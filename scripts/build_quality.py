#!/usr/bin/env python3
"""Build the data-quality & verification page from committed registry data.

Reads only committed files under data/ and master/ (plus the deterministic
fact census helpers in scripts/factlib.py) and writes:

  data/quality.json  — machine-readable quality snapshot (schema 1)
  quality.html       — static "Data quality & verification" page

No host names, URLs or paths from the exposed-file probe results are
published here: exposed-probe output is aggregate counts only.

Deterministic: generated_at is today's UTC date at midnight, object keys use
fixed insertion order, probe files and category rows are sorted, and schema
fields / incident statuses keep their canonical order.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
MASTER = ROOT / "master"
PROBES = DATA / "probes"
BASE = "https://bankregistry.cashlessconsumer.in"
DOCS_BANK_FACTS = "https://github.com/CCAgentOrg/bank-registry/blob/main/docs/bank-facts.md"
DOCS_CENSUS = "https://github.com/CCAgentOrg/bank-registry/blob/main/docs/bank-facts-census.md"
DOCS_DEEP = "https://github.com/CCAgentOrg/bank-registry/blob/main/docs/deep-research.md"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factlib as F  # noqa: E402

FRESH_DAYS = 2
AGING_DAYS = 7
SWEEP_KINDS = {"web": "hourly sweep", "exposed": "hourly sweep"}
STATUS_ORDER = [
    "verified",
    "defacement-verified",
    "bank-confirmed",
    "regulator-confirmed",
    "reported",
    "under-verification",
    "claim-unverified",
]


def esc(s):
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def load(rel, default):
    p = ROOT / rel
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def fmt(n):
    """Format a number for HTML; non-numeric values are escaped as text."""
    if n is None:
        return "—"
    if isinstance(n, bool):
        return esc(str(n))
    if isinstance(n, int):
        return f"{n:,}"
    if isinstance(n, float):
        return f"{n:,.1f}"
    return esc(str(n))


def as_dict(v):
    return v if isinstance(v, dict) else {}


def pct(n, d):
    if not d or not isinstance(n, (int, float)):
        return None
    return round(min(100.0, max(0.0, 100.0 * n / d)), 1)


def pct_str(n, d):
    v = pct(n, d)
    return "—" if v is None else f"{v:.1f}%"


def parse_day(value):
    if not value:
        return None
    try:
        s = str(value)
        if "T" in s:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
        return date.fromisoformat(s[:10])
    except Exception:  # noqa: BLE001
        try:
            return date.fromisoformat(s[:10])
        except Exception:  # noqa: BLE001
            return None


def freshness(generated_at, ref_day):
    gd = parse_day(generated_at)
    if gd is None or ref_day is None:
        return None, "stale", "bad"
    age = (ref_day - gd).days
    if age <= FRESH_DAYS:
        return age, "fresh", "ok"
    if age <= AGING_DAYS:
        return age, "aging", "warn"
    return age, "stale", "bad"


def _sub(d, key, default=None):
    v = d.get(key, default)
    return v if isinstance(v, dict) else {}


def probe_metrics(name, summary):
    """Aggregate-only metrics for each known probe; safe on missing keys."""
    s = summary or {}
    if name == "web":
        grades = _sub(s, "grades")
        return {
            "hosts": s.get("hosts"),
            "responded": s.get("responded"),
            "grades": {k: grades.get(k) for k in ("A", "B", "C", "D", "F") if k in grades},
            "cert_expired": s.get("cert_expired"),
            "cert_none": s.get("cert_none"),
            "cert_within_30d": s.get("cert_within_30d"),
            "cert_within_14d": s.get("cert_within_14d"),
            "chain_invalid": s.get("chain_invalid"),
            "hsts": s.get("hsts"),
            "hsts_preload": s.get("hsts_preload"),
            "weak_tls": s.get("weak_tls"),
            "cookies": s.get("cookies"),
            "cookies_unflagged": s.get("cookies_unflagged"),
            "san_mismatch": s.get("san_mismatch"),
        }
    if name == "exposed":
        marker = _sub(s, "marker_hits")
        paths = _sub(s, "paths")
        return {
            "hosts_probed": s.get("hosts_probed"),
            "hosts_with_response": s.get("hosts_with_response"),
            "hits_total": s.get("hits_total"),
            "marker_hits_total": sum(v for v in marker.values() if isinstance(v, (int, float))),
            "marker_path_types": len(marker),
            "probed_path_types": len(paths),
        }
    if name == "dmarc":
        return {k: s.get(k) for k in ("reject", "quarantine", "none", "missing")}
    if name == "spf":
        return {k: s.get(k) for k in ("minus_all", "tilde_all", "plus_all", "other_all", "no_all", "missing", "over10")}
    if name == "dkim":
        sel = _sub(s, "by_selector")
        return {
            "apexes_with_selector": s.get("apexes_with_selector"),
            "none_found": s.get("none_found"),
            "selectors": len(sel),
        }
    if name == "dnssec":
        states = _sub(s, "states")
        algs = _sub(s, "algorithms")
        return {
            "states": {k: states[k] for k in sorted(states)},
            "algorithms": {k: algs[k] for k in sorted(algs)},
        }
    if name == "ns":
        return {k: s.get(k) for k in ("apexes", "median_ns", "max_ns", "one_or_zero")}
    if name == "mx":
        return {k: s.get(k) for k in ("has_mx", "no_mx")}
    if name == "mail":
        return {k: s.get(k) for k in ("with_mx", "no_mx", "mta_sts", "mta_sts_enforce", "mta_sts_testing", "dane", "tls_rpt", "bimi")}
    if name == "securitytxt":
        return {k: s.get(k) for k in ("found", "missing_or_unreachable")}
    if name == "caa":
        return {k: s.get(k) for k in ("present", "missing")}
    if name == "cname-hosts":
        return {k: s.get(k) for k in ("cnames", "dangling", "hosts", "takeover_risk")}
    if name == "cname":
        # Apex-level CNAME check: keep the checked count and only non-zero findings.
        out = {"hosts": s.get("hosts")}
        for k in ("cnames", "dangling", "takeover_risk"):
            if s.get(k):
                out[k] = s.get(k)
        return out
    if name == "ipv6":
        return {k: s.get(k) for k in ("apex_and_www", "apex_only", "www_only", "none")}
    if name == "benchmark":
        out = {}
        for g in sorted(s):
            v = s[g]
            if isinstance(v, dict):
                out[g] = {k: v[k] for k in sorted(v) if isinstance(v[k], (int, float))}
        return out
    return {}


def build_probe_categories(lookup, banks, categories, alive_hosts):
    """Category coverage helpers for the probe matrix (aggregate-only)."""
    apex_bank = {}
    bank_apexes = {}
    all_apexes = set()
    for b in lookup.get("banks") or []:
        if not isinstance(b, dict):
            continue
        bid = b.get("id")
        for a in b.get("apexes") or []:
            if isinstance(a, dict) and a.get("d"):
                d = str(a["d"]).lower().strip(".")
                all_apexes.add(d)
                if bid:
                    apex_bank[d] = bid
                    bank_apexes.setdefault(bid, set()).add(d)
    for o in lookup.get("others") or []:
        if isinstance(o, dict) and o.get("d"):
            all_apexes.add(str(o["d"]).lower().strip("."))

    def longest_apex(host):
        h = str(host or "").lower().strip(".")
        if not h:
            return None
        parts = h.split(".")
        for i in range(len(parts)):
            cand = ".".join(parts[i:])
            if cand in all_apexes:
                return cand
        return None

    def category(bid):
        b = banks.get(bid) or {}
        cat = b.get("category")
        return cat if cat in categories else None

    alive_set = {str(h).lower() for h in alive_hosts}
    bank_alive_hosts = {}
    for h in alive_set:
        ap = longest_apex(h)
        bid = apex_bank.get(ap) if ap else None
        if bid and category(bid):
            bank_alive_hosts.setdefault(bid, set()).add(h)
    host_denom = set(bank_alive_hosts)
    apex_denom = {bid for bid in apex_bank.values() if category(bid)}

    def by_category(denom, covered):
        rows = []
        for cat in categories:
            cat_banks = [bid for bid in denom if category(bid) == cat]
            cov = sum(1 for bid in cat_banks if bid in covered)
            rows.append({
                "category": cat,
                "banks": len(cat_banks),
                "covered": cov,
                "coverage_pct": pct(cov, len(cat_banks)),
            })
        return rows

    def host_cov(results):
        res = {str(k).lower() for k in results}
        measured = res & alive_set if alive_set else res
        covered = set()
        for h in measured:
            ap = longest_apex(h)
            bid = apex_bank.get(ap) if ap else None
            if bid and category(bid):
                covered.add(bid)
        return by_category(host_denom, covered), len(host_denom)

    def apex_cov(results):
        covered = set()
        for k in results:
            ap = longest_apex(k)
            bid = apex_bank.get(ap) if ap else None
            if bid and category(bid):
                covered.add(bid)
        return by_category(apex_denom, covered), len(apex_denom)

    return host_cov, apex_cov


def build_probes(total_hosts, alive_hosts, scope_apexes, ref_day, lookup, banks, categories):
    files = []
    by_probe = {}
    alive_set = set(alive_hosts)
    denominator_hosts = len(alive_set) or total_hosts
    host_cov, apex_cov = build_probe_categories(lookup, banks, categories, alive_hosts)
    for path in sorted(PROBES.glob("*.json")):
        if path.name == "sweep-status.json":
            continue
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(d, dict):
            continue
        name = path.name
        stem = path.stem
        probe = d.get("probe") or stem
        results = d.get("results") if isinstance(d.get("results"), dict) else {}
        host_level = probe in ("web", "exposed") or name == "cname-hosts.json"
        if host_level:
            # Coverage of the alive host estate actually present in this probe's results.
            measured = len(set(results) & alive_set) if alive_set else len(results)
            denominator = denominator_hosts
            unit = "alive hosts"
            metric_key = "cname-hosts" if name == "cname-hosts.json" else probe
            cov_rows, cov_denom = host_cov(results)
            cov_entry = {
                "scope": "alive_hosts",
                "denominator": cov_denom,
                "method": "eligible banks with at least one alive host; covered if any alive host present in this probe's results maps to one of the bank's apexes (longest-suffix apex match)",
                "mapped": True,
                "by_category": cov_rows,
            }
        elif name == "benchmark.json" or probe == "benchmark":
            unit = "sample hosts"
            measured = len(results)
            denominator = None
            metric_key = "benchmark"
            cov_entry = {
                "scope": "comparison_sample",
                "denominator": 0,
                "method": "comparison sample of non-.bank.in main-bank and gov.in sites; not mapped to registry banks",
                "mapped": False,
                "by_category": [],
            }
        else:
            unit = "bank apexes"
            measured = d.get("apex_count")
            denominator = scope_apexes
            metric_key = probe
            cov_rows, cov_denom = apex_cov(results)
            cov_entry = {
                "scope": "bank_apexes",
                "denominator": cov_denom,
                "method": "eligible banks with at least one apex in data/lookup.json; covered if any of their apexes is a key in this probe's results",
                "mapped": True,
                "by_category": cov_rows,
            }
        gen = d.get("generated_at") or ""
        age, status, status_cls = freshness(gen, ref_day)
        cadence = "hourly sweep" if probe in ("web", "exposed") else "manual snapshot"
        files.append({
            "name": name,
            "probe": probe,
            "unit": unit,
            "measured": measured,
            "denominator": denominator,
            "coverage_pct": pct(measured, denominator),
            "generated_at": gen,
            "age_days": age,
            "status": status,
            "status_class": status_cls,
            "cadence": cadence,
            "vantage": d.get("vantage") or "",
            "metrics": probe_metrics(metric_key, as_dict(d.get("summary"))),
        })
        by_probe[stem] = cov_entry
    sweep_path = PROBES / "sweep-status.json"
    sweep = None
    if sweep_path.exists():
        try:
            sweep = json.loads(sweep_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            sweep = None
    return {
        "reference_date": ref_day.isoformat() if ref_day else "",
        "files": files,
        "sweep": sweep,
        "by_category": {"probes": by_probe},
    }


DATASET_TS_FIELDS = (
    "generated_at", "snapshot", "updated", "date", "generated",
    "fetched_at", "as_of", "created",
)


def dataset_timestamp(rel_path):
    p = DATA / rel_path
    if p.suffix.lower() != ".json":
        return "", ""
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return "", ""
    if isinstance(d, dict):
        for key in DATASET_TS_FIELDS:
            v = d.get(key)
            if isinstance(v, str) and v.strip():
                return v.strip(), key
    return "", ""


def build_datasets(ref_day):
    catalog = as_dict(load("data/catalog.json", {}))
    entries = catalog.get("files") if isinstance(catalog.get("files"), list) else []
    files = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        rel = str(e.get("path") or "")
        if e.get("class") not in ("upstream", "derived", "probe"):
            continue
        if not rel or any(ch in rel for ch in "*?["):
            continue
        if rel.startswith("probes/") or rel == "quality.json":
            continue
        if not (DATA / rel).is_file():
            continue
        as_of, field = dataset_timestamp(rel)
        age = None
        status, status_cls = "no timestamp", ""
        if as_of:
            day = parse_day(as_of)
            if day is not None:
                age = (ref_day - day).days
                if age <= FRESH_DAYS:
                    status, status_cls = "fresh", "ok"
                elif age <= AGING_DAYS:
                    status, status_cls = "aging", "warn"
                else:
                    status, status_cls = "stale", "bad"
        files.append({
            "path": rel,
            "class": e.get("class") or "",
            "producer": e.get("producer") or "",
            "cadence": e.get("cadence") or "",
            "as_of": as_of,
            "as_of_field": field,
            "age_days": age,
            "status": status,
            "status_class": status_cls,
        })
    files.sort(key=lambda x: x["path"])
    return {
        "reference_date": ref_day.isoformat() if ref_day else "",
        "definition": (
            "Moving datasets from data/catalog.json with a concrete on-disk path. Wildcard catalog "
            "entries (probes/*.json, badges/*.json, exports/*.csv), static files, and this report "
            "(data/quality.json) are excluded. as_of is taken from an explicit top-level metadata "
            "field in the committed file (generated_at, snapshot, updated, date, generated, "
            "fetched_at, as_of or created); files without one are reported as no timestamp, never "
            "from filesystem mtime. Age is measured against reference_date."
        ),
        "files": files,
    }



def build_completeness(today):
    schema = F.load_schema()
    banks = F.load_banks()
    allfacts = F.load_all_facts()
    eligible = {bid: b for bid, b in banks.items() if b.get("category") in F.categories_for(schema)}
    contacts = as_dict(as_dict(load("data/contacts.json", {})).get("banks"))
    legals = as_dict(as_dict(load("data/legal.json", {})).get("banks"))

    def flags(bid):
        bank = eligible[bid]
        cat = bank.get("category") or ""
        app = F.applicable_fields(schema, cat)
        facts = (allfacts.get(bid) or {}).get("facts") or {}
        missing = sum(1 for f, need in app.items() if need == "required" and f not in facts)
        all_req = missing == 0
        cont = as_dict(contacts.get(bid))
        legal = as_dict(legals.get(bid))
        website = bool(cont.get("website"))
        contact_complete = cont.get("status") == "complete"
        return {
            "with_apex": bool(bank.get("apexes")),
            "website_on_record": website,
            "contact_complete": contact_complete,
            "with_reviewed_facts": bool(facts),
            "full_fact_profile": all_req,
            "full_core_profile": all_req and website and contact_complete,
            "missing_required_fact_instances": missing,
            "cin_found": as_dict(legal.get("cin")).get("status") == "found",
            "gstin_found": as_dict(legal.get("gstin")).get("status") == "found",
            "listed_nse_bse": bool(legal.get("listed")),
        }

    per_bank = {bid: flags(bid) for bid in eligible}
    flag_keys = [
        "with_apex", "website_on_record", "contact_complete", "with_reviewed_facts",
        "full_fact_profile", "full_core_profile", "missing_required_fact_instances",
        "cin_found", "gstin_found", "listed_nse_bse",
    ]

    def aggregate(ids):
        out = {"banks": len(ids)}
        for key in flag_keys:
            if key == "missing_required_fact_instances":
                out[key] = sum(per_bank[bid][key] for bid in ids)
            else:
                out[key] = sum(1 for bid in ids if per_bank[bid][key])
        return out

    totals = aggregate(list(eligible))
    by_category = []
    for cat in sorted({b.get("category") for b in eligible.values()}):
        ids = [bid for bid, b in eligible.items() if b.get("category") == cat]
        row = {"category": cat}
        row.update(aggregate(ids))
        by_category.append(row)
    tiers = {
        "banks": totals["banks"],
        "with_apex": totals["with_apex"],
        "website_on_record": totals["website_on_record"],
        "contact_complete": totals["contact_complete"],
        "with_reviewed_facts": totals["with_reviewed_facts"],
        "full_fact_profile": totals["full_fact_profile"],
        "full_core_profile": totals["full_core_profile"],
    }
    return {
        "as_of": today,
        "definition": (
            "Scope mirrors scripts/fact_ops.py census: active banks in master/active-banks.json whose "
            "category is in master/bank-facts-schema.json categories (category 'other' excluded). "
            "with_apex = bank has at least one apex in master/active-banks.json. website_on_record = "
            "non-empty website in data/contacts.json. contact_complete = contacts.json status "
            "'complete'. with_reviewed_facts = at least one accepted profile fact in "
            "master/bank-facts/*.json. full_fact_profile = every schema-required field applicable to "
            "the bank's category has an accepted fact (optional fields are not required). "
            "full_core_profile = full_fact_profile plus website_on_record plus contact_complete. "
            "missing_required_fact_instances = required field-instances without a reviewed fact across "
            "the category. CIN/GSTIN/listed mirror data/legal.json status/listed flags and are not "
            "part of the core profile because CIN and listing do not apply to most co-operatives."
        ),
        "totals": totals,
        "by_category": by_category,
        "tiers": tiers,
    }


def build_facts(today):
    schema = F.load_schema()
    banks = F.load_banks()
    allfacts = F.load_all_facts()
    eligible = {bid: b for bid, b in banks.items() if b.get("category") in F.categories_for(schema)}
    contacts = as_dict(as_dict(load("data/contacts.json", {})).get("banks"))
    legals = as_dict(as_dict(load("data/legal.json", {})).get("banks"))

    n = len(eligible)
    fields = []
    for field, spec in schema["fields"].items():
        applicable = required = accepted = stale_f = 0
        present_required = 0
        for bid, bank in eligible.items():
            app = F.applicable_fields(schema, bank.get("category") or "")
            if field not in app:
                continue
            applicable += 1
            facts = (allfacts.get(bid) or {}).get("facts") or {}
            fact = facts.get(field)
            if app[field] == "required":
                required += 1
                if field in facts:
                    present_required += 1
            if fact:
                accepted += 1
                if (fact.get("review_after") or "") < today:
                    stale_f += 1
        fields.append({
            "field": field,
            "label": spec.get("label", field),
            "applicable": applicable,
            "required": required,
            "accepted": accepted,
            "stale": stale_f,
            "missing_required": max(0, required - present_required),
            "coverage_pct": pct(accepted, applicable),
        })

    by_category = []
    for cat in sorted({b.get("category") for b in eligible.values()}):
        ids = [bid for bid, b in eligible.items() if b.get("category") == cat]
        miss = acc = st = 0
        for bid in ids:
            app = F.applicable_fields(schema, cat)
            facts = (allfacts.get(bid) or {}).get("facts") or {}
            for f, need in app.items():
                if need == "required" and f not in facts:
                    miss += 1
            for fact in facts.values():
                acc += 1
                if (fact.get("review_after") or "") < today:
                    st += 1
        by_category.append({
            "category": cat,
            "banks": len(ids),
            "missing_required": miss,
            "accepted": acc,
            "stale": st,
        })

    stale_total = sum(1 for bid in eligible for fact in ((allfacts.get(bid) or {}).get("facts") or {}).values()
                      if (fact.get("review_after") or "") < today)
    facts_accepted = sum(len((allfacts.get(bid) or {}).get("facts") or {}) for bid in banks)
    banks_with_facts = len([bid for bid in banks if (allfacts.get(bid) or {}).get("facts")])

    registry_coverage = {
        "active_banks_in_scope": n,
        "excluded_other_records": len(banks) - n,
        "official_website_on_record": sum(1 for bid in eligible if (contacts.get(bid) or {}).get("website")),
        "official_website_pct": pct(sum(1 for bid in eligible if (contacts.get(bid) or {}).get("website")), n),
        "contact_record_complete": sum(1 for bid in eligible if (contacts.get(bid) or {}).get("status") == "complete"),
        "contact_record_complete_pct": pct(sum(1 for bid in eligible if (contacts.get(bid) or {}).get("status") == "complete"), n),
        "cin_found": sum(1 for bid in eligible if ((legals.get(bid) or {}).get("cin") or {}).get("status") == "found"),
        "gstin_found": sum(1 for bid in eligible if ((legals.get(bid) or {}).get("gstin") or {}).get("status") == "found"),
        "listed_nse_bse": sum(1 for bid in eligible if (legals.get(bid) or {}).get("listed")),
    }

    log = as_dict(load("master/bank-facts-log.json", {"events": []}))
    events = log.get("events") if isinstance(log.get("events"), list) else []
    by_decision = {}
    for e in events:
        if not isinstance(e, dict):
            continue
        dec = e.get("decision") or "unknown"
        by_decision[dec] = by_decision.get(dec, 0) + 1
    holds = by_decision.get("hold", 0)
    rejects = by_decision.get("reject", 0) + by_decision.get("invalid-accept", 0)

    return {
        "as_of": today,
        "banks_in_scope": n,
        "banks_with_facts": banks_with_facts,
        "facts_accepted": facts_accepted,
        "holds": holds,
        "rejects": rejects,
        "audit_events": len(events),
        "log_by_decision": {k: by_decision[k] for k in sorted(by_decision)},
        "stale": stale_total,
        "fields": fields,
        "by_category": by_category,
        "registry_coverage": registry_coverage,
    }


def build_incidents(snapshot, sweep_state):
    inc = as_dict(load("data/incidents.json", {}))
    items = as_dict(inc.get("incidents"))
    status_labels = as_dict(inc.get("status_labels"))
    status_classes = as_dict(inc.get("status_classes"))
    sweep_state = as_dict(sweep_state)
    counts = {}
    levels = {}
    for item in items.values():
        if not isinstance(item, dict):
            continue
        st = item.get("status") or "unknown"
        counts[st] = counts.get(st, 0) + 1
        lv = item.get("level") or "unknown"
        levels[lv] = levels.get(lv, 0) + 1
    order = [s for s in STATUS_ORDER if s in status_labels or s in counts]
    extra = sorted(set(counts) - set(order))
    by_status = []
    verified = unverified = 0
    for st in order + extra:
        c = counts.get(st, 0)
        if status_classes.get(st) == "ok":
            verified += c
        else:
            unverified += c
        by_status.append({
            "status": st,
            "label": status_labels.get(st, st),
            "class": status_classes.get(st, "warn"),
            "count": c,
        })
    sweep_banks = as_dict(sweep_state.get("banks"))
    tiers = {}
    by_date = {}
    by_month = {}
    for rec in sweep_banks.values():
        if not isinstance(rec, dict):
            continue
        t = rec.get("tier") or "unknown"
        tiers[t] = tiers.get(t, 0) + 1
        sd = rec.get("swept")
        if isinstance(sd, str) and sd.strip():
            day = sd.strip()
            by_date[day] = by_date.get(day, 0) + 1
            mon = day[:7]
            by_month[mon] = by_month.get(mon, 0) + 1
    swept = sum(1 for rec in sweep_banks.values() if isinstance(rec, dict) and rec.get("swept"))
    findings = sum(rec.get("findings", 0) for rec in sweep_banks.values()
                   if isinstance(rec, dict) and isinstance(rec.get("findings"), (int, float)))

    watch_raw = as_dict(load("master/incident-watch.json", {}))
    raw_items = watch_raw.get("watch_items") if isinstance(watch_raw.get("watch_items"), list) else []
    w_items = []
    w_status = {}
    w_kind = {}
    w_tier = {}
    for it in raw_items:
        if not isinstance(it, dict):
            continue
        note = str(it.get("note") or "")
        note = re.sub(r"https?://\S+", "[url]", note)
        note = re.sub(r"\b[a-z0-9][a-z0-9.-]*\.(?:bank\.in|co\.in|in|com|org|net)\b", "[domain]", note)
        w_items.append({
            "id": str(it.get("id") or ""),
            "bank": str(it.get("bank") or ""),
            "incident_id": str(it.get("incident_id") or ""),
            "note": note,
        })
        for key, bucket in (("status", w_status), ("kind", w_kind), ("tier", w_tier)):
            v = it.get(key)
            if isinstance(v, str) and v:
                bucket[v] = bucket.get(v, 0) + 1
    watch = {
        "count": len(w_items),
        "with_bank": sum(1 for it in w_items if it["bank"]),
        "with_incident": sum(1 for it in w_items if it["incident_id"]),
        "by_status": {k: w_status[k] for k in sorted(w_status)},
        "by_kind": {k: w_kind[k] for k in sorted(w_kind)},
        "by_tier": {k: w_tier[k] for k in sorted(w_tier)},
        "items": w_items,
    }
    return {
        "snapshot": snapshot,
        "updated": inc.get("updated") or "",
        "window": as_dict(inc.get("window")),
        "counts": {
            "incidents": len(items),
            "banks": len(as_dict(inc.get("by_bank"))),
            "apexes": len(as_dict(inc.get("by_apex"))),
        },
        "by_status": by_status,
        "by_level": {k: levels[k] for k in sorted(levels)},
        "verified": verified,
        "unverified": unverified,
        "watch": watch,
        "swept": {
            "updated": sweep_state.get("updated") or "",
            "total_banks": len(sweep_banks),
            "swept_banks": swept,
            "unswept_banks": max(0, len(sweep_banks) - swept),
            "findings_total": findings,
            "by_tier": {k: tiers[k] for k in sorted(tiers)},
            "by_date": {k: by_date[k] for k in sorted(by_date)},
            "by_month": {k: by_month[k] for k in sorted(by_month)},
        },
    }


def build_hygiene():
    summary = as_dict(load("master/summary.json", {}))
    queue = as_dict(load("master/review-queue.json", {}))
    items = queue.get("items") if isinstance(queue.get("items"), list) else []
    by_kind = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        k = it.get("kind") or "unknown"
        by_kind[k] = by_kind.get(k, 0) + 1
    master = {
        "snapshot": summary.get("snapshot") or "",
        "banks": summary.get("banks"),
        "rbi_listed": summary.get("rbi_listed"),
        "with_apex": summary.get("with_apex"),
        "with_ifsc": summary.get("with_ifsc"),
        "apexes_assigned": summary.get("apexes_assigned"),
        "ifsc_codes": summary.get("ifsc_codes"),
        "legacy_codes": summary.get("legacy_codes"),
        "legacy_groups": summary.get("legacy_groups"),
        "by_category": {k: as_dict(summary.get("by_category"))[k] for k in sorted(as_dict(summary.get("by_category")))},
        "queue": {k: as_dict(summary.get("queue"))[k] for k in sorted(as_dict(summary.get("queue")))},
    }
    return {
        "master": master,
        "review_queue": {
            "counts": {k: as_dict(queue.get("counts"))[k] for k in sorted(as_dict(queue.get("counts")))},
            "total": len(items),
            "by_kind": {k: by_kind[k] for k in sorted(by_kind)},
        },
    }


def metrics_summary(metrics, max_items=8):
    parts = []
    for k, v in metrics.items():
        if isinstance(v, dict):
            sub = ", ".join(f"{sk} {sv}" for sk, sv in list(v.items())[:max_items])
            if len(v) > max_items:
                sub += f", +{len(v) - max_items} more"
            parts.append(f"{k}: {sub}")
        elif v is not None:
            parts.append(f"{k} {fmt(v)}")
    return " · ".join(parts)


def render_sweep(sweep):
    if not sweep:
        return '<p class="kiclaim"><b>Sweep status unavailable.</b> No <code>data/probes/sweep-status.json</code> has been published yet.</p>'
    probes = sweep.get("probes") if isinstance(sweep, dict) else None
    if not isinstance(probes, dict) or not probes:
        return '<p class="kiclaim"><b>Sweep status unavailable.</b> The sweep-status file has no probe entries yet.</p>'
    rows = []
    for key in sorted(probes):
        rec = as_dict(probes.get(key))
        cur = rec.get("cursor")
        total = rec.get("hosts_total")
        pct_txt = pct_str(cur, total) if isinstance(cur, (int, float)) and isinstance(total, (int, float)) else "—"
        slices = rec.get("slices")
        sl_txt = len(slices) if isinstance(slices, list) else (slices if slices is not None else "—")
        rows.append(
            f'<tr><td><span class="mono">{esc(key)}</span></td>'
            f'<td>{esc(rec.get("kind", ""))}</td>'
            f'<td>{esc(rec.get("vantage", ""))}</td>'
            f'<td>{esc(rec.get("cycle", ""))}</td>'
            f'<td>{fmt(cur)} / {fmt(total)} ({pct_txt})</td>'
            f'<td>{esc(sl_txt)}</td>'
            f'<td>{esc(rec.get("last_run_at", ""))}</td></tr>'
        )
    return (
        '<p class="ksub">Resumable sweep cursor state'
        + (f' · updated {esc(sweep.get("updated_at"))}' if sweep.get("updated_at") else "")
        + '.</p>'
        '<div class="ktable-wrap" tabindex="0" role="region" aria-label="Hourly sweep status">'
        '<table class="khosts"><thead><tr>'
        '<th>Probe</th><th>Kind</th><th>Vantage</th><th>Cycle</th><th>Cursor / total</th><th>Slices</th><th>Last run</th>'
        '</tr></thead><tbody>' + "".join(rows) + '</tbody></table></div>'
        '<p class="table-hint">Swipe the table sideways for more columns →</p>'
    )


def build_html(q):
    snapshot = q["snapshot"]
    scope = q["scope"]
    probes = q["probes"]
    files = probes["files"]
    facts = q["facts"]
    inc = q["incidents"]
    hyg = q["hygiene"]
    rc = facts["registry_coverage"]
    master = hyg["master"]
    rq = hyg["review_queue"]
    comp = q["completeness"]
    ds = q["datasets"]
    probe_cat = as_dict(as_dict(probes.get("by_category")).get("probes"))

    fresh_n = sum(1 for f in files if f["status"] == "fresh")
    aging_n = sum(1 for f in files if f["status"] == "aging")
    stale_n = sum(1 for f in files if f["status"] == "stale")
    sweep_n = sum(1 for f in files if f["cadence"] == "hourly sweep")
    manual_n = len(files) - sweep_n

    probe_rows = []
    for f in files:
        cov = "—" if f["coverage_pct"] is None else f'{f["coverage_pct"]:.1f}%'
        meas = f'{fmt(f["measured"])} / {fmt(f["denominator"]) if f["denominator"] is not None else "—"} ({cov})'
        age_txt = "—" if f["age_days"] is None else f'{f["age_days"]}d'
        metrics = metrics_summary(f["metrics"])
        probe_rows.append(
            f'<tr><td><span class="mono">{esc(f["probe"])}</span>'
            f'<br><span class="kfoot">{esc(f["name"])}</span></td>'
            f'<td>{esc(f["unit"])}</td>'
            f'<td>{esc(meas)}</td>'
            f'<td>{esc(f["generated_at"])}<br>age {esc(age_txt)} '
            f'<span class="kp {esc(f["status_class"])}">{esc(f["status"])}</span></td>'
            f'<td>{esc(f["cadence"])}</td>'
            f'<td>{esc(f["vantage"])}</td>'
            f'<td>{esc(metrics)}</td></tr>'
        )
    probe_table = (
        '<div class="ktable-wrap" tabindex="0" role="region" aria-label="Probe coverage and freshness">'
        '<table class="khosts"><thead><tr>'
        '<th>Probe</th><th>Scope</th><th>Measured / denominator</th><th>Last refreshed</th>'
        '<th>Cadence</th><th>Vantage</th><th>Headline metrics (aggregate)</th>'
        '</tr></thead><tbody>' + "".join(probe_rows) + '</tbody></table></div>'
        '<p class="table-hint">Swipe the table sideways for more columns →</p>'
    )

    cat_names = [c["category"] for c in comp["by_category"]]
    scope_labels = {
        "alive_hosts": "alive-host banks",
        "bank_apexes": "apex-level banks",
        "comparison_sample": "comparison sample",
    }
    probe_cat_rows = []
    for pname in probe_cat:
        rec = as_dict(probe_cat.get(pname))
        scope_label = scope_labels.get(str(rec.get("scope") or ""), str(rec.get("scope") or ""))
        cats_map = {
            c.get("category"): c for c in (rec.get("by_category") or [])
            if isinstance(c, dict)
        }
        cells = []
        for cat in cat_names:
            c = cats_map.get(cat)
            if not c:
                cells.append('<td>—</td>')
            else:
                cov = "—" if c.get("coverage_pct") is None else f'{c["coverage_pct"]:.1f}%'
                cells.append(
                    f'<td>{esc(cov)}<br><span class="kfoot">'
                    f'{fmt(c.get("covered"))} / {fmt(c.get("banks"))}</span></td>'
                )
        probe_cat_rows.append(
            f'<tr><td><span class="mono">{esc(pname)}</span>'
            f'<br><span class="kfoot">{esc(scope_label)}</span></td>'
            + "".join(cells) + '</tr>'
        )
    probe_cat_table = (
        '<div class="ktable-wrap" tabindex="0" role="region" aria-label="Probe coverage by bank category">'
        '<table class="khosts"><thead><tr><th>Probe</th>'
        + "".join(f'<th><span class="mono">{esc(c)}</span></th>' for c in cat_names)
        + '</tr></thead><tbody>' + "".join(probe_cat_rows) + '</tbody></table></div>'
        '<p class="table-hint">Swipe the table sideways for more columns →</p>'
    )

    ds_rows = []
    for d in ds["files"]:
        age_txt = "—" if d["age_days"] is None else f'{d["age_days"]}d'
        as_of_txt = esc(d["as_of"]) if d.get("as_of") else "—"
        field_txt = f' <span class="kfoot mono">{esc(d["as_of_field"])}</span>' if d.get("as_of_field") else ""
        ds_rows.append(
            f'<tr><td><span class="mono">{esc(d["path"])}</span></td>'
            f'<td>{esc(d["class"])}</td>'
            f'<td><span class="mono">{esc(d["producer"])}</span></td>'
            f'<td>{esc(d["cadence"])}</td>'
            f'<td>{as_of_txt}{field_txt}</td>'
            f'<td>{esc(age_txt)}</td>'
            f'<td><span class="kp {esc(d["status_class"])}">{esc(d["status"])}</span></td></tr>'
        )
    ds_table = (
        '<div class="ktable-wrap" tabindex="0" role="region" aria-label="Dataset freshness">'
        '<table class="khosts"><thead><tr>'
        '<th>File</th><th>Class</th><th>Producer</th><th>Cadence</th><th>As of</th><th>Age</th><th>Status</th>'
        '</tr></thead><tbody>' + "".join(ds_rows) + '</tbody></table></div>'
        '<p class="table-hint">Swipe the table sideways for more columns →</p>'
    )

    comp_rows = []
    for c in comp["by_category"]:
        comp_rows.append(
            f'<tr><td><span class="mono">{esc(c["category"])}</span></td>'
            f'<td>{fmt(c["banks"])}</td><td>{fmt(c["with_apex"])}</td>'
            f'<td>{fmt(c["website_on_record"])}</td><td>{fmt(c["contact_complete"])}</td>'
            f'<td>{fmt(c["with_reviewed_facts"])}</td><td>{fmt(c["full_fact_profile"])}</td>'
            f'<td>{fmt(c["full_core_profile"])}</td>'
            f'<td>{fmt(c["missing_required_fact_instances"])}</td>'
            f'<td>{fmt(c["cin_found"])}</td><td>{fmt(c["gstin_found"])}</td>'
            f'<td>{fmt(c["listed_nse_bse"])}</td></tr>'
        )
    comp_table = (
        '<div class="ktable-wrap" tabindex="0" role="region" aria-label="Bank completeness by category">'
        '<table class="khosts"><thead><tr>'
        '<th>Category</th><th>Banks</th><th>With apex</th><th>Website on record</th>'
        '<th>Contact complete</th><th>Reviewed facts</th><th>Full fact profile</th>'
        '<th>Full core profile</th><th>Missing required facts</th>'
        '<th>CIN found</th><th>GSTIN found</th><th>Listed NSE/BSE</th>'
        '</tr></thead><tbody>' + "".join(comp_rows) + '</tbody></table></div>'
        '<p class="table-hint">Swipe the table sideways for more columns →</p>'
    )

    field_rows = []
    for f in facts["fields"]:
        cov = "—" if f["coverage_pct"] is None else f'{f["coverage_pct"]:.1f}%'
        field_rows.append(
            f'<tr><td>{esc(f["label"])} <span class="mono">({esc(f["field"])})</span></td>'
            f'<td>{fmt(f["required"])}</td><td>{fmt(f["accepted"])}</td><td>{fmt(f["stale"])}</td>'
            f'<td>{fmt(f["missing_required"])}</td><td>{esc(cov)}</td></tr>'
        )
    field_table = (
        '<div class="ktable-wrap" tabindex="0" role="region" aria-label="Per-field fact coverage">'
        '<table class="khosts"><thead><tr>'
        '<th>Field</th><th>Required banks</th><th>Accepted</th><th>Stale</th><th>Missing required</th><th>Coverage</th>'
        '</tr></thead><tbody>' + "".join(field_rows) + '</tbody></table></div>'
        '<p class="table-hint">Swipe the table sideways for more columns →</p>'
    )

    cat_rows = []
    for c in facts["by_category"]:
        cat_rows.append(
            f'<tr><td><span class="mono">{esc(c["category"])}</span></td><td>{fmt(c["banks"])}</td>'
            f'<td>{fmt(c["missing_required"])}</td><td>{fmt(c["accepted"])}</td><td>{fmt(c["stale"])}</td></tr>'
        )
    cat_table = (
        '<div class="ktable-wrap" tabindex="0" role="region" aria-label="Fact coverage by category">'
        '<table class="khosts"><thead><tr>'
        '<th>Category</th><th>Banks</th><th>Missing required field-instances</th><th>Accepted</th><th>Stale</th>'
        '</tr></thead><tbody>' + "".join(cat_rows) + '</tbody></table></div>'
        '<p class="table-hint">Swipe the table sideways for more columns →</p>'
    )

    status_rows = []
    for s in inc["by_status"]:
        status_rows.append(
            f'<tr><td><span class="kp {esc(s["class"])}">{esc(s["label"])}</span> '
            f'<span class="kfoot mono">{esc(s["status"])}</span></td>'
            f'<td>{fmt(s["count"])}</td><td>{esc(s["class"])}</td></tr>'
        )
    status_table = (
        '<div class="ktable-wrap" tabindex="0" role="region" aria-label="Incident status breakdown">'
        '<table class="khosts"><thead><tr><th>Status</th><th>Incidents</th><th>Chip</th></tr></thead><tbody>'
        + "".join(status_rows) + '</tbody></table></div>'
        '<p class="table-hint">Swipe the table sideways for more columns →</p>'
    )

    sw = inc["swept"]
    tier_txt = ", ".join(f"{k} {v}" for k, v in sw["by_tier"].items()) or "—"
    lv4 = inc["by_level"].get("L4", 0)
    lv1 = inc["by_level"].get("L1", 0)
    watch = inc.get("watch") or {}
    watch_items = watch.get("items") if isinstance(watch.get("items"), list) else []
    watch_rows = "".join(
        f'<tr><td><span class="mono">{esc(it.get("id", ""))}</span></td>'
        f'<td><span class="mono">{esc(it.get("bank") or "—")}</span></td>'
        f'<td><span class="mono">{esc(it.get("incident_id") or "—")}</span></td>'
        f'<td>{esc(it.get("note", ""))}</td></tr>'
        for it in watch_items
    ) or '<tr><td colspan="4">No open watch items.</td></tr>'
    watch_table = (
        '<div class="ktable-wrap" tabindex="0" role="region" aria-label="Open incident-watch follow-ups">'
        '<table class="khosts"><thead><tr>'
        '<th>Watch id</th><th>Bank id</th><th>Incident id</th><th>Why / next check</th>'
        '</tr></thead><tbody>' + watch_rows + '</tbody></table></div>'
        '<p class="table-hint">Swipe the table sideways for more columns →</p>'
    )
    watch_group_chips = []
    for label, key in (("status", "by_status"), ("kind", "by_kind"), ("tier", "by_tier")):
        for k, v in as_dict(watch.get(key)).items():
            watch_group_chips.append(f'<span class="kp">{esc(label)}: {esc(k)} · {fmt(v)}</span>')
    watch_groups_txt = " ".join(watch_group_chips)
    tier_chips = " ".join(
        f'<span class="kp">{esc(k)} · {fmt(v)}</span>' for k, v in sw["by_tier"].items()
    ) or '<span class="kp">no tier data</span>'
    sweep_date_chips = " ".join(
        f'<span class="kp">{esc(k)} · {fmt(v)}</span>' for k, v in sw.get("by_date", {}).items()
    ) or '<span class="kp">no swept dates</span>'
    sweep_month_chips = " ".join(
        f'<span class="kp">{esc(k)} · {fmt(v)}</span>' for k, v in sw.get("by_month", {}).items()
    ) or '<span class="kp">no swept months</span>'

    q_rows = "".join(
        f'<tr><td><span class="mono">{esc(k)}</span></td><td>{fmt(v)}</td></tr>'
        for k, v in rq["counts"].items()
    ) or '<tr><td colspan="2">No open queue items.</td></tr>'

    desc = (
        "Data quality and verification for the .bank.in Birth & Death Registry: probe freshness, "
        "reviewed bank-fact coverage, incident verification levels, and master-data hygiene, "
        "built from committed registry data only."
    )
    canonical = f"{BASE}/quality.html"
    ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "WebPage",
                "@id": f"{canonical}#webpage",
                "url": canonical,
                "name": "Data quality & verification — bank.in Birth & Death Registry",
                "description": desc,
                "isPartOf": {"@id": f"{BASE}/#website"},
                "about": {"@id": f"{BASE}/#dataset"},
            },
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "bank.in Birth & Death Registry", "item": f"{BASE}/"},
                    {"@type": "ListItem", "position": 2, "name": "Data quality & verification", "item": canonical},
                ],
            },
        ],
    }
    ld_json = json.dumps(ld).replace("</", "<\\/")

    body = f"""<a class="skip-link" href="#main">Skip to main content</a>
<header class="khead">
  <a href="./">← bank.in Birth &amp; Death Registry</a>
  <nav class="knav" aria-label="Site"><a href="./?tab=bank">Find your bank</a><a href="bank/incidents/timeline.html">Incidents timeline</a><a href="review.html">Review → PR</a><a href="regulatory.html">RBI rules</a></nav>
  <span class="snap">Snapshot {esc(snapshot)}</span>
</header>
<main class="kwrap" id="main">
  <p class="kicker">Registry · Data quality</p>
  <h1>Data quality &amp; verification</h1>
  <p class="ksub">How fresh and complete the registry data is: probe coverage and age, reviewed bank-profile facts, incident verification levels, and master-data hygiene. Built from committed registry data only; the machine-readable version is <a href="data/quality.json"><code>data/quality.json</code></a> (generated {esc(q["generated_at"])}).</p>

  <section class="kcard" id="health">
    <h2>Health summary</h2>
    <div class="kgrid">
      <div class="kpi"><span class="n">{fmt(scope["hosts"])}</span><span class="l">hosts across {fmt(scope["banks"])} apex domains</span></div>
      <div class="kpi"><span class="n">{fmt(fresh_n)} / {fmt(aging_n)} / {fmt(stale_n)}</span><span class="l">probes fresh / aging / stale</span></div>
      <div class="kpi"><span class="n">{fmt(facts["banks_with_facts"])}</span><span class="l">banks with reviewed facts ({fmt(facts["facts_accepted"])} facts)</span></div>
      <div class="kpi"><span class="n">{fmt(inc["verified"])} / {fmt(inc["counts"]["incidents"])}</span><span class="l">incidents bench-verified or corroborated vs total</span></div>
      <div class="kpi"><span class="n">{fmt(rq["total"])}</span><span class="l">open review queue items</span></div>
      <div class="kpi"><span class="n">{fmt(facts["holds"])}</span><span class="l">fact claims on hold</span></div>
    </div>
    <p class="knote"><b>Scope sources:</b> {fmt(scope["hosts"])} hosts and {fmt(scope["banks"])} apex domains come from <code>data/stats.json</code> totals (including {fmt(scope["unmatched_others"])} unmatched apexes); probe coverage is measured against {fmt(scope["apex_banks"])} bank apexes from <code>data/lookup.json</code> active-bank assignments (unmatched apexes excluded) and {fmt(scope["alive"])} alive hosts from <code>data/hosts.json</code>. <b>Freshness definitions:</b> <span class="kp ok">fresh</span> ≤{FRESH_DAYS} days old · <span class="kp warn">aging</span> ≤{AGING_DAYS} days old · <span class="kp bad">stale</span> &gt;{AGING_DAYS} days old. Age is measured against the quality report date ({esc(probes["reference_date"])}). Probes labelled <b>hourly sweep</b> are rolling resumable sweeps of the host estate; <b>manual snapshot</b> probes are fixed apex-level snapshots taken on a given date and are not refreshed daily. All figures are computed from committed files; nothing here calls the network.</p>
  </section>

  <section class="kcard" id="probes">
    <h2>Probe coverage &amp; freshness</h2>
    <p class="ksub">{len(files)} probe files · {sweep_n} hourly sweep · {manual_n} manual snapshot.</p>
    {probe_table}
    <p class="knote">Coverage compares each probe's measured population to its scope: host-level probes (<span class="mono">web</span>, <span class="mono">exposed</span>, <span class="mono">cname-hosts</span>) count alive hosts present in the probe's <code>results</code> against {fmt(scope["alive"])} alive hosts from <code>data/hosts.json</code>; apex-level probes use <code>apex_count</code> against {fmt(scope["apex_banks"])} bank apexes from <code>data/lookup.json</code> (unmatched apexes excluded). Exposed-probe coverage is the share of alive hosts covered by the resumable sweep so far — not its hit rate; hits and response yield stay in the metrics column and current sweep progress is in <a href="#sweep">Hourly sweep status</a>. Exposed-file results are reported as aggregate counts only — no host names, URLs or paths are published. A manual snapshot stays labelled stale when its age exceeds {AGING_DAYS} days; it is a snapshot date, not a liveness claim.</p>
  </section>

  <section class="kcard" id="probe-categories">
    <h2>Probe coverage by bank category</h2>
    <p class="ksub">Share of eligible banks in each category with coverage in a probe, mapped through <code>data/lookup.json</code> apex assignments. Cells show covered / banks; aggregate counts only.</p>
    {probe_cat_table}
    <p class="knote">Method: for host-level probes (<span class="mono">web</span>, <span class="mono">exposed</span>, <span class="mono">cname-hosts</span>) the denominator is eligible banks with at least one alive host in <code>data/hosts.json</code>, and a bank is covered when any of its alive hosts appears in the probe's <code>results</code> after mapping the host to its apex by longest-suffix match among <code>data/lookup.json</code> apexes (banks and <code>others</code>) and then to the owning bank. For apex-level probes the denominator is eligible banks with at least one apex in <code>data/lookup.json</code>, and a bank is covered when any of its apexes is a key in the probe's <code>results</code>. Apexes in <code>others</code> are excluded from bank coverage. The <span class="mono">benchmark</span> file is a comparison sample of non-.bank.in domains and is not mapped to registry banks. Categories are the 11 schema categories; category <span class="mono">other</span> is excluded. No host names, URLs or exposed paths are published.</p>
  </section>

  <section class="kcard" id="sweep">
    <h2>Hourly sweep status</h2>
    {render_sweep(probes.get("sweep"))}
  </section>

  <section class="kcard" id="datasets">
    <h2>Dataset freshness</h2>
    <p class="ksub">Moving datasets from <a href="data/catalog.json"><code>data/catalog.json</code></a> with a concrete on-disk path · reference date {esc(ds["reference_date"])}.</p>
    {ds_table}
    <p class="knote">{esc(ds["definition"])} Freshness: <span class="kp ok">fresh</span> ≤{FRESH_DAYS} days · <span class="kp warn">aging</span> ≤{AGING_DAYS} days · <span class="kp bad">stale</span> &gt;{AGING_DAYS} days · <span class="kp">no timestamp</span> no explicit date field in the file. Per-probe files are in the probe table above; static reference files, catalog wildcard entries (<code>probes/*.json</code>, <code>badges/*.json</code>, <code>exports/*.csv</code>) and this report itself are not listed here.</p>
  </section>

  <section class="kcard" id="facts">
    <h2>Bank profile facts — verification coverage</h2>
    <p class="ksub">Scope {fmt(facts["banks_in_scope"])} active banks → {fmt(facts["banks_with_facts"])} banks with reviewed facts → {fmt(facts["facts_accepted"])} accepted facts · {fmt(facts["holds"])} holds · {fmt(facts["stale"])} stale · {fmt(facts["audit_events"])} audit events.</p>
    <p class="kiclaim">Accepted facts pass a sealed research gate (Scout → two blind Verifiers → Reviewer) and carry cited sources. Missing required fields are a research queue, not a score to fill by guessing; fields that do not apply to a category are excluded by the schema. Holds are claims the reviewer did not accept into the store and remain audit-logged.</p>
    <h3>Per-field coverage</h3>
    {field_table}
    <h3>By category</h3>
    {cat_table}
    <p class="knote">Method: <a href="{DOCS_BANK_FACTS}" rel="noopener">docs/bank-facts.md</a> · generated census: <a href="{DOCS_CENSUS}" rel="noopener">docs/bank-facts-census.md</a> · <a href="review.html">Review → PR</a> · <a href="data/bank-facts.json"><code>data/bank-facts.json</code></a>.</p>
  </section>

  <section class="kcard" id="completeness">
    <h2>Bank completeness by category</h2>
    <p class="ksub">Scope {fmt(comp["totals"]["banks"])} active banks (schema categories; <span class="mono">other</span> excluded) · {fmt(comp["totals"]["full_fact_profile"])} full fact profile · {fmt(comp["totals"]["full_core_profile"])} full core profile · {fmt(comp["totals"]["missing_required_fact_instances"])} missing required fact-instances.</p>
    <div class="kgrid">
      <div class="kpi"><span class="n">{fmt(comp["totals"]["website_on_record"])}</span><span class="l">banks with an official website on record</span></div>
      <div class="kpi"><span class="n">{fmt(comp["totals"]["contact_complete"])}</span><span class="l">contact records complete</span></div>
      <div class="kpi"><span class="n">{fmt(comp["totals"]["full_fact_profile"])}</span><span class="l">banks with all required profile facts</span></div>
      <div class="kpi"><span class="n">{fmt(comp["totals"]["full_core_profile"])}</span><span class="l">banks with full core profile (website + contact + facts)</span></div>
    </div>
    {comp_table}
    <p class="knote"><b>Definition:</b> <b>full fact profile</b> means every schema-required field applicable to the bank's category has an accepted fact in <code>master/bank-facts/*.json</code> (optional fields not required). <b>Full core profile</b> = full fact profile + an official website on record in <code>data/contacts.json</code> + contact record status <span class="mono">complete</span>. Website, contact, CIN, GSTIN and listing columns mirror <code>scripts/fact_ops.py census</code> definitions; CIN/GSTIN/listed are reported for context and excluded from the core profile because they do not apply to most co-operatives. {esc(comp["definition"])}</p>
  </section>

  <section class="kcard" id="incidents">
    <h2>Incident verification</h2>
    <p class="ksub">{fmt(inc["counts"]["incidents"])} incidents across {fmt(inc["counts"]["banks"])} banks / {fmt(inc["counts"]["apexes"])} apexes · bench-verified or corroborated statuses {fmt(inc["verified"])} · reported/under-verification/unverified {fmt(inc["unverified"])} · level split L4 {fmt(lv4)} / L1 {fmt(lv1)}.</p>
    {status_table}
    <h3>Open incident-watch follow-ups</h3>
    <p class="ksub">{fmt(watch.get("count", 0))} open watch items · {fmt(watch.get("with_bank", 0))} linked to a bank id · {fmt(watch.get("with_incident", 0))} linked to an incident id. {watch_groups_txt}</p>
    {watch_table}
    <p class="knote">Open follow-up items live in <code>master/incident-watch.json</code> and are public, non-PII watch instructions; an item is removed once resolved or superseded. Latest <code>data/incidents.json</code> update: {esc(inc["updated"] or "—")} (see <a href="#datasets">Dataset freshness</a>).</p>
    <h3>Deep-sweep coverage by date &amp; tier</h3>
    <p class="ksub">{fmt(sw["swept_banks"])} of {fmt(sw["total_banks"])} banks swept · {fmt(sw.get("unswept_banks", 0))} unswept · {fmt(sw["findings_total"])} findings recorded in sweep state (updated {esc(sw["updated"] or "—")}).</p>
    <p class="kpills">{tier_chips}</p>
    <p class="kpills">{sweep_date_chips}</p>
    <p class="kpills">{sweep_month_chips}</p>
    <p class="knote"><b>Sweep coverage:</b> {fmt(sw["swept_banks"])} of {fmt(sw["total_banks"])} banks swept (updated {esc(sw["updated"])}; tiers {esc(tier_txt)}; {fmt(sw["findings_total"])} findings recorded in sweep state). Explore the <a href="bank/incidents/timeline.html">chronological timeline</a> · <a href="bank/incidents/">banks with incidents</a> · <a href="{DOCS_DEEP}" rel="noopener">deep-research log</a>.</p>
    <p class="knote">Status chips: <span class="kp ok">ok</span> bench-verified, defacement-verified, bank-confirmed or regulator-confirmed · <span class="kp warn">warn</span> reported or under verification · <span class="kp bad">bad</span> claim unverified. A leak-site listing is never proof of a breach.</p>
  </section>

  <section class="kcard" id="hygiene">
    <h2>Registry hygiene</h2>
    <p class="ksub">Active-bank master (snapshot {esc(master["snapshot"])}): {fmt(master["banks"])} banks · {fmt(master["rbi_listed"])} RBI-listed · {fmt(master["with_apex"])} with an apex · {fmt(master["with_ifsc"])} with IFSC · {fmt(master["apexes_assigned"])} apex assignments.</p>
    <h3>Review queue</h3>
    <div class="ktable-wrap" tabindex="0" role="region" aria-label="Review queue by kind">
      <table class="khosts"><thead><tr><th>Review queue kind</th><th>Items</th></tr></thead><tbody>{q_rows}</tbody></table>
    </div>
    <p class="table-hint">Swipe the table sideways for more columns →</p>
    <p class="knote">Open review queue total: {fmt(rq["total"])} — triage and raise a PR via <a href="review.html">Review → PR</a>. Master category counts: {esc(", ".join(f"{k} {v}" for k, v in master["by_category"].items()))}.</p>
    <h3>Existing registry coverage (census scope)</h3>
    <div class="ktable-wrap" tabindex="0" role="region" aria-label="Existing registry coverage">
    <table class="khosts"><thead><tr><th>Metric</th><th>Banks</th><th>Share of scope</th></tr></thead><tbody>
      <tr><td>Active banks in scope</td><td>{fmt(rc["active_banks_in_scope"])}</td><td>—</td></tr>
      <tr><td>Official website on record</td><td>{fmt(rc["official_website_on_record"])}</td><td>{esc(pct_str(rc["official_website_on_record"], rc["active_banks_in_scope"]))}</td></tr>
      <tr><td>Contact record complete</td><td>{fmt(rc["contact_record_complete"])}</td><td>{esc(pct_str(rc["contact_record_complete"], rc["active_banks_in_scope"]))}</td></tr>
      <tr><td>CIN found</td><td>{fmt(rc["cin_found"])}</td><td>not applicable to most co-operatives</td></tr>
      <tr><td>GSTIN found</td><td>{fmt(rc["gstin_found"])}</td><td>{esc(pct_str(rc["gstin_found"], rc["active_banks_in_scope"]))}</td></tr>
      <tr><td>NSE/BSE listed</td><td>{fmt(rc["listed_nse_bse"])}</td><td>{esc(pct_str(rc["listed_nse_bse"], rc["active_banks_in_scope"]))}</td></tr>
    </tbody></table>
    </div>
    <p class="table-hint">Swipe the table sideways for more columns →</p>
    <p class="knote">{fmt(rc["excluded_other_records"])} records in category <span class="mono">other</span> are excluded from the profile-fact and census scope.</p>
  </section>

  <section class="kcard" id="method">
    <h2>Method &amp; sources</h2>
    <p class="kiclaim">This page is generated by <code>scripts/build_quality.py</code> from committed registry files only: <code>data/stats.json</code>, <code>data/lookup.json</code>, <code>data/probes/*.json</code> (and <code>sweep-status.json</code> when present), <code>master/active-banks.json</code>, <code>master/bank-facts-schema.json</code>, <code>master/bank-facts/*.json</code>, <code>master/bank-facts-log.json</code>, <code>master/incident-watch.json</code>, <code>data/catalog.json</code>, <code>data/incidents.json</code>, <code>data/sweep-state.json</code>, <code>master/summary.json</code>, <code>master/review-queue.json</code>, <code>data/contacts.json</code> and <code>data/legal.json</code>. Fact headline totals mirror <code>python3 scripts/fact_ops.py census --json</code>.</p>
    <p class="knote">Data catalog: <a href="data/catalog.json"><code>data/catalog.json</code></a> · source: <a href="https://github.com/CCAgentOrg/bank-registry" rel="noopener">github.com/CCAgentOrg/bank-registry</a> · <a href="about.html">about &amp; credits</a>.</p>
  </section>

  <p class="kfoot">Generated from the daily bank.in registry — <a href="./">census</a> · <a href="about.html">about</a> · <a href="data/quality.json">quality.json</a></p>
  <p class="kfoot">Cookieless analytics: GoatCounter (self-hosted by CashlessConsumer) counts aggregate page visits only — no cookies, IP addresses, user agents or individual pageviews. No advertising or cross-site trackers.</p>
</main>
<script data-goatcounter="https://stats.cashlessconsumer.in/bankregistry/count" async src="https://stats.cashlessconsumer.in/bankregistry/count.js"></script>"""

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Data quality &amp; verification — bank.in Birth &amp; Death Registry</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{canonical}">
<meta property="og:title" content="Data quality &amp; verification — bank.in Birth &amp; Death Registry">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{canonical}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="bank.in Birth &amp; Death Registry">
<meta name="robots" content="index,follow">
<meta name="twitter:card" content="summary">
<meta name="twitter:title" content="Data quality &amp; verification — bank.in Birth &amp; Death Registry">
<meta name="twitter:description" content="{esc(desc)}">
<link rel="alternate" type="text/markdown" title="LLM-friendly summary" href="{BASE}/llms.txt">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><rect width='100' height='100' rx='18' fill='%231e3a5f'/><text x='50' y='68' font-size='58' text-anchor='middle' fill='%23fff' font-family='Georgia'>B</text></svg>">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Instrument+Sans:ital,wght@0,400;0,500;0,600;0,700;1,400&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<link rel="stylesheet" href="assets/kundli.css">
<script type="application/ld+json">{ld_json}</script>
</head>
<body>
{body}
</body>
</html>
"""


def main() -> int:
    stats = as_dict(load("data/stats.json", {}))
    totals = as_dict(stats.get("totals"))
    snapshot = stats.get("snapshot") or str(date.today())
    today_utc = datetime.now(timezone.utc).date().isoformat()
    snap_day = parse_day(snapshot) or date.today()
    ref_day = max(snap_day, date.fromisoformat(today_utc))
    # census --json uses local date.today(); keep the same day reference
    today = F.today_iso()
    generated_at = f"{today_utc}T00:00:00Z"

    lookup = as_dict(load("data/lookup.json", {}))
    apexes = set()
    for b in lookup.get("banks") or []:
        if not isinstance(b, dict):
            continue
        for a in b.get("apexes") or []:
            if isinstance(a, dict) and a.get("d"):
                apexes.add(a["d"])
    others = {o.get("d") for o in lookup.get("others") or [] if isinstance(o, dict) and o.get("d")}
    hosts_raw = load("data/hosts.json", [])
    alive_hosts = {
        h.get("d") for h in (hosts_raw if isinstance(hosts_raw, list) else [])
        if isinstance(h, dict) and h.get("s") == "a" and h.get("d")
    }

    scope = {
        "snapshot": snapshot,
        "banks": totals.get("banks"),
        "hosts": totals.get("hosts"),
        "alive": totals.get("alive"),
        "silent": totals.get("silent"),
        "dead": totals.get("dead"),
        "apex_banks": len(apexes),
        "lookup_banks": len(lookup.get("banks") or []),
        "unmatched_others": len(others),
    }

    sweep_state = as_dict(load("data/sweep-state.json", {}))
    schema = F.load_schema()
    banks = F.load_banks()
    categories = sorted({b.get("category") for b in banks.values() if b.get("category") in F.categories_for(schema)})
    q = {
        "schema": 1,
        "snapshot": snapshot,
        "generated_at": generated_at,
        "scope": scope,
        "freshness_definitions": {
            "fresh_days": FRESH_DAYS,
            "aging_days": AGING_DAYS,
            "stale_days_gt": AGING_DAYS,
        },
        "probes": build_probes(scope["hosts"] or 0, alive_hosts, len(apexes), ref_day, lookup, banks, categories),
        "datasets": build_datasets(ref_day),
        "completeness": build_completeness(today),
        "facts": build_facts(today),
        "incidents": build_incidents(snapshot, sweep_state),
        "hygiene": build_hygiene(),
    }

    (DATA / "quality.json").write_text(json.dumps(q, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (ROOT / "quality.html").write_text(build_html(q), encoding="utf-8")
    print(
        f"build_quality: {len(q['probes']['files'])} probe files, "
        f"facts {q['facts']['facts_accepted']} accepted in {q['facts']['banks_with_facts']} banks "
        f"({q['facts']['banks_in_scope']} in scope), {q['incidents']['counts']['incidents']} incidents "
        f"→ data/quality.json, quality.html"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
