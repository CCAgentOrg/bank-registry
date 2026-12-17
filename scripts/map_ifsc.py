#!/usr/bin/env python3
"""Map bank.in apexes to IFSC bank identity (bank code + official name).

Reads:
    data/banks.json          apex census (with WHOIS registrant `regr`)
    data/ifsc_dir.json       IFSC bank directory from fetch_ifsc.py
Outputs:
    data/ifsc_map.json       {apex: {code, name, type, branches, sample, score}}
    cache/ifsc_review.json   unmatched / ambiguous candidates for manual review
"""
import json
import math
import re
import unicodedata
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
D = json.loads((ROOT / "data" / "ifsc_dir.json").read_text())
B = json.loads((ROOT / "data" / "banks.json").read_text())

STOP = {"the", "ltd", "limited", "bank", "banks", "co", "op", "cooperative",
        "operatives", "operative", "coop", "and", "of", "plc"}


def normtoks(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"co[\s\-\.]*operatives?", "coop", s)
    s = re.sub(r"co[\s\-\.]*op(erative)?s?", "coop", s)
    s = re.sub(r"co[\s\-\.]*operative", "coop", s)
    s = re.sub(r"cooperative", "coop", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return [t for t in s.split() if t and t not in STOP]


dtoks = {c: set(normtoks(v["name"])) for c, v in D.items()}
df = Counter()
for ts in dtoks.values():
    for t in ts:
        df[t] += 1


def w(t):
    return math.log(1 + len(D) / max(1, df.get(t, 0)))


def cov(a, bset):
    tot = sum(w(t) for t in a)
    hit = 0
    for t in a:
        if t in bset:
            hit += w(t)
        elif len(t) >= 4 and any(nt.startswith(t) for nt in bset):
            hit += w(t) * 0.85
    return hit / tot if tot else 0


def score(reg, label, c):
    a = set(normtoks(reg))
    b = dtoks[c]
    if not a or not b:
        return 0
    ca = cov(a, b)
    cb = cov(b, a)
    s = 0.72 * ca + 0.28 * cb
    if label and any(nt.startswith(label) or label.startswith(nt) for nt in b if len(nt) >= 4):
        s = min(1.05, s + 0.04)
    return s


THRESH = 0.7


def main():
    mapped, review, unmatched = {}, [], []
    for bank in B:
        apex = bank["d"]
        reg = bank.get("regr") or ""
        label = apex.split(".")[0]
        if not reg:
            unmatched.append({"apex": apex, "reason": "no registrant"})
            continue
        sc = sorted(((score(reg, label, c), c) for c in D), reverse=True)[:3]
        if sc[0][0] >= THRESH:
            c = sc[0][1]
            v = D[c]
            mapped[apex] = {
                "code": c,
                "name": v["name"],
                "type": v["type"],
                "branches": v["branches"],
                "sample": v["sample"],
                "score": round(sc[0][0], 2),
            }
        else:
            review.append({
                "apex": apex, "regr": reg,
                "candidates": [
                    {"code": c, "name": D[c]["name"], "score": round(s, 2)} for s, c in sc
                ],
            })

    # Apply reviewed apex→IFSC assignments from master/overrides.json so the
    # census (stats, reports, ifsc_states) agrees with the active-bank master.
    ov_path = ROOT / "master" / "overrides.json"
    if ov_path.exists():
        ov = json.loads(ov_path.read_text())
        for apex, c in (ov.get("apex_assignments") or {}).items():
            if c in D:
                v = D[c]
                mapped[apex] = {
                    "code": c,
                    "name": v["name"],
                    "type": v["type"],
                    "branches": v["branches"],
                    "sample": v["sample"],
                    "score": 1.0,
                    "source": "override",
                }

    (ROOT / "data" / "ifsc_map.json").write_text(
        json.dumps(mapped, sort_keys=True, indent=0)
    )
    (ROOT / "cache" / "ifsc_review.json").write_text(
        json.dumps({"review": review, "unmatched": unmatched}, indent=1)
    )
    print(f"mapped {len(mapped)} / {len(B)} apexes "
          f"({len(review)} review, {len(unmatched)} unmatched)")
    print(f"branches represented: {sum(v['branches'] for v in mapped.values())}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
