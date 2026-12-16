#!/usr/bin/env python3
"""State-level view: join razorpay/ifsc branch states to .bank.in coverage.

Reads:
    cache/IFSC.csv          razorpay/ifsc branch CSV (BANK, IFSC, STATE, ...)
    data/ifsc_dir.json      IFSC bank directory (code -> name, type, branches)
    data/ifsc_map.json      apex -> IFSC bank identity
    data/banks.json         apex census (host counts)

Output:
    data/ifsc_states.json   per-state branch / bank / apex coverage + per-apex top states

The IFSC CSV carries the issuing bank name per branch. We match that name to
ifsc_dir (exact, then normalised-token fallback) to recover the bank type (PSB,
Private, SFB, UCB, DCCB, RRB, ...) and then to the .bank.in apex via ifsc_map.
"""
import csv
import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CACHE = ROOT / "cache"
CSV = CACHE / "IFSC.csv"

STOP = {"the", "ltd", "limited", "bank", "banks", "co", "op", "cooperative",
        "operatives", "operative", "coop", "and", "of", "plc"}


def normtoks(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"co[\s\-\.]*operatives?", "coop", s)
    s = re.sub(r"co[\s\-\.]*operative", "coop", s)
    s = re.sub(r"co[\s\-\.]*op(erative)?s?", "coop", s)
    s = re.sub(r"cooperative", "coop", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return frozenset(t for t in s.split() if t and t not in STOP)


def main():
    if not CSV.exists():
        raise SystemExit(f"missing {CSV} — run fetch_ifsc.py first")

    d = json.loads((DATA / "ifsc_dir.json").read_text())
    m = json.loads((DATA / "ifsc_map.json").read_text())
    banks = json.loads((DATA / "banks.json").read_text())

    # IFSC bank name -> code (exact, then normalised tokens)
    name_to_code = {}
    toks = {}
    for code, v in d.items():
        name_to_code.setdefault(v["name"].strip(), code)
        toks[code] = normtoks(v["name"])

    def resolve(name):
        n = (name or "").strip()
        if n in name_to_code:
            return name_to_code[n], "exact"
        nt = normtoks(n)
        if not nt:
            return None, None
        best, bscore = None, 0.0
        for code, dt in toks.items():
            if not dt:
                continue
            inter = len(nt & dt)
            if not inter:
                continue
            sc = inter / max(1, min(len(nt), len(dt)))
            if sc > bscore:
                best, bscore = code, sc
        if best and bscore >= 0.6:
            return best, "fuzzy"
        return None, None

    code_to_apex = {}
    for apex, v in m.items():
        code_to_apex.setdefault(v.get("code"), []).append(apex)

    branches_by_state = Counter()
    banks_by_state = defaultdict(set)       # code or raw name marker
    code_state_branches = defaultdict(Counter)  # code -> state -> branches
    unresolved = Counter()

    with CSV.open(newline="", encoding="utf-8", errors="replace") as f:
        for row in csv.DictReader(f):
            state = (row.get("STATE") or "").strip().upper()
            if not state:
                continue
            bname = (row.get("BANK") or "").strip()
            branches_by_state[state] += 1
            if not bname:
                continue
            code, _how = resolve(bname)
            if code:
                banks_by_state[state].add(code)
                code_state_branches[code][state] += 1
            else:
                unresolved[bname] += 1

    bank_by_apex = {b["d"]: b for b in banks}
    # per-state apex set via mapped codes
    state_apexes = defaultdict(set)
    for code, stc in code_state_branches.items():
        for apex in code_to_apex.get(code, []):
            for st in stc:
                state_apexes[st].add(apex)

    total_branches = sum(branches_by_state.values())
    states = []
    for st, br in branches_by_state.most_common():
        codes = banks_by_state.get(st, set())
        apexes = state_apexes.get(st, set())
        by_type = Counter()
        for c in codes:
            t = (d.get(c) or {}).get("type") or "unknown"
            by_type[t] += 1
        with_hosts = sum(1 for a in apexes if (bank_by_apex.get(a) or {}).get("h", 0) > 0)
        top = sorted(
            ({"d": a, "b": code_state_branches.get((m.get(a) or {}).get("code"), {}).get(st, 0),
              "h": (bank_by_apex.get(a) or {}).get("h", 0),
              "t": (m.get(a) or {}).get("type") or ""}
             for a in apexes),
            key=lambda x: -x["b"])[:10]
        states.append({
            "name": st,
            "branches": br,
            "banks": len(codes),
            "apexes": len(apexes),
            "with_hosts": with_hosts,
            "by_type": dict(by_type.most_common()),
            "top": [x for x in top if x["b"] > 0][:8],
        })

    apex_states = {}
    for code, stc in code_state_branches.items():
        for apex in code_to_apex.get(code, []):
            top = stc.most_common(4)
            if top:
                apex_states[apex] = [[st, n] for st, n in top]

    out = {
        "updated": date.today().isoformat(),
        "source": "razorpay/ifsc IFSC.csv (branch STATE) joined to data/ifsc_dir.json + data/ifsc_map.json",
        "total_branches": total_branches,
        "states_total": len(states),
        "mapped_codes": len(code_state_branches),
        "unresolved_bank_names": len(unresolved),
        "states": states,
        "apex_states": apex_states,
    }
    (DATA / "ifsc_states.json").write_text(json.dumps(out, separators=(",", ":")) + "\n")
    print(f"ifsc_states: {len(states)} states · {total_branches} branches · "
          f"{len(code_state_branches)} codes · {len(apex_states)} apexes · "
          f"{len(unresolved)} unresolved bank names")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
