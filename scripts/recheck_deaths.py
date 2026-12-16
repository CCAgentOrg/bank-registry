#!/usr/bin/env python3
"""Re-check suspect deaths for the bank.in registry.

Suspects: hosts our bank-in-domains ledger once saw resolve (dns_resolves=true)
that captn3m0/bank.in's live list no longer includes.
A host is declared dead only on an NXDOMAIN answer from the resolver.
Output: cache/dead_verify.json  {host: ip_or_null}
"""
import csv
import ipaddress
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATUS_RE = re.compile(r"status: (\w+)")


def suspect_hosts() -> list[str]:
    master = ROOT.parent / "bank-in-domains" / "data" / "bank_domains_status.csv"
    up_live = {l.strip().lower() for l in
               (ROOT / "data" / "upstream" / "hostnames-live.txt").read_text().splitlines()
               if l.strip()}
    out = []
    with open(master, newline="") as f:
        for r in csv.DictReader(f):
            d = (r.get("domain") or "").strip().lower()
            if d and (r.get("dns_resolves") or "").strip().lower() == "true" and d not in up_live:
                out.append(d)
    return out


def _is_ip(s: str) -> bool:
    try:
        ipaddress.ip_address(s)
        return True
    except ValueError:
        return False


def check(host: str):
    try:
        p = subprocess.run(["dig", "+time=2", "+tries=1", "+short", host, "A"],
                           capture_output=True, text=True, timeout=10)
        for line in p.stdout.splitlines():
            tok = line.strip().split()[-1] if line.strip() else ""
            if _is_ip(tok):
                return host, tok
        if p.stdout.strip():
            return host, "resolves"
    except Exception:
        pass
    try:
        p = subprocess.run(["dig", "+time=2", "+tries=1", host, "A", "+noall", "+comments"],
                           capture_output=True, text=True, timeout=10)
        m = STATUS_RE.search(p.stdout)
        if m and m.group(1) == "NXDOMAIN":
            return host, None
    except Exception:
        pass
    return host, "unknown"


def main() -> int:
    hosts = suspect_hosts()
    print(f"suspects: {len(hosts)}")
    result = {}
    with ThreadPoolExecutor(max_workers=20) as ex:
        for host, res in ex.map(check, hosts):
            if res != "unknown":
                result[host] = res
    dead = sum(1 for v in result.values() if v is None)
    alive = len(result) - dead
    out = ROOT / "cache" / "dead_verify.json"
    out.write_text(json.dumps(result))
    print(f"rechecked {len(result)}: {dead} NXDOMAIN, {alive} still resolving")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
