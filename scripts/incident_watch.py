#!/usr/bin/env python3
"""Periodic cyber-incident watch helper for the bank-registry ledger.

This is the deterministic gate + apply layer used by the scheduled incident-watch
agent (see docs/incident-watch.md). The research agent discovers and directly
verifies candidates, writes a batch JSON, then runs:

    python3 scripts/incident_watch.py context --lookback-days 4
    python3 scripts/incident_watch.py resolve "Saraswat Co-operative Bank"
    python3 scripts/incident_watch.py validate cache/incident-watch/2026-12-28.json
    python3 scripts/incident_watch.py apply cache/incident-watch/2026-12-28.json \
        --commit --push

The script enforces the repo's editorial bar, dedupes idempotently against
data/incidents-source.json, rebuilds the incident/kundli/llms artifacts, appends
an audit record to master/incident-watch-log.json, and optionally commits and
pushes only the incident-related paths. It never touches user files such as
AGENTS.md or archive/, and never runs the destructive scripts/refresh.sh.

Commands:
    context   Print ledger summary, recent entries, open watch items and search leads.
    resolve   Search active banks by name/alias/IFSC/apex → canonical id + apexes.
    validate  Validate a candidate batch without writing anything.
    apply     Validate, write the seed, rebuild artifacts, log, optionally commit/push.
"""
import argparse
import copy
import hashlib
import json
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
SEED_PATH = ROOT / "data" / "incidents-source.json"
LOOKUP_PATH = ROOT / "data" / "lookup.json"
CONFIG_PATH = ROOT / "master" / "incident-watch.json"
LOG_PATH = ROOT / "master" / "incident-watch-log.json"

STATUSES = (
    "verified",
    "defacement-verified",
    "bank-confirmed",
    "regulator-confirmed",
    "reported",
    "under-verification",
    "claim-unverified",
)
STRONG_STATUSES = {
    "verified",
    "defacement-verified",
    "bank-confirmed",
    "regulator-confirmed",
}
LEVELS = {"L1", "L4"}
REQUIRED_ADD = (
    "id",
    "banks",
    "apexes",
    "date",
    "date_label",
    "actor",
    "type",
    "title",
    "claim",
    "status",
    "level",
    "verdict",
    "page",
    "sources",
)
ALLOWED_ADD_KEYS = set(REQUIRED_ADD) | {"op", "updated"}
ALLOWED_UPDATE_KEYS = {"op", "id", "changes", "add_sources", "reason"}
ALLOWED_UPDATE_FIELDS = {
    "date",
    "date_label",
    "actor",
    "type",
    "title",
    "claim",
    "status",
    "level",
    "verdict",
    "page",
    "banks",
    "apexes",
}
ALLOWED_BATCH_KEYS = {"schema", "generated_at", "window", "incidents", "dropped", "notes"}
ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
STAGE_PATHS = [
    "data/incidents-source.json",
    "data/incidents.json",
    "data/quality.json",
    "quality.html",
    "bank",
    "llms.txt",
    "llms-full.txt",
    "sitemap.xml",
    "master/incident-watch.json",
    "master/incident-watch-log.json",
]
BUILD_SCRIPTS = [
    "build_incidents.py",
    "build_kundli.py",
    "build_exports.py",
    "build_quality.py",
    "build_llms.py",
    "check_catalog.py",
]


def load_json(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, obj, *, ensure_ascii=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=ensure_ascii) + "\n", encoding="utf-8")


def parse_day(s):
    if not isinstance(s, str) or not DATE_RE.match(s):
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def day_label(d: date) -> str:
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def valid_url(s) -> bool:
    if not isinstance(s, str) or not s or any(ch.isspace() for ch in s):
        return False
    try:
        u = urlparse(s)
    except ValueError:
        return False
    return u.scheme in ("http", "https") and bool(u.netloc)


def norm_name(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def load_lookup():
    lookup = load_json(LOOKUP_PATH, {}) or {}
    banks = lookup.get("banks") or []
    meta = {}
    apex_to_banks = {}
    for b in banks:
        bid = b.get("id", "")
        apexes = [a.get("d") for a in (b.get("apexes") or []) if a.get("d")]
        meta[bid] = {
            "id": bid,
            "name": b.get("name") or bid,
            "aliases": b.get("aliases") or [],
            "catk": b.get("catk") or "",
            "rbi": bool(b.get("rbi")),
            "ifsc": b.get("ifsc") or [],
            "apexes": apexes,
        }
        for a in apexes:
            apex_to_banks.setdefault(a, set()).add(bid)
    return meta, apex_to_banks


def load_seed():
    return load_json(SEED_PATH, {"schema": 1, "incidents": []}) or {"schema": 1, "incidents": []}


def load_config():
    return load_json(
        CONFIG_PATH,
        {"schema": 1, "lookback_days": 4, "watch_items": []},
    ) or {"schema": 1, "lookback_days": 4, "watch_items": []}


def compact_record(inc):
    return {
        "id": inc.get("id"),
        "date": inc.get("date"),
        "date_label": inc.get("date_label"),
        "actor": inc.get("actor"),
        "type": inc.get("type"),
        "title": inc.get("title"),
        "claim": inc.get("claim"),
        "status": inc.get("status"),
        "level": inc.get("level"),
        "verdict": inc.get("verdict"),
        "page": inc.get("page"),
        "sources": list(inc.get("sources") or []),
        "banks": list(inc.get("banks") or []),
        "apexes": list(inc.get("apexes") or []),
        "updated": inc.get("updated"),
    }


def same_as_existing(candidate, existing):
    """True when an add candidate is an exact re-submission of an existing entry."""
    for key in ("id", "date", "date_label", "actor", "type", "title", "claim",
                "status", "level", "verdict", "page"):
        if candidate.get(key) != existing.get(key):
            return False
    for key in ("banks", "apexes"):
        if sorted(set(candidate.get(key) or [])) != sorted(set(existing.get(key) or [])):
            return False
    return sorted(set(candidate.get("sources") or [])) == sorted(set(existing.get("sources") or []))


def scan_pii(entry, label, errors, warnings):
    blob = json.dumps(entry, ensure_ascii=False)
    if "\u20b9" in blob:
        errors.append(f"{label}: uses the rupee symbol (₹) — PII-free style requires 'Rs'")
    text_fields = []
    for key in ("date_label", "actor", "type", "title", "claim", "verdict"):
        val = entry.get(key)
        if isinstance(val, str):
            text_fields.append((key, val))
    for key, val in text_fields:
        if "<" in val and ">" in val:
            warnings.append(f"{label}: {key} contains angle brackets — verify no raw HTML")
        for num in re.findall(r"(?<!\d)\d{9,18}(?!\d)", val):
            warnings.append(
                f"{label}: {key} contains a long digit run ({num[:4]}…) — "
                "confirm it is not an account/phone identifier"
            )


def validate_entry(entry, label, meta, apex_to_banks, as_of, errors, warnings):
    iid = entry.get("id")
    if not isinstance(iid, str) or not ID_RE.match(iid):
        errors.append(f"{label}: id must be a lowercase slug (a-z, 0-9, hyphens)")
    for key in ("id", "date", "date_label", "actor", "type", "title", "claim",
                "status", "level", "verdict", "page"):
        val = entry.get(key)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"{label}: missing/empty {key}")

    d = parse_day(entry.get("date"))
    if entry.get("date") is not None and d is None:
        errors.append(f"{label}: date must be YYYY-MM-DD")
    elif d and d > as_of:
        errors.append(f"{label}: date {entry.get('date')} is after --as-of {as_of}")

    banks = entry.get("banks")
    if not isinstance(banks, list) or not banks:
        errors.append(f"{label}: banks must be a non-empty list of master bank ids")
        banks = []
    else:
        if any(not isinstance(b, str) for b in banks):
            errors.append(f"{label}: banks must contain strings")
            banks = [b for b in banks if isinstance(b, str)]
        if len(set(banks)) != len(banks):
            errors.append(f"{label}: duplicate bank id in banks")
        for bid in banks:
            if bid not in meta:
                errors.append(f"{label}: bank id {bid!r} not in data/lookup.json")

    apexes = entry.get("apexes")
    if not isinstance(apexes, list):
        errors.append(f"{label}: apexes must be a list (may be empty)")
        apexes = []
    else:
        if any(not isinstance(a, str) for a in apexes):
            errors.append(f"{label}: apexes must contain strings")
            apexes = [a for a in apexes if isinstance(a, str)]
        if len(set(apexes)) != len(apexes):
            errors.append(f"{label}: duplicate apex in apexes")
        for apex in apexes:
            if apex not in apex_to_banks:
                errors.append(f"{label}: apex {apex!r} is not linked to an active bank in lookup.json")
                continue
            if banks and not (apex_to_banks[apex] & set(banks)):
                errors.append(
                    f"{label}: apex {apex} belongs to {sorted(apex_to_banks[apex])}, "
                    f"not to listed banks {banks}"
                )

    status = entry.get("status")
    level = entry.get("level")
    if status not in STATUSES:
        errors.append(f"{label}: unknown status {status!r}")
    elif level not in LEVELS:
        errors.append(f"{label}: level must be L1 or L4")
    else:
        if status in STRONG_STATUSES and level != "L4":
            errors.append(f"{label}: {status} requires L4")
        if status == "reported" and level != "L4":
            errors.append(f"{label}: reported requires L4 (leak-site-only claims stay claim-unverified L1)")
        if status == "claim-unverified" and level != "L1":
            errors.append(f"{label}: claim-unverified requires L1")

    page = entry.get("page")
    if page is not None and not valid_url(page):
        errors.append(f"{label}: page must be an http(s) URL")
    sources = entry.get("sources")
    if not isinstance(sources, list) or not sources:
        errors.append(f"{label}: sources must be a non-empty list of URLs")
    else:
        from collections import Counter
        counts = Counter(s for s in sources if isinstance(s, str))
        for s in sources:
            if not valid_url(s):
                errors.append(f"{label}: invalid source URL {s!r}")
        for s, n in counts.items():
            if n > 1:
                warnings.append(f"{label}: duplicate source URL listed {n} times: {s}")

    scan_pii(entry, label, errors, warnings)


def plan_batch(batch, seed, meta, apex_to_banks, as_of):
    plan = {"errors": [], "warnings": [], "adds": [], "updates": [], "noops": [], "dropped": []}
    errors, warnings = plan["errors"], plan["warnings"]

    if not isinstance(batch, dict):
        errors.append("batch must be a JSON object")
        return plan
    extra_keys = sorted(set(batch) - ALLOWED_BATCH_KEYS)
    if extra_keys:
        errors.append(f"batch has unknown top-level keys: {extra_keys}")
    if batch.get("schema") not in (None, 1):
        errors.append(f"batch schema must be 1 (got {batch.get('schema')!r})")
    items = batch.get("incidents")
    if not isinstance(items, list):
        errors.append("batch.incidents must be a list")
        return plan
    dropped = batch.get("dropped")
    if dropped is not None:
        if not isinstance(dropped, list):
            errors.append("batch.dropped must be a list when present")
        else:
            plan["dropped"] = dropped

    existing = {i["id"]: i for i in (seed.get("incidents") or []) if i.get("id")}
    page_owner = {i.get("page"): i.get("id") for i in (seed.get("incidents") or []) if i.get("page")}
    seen_add_ids = set()

    for idx, item in enumerate(items):
        label = f"item[{idx}]"
        if not isinstance(item, dict):
            errors.append(f"{label}: must be a JSON object")
            continue
        iid = item.get("id")
        if isinstance(iid, str) and iid:
            label = f"{label} ({iid})"
        op = item.get("op")
        if op not in ("add", "update"):
            errors.append(f"{label}: op must be 'add' or 'update'")
            continue

        if op == "add":
            extra = sorted(set(item) - ALLOWED_ADD_KEYS)
            if extra:
                errors.append(f"{label}: unknown add keys {extra}")
            for key in REQUIRED_ADD:
                if key not in item:
                    errors.append(f"{label}: missing required field {key}")
            entry = {k: item.get(k) for k in REQUIRED_ADD if k in item}
            if iid in existing:
                if same_as_existing(entry, existing[iid]):
                    plan["noops"].append((iid, "already in ledger with identical content — skipped"))
                    warnings.append(f"{label}: exact duplicate of existing entry — skipped")
                    continue
                errors.append(f"{label}: id already exists with different content — use op 'update'")
                continue
            if iid in seen_add_ids:
                errors.append(f"{label}: duplicate id within the same batch")
                continue
            err0 = len(errors)
            validate_entry(entry, label, meta, apex_to_banks, as_of, errors, warnings)
            if len(errors) > err0:
                continue
            if entry.get("page") in page_owner:
                warnings.append(
                    f"{label}: page URL already used by {page_owner[entry.get('page')]} — "
                    "confirm this is a distinct event, not a duplicate"
                )
            clean = {
                "id": entry.get("id"),
                "banks": list(entry.get("banks") or []),
                "apexes": list(entry.get("apexes") or []),
                "date": entry.get("date"),
                "date_label": entry.get("date_label"),
                "actor": entry.get("actor"),
                "type": entry.get("type"),
                "title": entry.get("title"),
                "claim": entry.get("claim"),
                "status": entry.get("status"),
                "level": entry.get("level"),
                "verdict": entry.get("verdict"),
                "page": entry.get("page"),
                "sources": list(dict.fromkeys(entry.get("sources") or [])),
                "updated": as_of.isoformat(),
            }
            plan["adds"].append(clean)
            seen_add_ids.add(iid)

        else:  # update
            extra = sorted(set(item) - ALLOWED_UPDATE_KEYS)
            if extra:
                errors.append(f"{label}: unknown update keys {extra}")
            if not isinstance(iid, str) or iid not in existing:
                errors.append(f"{label}: update id does not exist in data/incidents-source.json")
                continue
            reason = item.get("reason")
            if not isinstance(reason, str) or len(reason.strip()) < 5:
                errors.append(f"{label}: update needs a non-empty reason (>= 5 chars)")
            changes = item.get("changes")
            if changes is None:
                changes = {}
            if not isinstance(changes, dict):
                errors.append(f"{label}: changes must be an object")
                continue
            bad_fields = sorted(set(changes) - ALLOWED_UPDATE_FIELDS)
            if bad_fields:
                errors.append(f"{label}: unsupported change fields {bad_fields}")
                continue
            add_sources = item.get("add_sources")
            if add_sources is None:
                add_sources = []
            if not isinstance(add_sources, list):
                errors.append(f"{label}: add_sources must be a list of URLs")
                continue
            for s in add_sources:
                if not valid_url(s):
                    errors.append(f"{label}: invalid add_sources URL {s!r}")
            if not changes and not add_sources:
                errors.append(f"{label}: update has no changes or add_sources")
                continue

            cur = existing[iid]
            merged = dict(cur)
            for k, v in changes.items():
                merged[k] = v
            old_sources = list(cur.get("sources") or [])
            known_urls = set(old_sources) | {cur.get("page")}
            new_urls = []
            for s in add_sources:
                if s not in old_sources and s not in new_urls:
                    new_urls.append(s)
            if "status" in changes and changes["status"] != cur.get("status"):
                fresh = [s for s in new_urls if s not in known_urls]
                if not fresh:
                    errors.append(
                        f"{label}: status change requires at least one new source URL "
                        "not already cited by the entry"
                    )
            merged["sources"] = old_sources + new_urls
            err0 = len(errors)
            validate_entry(merged, label, meta, apex_to_banks, as_of, errors, warnings)
            if len(errors) > err0:
                continue

            actual_changes = {}
            for k, v in changes.items():
                if cur.get(k) != v:
                    actual_changes[k] = v
            if not actual_changes and not new_urls:
                plan["noops"].append((iid, "update changes nothing — skipped"))
                warnings.append(f"{label}: update is a no-op — skipped")
                continue
            plan["updates"].append({
                "id": iid,
                "changes": actual_changes,
                "all_requested_changes": changes,
                "add_sources": new_urls,
                "reason": (reason or "").strip(),
                "status_before": cur.get("status"),
                "status_after": merged.get("status"),
            })

    return plan


def update_seed_metadata(seed, as_of):
    old_updated = seed.get("updated") or ""
    seed["updated"] = max(old_updated, as_of.isoformat())
    window = seed.get("window")
    if isinstance(window, dict):
        old_to = window.get("to") or ""
        if old_to < as_of.isoformat():
            window["to"] = as_of.isoformat()
    desc = seed.get("description")
    if isinstance(desc, str):
        seed["description"] = re.sub(
            r"(\(\d{1,2} [A-Z][a-z]{2} \d{4} – )\d{1,2} [A-Z][a-z]{2} \d{4}(\))",
            lambda m: m.group(1) + day_label(as_of) + m.group(2),
            desc,
        )


def print_plan(plan):
    for err in plan["errors"]:
        print(f"ERROR {err}", file=sys.stderr)
    for warn in plan["warnings"]:
        print(f"WARN  {warn}", file=sys.stderr)
    for inc in plan["adds"]:
        print(f"ADD    {inc['id']} — {inc['date']} — {inc['status']} · {inc['level']} — {', '.join(inc['banks'])}")
    for upd in plan["updates"]:
        fields = ", ".join(sorted(upd["all_requested_changes"])) or "(sources only)"
        src_note = f"; +{len(upd['add_sources'])} source(s)" if upd["add_sources"] else ""
        print(f"UPDATE {upd['id']} — {fields}{src_note} — {upd['reason']}")
    for iid, why in plan["noops"]:
        print(f"NOOP   {iid} — {why}")
    print(
        f"plan: +{len(plan['adds'])} add, ~{len(plan['updates'])} update, "
        f"{len(plan['noops'])} no-op, {len(plan['errors'])} error(s), {len(plan['warnings'])} warning(s)"
    )


def apply_plan_to_seed(seed, plan, as_of):
    out = copy.deepcopy(seed)
    incidents = out.setdefault("incidents", [])
    by_id = {i["id"]: i for i in incidents}
    for rec in plan["adds"]:
        incidents.append(copy.deepcopy(rec))
        by_id[rec["id"]] = rec
    for upd in plan["updates"]:
        inc = by_id[upd["id"]]
        for k, v in upd["changes"].items():
            inc[k] = v
        if upd["add_sources"]:
            inc["sources"] = list(dict.fromkeys(list(inc.get("sources") or []) + upd["add_sources"]))
        inc["updated"] = as_of.isoformat()
    incidents.sort(key=lambda i: (i.get("date") or ""), reverse=True)
    update_seed_metadata(out, as_of)
    return out


def log_run(batch, plan, as_of, seed_after):
    log = load_json(LOG_PATH, {"schema": 1, "runs": []}) or {"schema": 1, "runs": []}
    log.setdefault("schema", 1)
    log.setdefault("runs", [])
    after_by_id = {i["id"]: i for i in (seed_after.get("incidents") or [])}
    added = []
    for rec in plan["adds"]:
        inc = after_by_id.get(rec["id"], rec)
        added.append({
            "id": rec["id"],
            "date": inc.get("date"),
            "status": inc.get("status"),
            "level": inc.get("level"),
            "banks": inc.get("banks") or [],
            "apexes": inc.get("apexes") or [],
            "title": inc.get("title"),
            "page": inc.get("page"),
        })
    updated = []
    for upd in plan["updates"]:
        inc = after_by_id.get(upd["id"], {})
        updated.append({
            "id": upd["id"],
            "fields": sorted(upd["changes"]),
            "status_before": upd["status_before"],
            "status_after": inc.get("status"),
            "sources_added": upd["add_sources"],
            "reason": upd["reason"],
        })
    canonical_batch = json.dumps(batch, sort_keys=True, ensure_ascii=False).encode("utf-8")
    run = {
        "run_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "as_of": as_of.isoformat(),
        "batch_sha256": hashlib.sha256(canonical_batch).hexdigest(),
        "added": added,
        "updated": updated,
    }
    if plan["dropped"]:
        run["dropped"] = plan["dropped"]
    if batch.get("notes"):
        run["notes"] = batch.get("notes")
    log["runs"].append(run)
    log["updated"] = max(log.get("updated") or "", as_of.isoformat())
    save_json(LOG_PATH, log, ensure_ascii=False)
    return run


def rebuild_artifacts():
    for script in BUILD_SCRIPTS:
        print(f"→ python3 scripts/{script}")
        subprocess.run([sys.executable, str(ROOT / "scripts" / script)], cwd=ROOT, check=True)


GUARD_PATHS = [
    "data/incidents-source.json",
    "data/incidents.json",
    "data/quality.json",
    "quality.html",
    "bank",
    "llms.txt",
    "llms-full.txt",
    "sitemap.xml",
    "master/incident-watch-log.json",
]


def dirty_incident_paths():
    out = subprocess.run(
        ["git", "status", "--porcelain", "--"] + GUARD_PATHS,
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout
    return [line for line in out.splitlines() if line.strip()]


def run_git(args, check=True):
    return subprocess.run(["git"] + args, cwd=ROOT, check=check)


def git_commit_and_push(message, push):
    staged_before = subprocess.run(
        ["git", "diff", "--cached", "--name-only"], cwd=ROOT,
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    if staged_before:
        print(
            "ERROR: index already has staged changes; refusing to mix them into the incident commit:\n  "
            + "\n  ".join(staged_before),
            file=sys.stderr,
        )
        return None
    run_git(["add", "--"] + STAGE_PATHS)
    staged = subprocess.run(
        ["git", "diff", "--cached", "--name-only"], cwd=ROOT,
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    if not staged:
        print("git: no incident changes to commit")
        return None
    allowed_prefixes = tuple(
        p + "/" for p in STAGE_PATHS if not re.search(r"\.(json|txt|xml)$", p)
    )
    unexpected = [
        p for p in staged
        if not (p in STAGE_PATHS or any(p.startswith(pref) for pref in allowed_prefixes))
    ]
    if unexpected:
        print(
            "ERROR: refusing to commit unexpected paths:\n  " + "\n  ".join(unexpected),
            file=sys.stderr,
        )
        return None
    run_git([
        "-c", "user.name=Zo bot",
        "-c", "user.email=cashlessconsumer@zo.computer",
        "commit", "-q", "-m", message,
    ])
    sha = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    print(f"git: committed {sha} — {message}")
    if push:
        run_git(["fetch", "origin", "main"])
        ancestor = run_git(["merge-base", "--is-ancestor", "origin/main", "HEAD"], check=False)
        if ancestor.returncode != 0:
            print("git: origin/main moved — rebasing with --autostash before push")
            run_git(["rebase", "--autostash", "origin/main"])
        run_git(["push", "origin", "HEAD:main"])
        print(f"git: pushed {sha} to origin/main")
    return sha


def cmd_context(args):
    seed = load_seed()
    config = load_config()
    incidents = seed.get("incidents") or []
    as_of = parse_day(args.as_of) if args.as_of else date.today()
    if not as_of:
        print("invalid --as-of date", file=sys.stderr)
        return 2
    lookback_days = args.lookback_days or config.get("lookback_days") or 4
    start = as_of - timedelta(days=lookback_days)
    recent = incidents[: args.recent]
    recently_updated = sorted(
        [i for i in incidents if (i.get("updated") or "") >= start.isoformat()],
        key=lambda i: (i.get("updated") or "", i.get("date") or ""),
        reverse=True,
    )[: args.recent]
    ctx = {
        "as_of": as_of.isoformat(),
        "ledger": {
            "updated": seed.get("updated"),
            "window": seed.get("window"),
            "incidents": len(incidents),
            "banks": len({b for i in incidents for b in (i.get("banks") or [])}),
            "apexes": len({a for i in incidents for a in (i.get("apexes") or [])}),
        },
        "lookback": {
            "days": lookback_days,
            "from": start.isoformat(),
            "to": as_of.isoformat(),
        },
        "watch_items": config.get("watch_items") or [],
        "recent": [
            {
                "id": i.get("id"),
                "date": i.get("date"),
                "status": i.get("status"),
                "level": i.get("level"),
                "banks": i.get("banks"),
                "title": i.get("title"),
                "page": i.get("page"),
                "updated": i.get("updated"),
            }
            for i in recent
        ],
        "recently_updated": [
            {
                "id": i.get("id"),
                "date": i.get("date"),
                "updated": i.get("updated"),
                "status": i.get("status"),
                "level": i.get("level"),
                "banks": i.get("banks"),
                "title": i.get("title"),
            }
            for i in recently_updated
        ],
        "search_leads": [
            f'Indian bank cyber incident OR cyber attack OR data breach OR ransomware after:{start.isoformat()}',
            f'bank "mobile banking" OR "internet banking" suspended OR down cyber after:{start.isoformat()}',
            f'bank cyber heist OR "unauthorised transactions" OR "cyber fraud" India after:{start.isoformat()}',
            f'site:rbi.org.in penalty "cyber security framework" after:{start.isoformat()}',
            f'site:rbi.org.in "Cyber Security Framework" bank penalty {as_of.strftime("%B %Y")}',
            f'Indian bank defacement OR "leak site" ransomware claim after:{start.isoformat()}',
            'Indian bank cyber incident site:bseindia.com OR site:nseindia.com',
        ],
    }
    if args.json:
        print(json.dumps(ctx, indent=1, ensure_ascii=False))
        return 0
    L = ctx["ledger"]
    win = L.get("window") or {}
    print(f"Incident watch context — as of {ctx['as_of']}")
    print(f"Ledger: {L['incidents']} incidents / {L['banks']} banks / {L['apexes']} apexes; "
          f"seed updated {L['updated']}; window {win.get('from', '?')} → {win.get('to', '?')}")
    print(f"Lookback: {ctx['lookback']['from']} → {ctx['lookback']['to']} ({lookback_days} days)")
    print("\nOpen watch items (master/incident-watch.json):")
    if ctx["watch_items"]:
        for w in ctx["watch_items"]:
            if isinstance(w, dict):
                bits = [w.get("id") or "-"]
                if w.get("bank"):
                    bits.append(f"bank={w['bank']}")
                if w.get("incident_id"):
                    bits.append(f"incident={w['incident_id']}")
                print(f"- {' · '.join(bits)} — {w.get('note', '')}")
            else:
                print(f"- {w}")
    else:
        print("- (none configured)")
    print(f"\nRecent ledger entries (newest {len(ctx['recent'])}):")
    for r in ctx["recent"]:
        print(f"- {r['date']} | {r['id']} | {r['status']} {r['level']} | "
              f"{', '.join(r['banks'] or [])} | {r['title']} | {r['page']}")
    print(f"\nTouched in the lookback window (updated ≥ {start.isoformat()}; {len(ctx['recently_updated'])}):")
    for r in ctx["recently_updated"]:
        print(f"- updated {r['updated']} | {r['date']} | {r['id']} | {r['status']} {r['level']} | {r['title']}")
    print("\nSuggested search leads (verify originals before filing):")
    for q in ctx["search_leads"]:
        print(f"- {q}")
    print("\nResolve bank ids/apexes with: python3 scripts/incident_watch.py resolve \"<bank name>\"")
    return 0


def _lookup_raw():
    return load_json(LOOKUP_PATH, {}) or {}


STOP_TOKENS = {
    "the", "bank", "banks", "limited", "ltd", "co", "op", "operative",
    "cooperative", "urban", "sahakari", "niyamit",
}


def meaningful_tokens(s):
    return [t for t in norm_name(s).split() if t not in STOP_TOKENS and len(t) >= 2]


def cmd_resolve(args):
    raw = _lookup_raw()
    banks = raw.get("banks") or []
    queries = [q.strip() for q in args.queries if q and q.strip()]
    if not queries:
        print("usage: incident_watch.py resolve \"<bank name or apex or IFSC>\"", file=sys.stderr)
        return 2
    scored = []
    for b in banks:
        apexes = [a.get("d") for a in (b.get("apexes") or []) if a.get("d")]
        ifsc = b.get("ifsc") or []
        hay = " ".join([
            b.get("id") or "",
            b.get("name") or "",
            " ".join(b.get("aliases") or []),
            " ".join(apexes),
            " ".join(ifsc),
        ]).lower()
        hay_tokens = set(norm_name(hay).split())
        score = 0
        for q in queries:
            ql = q.lower().strip()
            if ql in (b.get("id", "").lower(), (b.get("name") or "").lower()) or ql in [a.lower() for a in apexes] or ql.upper() in ifsc:
                score += 100
            q_tokens = meaningful_tokens(ql)
            if not q_tokens:
                continue
            if all(t in hay_tokens for t in q_tokens):
                score += 50 + len(q_tokens)
            else:
                score += sum(1 for t in q_tokens if t in hay_tokens)
        if score > 0:
            scored.append((score, b, apexes))
    scored.sort(key=lambda x: (-x[0], (x[1].get("name") or "").lower()))
    if not scored:
        print("no matching active banks")
        return 0
    print(f"matches: {len(scored)} (showing up to {args.limit})")
    for score, b, apexes in scored[: args.limit]:
        print(
            f"{b.get('id')} | {b.get('name')} | {b.get('catk') or b.get('cat') or ''} | "
            f"RBI-listed={'yes' if b.get('rbi') else 'no'} | "
            f"apexes={','.join(apexes) or '(none)'} | "
            f"IFSC={','.join(b.get('ifsc') or []) or '(none)'} | score={score}"
        )
    return 0


def cmd_validate(args):
    as_of = parse_day(args.as_of) if args.as_of else date.today()
    if not as_of:
        print("invalid --as-of date", file=sys.stderr)
        return 2
    batch = load_json(Path(args.batch))
    if batch is None:
        print(f"cannot read batch file: {args.batch}", file=sys.stderr)
        return 2
    seed = load_seed()
    meta, apex_to_banks = load_lookup()
    plan = plan_batch(batch, seed, meta, apex_to_banks, as_of)
    print_plan(plan)
    if args.json:
        print(json.dumps({
            "ok": not plan["errors"],
            "adds": len(plan["adds"]),
            "updates": len(plan["updates"]),
            "noops": len(plan["noops"]),
            "errors": plan["errors"],
            "warnings": plan["warnings"],
        }, indent=1, ensure_ascii=False))
    return 1 if plan["errors"] else 0


def cmd_apply(args):
    if args.push and not args.commit:
        print("--push requires --commit", file=sys.stderr)
        return 2
    as_of = parse_day(args.as_of) if args.as_of else date.today()
    if not as_of:
        print("invalid --as-of date", file=sys.stderr)
        return 2
    batch_path = Path(args.batch)
    batch = load_json(batch_path)
    if batch is None:
        print(f"cannot read batch file: {batch_path}", file=sys.stderr)
        return 2
    seed = load_seed()
    meta, apex_to_banks = load_lookup()
    plan = plan_batch(batch, seed, meta, apex_to_banks, as_of)
    print_plan(plan)
    if plan["errors"]:
        print("apply: aborted — fix validation errors above", file=sys.stderr)
        return 1
    if not plan["adds"] and not plan["updates"]:
        print("apply: no ledger changes (nothing written)")
        return 0
    if not args.dry_run:
        dirty = dirty_incident_paths()
        if dirty:
            print(
                "apply: aborted — incident/generated paths already have uncommitted changes:\n  "
                + "\n  ".join(dirty)
                + "\nCommit or discard them first so the watch does not mix local edits into its run.",
                file=sys.stderr,
            )
            return 1
    new_seed = apply_plan_to_seed(seed, plan, as_of)
    if args.dry_run:
        print("apply: dry-run — no files written, no rebuild, no commit")
        return 0
    save_json(SEED_PATH, new_seed, ensure_ascii=True)
    run = log_run(batch, plan, as_of, new_seed)
    print(f"seed: wrote {SEED_PATH.relative_to(ROOT)} (+{len(plan['adds'])} / ~{len(plan['updates'])})")
    print(f"log:  appended run to {LOG_PATH.relative_to(ROOT)} "
          f"(+{len(run['added'])} added, ~{len(run['updated'])} updated)")
    if not args.no_rebuild:
        rebuild_artifacts()
    if args.commit:
        message = args.message or (
            f"incidents: automated watch — +{len(plan['adds'])} added, "
            f"~{len(plan['updates'])} updated ({as_of.isoformat()})"
        )
        sha = git_commit_and_push(message, args.push)
        if args.push and not sha:
            return 1
    else:
        print("git: changes left uncommitted (use --commit --push to publish)")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("context", help="print ledger summary, recent entries, watch items and search leads")
    c.add_argument("--lookback-days", type=int, default=0)
    c.add_argument("--recent", type=int, default=30)
    c.add_argument("--as-of", default="")
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=cmd_context)

    r = sub.add_parser("resolve", help="search active banks by name/alias/IFSC/apex")
    r.add_argument("queries", nargs="+")
    r.add_argument("--limit", type=int, default=12)
    r.set_defaults(func=cmd_resolve)

    v = sub.add_parser("validate", help="validate a candidate batch JSON without writing")
    v.add_argument("batch")
    v.add_argument("--as-of", default="")
    v.add_argument("--json", action="store_true")
    v.set_defaults(func=cmd_validate)

    a = sub.add_parser("apply", help="apply a validated batch, rebuild artifacts, optionally commit/push")
    a.add_argument("batch")
    a.add_argument("--as-of", default="")
    a.add_argument("--dry-run", action="store_true")
    a.add_argument("--no-rebuild", action="store_true")
    a.add_argument("--commit", action="store_true")
    a.add_argument("--push", action="store_true")
    a.add_argument("--message", default="")
    a.set_defaults(func=cmd_apply)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
