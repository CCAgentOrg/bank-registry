#!/usr/bin/env python3
"""Deterministic operations for the independently reviewed bank-facts system.

Commands:
    status                         Counts of facts, due reviews and held claims.
    plan [--limit N] [--json]      Work queue: missing, stale, changed-source banks.
    packet --bank ID [--bundle B]  Task packet for Scout / Verifier / Reviewer.
    validate ROLE PATH             Validate one role output or a complete bundle dir.
    validate-bundle DIR            Validate all four sealed outputs together.
    apply DIR                      Gate + write accepted facts, audit log, source ledger.
    source-check                   Fetch monitored source URLs and flag content changes.
    resolve-source                 Clear a pending source change after Sentry triage.
    census [--write PATH] [--json] Reproducible profile-fact census.

Agent charters live in agents/bank-facts/. The command never invokes an LLM;
a scheduler/runner supplies fresh agent sessions and saves their JSON outputs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factlib as F  # noqa: E402

ROLE_FILES = {
    "scout": "scout.json",
    "verifier-a": "verifier-a.json",
    "verifier-b": "verifier-b.json",
    "review": "review.json",
}
UA = "bank-registry-fact-sentry/1.0 (read-only; +https://bankregistry.cashlessconsumer.in/)"


def cmd_status(_args):
    schema = F.load_schema()
    banks = F.load_banks()
    allfacts = F.load_all_facts()
    today = F.today_iso()
    accepted = stale = 0
    fields = set()
    for obj in allfacts.values():
        for field, fact in (obj.get("facts") or {}).items():
            accepted += 1
            fields.add(field)
            if (fact.get("review_after") or "") < today:
                stale += 1
    ledger = F.load_ledger()
    changed = sum(1 for s in ledger["sources"].values() if s.get("pending_change"))
    log = F.load_json(F.LOG_PATH, {"events": []}) or {"events": []}
    held = sum(1 for e in log.get("events", []) if e.get("decision") in ("hold", "reject", "invalid-accept"))
    print(f"banks: {len(banks)}  with canonical facts: {len(allfacts)}  accepted fields: {accepted}  stale: {stale}")
    print(f"fields covered: {len(fields)}/{len(schema['fields'])}  monitored sources: {len(ledger['sources'])}  source changes pending: {changed}")
    print(f"audit events: {len(log.get('events', []))}  held/rejected: {held}")
    return 0


def _all_fact_urls(allfacts):
    mapping = {}
    for bid, obj in allfacts.items():
        for url, fields in F.evidence_urls_for(obj).items():
            mapping.setdefault(url, {})[bid] = fields
    return mapping


def _sync_ledger_links(ledger, allfacts):
    mapping = _all_fact_urls(allfacts)
    for url, rec in ledger["sources"].items():
        rec["banks"] = {bid: sorted(fields) for bid, fields in mapping.get(url, {}).items()}
    for url, banks in mapping.items():
        if url not in ledger["sources"]:
            now = datetime.now(timezone.utc).isoformat()
            ledger["sources"][url] = {
                "url": url, "banks": {b: sorted(f) for b, f in banks.items()},
                "first_seen": now, "last_checked": "", "last_status": "",
                "content_sha256": "", "pending_change": False, "changed_at": "",
                "snapshot": "", "consecutive_errors": 0,
            }
    return ledger


def _due_fields(bank, obj, schema, ledger, today):
    cat = bank.get("category") or ""
    applic = F.applicable_fields(schema, cat)
    facts = (obj or {}).get("facts") or {}
    missing = [f for f, need in applic.items() if need == "required" and f not in facts]
    stale = [f for f, fact in facts.items() if (fact.get("review_after") or "") < today]
    changed = []
    for rec in ledger["sources"].values():
        if rec.get("pending_change") and bank["id"] in (rec.get("banks") or {}):
            changed.extend(rec["banks"][bank["id"]])
    return sorted(set(changed)), sorted(set(stale)), missing, applic


def cmd_plan(args):
    schema = F.load_schema()
    banks = F.load_banks()
    allfacts = F.load_all_facts()
    ledger = _sync_ledger_links(F.load_ledger(), allfacts)
    today = args.today or F.today_iso()
    rows = []
    for bid, bank in banks.items():
        if bank.get("category") not in F.categories_for(schema):
            continue
        changed, stale, missing, applic = _due_fields(bank, allfacts.get(bid), schema, ledger, today)
        optional_missing = [f for f, need in applic.items() if need == "optional" and f not in (allfacts.get(bid, {}).get("facts") or {})]
        if not (changed or stale or missing or optional_missing):
            continue
        rows.append({
            "bank_id": bid, "name": bank.get("name", ""), "category": bank.get("category", ""),
            "changed_fields": changed, "stale_fields": stale, "missing_required": missing,
            "optional_missing": optional_missing,
            "requested_fields": sorted(set(changed + stale + missing + optional_missing)),
            "reasons": [r for r, ok in (("changed-source", changed), ("stale", stale), ("missing", missing), ("optional-missing", optional_missing)) if ok],
        })
    rows.sort(key=lambda r: (0 if r["changed_fields"] else 1, 0 if r["stale_fields"] else 1, -len(r["missing_required"]), r["name"]))
    if args.limit:
        rows = rows[:args.limit]
    if args.json:
        print(json.dumps({"schema": 1, "today": today, "total": len(rows), "items": rows}, indent=1, ensure_ascii=False))
    else:
        print(f"{len(rows)} bank(s) need work as of {today}")
        for r in rows[:30]:
            bits = []
            if r["changed_fields"]:
                bits.append("changed=" + ",".join(r["changed_fields"]))
            if r["stale_fields"]:
                bits.append("stale=" + ",".join(r["stale_fields"]))
            if r["missing_required"]:
                bits.append("missing=" + ",".join(r["missing_required"]))
            print(f"- {r['bank_id']} [{r['category']}] {'; '.join(bits)}")
        if len(rows) > 30:
            print(f"... {len(rows) - 30} more")
    return 0


def _bank_for_packet(bank_id):
    banks = F.load_banks()
    if bank_id not in banks:
        raise SystemExit(f"unknown bank id: {bank_id}")
    b = banks[bank_id]
    return {
        "bank_id": bank_id,
        "name": b.get("name", ""),
        "aliases": b.get("aliases", []) or [],
        "category": b.get("category", ""),
        "rbi_listed": bool(b.get("rbi_listed")),
        "ifsc_codes": b.get("ifsc_codes", []) or [],
        "apexes": b.get("apexes", []) or [],
        "websites": b.get("websites", []) or [],
        "state_footprint": list((b.get("ifsc_states") or {}).keys())[:8],
    }


def make_packet(bank_id, bundle="", fields=None):
    schema = F.load_schema()
    packet_bank = _bank_for_packet(bank_id)
    banks = F.load_banks()
    allfacts = F.load_all_facts()
    ledger = _sync_ledger_links(F.load_ledger(), allfacts)
    today = F.today_iso()
    obj = allfacts.get(bank_id)
    changed, stale, missing, applic = _due_fields(banks[bank_id], obj, schema, ledger, today)
    optional = [f for f, need in applic.items() if need == "optional" and f not in ((obj or {}).get("facts") or {})]
    requested = sorted(set(changed + stale + missing + optional))
    if fields:
        wanted = [f.strip() for f in fields.split(",") if f.strip()]
        unknown = [f for f in wanted if f not in applic]
        if unknown:
            raise F.FactError(f"fields not applicable/in schema: {', '.join(unknown)}")
        requested = sorted(set(wanted))
    bundle = bundle or date.today().isoformat() + "-01"
    out_dir = F.BUNDLE_ROOT / bank_id / bundle
    existing = {}
    for f in requested:
        fact = ((obj or {}).get("facts") or {}).get(f)
        if fact:
            existing[f] = {"value": fact.get("value"), "as_of": fact.get("as_of"), "review_after": fact.get("review_after"), "basis": fact.get("basis")}
    changed_sources = [
        {"url": u, "fields": r["banks"].get(bank_id), "changed_at": r.get("changed_at", ""), "pending_change": True}
        for u, r in ledger["sources"].items() if r.get("pending_change") and bank_id in (r.get("banks") or {})
    ]
    return {
        "schema": 1,
        "today": today,
        "bundle_id": bundle,
        "bank": packet_bank,
        "schema_version": schema.get("version"),
        "requested_fields": [{"name": f, **schema["fields"][f]} for f in requested],
        "existing_facts": existing,
        "changed_sources": changed_sources,
        "output_dir": str(out_dir.relative_to(F.ROOT)),
        "roles": ["scout", "verifier-a", "verifier-b", "reviewer"],
    }


def cmd_packet(args):
    packet = make_packet(args.bank, args.bundle, args.fields)
    print(json.dumps(packet, indent=1, ensure_ascii=False))
    return 0


def _read_role(path, role):
    obj = F.load_json(path)
    if obj is None:
        raise F.FactError(f"missing {role} output: {path}")
    return obj


def validate_bundle_dir(bundle_dir, schema=None, banks=None):
    schema = schema or F.load_schema()
    banks = banks or F.load_banks()
    bundle_dir = Path(bundle_dir)
    files = {role: bundle_dir / name for role, name in ROLE_FILES.items()}
    for role, path in files.items():
        if not path.exists():
            raise F.FactError(f"missing {role} file: {path}")
    scout = _read_role(files["scout"], "scout")
    va = _read_role(files["verifier-a"], "verifier-a")
    vb = _read_role(files["verifier-b"], "verifier-b")
    review = _read_role(files["review"], "review")
    bid = scout.get("bank_id")
    if bid not in banks:
        raise F.FactError(f"unknown bank_id {bid!r}")
    review = dict(review)
    review["_bundle"] = bundle_dir.name
    F.validate_bundle(scout, va, vb, review, banks[bid], schema)
    return scout, va, vb, review, banks[bid], schema


def cmd_validate(args):
    schema = F.load_schema()
    banks = F.load_banks()
    try:
        if args.role == "bundle":
            bundle = Path(args.path)
            for role, name in ROLE_FILES.items():
                if not (bundle / name).exists():
                    raise F.FactError(f"missing {role} file: {bundle / name}")
            scout, va, vb, review, bank, _ = validate_bundle_dir(bundle, schema, banks)
            accepted, events, errors = F.adjudicate(scout, va, vb, review, bank, schema)
            if errors:
                print("INVALID\n" + "\n".join(" - " + e for e in errors), file=sys.stderr)
                return 1
            print(f"bundle OK: {len(accepted)} accept, {len(events) - len(accepted)} hold/reject")
            return 0
        bid = args.bank
        if not bid:
            # infer bank_id from the file for single-role checks
            obj = F.load_json(Path(args.path))
            bid = (obj or {}).get("bank_id")
        if bid not in banks:
            raise F.FactError(f"unknown or missing bank id: {bid!r}")
        bank = banks[bid]
        obj = _read_role(args.path, args.role)
        if args.role == "scout":
            F.validate_scout(obj, bank, schema)
        elif args.role in ("verifier", "verifier-a", "verifier-b"):
            if not args.scout:
                raise F.FactError("verifier validation needs --scout scout.json")
            scout = _read_role(args.scout, "scout")
            F.validate_verifier(obj, scout, bank, schema, args.role)
        elif args.role == "review":
            if not args.scout:
                raise F.FactError("review validation needs --scout scout.json")
            scout = _read_role(args.scout, "scout")
            F.validate_review(obj, scout, bank, schema)
        else:
            raise F.FactError(f"unknown role: {args.role}")
        print(f"{args.role} OK for {bid}")
        return 0
    except F.FactError as exc:
        print(f"INVALID: {exc}", file=sys.stderr)
        return 1


def _bundle_hashes(bundle):
    out = {}
    for role, name in ROLE_FILES.items():
        p = bundle / name
        if p.exists():
            out[role] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def cmd_apply(args):
    schema = F.load_schema()
    banks = F.load_banks()
    bundle = Path(args.bundle)
    try:
        scout, va, vb, review, bank, _ = validate_bundle_dir(bundle, schema, banks)
        accepted, events, errors = F.adjudicate(scout, va, vb, review, bank, schema)
        bundle_hashes = _bundle_hashes(bundle)
        now = datetime.now(timezone.utc).isoformat()
        if errors:
            # Refuse to publish, but keep the audit trail of the rejected
            # decisions (for example a Reviewer accept over a Verifier reject).
            for e in events:
                e["bundle"] = bundle.name
                e["at"] = now
                e["bundle_hashes"] = bundle_hashes
            if events:
                F.append_log(events)
            print("REFUSED — bundle did not pass the gate:\n" + "\n".join(" - " + e for e in errors), file=sys.stderr)
            return 1
        if not accepted and not args.log_holds:
            print("no accepted facts; nothing written (use --log-holds to record holds)")
            return 0
        for fact in accepted:
            fact.setdefault("review", {})["bundle_hashes"] = bundle_hashes
        obj = F.load_bank_facts(bank["id"])
        facts = obj.setdefault("facts", {})
        for fact in accepted:
            field = fact["field"]
            prev = facts.get(field)
            rec = {k: v for k, v in fact.items() if k != "field"}
            rec["revision"] = int((prev or {}).get("revision", 0)) + 1
            rec["review"] = dict(rec.get("review") or {})
            rec["review"]["bundle"] = bundle.name
            facts[field] = rec
            if prev:
                for e in events:
                    if e["field"] == field and e["decision"] == "accept":
                        e["previous_value"] = prev.get("value")
        if accepted:
            obj["updated_at"] = now
            F.save_bank_facts(bank["id"], obj)
            F.register_sources(bank["id"], accepted)
        if events:
            for e in events:
                e["bundle"] = bundle.name
                e["at"] = now
                e["bundle_hashes"] = bundle_hashes
            F.append_log(events)
        holds = len(events) - len(accepted)
        print(f"applied {len(accepted)} accepted fact(s) to {bank['id']}; {holds} held/rejected logged")
        if args.rebuild and accepted:
            import subprocess
            subprocess.run([sys.executable, str(F.ROOT / "scripts" / "build_bank_facts.py")], check=True)
        return 0
    except F.FactError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1


def _fetch(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/json,text/plain,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(3_000_000)
        status = getattr(resp, "status", 200)
        return status, data, dict(resp.headers)


def cmd_source_check(args):
    allfacts = F.load_all_facts()
    ledger = _sync_ledger_links(F.load_ledger(), allfacts)
    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat()
    candidates = []
    for url, rec in ledger["sources"].items():
        if args.url and url != args.url:
            continue
        if not rec.get("banks"):
            continue
        if not args.all and args.url is None:
            last = rec.get("last_checked") or ""
            if last:
                try:
                    if now_dt - F.parse_timestamp(last) < timedelta(days=args.max_age_days):
                        continue
                except Exception:  # noqa: BLE001
                    pass
        candidates.append((url, rec))
    candidates.sort(key=lambda x: x[1].get("last_checked") or "")
    if args.limit:
        candidates = candidates[:args.limit]
    changed = errors = checked = 0
    for url, rec in candidates:
        rec["last_checked"] = now
        try:
            status, data, headers = _fetch(url, args.timeout)
            digest = hashlib.sha256(data).hexdigest()
            rec["last_status"] = f"http:{status}"
            rec["consecutive_errors"] = 0
            old = rec.get("content_sha256") or ""
            if old and old != digest:
                rec["pending_change"] = True
                rec["changed_at"] = now
                rec["previous_sha256"] = old
                changed += 1
            elif not old:
                # First observation: set the baseline, not a change.
                rec["pending_change"] = False
            # If a change is already pending, an unchanged re-fetch must not
            # clear it. Only an accepted review (apply) or an explicit triage
            # resolution clears pending_change.
            rec["content_sha256"] = digest
            rec["etag"] = headers.get("ETag", headers.get("etag", ""))
            rec["last_modified"] = headers.get("Last-Modified", headers.get("last-modified", ""))
            F.SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
            snap = F.SNAPSHOT_DIR / f"{digest[:16]}.txt"
            if not snap.exists():
                snap.write_bytes(data)
            rec["snapshot"] = str(snap.relative_to(F.ROOT))
            checked += 1
        except Exception as exc:  # noqa: BLE001
            rec["last_status"] = "error"
            rec["last_error"] = str(exc)[:200]
            rec["consecutive_errors"] = int(rec.get("consecutive_errors", 0)) + 1
            errors += 1
    F.save_ledger(ledger)
    print(f"checked {checked + errors} source(s): {checked} ok, {errors} errors, {changed} changed")
    if changed:
        print("run: python3 scripts/fact_ops.py plan --json")
    return 0


def cmd_resolve_source(args):
    """Clear a pending source-change flag after Sentry triage (cosmetic/no-change)."""
    ledger = _sync_ledger_links(F.load_ledger(), F.load_all_facts())
    rec = ledger["sources"].get(args.url)
    if not rec:
        print(f"source not monitored: {args.url}", file=sys.stderr)
        return 1
    if not rec.get("pending_change"):
        print("no pending change for that source")
        return 0
    wanted = {x.strip() for x in (args.fields or "").split(",") if x.strip()}
    now = datetime.now(timezone.utc).isoformat()
    rec["pending_change"] = False
    rec["changed_at"] = ""
    rec["triaged_at"] = now
    rec["triage_reason"] = args.reason
    events = []
    for bid, fields in (rec.get("banks") or {}).items():
        for field in fields:
            if wanted and field not in wanted:
                continue
            events.append({
                "at": now, "bank_id": bid, "field": field, "decision": "source-cleared",
                "basis": "", "value": None, "reason": args.reason,
                "runs": {"sentry": args.run_id or "human"},
            })
    F.save_ledger(ledger)
    if events:
        F.append_log(events)
    print(f"cleared pending change for {args.url}; logged {len(events)} field event(s)")
    return 0


def _pct(n, d):
    return f"{(100.0 * n / d):.1f}%" if d else "—"


def census_markdown(schema, banks, allfacts, today):
    eligible = {bid: b for bid, b in banks.items() if b.get("category") in F.categories_for(schema)}
    contacts = (F.load_json(F.DATA / "contacts.json", {}) or {}).get("banks", {})
    legals = (F.load_json(F.DATA / "legal.json", {}) or {}).get("banks", {})
    n = len(eligible)
    facts_total = sum(len((allfacts.get(bid) or {}).get("facts") or {}) for bid in eligible)
    stale = sum(1 for bid in eligible for fact in ((allfacts.get(bid) or {}).get("facts") or {}).values() if (fact.get("review_after") or "") < today)
    lines = [
        "# Bank profile facts — census",
        "",
        f"Generated from the local registry on **{today}** by `python3 scripts/fact_ops.py census`. Do not hand-edit.",
        "",
        "The profile-facts store supplements the existing contact and legal stores; it does not duplicate them.",
        "",
        "## Existing registry coverage",
        "",
        f"- Active banks in scope: **{n}** ({len(banks) - n} records in category `other` are excluded).",
        f"- Official website on record: **{sum(1 for bid in eligible if (contacts.get(bid) or {}).get('website'))}** ({_pct(sum(1 for bid in eligible if (contacts.get(bid) or {}).get('website')), n)}).",
        f"- Contact record complete: **{sum(1 for bid in eligible if (contacts.get(bid) or {}).get('status') == 'complete')}** ({_pct(sum(1 for bid in eligible if (contacts.get(bid) or {}).get('status') == 'complete'), n)}).",
        f"- CIN found: **{sum(1 for bid in eligible if ((legals.get(bid) or {}).get('cin') or {}).get('status') == 'found')}** (not applicable to most co-operatives).",
        f"- GSTIN found: **{sum(1 for bid in eligible if ((legals.get(bid) or {}).get('gstin') or {}).get('status') == 'found')}**; NSE/BSE listed: **{sum(1 for bid in eligible if (legals.get(bid) or {}).get('listed'))}**.",
        "",
        "## Reviewed profile facts",
        "",
        f"- Canonical facts accepted: **{facts_total}** across **{len([bid for bid in eligible if (allfacts.get(bid) or {}).get('facts')])}** banks.",
        f"- Facts past their review date (stale): **{stale}**.",
        "",
        "| Field | Required banks | Accepted | Stale | Missing required | Coverage |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for field, spec in schema["fields"].items():
        applicable = required = accepted = stale_f = missing = 0
        for bid, bank in eligible.items():
            app = F.applicable_fields(schema, bank.get("category") or "")
            if field not in app:
                continue
            applicable += 1
            if app[field] == "required":
                required += 1
            fact = ((allfacts.get(bid) or {}).get("facts") or {}).get(field)
            if fact:
                accepted += 1
                if (fact.get("review_after") or "") < today:
                    stale_f += 1
        missing = required - sum(1 for bid, bank in eligible.items() if F.applicable_fields(schema, bank.get("category") or "").get(field) == "required" and field in ((allfacts.get(bid) or {}).get("facts") or {}))
        lines.append(f"| {spec['label']} (`{field}`) | {required} | {accepted} | {stale_f} | {max(0, missing)} | {_pct(accepted, applicable)} |")
    lines += [
        "",
        "## By category",
        "",
        "| Category | Banks | Missing required field-instances | Accepted | Stale |",
        "|---|---:|---:|---:|---:|",
    ]
    cats = sorted({b.get("category") for b in eligible.values()})
    for cat in cats:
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
        lines.append(f"| {cat} | {len(ids)} | {miss} | {acc} | {st} |")
    lines += [
        "",
        "## How to read this",
        "",
        "- **Accepted** means a validated bundle passed the Scout → two blind Verifiers → Reviewer gate.",
        "- **Missing** is the number of required field-instances without a reviewed fact. It is a research queue, not a score to fill by guessing.",
        "- `not applicable` fields (for example CIN for co-operatives) are excluded by the schema; missing never becomes a negative answer.",
        "- The source ledger and pending-change queue live in gitignored `cache/bank-facts/` and are regenerated by `source-check` and `plan`.",
        "",
    ]
    return "\n".join(lines)


def cmd_census(args):
    schema = F.load_schema()
    banks = F.load_banks()
    allfacts = F.load_all_facts()
    today = args.today or F.today_iso()
    md = census_markdown(schema, banks, allfacts, today)
    if args.json:
        data = {
            "schema": 1, "as_of": today, "banks_in_scope": sum(1 for b in banks.values() if b.get("category") in F.categories_for(schema)),
            "facts_accepted": sum(len((allfacts.get(bid) or {}).get("facts") or {}) for bid in banks),
            "banks_with_facts": len([bid for bid in banks if (allfacts.get(bid) or {}).get("facts")]),
        }
        print(json.dumps(data, indent=1))
        return 0
    if args.write:
        path = Path(args.write)
        if not path.is_absolute():
            path = F.ROOT / path
        path.write_text(md, encoding="utf-8")
        print(f"wrote {path}")
    else:
        print(md)
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status").set_defaults(func=cmd_status)

    pp = sub.add_parser("plan")
    pp.add_argument("--limit", type=int, default=0)
    pp.add_argument("--json", action="store_true")
    pp.add_argument("--today", help="override today's date for deterministic checks")
    pp.set_defaults(func=cmd_plan)

    pk = sub.add_parser("packet")
    pk.add_argument("--bank", required=True)
    pk.add_argument("--bundle", default="")
    pk.add_argument("--fields", help="comma-separated override for a narrow pilot packet")
    pk.set_defaults(func=cmd_packet)

    pv = sub.add_parser("validate")
    pv.add_argument("role", choices=["scout", "verifier", "verifier-a", "verifier-b", "review", "bundle"])
    pv.add_argument("path")
    pv.add_argument("--bank")
    pv.add_argument("--scout")
    pv.set_defaults(func=cmd_validate)

    pa = sub.add_parser("apply")
    pa.add_argument("bundle")
    pa.add_argument("--log-holds", action="store_true")
    pa.add_argument("--rebuild", action="store_true")
    pa.set_defaults(func=cmd_apply)

    ps = sub.add_parser("source-check")
    ps.add_argument("--all", action="store_true")
    ps.add_argument("--url")
    ps.add_argument("--limit", type=int, default=0)
    ps.add_argument("--max-age-days", type=int, default=7)
    ps.add_argument("--timeout", type=float, default=20.0)
    ps.set_defaults(func=cmd_source_check)

    prs = sub.add_parser("resolve-source")
    prs.add_argument("--url", required=True)
    prs.add_argument("--fields", help="comma-separated fields; default all fields mapped to this URL")
    prs.add_argument("--reason", required=True)
    prs.add_argument("--run-id", default="")
    prs.set_defaults(func=cmd_resolve_source)

    pc = sub.add_parser("census")
    pc.add_argument("--write")
    pc.add_argument("--json", action="store_true")
    pc.add_argument("--today")
    pc.set_defaults(func=cmd_census)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
