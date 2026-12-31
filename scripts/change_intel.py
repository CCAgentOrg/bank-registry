#!/usr/bin/env python3
"""Daily change-intelligence collector for the .bank.in registry.

Reads the local registry snapshots under data/ and master/, compares them with
the compact baseline at cache/change-intel/last.json, and writes:

    cache/change-intel/<date>/intel.json   structured deltas + ranked candidates
    cache/change-intel/<date>/digest.md    short human-readable digest
    cache/change-intel/last.json           baseline (written atomically, last)

Deterministic: the same date + files + baseline produce the same output (no wall
clock; timestamps are derived from --date). Read-only on repo inputs, no network
calls, nothing written outside cache/.

Usage:
    python3 scripts/change_intel.py collect [--date YYYY-MM-DD] [--force-baseline]
    python3 scripts/change_intel.py show --date YYYY-MM-DD [--json]

The baseline records the date it was seeded for. `collect` refuses (exit 2) when
that baseline date is on or after --date, or when an existing same-day
intel.json with candidates would be overwritten by a run with fewer candidates,
unless --force-baseline is given.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CACHE = ROOT / "cache" / "change-intel"
BASELINE = CACHE / "last.json"
SCHEMA = 1
MAX_CANDIDATES = 10

STATUS_RANK = {
    "verified": 5,
    "defacement-verified": 5,
    "bank-confirmed": 5,
    "regulator-confirmed": 5,
    "reported": 3,
    "under-verification": 2,
    "claim-unverified": 1,
}

FLAG_SUBSTR = ("uat", "staging", "preprod", "sandbox", "backup", "demo")
FLAG_SEG = ("dev", "test", "admin", "stage")
FLAG_SEG_RE = re.compile(r"(?:^|[-_.])(" + "|".join(FLAG_SEG) + r")(?:[-_.0-9]|$)")


# --------------------------------------------------------------------------- io

def load_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json_atomic(path: Path, obj, compact: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if compact:
        text = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
    else:
        text = json.dumps(obj, ensure_ascii=False, indent=1) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def parse_date(value: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise SystemExit(f"invalid --date {value!r}: expected YYYY-MM-DD")


def digest(names) -> str:
    h = hashlib.sha256()
    for n in sorted(names):
        h.update(str(n).encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()[:16]


def json_digest(obj) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def age_days(ts, run_date: str):
    if not ts:
        return None
    try:
        return (date.fromisoformat(run_date) - date.fromisoformat(str(ts)[:10])).days
    except ValueError:
        return None


def clip(text, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(text if text is not None else "")).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit + 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return (cut or text[:limit]).rstrip() + "…"


def ev(ref, label, value, detail=None):
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(x) for x in value)
    elif isinstance(value, dict):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if isinstance(value, str):
        value = clip(value, 220)
    item = {"ref": ref, "label": clip(label, 120), "value": value}
    if detail:
        item["detail"] = clip(detail, 320)
    return item


# ------------------------------------------------------------------- snapshots

def load_all() -> dict:
    return {
        "hosts": load_json(DATA / "hosts.json", []),
        "lookup": load_json(DATA / "lookup.json", {}),
        "web": load_json(DATA / "probes" / "web.json", {}),
        "exposed": load_json(DATA / "probes" / "exposed.json", {}),
        "quality": load_json(DATA / "quality.json", {}),
        "changes": load_json(DATA / "changes.json", {}),
        "facts_log": load_json(ROOT / "master" / "bank-facts-log.json", {}),
        "incidents": load_json(DATA / "incidents.json", {}),
        "watch": load_json(ROOT / "master" / "incident-watch.json", {}),
        "review": load_json(ROOT / "master" / "review-queue.json", {}),
    }


def build_apex_index(lookup: dict) -> dict:
    """apex -> {id, name, category} for mapped banks, None for unmatched others."""
    idx: dict = {}
    for b in lookup.get("banks", []) or []:
        if not isinstance(b, dict):
            continue
        info = {"id": b.get("id", "") or "", "name": b.get("name", "") or "", "category": b.get("cat", "") or ""}
        for ap in b.get("apexes", []) or []:
            d = ap.get("d") if isinstance(ap, dict) else (ap if isinstance(ap, str) else "")
            if d and d not in idx:
                idx[d] = info
    for o in lookup.get("others", []) or []:
        if isinstance(o, dict) and o.get("d") and o["d"] not in idx:
            idx[o["d"]] = None
    return idx


def build_snapshot(D: dict, run_date: str):
    cur: dict = {"schema": SCHEMA, "date": run_date}
    ctx: dict = {}

    # --- hosts
    host_rows = [h for h in (D.get("hosts") or []) if isinstance(h, dict) and h.get("d")]
    hosts_by_name = {h["d"]: h for h in host_rows}
    by_status = Counter(h.get("s") for h in host_rows)
    apexes = sorted({h.get("a") for h in host_rows if h.get("a")})
    cur["hosts"] = {
        "total": len(host_rows),
        "by_status": {k: int(v) for k, v in sorted(by_status.items())},
        "apexes_count": len(apexes),
        "apexes": apexes,
        "hosts_sha": digest(hosts_by_name.keys()),
    }

    # --- lookup
    lookup = D.get("lookup") or {}
    apex_idx = build_apex_index(lookup)
    banks_by_id = {b.get("id"): b for b in (lookup.get("banks", []) or []) if isinstance(b, dict) and b.get("id")}
    others = [o for o in (lookup.get("others", []) or []) if isinstance(o, dict) and o.get("d")]
    cur["hosts"]["unmapped_apexes"] = sorted(a for a in apexes if a not in apex_idx)
    cur["lookup"] = {
        "banks": len(lookup.get("banks") or []),
        "others": len(others),
        "apexes": sorted(apex_idx.keys()),
        "unmapped_apexes": sorted(k for k, v in apex_idx.items() if v is None),
    }

    # --- probes (live files)
    web = D.get("web") or {}
    ws = web.get("summary", {}) if isinstance(web, dict) else {}
    grades = ws.get("grades", {}) or {}
    cur["probes"] = {
        "web": {
            "generated_at": web.get("generated_at", "") if isinstance(web, dict) else "",
            "hosts": ws.get("hosts", web.get("host_count") if isinstance(web, dict) else None),
            "responded": ws.get("responded"),
            "grades": {g: int(grades.get(g, 0) or 0) for g in ("A", "B", "C", "D", "F")},
            "cert_expired": ws.get("cert_expired"),
            "cert_none": ws.get("cert_none"),
            "cert_within_14d": ws.get("cert_within_14d"),
            "cert_within_30d": ws.get("cert_within_30d"),
            "chain_invalid": ws.get("chain_invalid"),
            "weak_tls": ws.get("weak_tls"),
            "hsts": ws.get("hsts"),
            "san_mismatch": ws.get("san_mismatch"),
        },
    }
    exposed = D.get("exposed") or {}
    es = exposed.get("summary", {}) if isinstance(exposed, dict) else {}
    marker = es.get("marker_hits", {}) if isinstance(es.get("marker_hits", {}), dict) else {}
    paths = es.get("paths", {}) if isinstance(es.get("paths", {}), dict) else {}
    marker_total = sum(v for v in marker.values() if isinstance(v, (int, float)) and not isinstance(v, bool))
    cur["probes"]["exposed"] = {
        "generated_at": exposed.get("generated_at", "") if isinstance(exposed, dict) else "",
        "hosts_probed": es.get("hosts_probed"),
        "hosts_with_response": es.get("hosts_with_response"),
        "hits_total": es.get("hits_total"),
        "marker_hits_total": marker_total if marker else None,
        "marker_hits": {k: int(v) for k, v in sorted(marker.items())},
        "paths": {k: int(v) for k, v in sorted(paths.items())},
    }

    # --- quality (data/quality.json)
    q = D.get("quality") or {}
    probe_files = {}
    for f in (q.get("probes") or {}).get("files", []) or []:
        if not isinstance(f, dict):
            continue
        probe_files[f.get("name", "")] = {
            "probe": f.get("probe", ""),
            "status": f.get("status", ""),
            "age_days": f.get("age_days"),
            "generated_at": f.get("generated_at", ""),
            "coverage_pct": f.get("coverage_pct"),
            "cadence": f.get("cadence", ""),
        }
    datasets = {}
    for f in (q.get("datasets") or {}).get("files", []) or []:
        if not isinstance(f, dict):
            continue
        datasets[f.get("path", "")] = {
            "class": f.get("class", ""),
            "as_of": f.get("as_of", ""),
            "age_days": f.get("age_days"),
            "status": f.get("status", ""),
        }
    completeness = q.get("completeness") or {}
    facts_q = q.get("facts") or {}
    events = [e for e in ((D.get("facts_log") or {}).get("events") or []) if isinstance(e, dict)]
    scope = q.get("scope") or {}
    if not scope:
        scope = {
            "snapshot": "",
            "hosts": cur["hosts"]["total"],
            "alive": by_status.get("a", 0),
            "silent": by_status.get("s", 0),
            "dead": by_status.get("d", 0),
            "apex_banks": cur["hosts"]["apexes_count"],
            "lookup_banks": cur["lookup"]["banks"],
            "unmatched_others": cur["lookup"]["others"],
        }
    facts_snap = {
        "as_of": facts_q.get("as_of", ""),
        "banks_in_scope": facts_q.get("banks_in_scope"),
        "banks_with_facts": facts_q.get("banks_with_facts"),
        "facts_accepted": facts_q.get("facts_accepted"),
        "holds": facts_q.get("holds"),
        "rejects": facts_q.get("rejects"),
        "stale": facts_q.get("stale"),
        "log_events": len(events),
        "log_accepted": sum(1 for e in events if e.get("decision") == "accept"),
        "log_holds": sum(1 for e in events if e.get("decision") == "hold"),
        "log_rejects": sum(1 for e in events if e.get("decision") == "reject"),
    }
    cur["quality"] = {
        "generated_at": q.get("generated_at", ""),
        "snapshot": q.get("snapshot", ""),
        "scope": scope,
        "probe_files": probe_files,
        "datasets": datasets,
        "stale_probes": sorted(n for n, p in probe_files.items() if p.get("status") == "stale"),
        "stale_datasets": sorted(p for p, d in datasets.items() if d.get("status") == "stale"),
        "completeness": {
            "as_of": completeness.get("as_of", ""),
            "totals": {k: v for k, v in sorted((completeness.get("totals") or {}).items())
                       if isinstance(v, (int, float)) and not isinstance(v, bool)},
        },
        "facts": facts_snap,
    }

    # --- changes.json
    changes = D.get("changes") or {}
    days = changes.get("days", []) or []
    latest_day = days[0] if days and isinstance(days[0], dict) else {}
    changes_latest = {
        "new_hosts_n": latest_day.get("new_hosts_n", len(latest_day.get("new_hosts", []) or [])),
        "deaths_n": latest_day.get("deaths_n", len(latest_day.get("deaths", []) or [])),
        "revived_n": latest_day.get("revived_n", len(latest_day.get("revived", []) or [])),
        "new_banks_n": latest_day.get("new_banks_n", len(latest_day.get("new_banks", []) or [])),
        "cert_expiring_30d_n": latest_day.get("cert_expiring_30d_n"),
        "grade_drops_n": latest_day.get("grade_drops_n", len(latest_day.get("grade_drops", []) or [])),
    } if latest_day else {}
    cur["changes"] = {
        "updated": changes.get("updated", ""),
        "latest_date": latest_day.get("date", ""),
        "latest_sha": json_digest(latest_day) if latest_day else "",
        "latest": changes_latest,
        "days_count": len(days),
    }

    # --- incidents
    incidents = D.get("incidents") or {}
    inc_map = incidents.get("incidents", {}) or {}
    q_inc = q.get("incidents", {}) or {}
    by_status_q = {row.get("status"): row.get("count") for row in (q_inc.get("by_status") or []) if isinstance(row, dict)}
    cur["incidents"] = {
        "updated": incidents.get("updated", ""),
        "snapshot": incidents.get("snapshot", ""),
        "window": incidents.get("window", {}) or {},
        "counts": incidents.get("counts", {}) or {},
        "verified": q_inc.get("verified"),
        "unverified": q_inc.get("unverified"),
        "by_status": by_status_q,
        "id_status": {k: (v.get("status", "") if isinstance(v, dict) else "") for k, v in sorted(inc_map.items())},
    }

    # --- watch + review queue
    watch_items = [w for w in ((D.get("watch") or {}).get("watch_items") or []) if isinstance(w, dict)]
    cur["watch"] = {
        "count": len(watch_items),
        "ids": sorted(w.get("id", "") for w in watch_items if w.get("id")),
    }
    review = D.get("review") or {}
    review_items = [r for r in (review.get("items") or []) if isinstance(r, dict)]
    cur["review_queue"] = {
        "total": len(review_items),
        "counts": {k: int(v) for k, v in sorted((review.get("counts") or {}).items())},
        "ids": sorted(f"{r.get('kind', '')}:{r.get('id') or ''}" for r in review_items),
    }

    ctx.update({
        "hosts_by_name": hosts_by_name,
        "apex_idx": apex_idx,
        "others_by_apex": {o["d"]: o for o in others},
        "banks_by_id": banks_by_id,
        "latest_day": latest_day,
        "events": events,
        "incident_map": inc_map,
        "status_class": incidents.get("status_classes", {}) or {},
        "watch_items": watch_items,
        "review_items": review_items,
        "quality_incidents": q_inc,
        "quality_datasets": datasets,
        "quality_probe_files": probe_files,
        "completeness": completeness,
    })
    return cur, ctx


# --------------------------------------------------------------------- deltas

def flatten_metrics(obj: dict, skip=("generated_at",)) -> dict:
    out = {}
    for k, v in (obj or {}).items():
        if k in skip or isinstance(v, bool):
            continue
        if isinstance(v, (int, float)):
            out[k] = v
        elif isinstance(v, dict):
            for kk, vv in v.items():
                if isinstance(vv, (int, float)) and not isinstance(vv, bool):
                    out[f"{k}.{kk}"] = vv
    return out


def changed_numbers(prev_m: dict, cur_m: dict) -> dict:
    out = {}
    for k in sorted(set(prev_m) | set(cur_m)):
        a, b = prev_m.get(k), cur_m.get(k)
        if a == b:
            continue
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            out[k] = {"previous": a, "current": b, "delta": b - a}
        else:
            out[k] = {"previous": a, "current": b, "delta": None}
    return out


def counter_diff(prev_d: dict, cur_d: dict) -> dict:
    out = {}
    for k in sorted(set(prev_d) | set(cur_d)):
        a, b = prev_d.get(k, 0), cur_d.get(k, 0)
        if a != b:
            out[k] = b - a
    return out


def compute_deltas(prev, cur, ctx, run_date):
    first = prev is None
    pq = (prev or {}).get("quality", {}) if prev else {}
    out: dict = {"first_run": first, "negatives": []}

    # --- probes
    probes_delta = {}
    for name in ("web", "exposed"):
        cp = cur["probes"].get(name, {})
        pp = ((prev or {}).get("probes", {}) or {}).get(name, {}) if prev else {}
        prev_age = age_days(pp.get("generated_at", ""), (prev or {}).get("date", "") or run_date) if prev else None
        cur_age = age_days(cp.get("generated_at", ""), run_date)
        if prev:
            m_prev = flatten_metrics(pp, skip=("generated_at",)) if name == "web" else {
                k: v for k, v in pp.items() if isinstance(v, (int, float)) and not isinstance(v, bool) and k != "generated_at"}
            m_cur = flatten_metrics(cp, skip=("generated_at",)) if name == "web" else {
                k: v for k, v in cp.items() if isinstance(v, (int, float)) and not isinstance(v, bool) and k != "generated_at"}
            metrics = changed_numbers(m_prev, m_cur)
            gen_changed = pp.get("generated_at", "") != cp.get("generated_at", "")
        else:
            metrics = {}
            gen_changed = None
        probes_delta[name] = {
            "generated_at": {"previous": pp.get("generated_at", "") if prev else "", "current": cp.get("generated_at", ""), "changed": gen_changed},
            "age_days": {"previous": prev_age, "current": cur_age},
            "metrics": metrics,
        }
    out["probes"] = probes_delta

    # --- hosts
    if prev:
        ph, ch = prev.get("hosts", {}) or {}, cur["hosts"]
        prev_apexes = set(ph.get("apexes", []) or [])
        cur_apexes = set(ch["apexes"])
        out["hosts"] = {
            "sha_changed": ph.get("hosts_sha") != ch["hosts_sha"],
            "total_delta": ch["total"] - (ph.get("total", 0) or 0),
            "by_status_delta": counter_diff(ph.get("by_status", {}) or {}, ch["by_status"]),
            "apexes_added": sorted(cur_apexes - prev_apexes),
            "apexes_removed": sorted(prev_apexes - cur_apexes),
            "unmapped_apexes": ch.get("unmapped_apexes", []),
        }
    else:
        out["hosts"] = None

    # --- lookup
    if prev:
        pl, cl = prev.get("lookup", {}) or {}, cur["lookup"]
        out["lookup"] = {
            "banks_delta": cl["banks"] - (pl.get("banks", 0) or 0),
            "others_delta": cl["others"] - (pl.get("others", 0) or 0),
            "apexes_added": sorted(set(cl["apexes"]) - set(pl.get("apexes", []) or [])),
            "apexes_removed": sorted(set(pl.get("apexes", []) or []) - set(cl["apexes"])),
        }
    else:
        out["lookup"] = None

    # --- changes.json latest entry (always included; novelty flagged)
    ch_now, ch_prev = cur["changes"], (prev or {}).get("changes") if prev else None
    entry_changed = None if not prev else (
        ch_prev.get("latest_date") != ch_now.get("latest_date") or ch_prev.get("latest_sha") != ch_now.get("latest_sha"))
    out["changes"] = {
        "latest_date": ch_now.get("latest_date", ""),
        "previous_latest_date": (ch_prev or {}).get("latest_date", "") if ch_prev else "",
        "entry_changed": entry_changed,
        "latest": ch_now.get("latest", {}),
    }

    # --- stale datasets / probe freshness
    cq = cur["quality"]
    st = {
        "current_datasets": cq["stale_datasets"],
        "current_probes": cq["stale_probes"],
        "new_datasets": [],
        "resolved_datasets": [],
        "new_probes": [],
        "dataset_age_changes": {},
        "probe_file_changes": {},
    }
    if prev:
        prev_stale_ds = set(pq.get("stale_datasets", []) or [])
        prev_stale_pr = set(pq.get("stale_probes", []) or [])
        st["new_datasets"] = sorted(set(cq["stale_datasets"]) - prev_stale_ds)
        st["resolved_datasets"] = sorted(prev_stale_ds - set(cq["stale_datasets"]))
        st["new_probes"] = sorted(set(cq["stale_probes"]) - prev_stale_pr)
        for p in sorted(cq["datasets"]):
            a = (pq.get("datasets", {}) or {}).get(p)
            b = cq["datasets"][p]
            if a and a.get("age_days") != b.get("age_days"):
                st["dataset_age_changes"][p] = {"previous": a.get("age_days"), "current": b.get("age_days")}
        for name in sorted(set(cq["probe_files"]) | set(pq.get("probe_files", {}) or {})):
            a = (pq.get("probe_files", {}) or {}).get(name, {})
            b = cq["probe_files"].get(name, {})
            diff = {}
            for k in ("status", "age_days", "generated_at", "coverage_pct"):
                if a.get(k) != b.get(k):
                    diff[k] = {"previous": a.get(k), "current": b.get(k)}
            if diff:
                st["probe_file_changes"][name] = diff
    out["stale"] = st

    # --- completeness
    comp_cur = cq.get("completeness", {}).get("totals", {})
    if prev:
        comp_prev = ((pq.get("completeness", {}) or {}).get("totals", {}) or {})
        out["completeness"] = {"metrics": changed_numbers(comp_prev, comp_cur)}
    else:
        out["completeness"] = {"metrics": {}}

    # --- facts
    cf = cq["facts"]
    if prev:
        pf = pq.get("facts", {}) or {}
        prev_n = int(pf.get("log_events", 0) or 0)
        cur_n = int(cf.get("log_events", 0) or 0)
        events = ctx["events"]
        new_events = events[prev_n:cur_n] if 0 <= prev_n <= cur_n else []
        new_by_decision = dict(sorted(Counter(e.get("decision", "") for e in new_events).items()))
        new_by_bank = dict(sorted(Counter(e.get("bank_id", "") for e in new_events).items()))
        out["facts"] = {
            "accepted": changed_numbers({"v": pf.get("facts_accepted")}, {"v": cf.get("facts_accepted")}).get("v"),
            "holds": changed_numbers({"v": pf.get("holds")}, {"v": cf.get("holds")}).get("v"),
            "banks_with_facts": changed_numbers({"v": pf.get("banks_with_facts")}, {"v": cf.get("banks_with_facts")}).get("v"),
            "new_events_n": len(new_events),
            "new_by_decision": new_by_decision,
            "new_by_bank": new_by_bank,
            "sample": [f"{e.get('bank_id', '')}.{e.get('field', '')} ({e.get('decision', '')})" for e in new_events[:5]],
        }
    else:
        out["facts"] = {"accepted": None, "holds": None, "banks_with_facts": None,
                        "new_events_n": None, "new_by_decision": {}, "new_by_bank": {}, "sample": []}

    # --- incidents
    ci = cur["incidents"]
    if prev:
        pi = prev.get("incidents", {}) or {}
        prev_map = pi.get("id_status", {}) or {}
        cur_map = ci["id_status"]
        status_changes = {}
        downgrades = []
        for k in sorted(set(prev_map) & set(cur_map)):
            if prev_map[k] != cur_map[k]:
                status_changes[k] = {"previous": prev_map[k], "current": cur_map[k]}
                if STATUS_RANK.get(cur_map[k], 3) < STATUS_RANK.get(prev_map[k], 3):
                    downgrades.append(k)
        numeric_prev = {"incidents": (pi.get("counts") or {}).get("incidents"), "banks": (pi.get("counts") or {}).get("banks"),
                        "apexes": (pi.get("counts") or {}).get("apexes"), "verified": pi.get("verified"),
                        "unverified": pi.get("unverified")}
        numeric_prev.update({f"status.{s}": c for s, c in (pi.get("by_status", {}) or {}).items()})
        numeric_cur = {"incidents": (ci.get("counts") or {}).get("incidents"), "banks": (ci.get("counts") or {}).get("banks"),
                       "apexes": (ci.get("counts") or {}).get("apexes"), "verified": ci.get("verified"),
                       "unverified": ci.get("unverified")}
        numeric_cur.update({f"status.{s}": c for s, c in (ci.get("by_status", {}) or {}).items()})
        out["incidents"] = {
            "updated": ci.get("updated", ""),
            "updated_changed": pi.get("updated", "") != ci.get("updated", ""),
            "new_ids": sorted(set(cur_map) - set(prev_map)),
            "removed_ids": sorted(set(prev_map) - set(cur_map)),
            "status_changes": status_changes,
            "downgrades": downgrades,
            "metrics": changed_numbers(
                {k: v for k, v in numeric_prev.items() if isinstance(v, (int, float))},
                {k: v for k, v in numeric_cur.items() if isinstance(v, (int, float))}),
        }
    else:
        out["incidents"] = {"updated": ci.get("updated", ""), "updated_changed": None, "new_ids": [],
                            "removed_ids": [], "status_changes": {}, "downgrades": [], "metrics": {}}

    # --- watch / review queue
    if prev:
        pw, cw = prev.get("watch", {}) or {}, cur["watch"]
        pr, cr = prev.get("review_queue", {}) or {}, cur["review_queue"]
        out["watch"] = {"count": cw["count"], "previous_count": pw.get("count"),
                        "added": sorted(set(cw["ids"]) - set(pw.get("ids", []) or [])),
                        "removed": sorted(set(pw.get("ids", []) or []) - set(cw["ids"]))}
        out["review_queue"] = {
            "total": cr["total"], "previous_total": pr.get("total"),
            "counts": cr["counts"], "counts_delta": counter_diff(pr.get("counts", {}) or {}, cr["counts"]),
            "added": sorted(set(cr["ids"]) - set(pr.get("ids", []) or [])),
            "removed": sorted(set(pr.get("ids", []) or []) - set(cr["ids"])),
        }
    else:
        out["watch"] = {"count": cur["watch"]["count"], "previous_count": None, "added": [], "removed": []}
        out["review_queue"] = {"total": cur["review_queue"]["total"], "previous_total": None,
                               "counts": cur["review_queue"]["counts"], "counts_delta": {}, "added": [], "removed": []}

    out["negatives"] = collect_negatives(prev, cur, out, ctx)
    return out


def collect_negatives(prev, cur, deltas, ctx) -> list:
    neg = []

    def add(label, previous, current, ref, detail=""):
        item = {"label": label, "previous": previous, "current": current, "ref": ref}
        if detail:
            item["detail"] = clip(detail, 240)
        neg.append(item)

    def metric(probe, key):
        entry = deltas["probes"].get(probe, {}).get("metrics", {}).get(key)
        return entry if entry and isinstance(entry.get("delta"), (int, float)) else None

    def threshold(probe, key, label, direction, ref):
        entry = metric(probe, key)
        if not entry:
            return
        d = entry["delta"]
        if (direction == "up" and d > 0) or (direction == "down" and d < 0):
            add(label, entry["previous"], entry["current"], ref, f"delta {d:+d}")

    for key, label, direction in (
        ("hosts", "web probe host count fell", "down"),
        ("responded", "web probe responding hosts fell", "down"),
        ("cert_expired", "expired certificates increased", "up"),
        ("cert_none", "hosts without a certificate increased", "up"),
        ("chain_invalid", "invalid certificate chains increased", "up"),
        ("grades.F", "web grade F count rose", "up"),
        ("grades.A", "web grade A count fell", "down"),
    ):
        threshold("web", key, label, direction, "data/probes/web.json#summary")

    entry = metric("exposed", "hosts_probed")
    if entry and entry["delta"] < 0:
        add("exposed sweep hosts_probed fell (rolling window)", entry["previous"], entry["current"],
            "data/probes/exposed.json#summary", f"delta {entry['delta']:+d}")
    entry = metric("exposed", "hits_total")
    if entry and entry["delta"] and entry["delta"] > 0:
        add("exposed path hits recorded increased", entry["previous"], entry["current"],
            "data/probes/exposed.json#summary", f"delta {entry['delta']:+d}; verify before any claim")

    st = deltas.get("stale", {})
    if st.get("new_datasets") or st.get("new_probes"):
        add("new stale datasets/probes", len((prev or {}).get("quality", {}).get("stale_datasets", []) or []) if prev else None,
            len(st.get("current_datasets", [])) + len(st.get("current_probes", [])), "data/quality.json#datasets.files",
            "new datasets: " + ", ".join(st.get("new_datasets", [])) + ("; new probes: " + ", ".join(st.get("new_probes", [])) if st.get("new_probes") else ""))
    for path, diff in sorted((st.get("dataset_age_changes") or {}).items()):
        a, b = diff.get("previous"), diff.get("current")
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and b > a:
            add(f"dataset aged: {path}", a, b, "data/quality.json#datasets.files", "age_days increased")
    for name, diff in sorted((st.get("probe_file_changes") or {}).items()):
        age = diff.get("age_days")
        status = diff.get("status")
        if (age and isinstance(age.get("current"), (int, float)) and isinstance(age.get("previous"), (int, float))
                and age["current"] > age["previous"]):
            add(f"probe snapshot aged: {name}", age["previous"], age["current"], "data/quality.json#probes.files",
                f"status {diff.get('status', {}).get('current', '')}" if status else "")
        elif status and status.get("current") == "stale" and status.get("previous") != "stale":
            add(f"probe snapshot became stale: {name}", status.get("previous"), status.get("current"),
                "data/quality.json#probes.files")

    facts_delta = deltas.get("facts", {})
    if facts_delta.get("holds") and facts_delta["holds"]["delta"] > 0:
        add("fact holds increased", facts_delta["holds"]["previous"], facts_delta["holds"]["current"],
            "master/bank-facts-log.json#events", f"delta {facts_delta['holds']['delta']:+d}")
    new_rejects = (facts_delta.get("new_by_decision") or {}).get("reject")
    if new_rejects:
        add("new fact reject decisions logged", 0, new_rejects, "master/bank-facts-log.json#events")
    if facts_delta.get("accepted") and facts_delta["accepted"]["delta"] < 0:
        add("accepted facts count fell", facts_delta["accepted"]["previous"], facts_delta["accepted"]["current"],
            "data/quality.json#facts")

    inc_delta = deltas.get("incidents", {})
    for inc_id in inc_delta.get("downgrades", []) or []:
        ch = (inc_delta.get("status_changes") or {}).get(inc_id, {})
        add(f"incident status downgraded: {inc_id}", ch.get("previous"), ch.get("current"),
            f"data/incidents.json#incidents.{inc_id}")
    for key, label, direction in (("verified", "verified incidents count fell", "down"),
                                  ("unverified", "unverified incidents count rose", "up")):
        entry = (inc_delta.get("metrics") or {}).get(key)
        if entry and isinstance(entry.get("delta"), (int, float)):
            if (direction == "up" and entry["delta"] > 0) or (direction == "down" and entry["delta"] < 0):
                add(label, entry["previous"], entry["current"], "data/quality.json#incidents", f"delta {entry['delta']:+d}")

    for key, entry in sorted((deltas.get("completeness", {}).get("metrics") or {}).items()):
        if key in ("missing_required_fact_instances", "banks") or not isinstance(entry.get("delta"), (int, float)):
            continue
        if entry["delta"] < 0:
            add(f"completeness metric fell: {key}", entry["previous"], entry["current"], "data/quality.json#completeness.totals", f"delta {entry['delta']:+d}")
    entry = (deltas.get("completeness", {}).get("metrics") or {}).get("missing_required_fact_instances")
    if entry and isinstance(entry.get("delta"), (int, float)) and entry["delta"] > 0:
        add("missing required fact instances increased", entry["previous"], entry["current"],
            "data/quality.json#completeness.totals", f"delta {entry['delta']:+d}")

    est = deltas.get("hosts")
    if est:
        if est["total_delta"] < 0:
            add("host estate shrank", cur["hosts"]["total"] - est["total_delta"], cur["hosts"]["total"], "data/hosts.json",
                "deaths outnumbered additions since baseline")
        if est["apexes_removed"]:
            add("apexes left the estate", len(est["apexes_removed"]), len(cur["hosts"]["apexes"]), "data/hosts.json",
                ", ".join(est["apexes_removed"][:8]))
    lt = deltas.get("lookup")
    if lt and lt["apexes_removed"]:
        add("lookup lost apex assignments", None, len(lt["apexes_removed"]), "data/lookup.json",
            ", ".join(lt["apexes_removed"][:8]))
    rq = deltas.get("review_queue", {})
    if rq.get("previous_total") is not None and rq["total"] > rq["previous_total"]:
        add("review queue grew", rq["previous_total"], rq["total"], "master/review-queue.json", ", ".join(rq.get("added", [])[:6]))
    return neg


# ----------------------------------------------------------------- candidates

def naming_flags(name: str, apex: str) -> list:
    """Heuristic label match: substrings uat/staging/preprod/sandbox/backup/demo and
    separator-delimited dev/test/admin/stage on labels left of the apex (or the apex label)."""
    name = (name or "").lower()
    apex = (apex or "").lower()
    parts = []
    if apex and name.endswith("." + apex) and name != apex:
        parts.append(("sub", name[: -(len(apex) + 1)]))
    elif name and name != apex:
        parts.append(("sub", name))
    if apex:
        parts.append(("apex", apex.split(".")[0]))
    elif name:
        parts.append(("apex", name.split(".")[0]))
    found = set()
    for where, text in parts:
        if not text:
            continue
        low = text.lower()
        for tok in FLAG_SUBSTR:
            if tok in low:
                found.add(f"{where}:{tok}")
        for m in FLAG_SEG_RE.finditer(low):
            found.add(f"{where}:{m.group(1)}")
    return sorted(found)


def bank_fields(ctx: dict, apex: str) -> dict:
    if not apex:
        return {}
    info = ctx["apex_idx"].get(apex)
    if not info:
        return {"bank_apex": apex}
    return {"bank_id": info["id"], "bank_name": info["name"], "category": info["category"], "bank_apex": apex}


def make_candidate(kind, title, severity, novelty, evidence, signals, angle, bank=None) -> dict:
    c = {"kind": kind, "title": title}
    if bank:
        for k in ("bank_id", "bank_name", "category", "bank_apex"):
            if bank.get(k):
                c[k] = bank[k]
    c.update({
        "severity": severity,
        "novelty": novelty,
        "evidence": evidence,
        "signals": signals,
        "suggested_angle": angle,
    })
    return c


def build_candidates(run_date: str, D: dict, cur: dict, deltas: dict, ctx: dict, first_run: bool) -> list:
    items: list = []  # (score, candidate)
    cq = cur["quality"]
    changes_latest = cur["changes"].get("latest", {}) or {}
    latest_date = cur["changes"].get("latest_date", "")
    latest_day = ctx["latest_day"]
    entry_changed = deltas.get("changes", {}).get("entry_changed")
    changes_new = first_run or bool(entry_changed)

    def novelty(is_new: bool) -> str:
        if first_run:
            return "first-run"
        return "new" if is_new else "standing"

    # 1. naming flags on new hosts / new apexes
    new_hosts = [h for h in (latest_day.get("new_hosts", []) or []) if isinstance(h, dict) and h.get("d")]
    flagged = []
    for h in new_hosts:
        flags = naming_flags(h.get("d", ""), h.get("a", ""))
        if flags:
            cur_h = ctx["hosts_by_name"].get(h["d"]) or h
            flagged.append({"d": h["d"], "a": h.get("a", ""), "s": cur_h.get("s", ""), "flags": flags})
    flagged_apexes = []
    for apex in (latest_day.get("new_banks", []) or []):
        flags = naming_flags(apex, apex)
        if flags:
            flagged_apexes.append({"a": apex, "flags": flags})
    if flagged or flagged_apexes:
        by_apex = Counter(f["a"] for f in flagged if f.get("a"))
        top_apex = sorted(by_apex.items(), key=lambda kv: (-kv[1], kv[0]))[0][0] if by_apex else flagged_apexes[0]["a"]
        bank = bank_fields(ctx, top_apex)
        alive = sum(1 for f in flagged if f["s"] == "a")
        silent = sum(1 for f in flagged if f["s"] == "s")
        n_flag = len(flagged) + len(flagged_apexes)
        score = 88 + (2 if alive else 0) - (0 if changes_new else 8)
        evidence = [
            ev("data/changes.json#days[0].new_hosts", "new hosts in latest change day", latest_date or "unknown",
               f"{len(new_hosts)} new hosts listed; {len(flagged)} match naming flags"),
        ]
        if flagged:
            evidence.append(ev("data/hosts.json", "flagged hosts in current estate", f"{alive} alive / {silent} silent",
                               "; ".join(f"{f['d']} ({f['s'] or '?'}; {','.join(f['flags'])})" for f in flagged[:8])))
        if flagged_apexes:
            evidence.append(ev("data/changes.json#days[0].new_banks", "new apexes matching naming flags",
                               [x["a"] for x in flagged_apexes]))
        if bank:
            evidence.append(ev("data/lookup.json", "bank mapping for most-affected apex",
                               bank.get("bank_name") or "(unmapped apex)", top_apex))
        if flagged and flagged_apexes:
            title = f"{n_flag} new hosts/apexes carry test, UAT or admin-style names"
        elif flagged:
            title = f"{n_flag} new host(s) carry test, UAT or admin-style names"
        else:
            title = f"{n_flag} new apex(es) carry test, UAT or admin-style names"
        items.append((score, make_candidate(
            "naming-flags", title, "medium", novelty(changes_new), evidence,
            {
                "new_hosts_n": len(new_hosts),
                "flagged_hosts": [f["d"] for f in flagged][:12],
                "flagged_apexes": [x["a"] for x in flagged_apexes][:6],
                "flags_by_host": {f["d"]: f["flags"] for f in flagged[:12]},
                "alive": alive,
                "silent": silent,
                "rule": "heuristic label match: uat/staging/preprod/sandbox/backup/demo substrings; dev/test/admin/stage as segments",
            },
            "Identify what the flagged names actually serve (title, certificate, redirect) with passive checks only, then ask "
            "the bank whether QA/UAT hosts are meant to be publicly resolvable. A test-style name is a question, not a breach.",
            bank=bank)))

    # 2. new hosts (latest change day)
    if new_hosts:
        n_new = changes_latest.get("new_hosts_n", len(new_hosts)) or len(new_hosts)
        by_status = Counter((ctx["hosts_by_name"].get(h["d"]) or h).get("s", "") for h in new_hosts)
        by_apex = Counter(h.get("a", "") for h in new_hosts if h.get("a"))
        top_apexes = sorted(by_apex.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
        # attach a bank only when one apex clearly leads; an estate-wide list spans several banks
        lead_apex = top_apexes[0][0] if top_apexes and (len(top_apexes) == 1 or top_apexes[0][1] > top_apexes[1][1]) else ""
        bank = bank_fields(ctx, lead_apex) if lead_apex else {}
        score = 72 + (4 if n_new >= 10 else 0) - (0 if changes_new else 10)
        evidence = [
            ev("data/changes.json#days[0].new_hosts", "new hosts in latest change day", n_new, f"date {latest_date}"),
            ev("data/hosts.json", "new hosts by current status",
               ", ".join(f"{k or '?'} {v}" for k, v in sorted(by_status.items())),
               "; ".join(sorted(h["d"] for h in new_hosts)[:8])),
            ev("data/changes.json#days[0].new_hosts", "new hosts by apex",
               ", ".join(f"{a} ({n})" for a, n in top_apexes)),
        ]
        if bank:
            evidence.append(ev("data/lookup.json", "bank for the most-affected apex", bank.get("bank_name") or "(unmapped apex)", bank.get("bank_apex")))
        items.append((score, make_candidate(
            "new-hosts", f"{n_new} new hosts joined the .bank.in estate on {latest_date}", "medium", novelty(changes_new), evidence,
            {
                "new_hosts_n": n_new,
                "latest_date": latest_date,
                "by_status": {k: int(v) for k, v in sorted(by_status.items())},
                "by_apex_top": [{"apex": a, "hosts": n} for a, n in top_apexes],
                "sample": sorted(h["d"] for h in new_hosts)[:10],
            },
            "Group the new hosts by what they appear to be (payments, BBPS, UPI, internal tooling) and pick one bank-verifiable "
            "fact per host, not a list dump. A new host is a lead to check passively, not a finding by itself.",
            bank=bank)))

    # 3. new apexes (latest change day)
    new_banks = [a for a in (latest_day.get("new_banks", []) or []) if a]
    if new_banks:
        host_counts = Counter(h.get("a") for h in (D.get("hosts") or []) if isinstance(h, dict) and h.get("a") in set(new_banks))
        mapped = []
        for a in new_banks:
            info = ctx["apex_idx"].get(a)
            other = ctx["others_by_apex"].get(a) or {}
            mapped.append({"apex": a, "mapped": bool(info), "in_lookup": a in ctx["apex_idx"],
                           "bank_id": info["id"] if info else "", "bank_name": info["name"] if info else "",
                           "category": info["category"] if info else "",
                           "hosts": int(host_counts.get(a, 0)), "flags": naming_flags(a, a),
                           "other": {k: other.get(k) for k in ("h", "a", "s", "dl", "ht", "created", "first", "reg", "del", "nsc", "inz", "https", "regr")}})
        unmapped = [m["apex"] for m in mapped if not m["mapped"]]
        top = sorted(mapped, key=lambda m: (0 if m["mapped"] else 1, -m["hosts"], m["apex"]))[0]
        bank = bank_fields(ctx, top["apex"])
        score = 76 + (4 if unmapped else 0) - (0 if changes_new else 10)
        state_bits = []
        for m in mapped[:8]:
            o = m["other"]
            if m["mapped"]:
                state_bits.append(f"{m['apex']} -> {m['bank_name']} ({m['category']})")
            elif m["in_lookup"]:
                state_bits.append(
                    f"{m['apex']} -> unmatched in lookup others (hosts {o.get('h')}, alive {o.get('a')}, "
                    f"registered {o.get('reg')}, delegated {o.get('del')}, ns {o.get('nsc')}, https {o.get('https')}"
                    + (f", registrant {o.get('regr')}" if o.get("regr") else "") + ")")
            else:
                state_bits.append(f"{m['apex']} -> not in lookup")
        evidence = [
            ev("data/changes.json#days[0].new_banks", "new apexes in latest change day", new_banks, f"date {latest_date}"),
            ev("data/lookup.json", "lookup mapping for new apexes",
               f"{len(new_banks) - len(unmapped)} bank-mapped / {len(unmapped)} unmatched", "; ".join(state_bits)),
            ev("data/hosts.json", "hosts under new apexes", ", ".join(f"{m['apex']} ({m['hosts']})" for m in mapped[:8])),
        ]
        if any(m["flags"] for m in mapped):
            evidence.append(ev("data/changes.json#days[0].new_banks", "new apexes with test-style names",
                               [m["apex"] for m in mapped if m["flags"]]))
        items.append((score, make_candidate(
            "new-apexes", f"{len(new_banks)} new .bank.in apex(es) appeared on {latest_date}: " + ", ".join(new_banks[:4]) + ("…" if len(new_banks) > 4 else ""),
            "medium", novelty(changes_new), evidence,
            {
                "new_apexes": new_banks,
                "mapped": [{"apex": m["apex"], "bank_id": m["bank_id"], "bank_name": m["bank_name"], "category": m["category"]} for m in mapped if m["mapped"]],
                "unmapped": unmapped,
                "unmapped_detail": [{"apex": m["apex"], "in_lookup_others": m["in_lookup"],
                                     "hosts": m["hosts"], "alive": (m["other"] or {}).get("a"),
                                     "registered": (m["other"] or {}).get("reg"), "delegated": (m["other"] or {}).get("del"),
                                     "ns": (m["other"] or {}).get("nsc"), "https": (m["other"] or {}).get("https"),
                                     "registrant": (m["other"] or {}).get("regr") or ""} for m in mapped if not m["mapped"]],
                "hosts_per_apex": {m["apex"]: m["hosts"] for m in mapped},
                "flags": {m["apex"]: m["flags"] for m in mapped if m["flags"]},
            },
            "A new apex usually means a new bank listing or a fresh delegation. Confirm which bank (or co-operative) it belongs to "
            "and whether lookup.json still needs a mapping; ask before attaching a name to an unmapped apex.",
            bank=bank)))

    # 4. deaths
    deaths = [x for x in (latest_day.get("deaths", []) or []) if isinstance(x, dict) and x.get("d")]
    if deaths:
        apex_deaths = [x for x in deaths if x.get("d") == x.get("a")]
        top = sorted(deaths, key=lambda x: (0 if x.get("d") == x.get("a") else 1, x.get("d", "")))[0]
        bank = bank_fields(ctx, top.get("a", ""))
        score = (78 if apex_deaths else 66) - (0 if changes_new else 10)
        cur_states = []
        for x in deaths[:8]:
            h = ctx["hosts_by_name"].get(x["d"], {})
            cur_states.append(f"{x['d']} (was {x.get('was', '?')}, now {h.get('s', '?')}, fl {h.get('fl', '?')})")
        title = f"{len(deaths)} host(s) marked dead on {latest_date}" + (
            f", including apex {apex_deaths[0]['d']}" if apex_deaths else "")
        evidence = [
            ev("data/changes.json#days[0].deaths", "deaths in latest change day", len(deaths),
               "; ".join(f"{x['d']} (was {x.get('was', '?')})" for x in deaths[:8])),
            ev("data/hosts.json", "current state of dead hosts", f"{sum(1 for x in deaths if (ctx['hosts_by_name'].get(x['d']) or {}).get('s') == 'd')} of {len(deaths)} now status d",
               "; ".join(cur_states)),
        ]
        items.append((score, make_candidate(
            "host-deaths", title, "high" if apex_deaths else "medium", novelty(changes_new), evidence,
            {"deaths_n": len(deaths), "deaths": [{"d": x.get("d"), "a": x.get("a"), "was": x.get("was")} for x in deaths[:12]],
             "apex_deaths": [x["d"] for x in apex_deaths]},
            "A dead apex is a real change in the bank's public surface: check whether it now 404s, moved, or lapsed, and say "
            "plainly that a dead host is not proof of anything beyond what the probe recorded.",
            bank=bank)))

    # 5. revivals
    revived = [x for x in (latest_day.get("revived", []) or []) if isinstance(x, dict) and x.get("d")]
    if revived:
        top = sorted(revived, key=lambda x: x.get("d", ""))[0]
        bank = bank_fields(ctx, top.get("a", ""))
        score = 60 - (0 if changes_new else 10)
        evidence = [
            ev("data/changes.json#days[0].revived", "revived hosts in latest change day", len(revived),
               "; ".join(f"{x['d']} (was {x.get('was', 'd')}, now {x.get('now', '?')})" for x in revived[:8])),
            ev("data/hosts.json", "current status of revived hosts",
               ", ".join(sorted({(ctx["hosts_by_name"].get(x["d"]) or {}).get("s", "?") for x in revived}))),
        ]
        items.append((score, make_candidate(
            "host-revivals", f"{len(revived)} previously dead host(s) came back on {latest_date}", "low", novelty(changes_new), evidence,
            {"revived_n": len(revived), "revived": [{"d": x.get("d"), "a": x.get("a"), "now": x.get("now")} for x in revived[:12]]},
            "Revivals often mean a re-delegation or a domain returning to service; confirm what the host now serves before "
            "treating it as either good or bad news.", bank=bank)))

    # 6. certificate cliff
    pw = cur["probes"]["web"]
    web_m = deltas["probes"]["web"]["metrics"]
    if pw.get("hosts") is not None and (pw.get("cert_within_14d") is not None or pw.get("cert_within_30d") is not None):
        d14 = (web_m.get("cert_within_14d") or {}).get("delta")
        dexp = (web_m.get("cert_expired") or {}).get("delta")
        changed = bool(d14) or bool(dexp)
        score = 76 + (6 if (d14 or 0) > 0 else 0) + (4 if (dexp or 0) > 0 else 0) - (0 if (changed or first_run) else 10)
        cert_list = sorted([x for x in (latest_day.get("cert_expiring", []) or []) if isinstance(x, dict)],
                           key=lambda x: (x.get("days", 999), x.get("d", "")))
        top_host = cert_list[0] if cert_list else None
        apex = ((ctx["hosts_by_name"].get(top_host["d"]) or {}).get("a", "") if top_host else "")
        bank = bank_fields(ctx, apex)
        evidence = [
            ev("data/probes/web.json#summary", "certificate expiry counts",
               f"expired {pw.get('cert_expired')} · within 14d {pw.get('cert_within_14d')} · within 30d {pw.get('cert_within_30d')} · no cert {pw.get('cert_none')}",
               f"web probe generated_at {pw.get('generated_at', '')}; {pw.get('hosts')} hosts"),
            ev("data/changes.json#days[0].cert_expiring_30d_n", "hosts with certs expiring within 30d (change day)", changes_latest.get("cert_expiring_30d_n"),
               f"date {latest_date}"),
        ]
        if changed:
            bits = []
            if d14:
                e = web_m["cert_within_14d"]
                bits.append(f"within_14d {e['previous']}→{e['current']}")
            if dexp:
                e = web_m["cert_expired"]
                bits.append(f"expired {e['previous']}→{e['current']}")
            evidence.append(ev("cache/change-intel/last.json", "certificate metrics since baseline", "; ".join(bits)))
        if cert_list:
            evidence.append(ev("data/changes.json#days[0].cert_expiring", "soonest expiring certs on the change day",
                               "; ".join(f"{x['d']} ({x.get('days')}d)" for x in cert_list[:5])))
        items.append((score, make_candidate(
            "cert-cliff", f"{pw.get('cert_within_30d')} hosts have certs expiring within 30 days ({pw.get('cert_within_14d')} within 14); {pw.get('cert_expired')} already expired",
            "high" if ((d14 or 0) > 0 or (dexp or 0) > 0) else "medium", novelty(changed), evidence,
            {"cert_expired": pw.get("cert_expired"), "cert_none": pw.get("cert_none"),
             "cert_within_14d": pw.get("cert_within_14d"), "cert_within_30d": pw.get("cert_within_30d"),
             "cert_expiring_30d_n_change_day": changes_latest.get("cert_expiring_30d_n"),
             "delta": {k: v for k, v in web_m.items() if k.startswith("cert_")},
             "sample_soonest": [{"d": x["d"], "days": x.get("days")} for x in cert_list[:6]]},
            "A renewal cliff is an operational risk, not an incident: track whether the same names are reissued before expiry and "
            "say which side (bank, vendor, shared host) holds the certificate.",
            bank=bank)))

    # 7. web grades
    pg = pw.get("grades", {}) or {}
    if pg:
        f_delta = (web_m.get("grades.F") or {}).get("delta")
        a_delta = (web_m.get("grades.A") or {}).get("delta")
        grade_drops_n = changes_latest.get("grade_drops_n", 0) or 0
        erosion = bool((f_delta or 0) > 0 or (a_delta or 0) < 0 or grade_drops_n)
        score = 64 + (10 if erosion else 0) - (0 if (erosion or first_run) else 8)
        evidence = [
            ev("data/probes/web.json#summary", "web trust grade distribution",
               ", ".join(f"{g} {pg.get(g, 0)}" for g in ("A", "B", "C", "D", "F")),
               f"{pw.get('hosts')} hosts probed; {pw.get('responded')} responded; generated_at {pw.get('generated_at', '')}"),
            ev("data/probes/web.json#summary", "TLS and header gaps",
               f"no cert {pw.get('cert_none')} · chain invalid {pw.get('chain_invalid')} · weak TLS {pw.get('weak_tls')} · HSTS {pw.get('hsts')} · SAN mismatch {pw.get('san_mismatch')}"),
            ev("data/changes.json#days[0].grade_drops_n", "grade drops recorded on the change day", grade_drops_n, f"date {latest_date}"),
        ]
        if f_delta or a_delta:
            evidence.append(ev("cache/change-intel/last.json", "grade counts since baseline",
                               f"F {f_delta or 0:+d}, A {a_delta or 0:+d}"))
        items.append((score, make_candidate(
            "web-grades", f"Web trust grades: {pg.get('A', 0)} A and {pg.get('F', 0)} F across {pw.get('hosts')} probed hosts",
            "medium", novelty(erosion), evidence,
            {"grades": pg, "grades_delta": {k: v for k, v in web_m.items() if k.startswith("grades.")},
             "hosts": pw.get("hosts"), "responded": pw.get("responded"), "cert_none": pw.get("cert_none"),
             "chain_invalid": pw.get("chain_invalid"), "weak_tls": pw.get("weak_tls"), "grade_drops_n": grade_drops_n},
            "Grade F is a floor, not a finding: explain the specific missing control (no certificate, broken chain, weak TLS) "
            "from the probe numbers and resist ranking banks on a letter alone.")))

    # 8. exposed-path sweep
    pe = cur["probes"]["exposed"]
    pem = deltas["probes"]["exposed"]["metrics"]
    if pe.get("hosts_probed") is not None:
        scope_alive = (cq.get("scope") or {}).get("alive")
        share = round(100.0 * pe["hosts_probed"] / scope_alive, 1) if scope_alive else None
        delta_p = (pem.get("hosts_probed") or {}).get("delta")
        delta_h = (pem.get("hits_total") or {}).get("delta")
        changed = bool(delta_p) or bool(delta_h)
        score = 62 + (4 if changed else 0) - (0 if (changed or first_run) else 6)
        evidence = [
            ev("data/probes/exposed.json#summary", "exposed-path sweep totals",
               f"{pe.get('hits_total')} hits across {pe.get('hosts_probed')} hosts probed ({pe.get('hosts_with_response')} responded)",
               f"coverage {share}% of {scope_alive} alive hosts; generated_at {pe.get('generated_at', '')}"),
            ev("data/probes/exposed.json#summary.marker_hits", "content-marker hits (stronger than status-200 hits)", pe.get("marker_hits_total"),
               "; ".join(f"{k} {v}" for k, v in (pe.get("marker_hits") or {}).items() if v) or "none"),
            ev("data/probes/exposed.json#summary.paths", "recorded path hits",
               ", ".join(f"{k} {v}" for k, v in sorted((pe.get("paths") or {}).items()))),
            ev("data/quality.json#probes.files", "exposed probe coverage and freshness",
               f"status {(cq.get('probe_files', {}).get('exposed.json') or {}).get('status')} · age {(cq.get('probe_files', {}).get('exposed.json') or {}).get('age_days')}d · coverage {(cq.get('probe_files', {}).get('exposed.json') or {}).get('coverage_pct')}%"),
        ]
        if changed:
            evidence.append(ev("cache/change-intel/last.json", "exposed sweep since baseline",
                               f"hosts_probed {delta_p or 0:+d}, hits_total {delta_h or 0:+d}"))
        items.append((score, make_candidate(
            "exposed-hits", f"Exposed-path sweep: {pe.get('hits_total')} recorded hits across {pe.get('hosts_probed')} hosts, {pe.get('marker_hits_total')} marker matches",
            "medium", novelty(changed), evidence,
            {"hosts_probed": pe.get("hosts_probed"), "hosts_with_response": pe.get("hosts_with_response"),
             "hits_total": pe.get("hits_total"), "marker_hits_total": pe.get("marker_hits_total"),
             "marker_hits": pe.get("marker_hits"), "paths": pe.get("paths"), "coverage_of_alive_pct": share,
             "delta": {"hosts_probed": delta_p, "hits_total": delta_h}},
            "This is a rolling sweep, not a census: state the covered share and never fetch the flagged paths yourself. A 200 "
            "response is a soft-404/tarpit candidate until a passive check or the bank confirms what the path returns.")))

    # 9. stale snapshots
    st = deltas["stale"]
    stale_probes, stale_ds = cq["stale_probes"], cq["stale_datasets"]
    if stale_probes or stale_ds:
        new_stale = bool(st["new_datasets"] or st["new_probes"])
        ages = [p.get("age_days") for p in cq["probe_files"].values() if isinstance(p.get("age_days"), (int, float))]
        ages += [d.get("age_days") for d in cq["datasets"].values() if isinstance(d.get("age_days"), (int, float))]
        max_age = max(ages) if ages else None
        fresh_probes = sorted(n for n, p in cq["probe_files"].items() if p.get("status") == "fresh")
        untimestamped = sorted(p for p, d in cq["datasets"].items() if not d.get("as_of"))
        score = 80 + (8 if new_stale else 0) - (0 if (new_stale or first_run) else 10)
        title = f"{len(stale_probes)} probe snapshot(s) and {len(stale_ds)} dataset(s) are stale (oldest {max_age} days)"
        evidence = [
            ev("data/quality.json#probes.files", "stale probe snapshots",
               f"{len(stale_probes)} of {len(cq['probe_files'])} probe files",
               "; ".join(f"{n} (age {cq['probe_files'][n].get('age_days')}d, {cq['probe_files'][n].get('cadence', '')})" for n in stale_probes)),
            ev("data/quality.json#datasets.files", "stale datasets",
               ", ".join(f"{p} (age {cq['datasets'][p].get('age_days')}d)" for p in stale_ds),
               f"{len(stale_ds)} of {len(cq['datasets'])} timed datasets; {len(untimestamped)} datasets have no timestamp"),
            ev("data/quality.json#probes.files", "fresh probe files", ", ".join(fresh_probes) or "none",
               f"quality generated_at {cq.get('generated_at', '')}"),
        ]
        if new_stale:
            evidence.append(ev("cache/change-intel/last.json", "newly stale since baseline",
                               sorted(st["new_datasets"] + st["new_probes"])))
        items.append((score, make_candidate(
            "stale-data", title, "high" if new_stale else "medium", novelty(new_stale), evidence,
            {"stale_probes": stale_probes, "stale_datasets": stale_ds, "max_age_days": max_age,
             "fresh_probes": fresh_probes, "untimestamped_datasets": untimestamped,
             "new_stale_probes": st["new_probes"], "new_stale_datasets": st["new_datasets"],
             "probe_file_changes": st["probe_file_changes"]},
            "Any poster that leans on the stale DNS/mail/transport probes must carry a vintage stamp. Lead with what is fresh "
            "(web, exposed) and name which claims the stale snapshots cannot support.")))

    # 10. facts ledger
    cf = cq["facts"]
    fd = deltas["facts"]
    if cf.get("facts_accepted") is not None:
        new_n = fd.get("new_events_n") or 0
        new_by_decision = fd.get("new_by_decision") or {}
        new_acc = int(new_by_decision.get("accept", 0) or 0)
        new_hold = int(new_by_decision.get("hold", 0) or 0)
        changed = new_n > 0
        banks_scope, banks_facts = cf.get("banks_in_scope"), cf.get("banks_with_facts")
        pct = round(100.0 * banks_facts / banks_scope, 1) if banks_scope and banks_facts is not None else None
        score = 56 + (10 if changed else 0) + (2 if fd.get("holds") and (fd["holds"].get("delta") or 0) > 0 else 0) - (0 if (changed or first_run) else 6)
        title = f"Fact ledger: {cf.get('facts_accepted')} accepted, {cf.get('holds')} held across {banks_facts}/{banks_scope} banks"
        if changed:
            title += f"; {new_acc} new accept(s), {new_hold} new hold(s) since baseline"
        evidence = [
            ev("data/quality.json#facts", "reviewed bank-profile facts",
               f"accepted {cf.get('facts_accepted')} · holds {cf.get('holds')} · rejects {cf.get('rejects')} · banks with facts {banks_facts}/{banks_scope}",
               f"as_of {cf.get('as_of', '')}"),
            ev("master/bank-facts-log.json#events", "audit log events", cf.get("log_events"),
               f"accept {cf.get('log_accepted')} · hold {cf.get('log_holds')} · reject {cf.get('log_rejects')}"
               + (f"; new sample: {'; '.join(fd.get('sample', [])[:3])}" if fd.get("sample") else "")),
            ev("data/quality.json#completeness.totals", "profile completeness",
               f"missing required fact instances {(ctx['completeness'].get('totals') or {}).get('missing_required_fact_instances')}",
               f"banks in scope {(ctx['completeness'].get('totals') or {}).get('banks')}; with reviewed facts {(ctx['completeness'].get('totals') or {}).get('with_reviewed_facts')}"),
        ]
        items.append((score, make_candidate(
            "facts-ledger", title, "medium" if changed else "low", novelty(changed), evidence,
            {"facts_accepted": cf.get("facts_accepted"), "holds": cf.get("holds"), "rejects": cf.get("rejects"),
             "banks_with_facts": banks_facts, "banks_in_scope": banks_scope, "banks_with_facts_pct": pct,
             "new_events_n": fd.get("new_events_n"), "new_by_decision": new_by_decision,
             "new_by_bank": fd.get("new_by_bank"), "sample_new_events": fd.get("sample"),
             "missing_required_fact_instances": (ctx["completeness"].get("totals") or {}).get("missing_required_fact_instances")},
            "Fact coverage is still a small slice of the estate: pick one newly accepted fact that changes what readers know "
            "about a bank, cite its source, and say what remains unreviewed.")))

    # 11. incidents
    ci = cur["incidents"]
    cd = deltas["incidents"]
    inc_map = ctx["incident_map"]
    qi = ctx["quality_incidents"]

    def incident_brief(inc_id: str) -> dict:
        it = inc_map.get(inc_id) or {}
        return {"id": inc_id, "date": it.get("date", ""), "status": it.get("status", ""),
                "title": clip(it.get("title", ""), 140), "banks": it.get("banks", []) or [],
                "apexes": it.get("apexes", []) or []}

    if cd.get("new_ids"):
        ids = cd["new_ids"]
        briefs = [incident_brief(i) for i in ids[:5]]
        top = briefs[0]
        bank = {}
        if top["banks"]:
            b = ctx["banks_by_id"].get(top["banks"][0])
            apex = (top["apexes"] or [""])[0]
            if b:
                bank = {"bank_id": b.get("id", ""), "bank_name": b.get("name", ""), "category": b.get("cat", ""), "bank_apex": apex}
            elif apex:
                bank = bank_fields(ctx, apex)
        evidence = [
            ev("data/incidents.json#counts", "incident ledger counts",
               f"{((ci.get('counts') or {}).get('incidents'))} incidents / {((ci.get('counts') or {}).get('banks'))} banks / {((ci.get('counts') or {}).get('apexes'))} apexes",
               f"updated {ci.get('updated', '')}"),
            ev("data/quality.json#incidents", "verification split",
               f"verified {ci.get('verified')} · unverified {ci.get('unverified')}",
               "; ".join(f"{k} {v}" for k, v in sorted((ci.get('by_status') or {}).items()))),
        ]
        for b in briefs[:3]:
            evidence.append(ev(f"data/incidents.json#incidents.{b['id']}", "new incident entry",
                               f"{b['status']} · {b['date']}", b["title"]))
        if cd.get("status_changes"):
            evidence.append(ev("cache/change-intel/last.json", "status changes since baseline",
                               "; ".join(f"{k}: {v['previous']}→{v['current']}" for k, v in list(cd["status_changes"].items())[:5])))
        items.append((92, make_candidate(
            "incidents-new", f"{len(ids)} new incident ledger entr{'y' if len(ids) == 1 else 'ies'} since baseline: {briefs[0]['id']}",
            "high", "new", evidence,
            {"new_ids": ids, "new_entries": briefs, "status_changes": cd.get("status_changes"),
             "counts": ci.get("counts"), "verified": ci.get("verified"), "unverified": ci.get("unverified"),
             "by_status": ci.get("by_status"), "updated": ci.get("updated")},
            "Report the status exactly as the ledger holds it (bank-confirmed, reported, claim-unverified) and carry the "
            "primary source forward; never promote a claim to verified because it is new.",
            bank=bank)))
    elif first_run or cd.get("updated_changed") or cd.get("status_changes") or cd.get("removed_ids"):
        briefs = sorted(
            [incident_brief(i) for i in list(inc_map.keys())[:400]],
            key=lambda b: (b["date"], b["id"]), reverse=True)[:3]
        changed = bool(cd.get("updated_changed")) and not first_run or bool(cd.get("status_changes")) or bool(cd.get("removed_ids"))
        latest = briefs[0] if briefs else None
        bank = {}
        if latest and latest["banks"]:
            b = ctx["banks_by_id"].get(latest["banks"][0])
            apex = (latest["apexes"] or [""])[0]
            if b:
                bank = {"bank_id": b.get("id", ""), "bank_name": b.get("name", ""), "category": b.get("cat", ""), "bank_apex": apex}
        evidence = [
            ev("data/incidents.json#counts", "incident ledger counts",
               f"{((ci.get('counts') or {}).get('incidents'))} incidents / {((ci.get('counts') or {}).get('banks'))} banks / {((ci.get('counts') or {}).get('apexes'))} apexes",
               f"updated {ci.get('updated', '')}; window {((ci.get('window') or {}).get('from'))}..{((ci.get('window') or {}).get('to'))}"),
            ev("data/quality.json#incidents", "verification split",
               f"verified {ci.get('verified')} · unverified {ci.get('unverified')}",
               "; ".join(f"{k} {v}" for k, v in sorted((ci.get('by_status') or {}).items()))),
        ]
        for b in briefs:
            evidence.append(ev(f"data/incidents.json#incidents.{b['id']}", "recent incident entry",
                               f"{b['status']} · {b['date']}", b["title"]))
        if cd.get("status_changes"):
            evidence.append(ev("cache/change-intel/last.json", "status changes since baseline",
                               "; ".join(f"{k}: {v['previous']}→{v['current']}" for k, v in list(cd["status_changes"].items())[:5])))
        title = f"Incident ledger: {((ci.get('counts') or {}).get('incidents'))} entries across {((ci.get('counts') or {}).get('banks'))} banks (updated {ci.get('updated', '')})"
        items.append((66 if changed else 64, make_candidate(
            "incidents-ledger", title, "medium", novelty(changed), evidence,
            {"counts": ci.get("counts"), "verified": ci.get("verified"), "unverified": ci.get("unverified"),
             "by_status": ci.get("by_status"), "updated": ci.get("updated"), "latest": briefs,
             "status_changes": cd.get("status_changes"), "removed_ids": cd.get("removed_ids")},
            "The ledger's newest entries are the hook; pick one and state its evidence level. The verified/unverified split "
            "matters more than the headline count.",
            bank=bank)))

    # 12. open watch follow-ups
    w = cur["watch"]
    if w["count"]:
        watch_items = ctx["watch_items"]
        score = 50 - (0 if first_run else 8)
        evidence = [
            ev("master/incident-watch.json#watch_items", "open incident-watch follow-ups", w["count"],
               "; ".join(f"{x.get('id')} ({x.get('bank') or 'unassigned'})" for x in watch_items[:8])),
            ev("data/quality.json#incidents.watch", "watch count mirrored in quality.json",
               (qi.get("watch") or {}).get("count"), f"lookback_days {((D.get('watch') or {}).get('lookback_days'))}"),
        ]
        items.append((score, make_candidate(
            "watch-items", f"{w['count']} open incident-watch follow-ups remain", "low", novelty(False), evidence,
            {"count": w["count"],
             "items": [{"id": x.get("id"), "bank": x.get("bank", ""), "incident_id": x.get("incident_id", "")} for x in watch_items],
             "lookback_days": (D.get("watch") or {}).get("lookback_days"), "added": deltas["watch"].get("added")},
            "An open watch item is a promise to check, not a finding: say what would count as a development and what is still "
            "unconfirmed.")))

    # 13. review queue
    rq = cur["review_queue"]
    if rq["total"]:
        score = 48 - (0 if first_run else 8)
        evidence = [
            ev("master/review-queue.json#counts", "review queue counts", rq["total"],
               "; ".join(f"{k} {v}" for k, v in rq["counts"].items())),
            ev("master/review-queue.json#items", "queued record ids", rq["ids"][:9],
               "unmatched RBI banks and IFSC orphans awaiting a human decision"),
            ev("data/quality.json#hygiene.review_queue", "quality.json review queue mirror",
               (cur["quality"].get("hygiene") or {}).get("review_queue", {}).get("total") if isinstance(cur["quality"].get("hygiene"), dict) else None,
               "kept in sync by build_quality.py"),
        ]
        items.append((score, make_candidate(
            "review-queue", f"Review queue holds {rq['total']} unmatched record(s) ({', '.join(f'{k} {v}' for k, v in rq['counts'].items())})",
            "low", novelty(False), evidence,
            {"total": rq["total"], "counts": rq["counts"], "ids": rq["ids"], "added": deltas["review_queue"].get("added")},
            "Unmatched records cap how complete the registry story can be; a queue item is a transparency signal, not a bank "
            "finding.")))

    # 14. unmapped apexes in hosts.json
    unmapped = cur["hosts"].get("unmapped_apexes") or []
    if unmapped:
        score = 64 - (0 if (first_run or changes_new) else 8)
        items.append((score, make_candidate(
            "unmapped-apexes", f"{len(unmapped)} apex(es) in hosts.json are not mapped in lookup.json", "medium",
            novelty(changes_new),
            [ev("data/hosts.json", "apexes missing from lookup mapping", unmapped[:12], f"{len(unmapped)} of {cur['hosts']['apexes_count']} apexes unmapped"),
             ev("data/lookup.json", "lookup apex count", len(cur["lookup"]["apexes"]))],
            {"unmapped_apexes": unmapped[:20], "count": len(unmapped)},
            "An apex without a lookup entity cannot be attributed to a bank: find the registrant or bank page before naming it.",
            bank={"bank_apex": unmapped[0]})))

    # 15. negative deltas / regressions
    neg = deltas.get("negatives") or []
    if neg:
        first = neg[0]
        evidence = [ev(n.get("ref") or "cache/change-intel/last.json", n["label"],
                       f"{n.get('previous')} → {n.get('current')}", n.get("detail")) for n in neg[:4]]
        items.append((88, make_candidate(
            "regressions", f"Negative signals: {len(neg)} regression(s) since baseline, led by {first['label']}", "high", "new", evidence,
            {"negatives": neg[:12], "count": len(neg)},
            "Lead with what got worse — lost coverage, new staleness, downgraded verification — before the highlights. A "
            "regression is honest data quality, not a scandal.")))

    # rank deterministically: score desc, then kind, then title
    items.sort(key=lambda sc: (-sc[0], sc[1]["kind"], sc[1]["title"]))
    out = []
    for i, (_, cand) in enumerate(items[:MAX_CANDIDATES], 1):
        row = {"id": f"ci-{run_date}-{i:02d}"}
        row.update(cand)
        out.append(row)
    return out


# ------------------------------------------------------------------- outputs

def deltas_lines(deltas: dict) -> list:
    lines = []
    if deltas.get("first_run"):
        lines.append("- first run: no previous baseline; baseline seeded from current files")
    ch = deltas.get("changes", {})
    if ch.get("latest_date"):
        latest = ch.get("latest", {}) or {}
        tag = "new/changed" if (deltas.get("first_run") or ch.get("entry_changed")) else "already in baseline"
        lines.append(
            f"- changes.json latest day {ch['latest_date']} ({tag}): {latest.get('new_hosts_n', 0)} new hosts, "
            f"{latest.get('deaths_n', 0)} deaths, {latest.get('revived_n', 0)} revived, {latest.get('new_banks_n', 0)} new apexes, "
            f"{latest.get('cert_expiring_30d_n')} certs expiring <=30d, {latest.get('grade_drops_n', 0)} grade drops")
    for name in ("web", "exposed"):
        p = (deltas.get("probes") or {}).get(name)
        if not p:
            continue
        gen = p.get("generated_at", {})
        metrics = p.get("metrics", {})
        if metrics:
            parts = [f"{k} {v['previous']}→{v['current']}" for k, v in list(metrics.items())[:10]]
            tail = f" (+{len(metrics) - 10} more)" if len(metrics) > 10 else ""
            lines.append(f"- probe {name} (generated_at {gen.get('current', '')}): " + "; ".join(parts) + tail)
        else:
            lines.append(f"- probe {name}: generated_at {gen.get('current', '')} (no changed numeric metrics)")
    hd = deltas.get("hosts")
    if hd:
        parts = [f"total {hd['total_delta']:+d}"] + [f"{k} {v:+d}" for k, v in hd["by_status_delta"].items() if v]
        extra = ""
        if hd["apexes_added"] or hd["apexes_removed"]:
            extra = f"; apexes +{len(hd['apexes_added'])}/-{len(hd['apexes_removed'])}"
        lines.append("- hosts: " + ", ".join(parts) + extra)
    if deltas.get("lookup"):
        lt = deltas["lookup"]
        if lt["banks_delta"] or lt["others_delta"] or lt["apexes_added"] or lt["apexes_removed"]:
            lines.append(f"- lookup: banks {lt['banks_delta']:+d}, others {lt['others_delta']:+d}, apexes +{len(lt['apexes_added'])}/-{len(lt['apexes_removed'])}")
    st = deltas.get("stale", {})
    if st:
        new_st = list(st.get("new_datasets", [])) + list(st.get("new_probes", []))
        lines.append(f"- stale: {len(st.get('current_probes', []))} probe files, {len(st.get('current_datasets', []))} datasets"
                     + (f"; new: {', '.join(new_st)}" if new_st else ""))
    fd = deltas.get("facts", {})
    if fd.get("new_events_n"):
        lines.append(f"- facts: {fd['new_events_n']} new log event(s) {fd.get('new_by_decision', {})}")
    cd = deltas.get("incidents", {})
    if cd.get("new_ids") or cd.get("removed_ids") or cd.get("status_changes"):
        lines.append(f"- incidents: new {cd.get('new_ids', [])}, removed {cd.get('removed_ids', [])}, "
                     f"status changes {list((cd.get('status_changes') or {}).items())[:5]}")
    comp = (deltas.get("completeness") or {}).get("metrics", {})
    if comp:
        lines.append("- completeness: " + "; ".join(f"{k} {v['previous']}→{v['current']}" for k, v in list(comp.items())[:8]))
    neg = deltas.get("negatives", [])
    if neg:
        lines.append(f"- negatives ({len(neg)}): " + "; ".join(n["label"] for n in neg[:6]))
    if len(lines) == (1 if deltas.get("first_run") else 0):
        lines.append("- no material deltas since baseline")
    return lines


def build_digest(intel: dict) -> str:
    scope = intel.get("scope") or {}
    win = intel.get("window") or {}
    lines = [f"# Change intel digest — {intel['date']}", ""]
    if intel.get("first_run"):
        lines.append("- window: first run (no previous baseline; baseline seeded from current files)")
    else:
        lines.append(f"- window: since baseline {win.get('baseline_updated_at')}")
    lines.append(
        f"- scope: {scope.get('hosts')} hosts · {scope.get('alive')} alive / {scope.get('silent')} silent / {scope.get('dead')} dead · "
        f"{scope.get('apex_banks')} apex banks · lookup banks {scope.get('lookup_banks')} · unmatched others {scope.get('unmatched_others')}")
    lines.append(f"- generated_at: {intel['generated_at']} (derived from --date; deterministic)")
    lines.append("")
    lines.append(f"## Candidates ({len(intel['candidates'])})")
    lines.append("")
    for i, c in enumerate(intel["candidates"], 1):
        lines.append(f"### {i}. {c['id']} — {c['title']}")
        lines.append(f"- kind: `{c['kind']}` · severity: {c['severity']} · novelty: {c['novelty']}")
        if c.get("bank_id") or c.get("bank_name") or c.get("bank_apex"):
            who = c.get("bank_name") or "(unmapped)"
            ident = c.get("bank_id") or "—"
            lines.append(f"- bank: {who} ({ident}) · {c.get('bank_apex') or '—'}" + (f" · {c['category']}" if c.get("category") else ""))
        for e in c["evidence"]:
            det = f" — {e['detail']}" if e.get("detail") else ""
            lines.append(f"- evidence `{e['ref']}` — {e['label']}: {e['value']}{det}")
        lines.append(f"- angle: {c['suggested_angle']}")
        lines.append("")
    lines.append("## Deltas")
    lines.append("")
    lines.extend(deltas_lines(intel["deltas"]))
    lines.append("")
    return "\n".join(lines)


# ------------------------------------------------------------------ commands

def cmd_collect(args) -> int:
    run_date = parse_date(args.date) if args.date else datetime.now(timezone.utc).date().isoformat()
    force = bool(getattr(args, "force_baseline", False))
    prev = load_json(BASELINE)
    if not isinstance(prev, dict) or prev.get("schema") != SCHEMA:
        prev = None
    # The baseline carries the run date it was seeded for. A legacy baseline without
    # `date` is accepted once (migration) and gains `date` when rewritten below.
    prev_date = str(prev.get("date") or "") if prev else ""
    if prev is not None and prev_date and prev_date >= run_date and not force:
        print(
            f"error: baseline {BASELINE.relative_to(ROOT)} is dated {prev_date}, which is on or after --date {run_date}. "
            f"Refusing to collect: re-running on or before the baseline date would advance/rewind the baseline and lose "
            f"deltas. Pass --force-baseline to collect anyway.",
            file=sys.stderr)
        return 2
    first_run = prev is None

    D = load_all()
    cur, ctx = build_snapshot(D, run_date)
    deltas = compute_deltas(prev, cur, ctx, run_date)
    candidates = build_candidates(run_date, D, cur, deltas, ctx, first_run)

    day_dir = CACHE / run_date
    intel_path = day_dir / "intel.json"
    digest_path = day_dir / "digest.md"
    # Never silently replace a fuller same-day intel.json with a thinner one (e.g. a
    # re-collect after the baseline already advanced). Refuse unless forced.
    existing = load_json(intel_path)
    existing_n = len(existing.get("candidates") or []) if isinstance(existing, dict) and isinstance(existing.get("candidates"), list) else 0
    if existing_n > 0 and len(candidates) < existing_n and not force:
        print(
            f"error: {intel_path.relative_to(ROOT)} already exists with {existing_n} candidate(s); this run would write "
            f"{len(candidates)}. Refusing to overwrite the existing intel. Pass --force-baseline to overwrite anyway.",
            file=sys.stderr)
        return 2

    intel = {
        "schema": SCHEMA,
        "date": run_date,
        "generated_at": f"{run_date}T00:00:00Z",
        "window": {
            "since_previous_run": (prev or {}).get("updated_at"),
            "baseline_updated_at": (prev or {}).get("updated_at"),
        },
        "first_run": first_run,
        "scope": cur["quality"]["scope"],
        "deltas": deltas,
        "candidates": candidates,
    }
    digest_md = build_digest(intel)

    write_json_atomic(intel_path, intel)
    write_text_atomic(digest_path, digest_md)

    baseline = dict(cur)
    baseline["updated_at"] = f"{run_date}T00:00:00Z"
    baseline["date"] = run_date
    write_json_atomic(BASELINE, baseline, compact=True)

    print(f"collect: date={run_date} first_run={first_run} baseline={BASELINE.relative_to(ROOT)}"
          + (f" (baseline date {prev_date}, forced)" if prev_date and prev_date >= run_date and force else ""))
    print(f"wrote {intel_path.relative_to(ROOT)} ({len(candidates)} candidates)")
    print(f"wrote {digest_path.relative_to(ROOT)}")
    for c in candidates:
        bank = f" · {c.get('bank_name') or c.get('bank_apex')}" if (c.get("bank_name") or c.get("bank_apex")) else ""
        print(f"  {c['id']} [{c['severity']}/{c['novelty']}] {c['kind']}{bank} — {c['title']}")
    return 0


def cmd_show(args) -> int:
    run_date = parse_date(args.date)
    day_dir = CACHE / run_date
    if args.json:
        obj = load_json(day_dir / "intel.json")
        if obj is None:
            print(f"error: no intel.json for {run_date}; run collect first", file=sys.stderr)
            return 1
        print(json.dumps(obj, ensure_ascii=False, indent=1))
        return 0
    digest_path = day_dir / "digest.md"
    try:
        text = digest_path.read_text(encoding="utf-8")
    except OSError:
        print(f"error: no digest for {run_date}; run collect first", file=sys.stderr)
        return 1
    sys.stdout.write(text)
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="collect deltas and candidate findings, write intel.json/digest.md, update baseline")
    c.add_argument("--date", default="", help="YYYY-MM-DD (default: today UTC)")
    c.add_argument("--force-baseline", action="store_true",
                   help="collect even when the baseline date is on/after --date, or when an existing intel.json would be "
                        "replaced by one with fewer candidates")
    c.set_defaults(func=cmd_collect)
    s = sub.add_parser("show", help="print the digest (or intel.json with --json) for a date")
    s.add_argument("--date", required=True, help="YYYY-MM-DD")
    s.add_argument("--json", action="store_true", help="print intel.json instead of digest.md")
    s.set_defaults(func=cmd_show)
    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
