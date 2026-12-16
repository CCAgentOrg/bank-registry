#!/usr/bin/env python3
"""Build the IFSC institution directory from razorpay/ifsc release data.

Sources (latest release of razorpay/ifsc):
    banks.json       1,344 bank codes with type + one sample IFSC
    IFSC-list.json   all 177k IFSC codes
    sublet.json      IFSC -> sub-member bank code overrides

Bank names are resolved per code via https://ifsc.razorpay.com/<sample IFSC>
(cached in cache/ifsc_names.json so re-runs are cheap).

Output:
    data/ifsc_dir.json  {code: {name, type, sample, branches}}

`branches` counts IFSC codes whose bank code is this code
(sublet override first, then 4-letter prefix).
"""
import concurrent.futures
import json
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "cache"
CACHE.mkdir(exist_ok=True)

REL = "https://github.com/razorpay/ifsc/releases/latest/download"


def fetch(url: str, path: Path) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "bank-registry/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r:
        data = r.read()
    path.write_bytes(data)
    return data


def ensure_asset(name: str) -> Path:
    p = CACHE / name
    if not p.exists():
        print(f"fetching {name} ...", flush=True)
        fetch(f"{REL}/{name}", p)
    return p


def api_name(ifsc: str, retries: int = 2):
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(
                f"https://ifsc.razorpay.com/{ifsc}",
                headers={"User-Agent": "bank-registry/1.0"},
            )
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.loads(r.read())
                return d.get("BANK")
        except Exception:
            if i < retries:
                time.sleep(1.5)
    return None


def main() -> int:
    banks = json.loads(ensure_asset("banks.json").read_text())
    ifsc_list = json.loads(ensure_asset("IFSC-list.json").read_text())
    sublet = json.loads(ensure_asset("sublet.json").read_text())

    codes = sorted(banks)
    # sample IFSC per code; for prefixes absent from banks.json use a prefix sample
    by_prefix = Counter(c[:4] for c in ifsc_list)
    samples = {c: banks[c]["ifsc"] for c in codes}
    for p in sorted(by_prefix):
        if p not in samples:
            samples[p] = next(c for c in ifsc_list if c.startswith(p))

    cache_path = CACHE / "ifsc_names.json"
    names = json.loads(cache_path.read_text()) if cache_path.exists() else {}

    todo = [(c, samples[c]) for c in samples if c not in names or names[c] is None]
    print(f"resolving {len(todo)} bank names via ifsc.razorpay.com ...", flush=True)
    if todo:
        with concurrent.futures.ThreadPoolExecutor(8) as ex:
            for c, n in zip(
                [c for c, _ in todo],
                ex.map(lambda it: api_name(it[1]), todo),
            ):
                names[c] = n
        cache_path.write_text(json.dumps(names, indent=0, sort_keys=True))

    # branch counts per bank code (sublet override, else 4-letter prefix)
    branch = Counter()
    for ifsc in ifsc_list:
        branch[sublet.get(ifsc) or ifsc[:4]] += 1

    # CSV fallback for codes the API cannot resolve (dead sublet IFSCs etc.)
    missing_pre = [c for c in sorted(set(samples) | set(branch)) if not names.get(c)]
    if missing_pre:
        csv_path = CACHE / "IFSC.csv"
        if not csv_path.exists():
            print("fetching IFSC.csv (fallback names) ...", flush=True)
            fetch(f"{REL}/IFSC.csv", csv_path)
        import csv as _csv
        cand = {c: Counter() for c in missing_pre}
        for r in _csv.DictReader(csv_path.open(newline="", encoding="utf-8", errors="replace")):
            ifsc = (r.get("IFSC") or "").strip()
            code = sublet.get(ifsc) or ifsc[:4]
            if code in cand and (r.get("BANK") or "").strip():
                cand[code][r["BANK"].strip()] += 1
        for c in missing_pre:
            if cand[c]:
                names[c] = cand[c].most_common(1)[0][0]
        cache_path.write_text(json.dumps(names, indent=0, sort_keys=True))

    d = {}
    missing = []
    for c in sorted(set(samples) | set(branch)):
        name = names.get(c)
        if not name:
            missing.append(c)
            continue
        meta = banks.get(c, {})
        d[c] = {
            "name": name,
            "type": meta.get("type") or "",
            "sample": samples.get(c, ""),
            "branches": branch.get(c, 0),
        }
    print(f"codes: {len(d)} named, {len(missing)} unresolved {missing[:10]}")
    print(f"branches covered: {sum(v['branches'] for v in d.values())} / {len(ifsc_list)}")
    (ROOT / "data" / "ifsc_dir.json").write_text(
        json.dumps(d, sort_keys=True, separators=(",", ":"))
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
