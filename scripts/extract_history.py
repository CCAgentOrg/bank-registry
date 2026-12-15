#!/usr/bin/env python3
"""Regenerate lifecycle cache from the bank-in-domains git history.

Walks every commit touching data/bank_domains_status.csv and records, per
domain: first appearance date, first/last dns_resolves value, and the last
observed probe row.

Usage:
    python3 scripts/extract_history.py --bankin ../bank-in-domains \
        --out cache/lifecycle.json
"""
import argparse
import csv
import io
import json
import subprocess
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bankin", default=str(Path(__file__).resolve().parents[2] / "bank-in-domains"))
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "cache/lifecycle.json"))
    ap.add_argument("--file", default="data/bank_domains_status.csv")
    args = ap.parse_args()

    repo = Path(args.bankin)
    commits = [l.split() for l in subprocess.run(
        ["git", "-C", str(repo), "log", "--reverse", "--format=%H %cs", "--", args.file],
        capture_output=True, text=True, check=True).stdout.splitlines() if l.strip()]
    print(f"{len(commits)} commits")

    hist = {}
    for h, d in commits:
        out = subprocess.run(["git", "-C", str(repo), "show", f"{h}:{args.file}"],
                             capture_output=True, text=True).stdout
        for r in csv.DictReader(io.StringIO(out)):
            dom = r["domain"].strip().lower()
            if not dom:
                continue
            e = hist.setdefault(dom, {"first": d, "dns_flips": [], "https_flips": []})
            e["last_present"] = d
            dns = r["dns_resolves"].strip().lower() == "true"
            https = r["https_works"].strip().lower() == "true"
            if not e["dns_flips"] or e["dns_flips"][-1][1] != dns:
                e["dns_flips"].append([d, dns])
            if not e["https_flips"] or e["https_flips"][-1][1] != https:
                e["https_flips"].append([d, https])

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(hist))
    print(f"{len(hist)} domains -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
