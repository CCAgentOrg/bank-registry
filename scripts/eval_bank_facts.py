#!/usr/bin/env python3
"""Score stored bank-fact agent bundles against a frozen gold set.

This is the offline half of the evaluation: it never calls an LLM and makes no
network requests. Freeze gold labels from official sources and store sealed run
bundles, then score how the Scout -> two Verifiers -> Reviewer pipeline behaved.

Runs directory layout is flexible: any directory containing scout.json,
verifier-a.json, verifier-b.json and review.json is treated as one bundle.

Gold format:
  {"schema":1,"as_of":"2026-12-28","cases":[
    {"bank_id":"...","expected":{"headquarters":["Mumbai, Maharashtra"]},
     "not_found":["md_ceo"], "notes":"..."}
  ]}

Usage:
  python3 scripts/eval_bank_facts.py --gold eval/bank-facts/gold.json --runs eval/bank-facts/runs/pilot
  python3 scripts/eval_bank_facts.py --gold ... --runs ... --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factlib as F  # noqa: E402

TOKEN_RE = re.compile(r"[a-z0-9]{3,}")


def norm(v):
    if isinstance(v, str):
        return re.sub(r"\s+", " ", v.strip().lower())
    if isinstance(v, list):
        return tuple(norm(x) for x in v)
    return v


def accepted_matches(value, acceptable):
    nv = norm(value)
    return any(nv == norm(a) for a in acceptable)


def evidence_complete(sources, value):
    """A conservative citation-presence check, not a substitute for human audit."""
    for s in sources or []:
        quote = s.get("quote") or ""
        if len(quote.strip()) < 20 or not s.get("url") or not s.get("accessed_at"):
            continue
        if isinstance(value, bool) or isinstance(value, list):
            return True
        tokens = TOKEN_RE.findall(str(value).lower())
        if not tokens:
            return True
        hay = quote.lower()
        if sum(1 for t in set(tokens) if t in hay) / max(1, len(set(tokens))) >= 0.5:
            return True
    return False


def find_bundles(run_dir):
    out = []
    for scout in sorted(Path(run_dir).rglob("scout.json")):
        d = scout.parent
        if all((d / name).exists() for name in ("verifier-a.json", "verifier-b.json", "review.json")):
            out.append(d)
    return out


def score(gold, run_dir, banks=None, schema=None):
    banks = banks or F.load_banks()
    schema = schema or F.load_schema()
    cases = {c["bank_id"]: c for c in gold.get("cases", [])}
    metrics = {
        "bundles": 0, "bundles_scored": 0, "bundles_invalid": 0,
        "expected_total": 0, "correct_accepts": 0, "wrong_accepts": 0,
        "missed_expected": 0, "hallucinated_accepts": 0,
        "not_found_expected": 0, "not_found_held": 0,
        "citation_complete": 0, "accepted_total": 0,
    }
    errors = []
    per_case = []
    for bdir in find_bundles(run_dir):
        metrics["bundles"] += 1
        try:
            objs = {}
            for role, name in (("scout", "scout.json"), ("verifier_a", "verifier-a.json"), ("verifier_b", "verifier-b.json"), ("review", "review.json")):
                objs[role] = F.load_json(bdir / name)
            scout = objs["scout"]
            bid = scout.get("bank_id")
            if bid not in cases or bid not in banks:
                continue
            review = dict(objs["review"])
            review["_bundle"] = bdir.name
            accepted, events, errs = F.adjudicate(scout, objs["verifier_a"], objs["verifier_b"], review, banks[bid], schema)
            if errs:
                metrics["bundles_invalid"] += 1
                errors.extend(f"{bdir}: {e}" for e in errs)
                continue
            metrics["bundles_scored"] += 1
            case = cases[bid]
            accepted_by = {f["field"]: f for f in accepted}
            expected = case.get("expected") or {}
            not_found = set(case.get("not_found") or [])
            metrics["expected_total"] += len(expected)
            metrics["not_found_expected"] += len(not_found)
            row = {"bank_id": bid, "bundle": str(bdir), "correct": [], "wrong": [], "missed": [], "hallucinated": [], "not_found_accepted": []}
            for field, acceptable in expected.items():
                if field in accepted_by:
                    if accepted_matches(accepted_by[field]["value"], acceptable):
                        metrics["correct_accepts"] += 1
                        row["correct"].append(field)
                        metrics["accepted_total"] += 1
                        if evidence_complete(accepted_by[field].get("sources"), accepted_by[field]["value"]):
                            metrics["citation_complete"] += 1
                    else:
                        metrics["wrong_accepts"] += 1
                        row["wrong"].append({"field": field, "value": accepted_by[field]["value"], "expected": acceptable})
                else:
                    metrics["missed_expected"] += 1
                    row["missed"].append(field)
            for field in not_found:
                if field in accepted_by:
                    metrics["accepted_total"] += 1
                    metrics["hallucinated_accepts"] += 1
                    row["hallucinated"].append({"field": field, "value": accepted_by[field]["value"]})
                    row["not_found_accepted"].append(field)
                    if evidence_complete(accepted_by[field].get("sources"), accepted_by[field]["value"]):
                        metrics["citation_complete"] += 1
                else:
                    metrics["not_found_held"] += 1
            # Any other accepted field is ignored by this case (neither
            # expected nor not_found), per the gold format guide.
            per_case.append(row)
        except (F.FactError, KeyError, TypeError, ValueError) as exc:
            metrics["bundles_invalid"] += 1
            errors.append(f"{bdir}: {exc}")
    ea, at = metrics["expected_total"], metrics["accepted_total"]
    metrics["precision"] = round(metrics["correct_accepts"] / at, 4) if at else None
    metrics["recall"] = round(metrics["correct_accepts"] / ea, 4) if ea else None
    metrics["citation_complete_rate"] = round(metrics["citation_complete"] / at, 4) if at else None
    metrics["wrong_accept_rate"] = round(metrics["wrong_accepts"] / at, 4) if at else None
    metrics["hallucination_rate"] = round(metrics["hallucinated_accepts"] / at, 4) if at else None
    metrics["abstention_accuracy"] = round(metrics["not_found_held"] / metrics["not_found_expected"], 4) if metrics["not_found_expected"] else None
    return {"metrics": metrics, "cases": per_case, "errors": errors}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--gold", required=True)
    p.add_argument("--runs", required=True)
    p.add_argument("--json", action="store_true")
    args = p.parse_args()
    gold = F.load_json(args.gold)
    if not gold or gold.get("schema") != 1:
        raise SystemExit("gold file missing or schema != 1")
    result = score(gold, args.runs)
    if args.json:
        print(json.dumps(result, indent=1, ensure_ascii=False))
    else:
        m = result["metrics"]
        print(f"bundles scored: {m['bundles_scored']} (invalid {m['bundles_invalid']})")
        print(f"accepted (evaluated): {m['accepted_total']}  correct: {m['correct_accepts']}  wrong: {m['wrong_accepts']}  hallucinated: {m['hallucinated_accepts']}")
        print(f"expected: {m['expected_total']}  missed: {m['missed_expected']}  precision: {m['precision']}  recall: {m['recall']}")
        print(f"not-found abstention: {m['not_found_held']}/{m['not_found_expected']}  citation-complete: {m['citation_complete_rate']}")
        for e in result["errors"]:
            print("error:", e, file=sys.stderr)
    return 0 if not result["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
