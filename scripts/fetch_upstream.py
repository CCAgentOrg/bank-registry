#!/usr/bin/env python3
"""Refresh the data/upstream/ snapshots from captn3m0/bank.in.

Downloads the daily git-scraped inventory files:
    hostnames.txt       every hostname ever seen
    hostnames-live.txt  hostnames resolving on the last upstream run
    domains.txt         registered X.bank.in domains
    domains.csv         WHOIS/delegation fields per domain
"""
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UP = ROOT / "data" / "upstream"
BASE = "https://raw.githubusercontent.com/captn3m0/bank.in/{ref}/data/{name}"
FILES = ["hostnames.txt", "hostnames-live.txt", "domains.txt", "domains.csv"]


def main() -> int:
    UP.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        req = urllib.request.Request(BASE.format(ref="main", name=name),
                                     headers={"User-Agent": "bank-registry-refresh"})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
        (UP / name).write_bytes(data)
        print(f"{name}: {len(data)} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
