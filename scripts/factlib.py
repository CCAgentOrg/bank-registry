#!/usr/bin/env python3
"""Shared validation and storage logic for reviewed bank-profile facts.

The canonical store is master/bank-facts/<bank-id>.json. Agent outputs are
validated bundles under cache/fact-bundles/<bank-id>/<bundle-id>/. Only
fact_ops.py apply writes the canonical store, and only after a Scout, two
distinct Verifiers and a distinct Reviewer have produced valid, sealed outputs.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
MASTER = ROOT / "master"
DATA = ROOT / "data"
CACHE = ROOT / "cache"
SCHEMA_PATH = MASTER / "bank-facts-schema.json"
FACTS_DIR = MASTER / "bank-facts"
LOG_PATH = MASTER / "bank-facts-log.json"
BUNDLE_ROOT = CACHE / "fact-bundles"
LEDGER_PATH = CACHE / "bank-facts" / "sources.json"
SNAPSHOT_DIR = CACHE / "bank-facts" / "snapshots"

RUN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,80}$")
DATE_RE = re.compile(r"^\d{4}(?:-\d{2}-\d{2})?$")
SHA_RE = re.compile(r"^(?:sha256:)?[0-9a-f]{64}$")


class FactError(ValueError):
    pass


def load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except Exception as exc:  # noqa: BLE001
        raise FactError(f"cannot read {path}: {exc}") from exc


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def load_schema():
    schema = load_json(SCHEMA_PATH)
    if not isinstance(schema, dict) or schema.get("schema") != 1:
        raise FactError("master/bank-facts-schema.json is missing or has an unsupported schema")
    return schema


def load_banks():
    banks = load_json(MASTER / "active-banks.json", {}) or load_json(DATA / "lookup.json", {})
    if isinstance(banks, dict) and "banks" in banks:
        banks = banks["banks"]
    if not isinstance(banks, list):
        raise FactError("master/active-banks.json is not readable")
    return {b["id"]: b for b in banks}


def categories_for(schema):
    return set(schema.get("categories", []))


def applicable_fields(schema, category):
    """Return {field: 'required'|'optional'} for a bank category."""
    out = {}
    cats = categories_for(schema)
    if category not in cats:
        return out
    for name, spec in schema["fields"].items():
        req = spec.get("required") or []
        opt = spec.get("optional") or []
        if "*" in req or category in req:
            out[name] = "required"
        elif "*" in opt or category in opt:
            out[name] = "optional"
    return out


def today_iso():
    return date.today().isoformat()


def parse_date(value, what="date"):
    try:
        return date.fromisoformat(value)
    except Exception as exc:  # noqa: BLE001
        raise FactError(f"{what} must be YYYY-MM-DD: {value!r}") from exc


def parse_timestamp(value, what="timestamp"):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception as exc:  # noqa: BLE001
        raise FactError(f"{what} must be ISO-8601: {value!r}") from exc


def _is_private_host(host):
    host = (host or "").lower().strip(".")
    if not host or host == "localhost" or host.endswith(".local"):
        return True
    if host in ("127.0.0.1", "::1", "0.0.0.0"):
        return True
    if re.match(r"^(10\.|192\.168\.|169\.254\.|172\.(1[6-9]|2\d|3[01])\.)", host):
        return True
    return False


def validate_value(field, value, schema):
    spec = schema["fields"][field]
    typ = spec["type"]
    if typ == "text":
        if not isinstance(value, str) or not value.strip():
            raise FactError(f"{field}: value must be non-empty text")
        if len(value) > 300:
            raise FactError(f"{field}: value is too long (max 300 chars)")
        if "\n" in value or "\r" in value:
            raise FactError(f"{field}: value must be single-line text")
        return value.strip()
    if typ == "date_year":
        if not isinstance(value, str) or not DATE_RE.match(value):
            raise FactError(f"{field}: value must be YYYY or YYYY-MM-DD")
        year = int(value[:4])
        if year < 1700 or year > date.today().year + 1:
            raise FactError(f"{field}: year out of range")
        if len(value) == 10:
            parse_date(value, field)
        return value
    if typ == "enum":
        if value not in spec.get("values", []):
            raise FactError(f"{field}: value must be one of {spec.get('values')}")
        return value
    if typ == "boolean":
        if not isinstance(value, bool):
            raise FactError(f"{field}: value must be true or false")
        return value
    if typ == "list":
        if not isinstance(value, list) or not value or not all(isinstance(x, str) and x.strip() for x in value):
            raise FactError(f"{field}: value must be a non-empty list of non-empty strings")
        if len(value) > 20 or any(len(x) > 200 for x in value):
            raise FactError(f"{field}: list is too large (max 20 items, 200 chars each)")
        return [x.strip() for x in value]
    raise FactError(f"{field}: unsupported schema type {typ!r}")


def validate_source(src, schema, where="source"):
    if not isinstance(src, dict):
        raise FactError(f"{where}: must be an object")
    url = src.get("url")
    if not isinstance(url, str) or not url.startswith(("https://", "http://")):
        raise FactError(f"{where}: url must start with http(s)://")
    parsed = urlparse(url)
    if _is_private_host(parsed.hostname):
        raise FactError(f"{where}: url host is private or local")
    publisher = src.get("publisher")
    if not isinstance(publisher, str) or not publisher.strip():
        raise FactError(f"{where}: publisher is required")
    if not isinstance(src.get("title", ""), str):
        raise FactError(f"{where}: title must be text")
    quote = src.get("quote")
    limit = int(schema.get("evidence", {}).get("max_quote_chars", 600))
    if not isinstance(quote, str) or not quote.strip():
        raise FactError(f"{where}: quote is required")
    if len(quote) > limit:
        raise FactError(f"{where}: quote exceeds {limit} chars")
    parse_date(src.get("accessed_at"), f"{where}.accessed_at")
    pub = src.get("published_at") or ""
    if pub:
        parse_date(pub, f"{where}.published_at")
    snap = src.get("snapshot") or ""
    if snap and not SHA_RE.match(snap):
        raise FactError(f"{where}: snapshot must be a sha256 digest")
    return src


def _validate_claim(claim, schema, category, where="claim"):
    if not isinstance(claim, dict):
        raise FactError(f"{where}: must be an object")
    field = claim.get("field")
    if field not in schema["fields"]:
        raise FactError(f"{where}: unknown field {field!r}")
    if field not in applicable_fields(schema, category):
        raise FactError(f"{where}: field {field} does not apply to category {category}")
    validate_value(field, claim.get("value"), schema)
    parse_date(claim.get("as_of"), f"{where}.as_of")
    sources = claim.get("sources")
    if not isinstance(sources, list) or len(sources) < int(schema.get("evidence", {}).get("min_sources", 1)):
        raise FactError(f"{where}: at least one source is required")
    for i, src in enumerate(sources):
        validate_source(src, schema, f"{where}.sources[{i}]")
    return claim


def _require_header(obj, role, bank_id, schema):
    if not isinstance(obj, dict):
        raise FactError(f"{role}: output must be a JSON object")
    if obj.get("schema") != 1:
        raise FactError(f"{role}: schema must be 1")
    if obj.get("role") != role:
        raise FactError(f"{role}: role must be {role!r}")
    rid = obj.get("run_id")
    if not isinstance(rid, str) or not RUN_ID_RE.match(rid):
        raise FactError(f"{role}: run_id must match {RUN_ID_RE.pattern}")
    if obj.get("bank_id") != bank_id:
        raise FactError(f"{role}: bank_id mismatch")
    if not isinstance(obj.get("agent_version"), str) or not obj["agent_version"]:
        raise FactError(f"{role}: agent_version is required")
    parse_timestamp(obj.get("generated_at"), f"{role}.generated_at")


def validate_scout(obj, bank, schema):
    _require_header(obj, "scout", bank["id"], schema)
    ic = obj.get("identity_check")
    if not isinstance(ic, dict) or not isinstance(ic.get("ok"), bool):
        raise FactError("scout: identity_check.ok must be boolean")
    if not isinstance(ic.get("anchors"), list) or not all(isinstance(x, str) for x in ic["anchors"]):
        raise FactError("scout: identity_check.anchors must be a list of strings")
    cat = bank.get("category") or bank.get("catk") or ""
    applic = applicable_fields(schema, cat)
    claims = obj.get("claims")
    if not isinstance(claims, list):
        raise FactError("scout: claims must be a list")
    seen = set()
    for i, claim in enumerate(claims):
        _validate_claim(claim, schema, cat, f"scout.claims[{i}]")
        if claim["field"] in seen:
            raise FactError(f"scout: duplicate claim for {claim['field']}")
        seen.add(claim["field"])
    nf = obj.get("not_found") or []
    if not isinstance(nf, list) or not all(isinstance(x, str) for x in nf):
        raise FactError("scout: not_found must be a list of field names")
    for f in nf:
        if f not in applic:
            raise FactError(f"scout: not_found field {f!r} does not apply")
        if f in seen:
            raise FactError(f"scout: {f} is both claimed and not_found")
    return obj


def _verdict_map(verifier, scout, schema, bank, label):
    cat = bank.get("category") or bank.get("catk") or ""
    claims = {c["field"]: c for c in scout.get("claims", [])}
    verdicts = verifier.get("verdicts")
    if not isinstance(verdicts, list):
        raise FactError(f"{label}: verdicts must be a list")
    out = {}
    for i, v in enumerate(verdicts):
        where = f"{label}.verdicts[{i}]"
        if not isinstance(v, dict):
            raise FactError(f"{where}: must be an object")
        field = v.get("field")
        if field not in claims:
            raise FactError(f"{where}: field {field!r} is not a Scout claim")
        if field in out:
            raise FactError(f"{where}: duplicate verdict for {field}")
        verdict = v.get("verdict")
        if verdict not in ("confirm", "reject", "abstain"):
            raise FactError(f"{where}: verdict must be confirm, reject or abstain")
        if not isinstance(v.get("identity_ok"), bool):
            raise FactError(f"{where}: identity_ok must be boolean")
        if verdict == "confirm":
            if not v.get("identity_ok"):
                raise FactError(f"{where}: cannot confirm with identity_ok=false")
            if v.get("value") != claims[field]["value"]:
                raise FactError(f"{where}: confirm value must match the Scout claim")
            sources = v.get("sources")
            if not isinstance(sources, list) or not sources:
                raise FactError(f"{where}: confirm requires at least one independently fetched source")
            for j, src in enumerate(sources):
                validate_source(src, schema, f"{where}.sources[{j}]")
        if verdict == "reject" and not (isinstance(v.get("notes"), str) and v["notes"].strip()):
            raise FactError(f"{where}: reject requires a reason in notes")
        out[field] = v
    missing = set(claims) - set(out)
    if missing:
        raise FactError(f"{label}: missing verdicts for {sorted(missing)}")
    for i, claim in enumerate(verifier.get("new_claims") or []):
        if not isinstance(claim, dict) or claim.get("field") not in schema["fields"]:
            raise FactError(f"{label}.new_claims[{i}]: unknown or missing field")
        if claim["field"] not in applicable_fields(schema, cat):
            raise FactError(f"{label}.new_claims[{i}]: field does not apply to category {cat}")
        validate_value(claim["field"], claim.get("value"), schema)
    return out


def validate_verifier(obj, scout, bank, schema, label="verifier"):
    _require_header(obj, "verifier", bank["id"], schema)
    if obj["run_id"] == scout["run_id"]:
        raise FactError(f"{label}: run_id must differ from the Scout")
    _verdict_map(obj, scout, schema, bank, label)
    return obj


def validate_review(obj, scout, bank, schema):
    _require_header(obj, "reviewer", bank["id"], schema)
    claims = {c["field"]: c for c in scout.get("claims", [])}
    decisions = obj.get("decisions")
    if not isinstance(decisions, list):
        raise FactError("reviewer: decisions must be a list")
    seen = set()
    for i, d in enumerate(decisions):
        where = f"reviewer.decisions[{i}]"
        if not isinstance(d, dict):
            raise FactError(f"{where}: must be an object")
        field = d.get("field")
        if field not in claims:
            raise FactError(f"{where}: field {field!r} is not a Scout claim")
        if field in seen:
            raise FactError(f"{where}: duplicate decision for {field}")
        seen.add(field)
        decision = d.get("decision")
        if decision not in ("accept", "hold", "reject"):
            raise FactError(f"{where}: decision must be accept, hold or reject")
        if not isinstance(d.get("reason"), str) or not d["reason"].strip():
            raise FactError(f"{where}: reason is required")
        if decision == "accept":
            if d.get("basis") not in ("independently-confirmed", "official-source"):
                raise FactError(f"{where}: accept needs a valid basis")
            if d.get("value") != claims[field]["value"]:
                raise FactError(f"{where}: accepted value must match the Scout claim; alternatives go back to research")
            parse_date(d.get("reviewed_at"), f"{where}.reviewed_at")
        else:
            if d.get("basis"):
                raise FactError(f"{where}: {decision} must not carry a basis")
    missing = set(claims) - seen
    if missing:
        raise FactError(f"reviewer: missing decisions for {sorted(missing)}")
    return obj


def validate_bundle(scout, va, vb, review, bank, schema):
    validate_scout(scout, bank, schema)
    validate_verifier(va, scout, bank, schema, "verifier-a")
    validate_verifier(vb, scout, bank, schema, "verifier-b")
    if va["run_id"] == vb["run_id"]:
        raise FactError("verifier-a and verifier-b must be distinct runs")
    validate_review(review, scout, bank, schema)
    if review["run_id"] in (scout["run_id"], va["run_id"], vb["run_id"]):
        raise FactError("reviewer must be a distinct run from Scout and both Verifiers")
    return True


def adjudicate(scout, va, vb, review, bank, schema):
    """Validate a bundle and return (accepted, events, errors).

    accepted: list of canonical field records ready to store.
    events: every reviewer decision, including holds/rejects, for the audit log.
    """
    errors = []
    accepted = []
    events = []
    try:
        validate_bundle(scout, va, vb, review, bank, schema)
    except FactError as exc:
        return [], [], [str(exc)]

    claims = {c["field"]: c for c in scout["claims"]}
    vad = {v["field"]: v for v in va["verdicts"]}
    vbd = {v["field"]: v for v in vb["verdicts"]}
    run_ref = {"scout": scout["run_id"], "verifier_a": va["run_id"], "verifier_b": vb["run_id"], "reviewer": review["run_id"]}
    now = datetime.now(timezone.utc).isoformat()
    cat = bank.get("category") or bank.get("catk") or ""
    applic = applicable_fields(schema, cat)

    for dec in review["decisions"]:
        field = dec["field"]
        claim = claims[field]
        a, b = vad[field], vbd[field]
        confirms = []
        if a["verdict"] == "confirm" and a["identity_ok"]:
            confirms.append("verifier_a")
        if b["verdict"] == "confirm" and b["identity_ok"]:
            confirms.append("verifier_b")
        rejectors = [label for label, v in (("verifier_a", a), ("verifier_b", b)) if v["verdict"] == "reject"]
        identity_bad = [label for label, v in (("verifier_a", a), ("verifier_b", b)) if not v["identity_ok"]]
        confirm_count = 1 + len(confirms)  # Scout claim is the first pass
        event = {
            "at": now,
            "bank_id": bank["id"],
            "field": field,
            "decision": dec["decision"],
            "basis": dec.get("basis") or "",
            "reason": dec["reason"],
            "value": claim["value"] if dec["decision"] == "accept" else None,
            "requested_value": claim["value"],
            "confirmations": confirm_count,
            "runs": run_ref,
        }
        if dec["decision"] != "accept":
            events.append(event)
            continue
        if identity_bad:
            errors.append(f"{field}: one or more verifiers marked identity_ok=false; hold required")
            event["decision"] = "invalid-accept"
            event["reason"] += " [gate: identity_ok=false]"
            events.append(event)
            continue
        if rejectors:
            errors.append(f"{field}: cannot accept while {','.join(rejectors)} reject the claim")
            event["decision"] = "invalid-accept"
            event["reason"] += " [gate: verifier reject]"
            events.append(event)
            continue
        if dec["basis"] == "independently-confirmed" and confirm_count < 2:
            errors.append(f"{field}: independently-confirmed needs at least one verifier confirm plus the Scout")
            event["decision"] = "invalid-accept"
            event["reason"] += " [gate: insufficient confirmations]"
            events.append(event)
            continue
        if field not in applic:
            errors.append(f"{field}: not applicable to category {cat}")
            event["decision"] = "invalid-accept"
            events.append(event)
            continue
        if scout["identity_check"]["ok"] is not True:
            errors.append(f"{field}: Scout identity_check is not ok")
            event["decision"] = "invalid-accept"
            events.append(event)
            continue
        sources = []
        seen_urls = set()
        source_sets = [claim["sources"]]
        if a["verdict"] == "confirm":
            source_sets.append(a.get("sources") or [])
        if b["verdict"] == "confirm":
            source_sets.append(b.get("sources") or [])
        for src_set in source_sets:
            for src in src_set:
                if src["url"] in seen_urls:
                    continue
                seen_urls.add(src["url"])
                sources.append({k: src.get(k, "") for k in ("url", "publisher", "title", "published_at", "accessed_at", "quote", "snapshot")})
        reviewed_at = dec["reviewed_at"]
        review_after = (parse_date(reviewed_at) + timedelta(days=int(schema["fields"][field]["ttl_days"]))).isoformat()
        accepted.append({
            "field": field,
            "value": claim["value"],
            "basis": dec["basis"],
            "as_of": claim["as_of"],
            "reviewed_at": reviewed_at,
            "review_after": review_after,
            "sources": sources,
            "review": {
                "bundle": review.get("_bundle", ""),
                "runs": run_ref,
                "confirmations": confirm_count,
            },
        })
        events.append(event)
    return accepted, events, errors


def canonical_path(bank_id):
    return FACTS_DIR / f"{bank_id}.json"


def load_bank_facts(bank_id):
    path = canonical_path(bank_id)
    obj = load_json(path, None)
    if not obj:
        return {"schema": 1, "id": bank_id, "updated_at": "", "facts": {}}
    if obj.get("id") != bank_id or obj.get("schema") != 1:
        raise FactError(f"invalid canonical fact file for {bank_id}")
    return obj


def load_all_facts():
    out = {}
    if not FACTS_DIR.exists():
        return out
    for path in sorted(FACTS_DIR.glob("*.json")):
        obj = load_json(path)
        bid = path.stem
        if obj and obj.get("id") == bid:
            out[bid] = obj
    return out


def save_bank_facts(bank_id, obj):
    write_json(canonical_path(bank_id), obj)


def append_log(events):
    obj = load_json(LOG_PATH, {"schema": 1, "events": []}) or {"schema": 1, "events": []}
    if obj.get("schema") != 1 or not isinstance(obj.get("events"), list):
        raise FactError("master/bank-facts-log.json has an unsupported shape")
    obj["events"].extend(events)
    write_json(LOG_PATH, obj)
    return obj


def source_key(url):
    return url


def load_ledger():
    obj = load_json(LEDGER_PATH, {"schema": 1, "sources": {}}) or {"schema": 1, "sources": {}}
    if not isinstance(obj.get("sources"), dict):
        raise FactError("cache/bank-facts/sources.json has an unsupported shape")
    return obj


def save_ledger(obj):
    write_json(LEDGER_PATH, obj)


def register_sources(bank_id, accepted):
    """Record source → fact links in the gitignored monitoring ledger."""
    ledger = load_ledger()
    now = datetime.now(timezone.utc).isoformat()
    for fact in accepted:
        for src in fact["sources"]:
            url = src["url"]
            rec = ledger["sources"].setdefault(url, {
                "url": url, "banks": {}, "first_seen": now, "last_checked": "",
                "last_status": "", "content_sha256": "", "pending_change": False,
                "changed_at": "", "snapshot": "", "consecutive_errors": 0,
            })
            rec.setdefault("banks", {}).setdefault(bank_id, [])
            if fact["field"] not in rec["banks"][bank_id]:
                rec["banks"][bank_id].append(fact["field"])
                rec["banks"][bank_id].sort()
            # A new accepted fact based on this URL resolves any pending source
            # change for the monitor. Cosmetic changes are cleared separately.
            rec["pending_change"] = False
            rec["changed_at"] = ""
    save_ledger(ledger)


def evidence_urls_for(bank_facts):
    urls = {}
    for field, fact in (bank_facts.get("facts") or {}).items():
        for src in fact.get("sources") or []:
            urls.setdefault(src["url"], []).append(field)
    return urls
