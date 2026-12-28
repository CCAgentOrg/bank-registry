#!/usr/bin/env python3
"""Build data/bank-facts.json from the reviewed canonical fact store.

Input:  master/active-banks.json + master/bank-facts/<bank-id>.json
Output: data/bank-facts.json (compact, public, keyed by bank id)

Run after fact_ops.py apply and before build_kundli.py / site deploy. Facts
past their review_after date are marked stale; they are never silently treated
as freshly verified. Source quotes and provenance are retained for citations.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factlib as F  # noqa: E402


def compact_sources(sources):
    out = []
    seen = set()
    for s in sources or []:
        if s.get("url") in seen:
            continue
        seen.add(s.get("url"))
        out.append({
            "url": s.get("url", ""),
            "publisher": s.get("publisher", ""),
            "title": s.get("title", ""),
            "published_at": s.get("published_at", ""),
            "accessed_at": s.get("accessed_at", ""),
            "quote": s.get("quote", ""),
        })
    return out


def main() -> int:
    schema = F.load_schema()
    banks = F.load_banks()
    snapshot = date.today().isoformat()
    allfacts = F.load_all_facts()
    out_banks = {}
    fields_out = {
        name: {"label": spec["label"], "type": spec["type"], "help": spec.get("help", "")}
        for name, spec in schema["fields"].items()
    }
    errors = []
    total = 0
    for bid, obj in sorted(allfacts.items()):
        if bid not in banks:
            errors.append(f"{bid}: fact file has no active-bank master record")
            continue
        bank = banks[bid]
        cat = bank.get("category") or ""
        applic = F.applicable_fields(schema, cat)
        facts_out = {}
        for field, fact in sorted((obj.get("facts") or {}).items()):
            try:
                if field not in schema["fields"]:
                    raise F.FactError(f"unknown field {field!r}")
                if field not in applic:
                    raise F.FactError(f"field {field!r} does not apply to category {cat}")
                value = F.validate_value(field, fact.get("value"), schema)
                if fact.get("basis") not in ("independently-confirmed", "official-source"):
                    raise F.FactError("missing or invalid basis")
                if not fact.get("sources"):
                    raise F.FactError("accepted fact has no sources")
                for i, src in enumerate(fact["sources"]):
                    F.validate_source(src, schema, f"{bid}.{field}.sources[{i}]")
                reviewed_at = fact.get("reviewed_at") or ""
                F.parse_date(reviewed_at, "reviewed_at")
                review_after = fact.get("review_after") or ""
                F.parse_date(review_after, "review_after")
                F.parse_date(fact.get("as_of"), "as_of")
            except F.FactError as exc:
                errors.append(f"{bid}.{field}: {exc}")
                continue
            facts_out[field] = {
                "value": value,
                "basis": fact["basis"],
                "as_of": fact.get("as_of", ""),
                "reviewed_at": reviewed_at,
                "review_after": review_after,
                "stale": review_after < snapshot,
                "sources": compact_sources(fact.get("sources")),
            }
            total += 1
        if facts_out:
            out_banks[bid] = {"name": bank.get("name", ""), "category": cat, "facts": facts_out}
    if errors:
        print("bank-facts build errors:\n" + "\n".join(" - " + e for e in errors), file=sys.stderr)
        return 1
    payload = {
        "schema": 1,
        "snapshot": snapshot,
        "generated_at": snapshot,
        "source": "master/bank-facts (Scout -> two blind Verifiers -> Reviewer)",
        "schema_version": schema.get("version"),
        "fields": fields_out,
        "banks": out_banks,
    }
    F.write_json(F.DATA / "bank-facts.json", payload)
    print(f"wrote data/bank-facts.json: {len(out_banks)} banks, {total} reviewed facts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
