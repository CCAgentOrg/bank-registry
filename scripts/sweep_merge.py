#!/usr/bin/env python3
"""Merge a curated deep-research sweep batch into the incident ledger + sweep state.

Usage: python3 scripts/sweep_merge.py <batch.json>

Batch file shape (curated by the sweep curator — every entry must already be in
final seed schema):

{
  "tier": "T1",
  "batch": 1,
  "banks": [
    {
      "id": "state-bank-of-india",
      "searches": 6,
      "incidents": [
        {"id": "...", "banks": ["state-bank-of-india"], "apexes": ["sbi.bank.in"],
         "date": "2019-01-02", "date_label": "2 Jan 2019", "actor": "...",
         "type": "data exposure", "title": "...", "claim": "...",
         "status": "reported", "level": "L4", "verdict": "...",
         "page": "https://...", "sources": ["https://..."], "updated": "2026-12-26"}
      ]
    }
  ]
}

Adds incidents to data/incidents-source.json (deduped by id, re-sorted by date
desc), marks each bank swept in data/sweep-state.json, and prints a summary.
"""
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(rel):
    return json.loads((ROOT / rel).read_text())


def main(argv):
    if len(argv) != 2:
        print("usage: sweep_merge.py <batch.json>", file=sys.stderr)
        return 2
    batch = json.loads(Path(argv[1]).read_text())
    tier = batch.get("tier", "T?")
    bno = batch.get("batch", 0)
    today = str(date.today())

    seed = load("data/incidents-source.json")
    lookup = load("data/lookup.json")
    meta = {b.get("id"): b for b in lookup.get("banks", [])}
    sweep = load("data/sweep-state.json")

    existing = {i["id"] for i in seed.get("incidents", [])}
    known_apexes = set()
    for b in meta.values():
        for a in (b.get("apexes") or []):
            if a.get("d"):
                known_apexes.add(a["d"])

    added, errors = [], []
    for b in batch.get("banks", []):
        bid = b.get("id")
        if bid not in meta:
            errors.append(f"{bid}: not in lookup.json")
            continue
        for inc in b.get("incidents", []):
            iid = inc.get("id")
            if not iid:
                errors.append(f"{bid}: incident missing id")
                continue
            if iid in existing:
                errors.append(f"{iid}: duplicate id, skipped")
                continue
            if bid not in (inc.get("banks") or []):
                errors.append(f"{iid}: banks must include {bid}")
                continue
            bad_apex = [a for a in inc.get("apexes", []) if a not in known_apexes]
            if bad_apex:
                errors.append(f"{iid}: unknown apexes {bad_apex}")
                continue
            for key in ("date", "actor", "type", "title", "claim", "status", "level", "verdict", "page"):
                if not inc.get(key):
                    errors.append(f"{iid}: missing {key}")
                    break
            else:
                inc.setdefault("updated", today)
                seed["incidents"].append(inc)
                existing.add(iid)
                added.append(iid)

    seed["incidents"].sort(key=lambda i: (i.get("date") or ""), reverse=True)
    seed["updated"] = today
    (ROOT / "data" / "incidents-source.json").write_text(json.dumps(seed, indent=1) + "\n")

    sweep["updated"] = today
    sweep.setdefault("banks", {})
    for b in batch.get("banks", []):
        bid = b.get("id")
        if bid not in meta:
            continue
        n = len([i for i in b.get("incidents", []) if i["id"] in set(added)])
        sweep["banks"][bid] = {
            "swept": today,
            "tier": tier,
            "batch": bno,
            "searches": b.get("searches", 0),
            "findings": n,
        }
    (ROOT / "data" / "sweep-state.json").write_text(json.dumps(sweep, indent=1) + "\n")

    print(f"sweep_merge: batch {tier}/{bno}: +{len(added)} incidents "
          f"({len(batch.get('banks', []))} banks swept)")
    for e in errors:
        print(f"  WARN {e}", file=sys.stderr)
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
