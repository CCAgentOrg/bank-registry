#!/usr/bin/env python3
"""Re-check suspect deaths for the bank.in registry.

Suspects: hosts our bank-in-domains ledger once saw resolve (dns_resolves=true)
that captn3m0/bank.in's live list no longer includes.
A host is declared dead when the resolver returns no address for it: NXDOMAIN,
or NOERROR with no A and no AAAA record. SERVFAIL/timeouts are left unknown.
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


A_RECORD_RE = re.compile(r"\sIN\s+A\s+([0-9.]+)\s*$")
AAAA_RECORD_RE = re.compile(r"\sIN\s+AAAA\s+[0-9a-fA-F:]+\s*$")


def _check_once(host: str):
    try:
        p = subprocess.run(["dig", "+time=3", "+tries=1", host, "A", "+noall", "+comments", "+answer"],
                           capture_output=True, text=True, timeout=15)
    except Exception:
        return "unknown"
    m = STATUS_RE.search(p.stdout)
    status = m.group(1) if m else ""
    if status == "NXDOMAIN":
        return None
    if status == "NOERROR":
        for line in p.stdout.splitlines():
            am = A_RECORD_RE.search(line)
            if am and _is_ip(am.group(1)):
                return am.group(1)
        try:
            q = subprocess.run(["dig", "+time=3", "+tries=1", host, "AAAA", "+noall", "+answer"],
                               capture_output=True, text=True, timeout=15)
            if AAAA_RECORD_RE.search(q.stdout):
                return "resolves"
        except Exception:
            return "unknown"
        return None
    return "unknown"


def check(host: str):
    for _ in range(2):
        r = _check_once(host)
        if r != "unknown":
            return host, r
    return host, "unknown"


def main() -> int:
    hosts = suspect_hosts()
    print(f"suspects: {len(hosts)}")
    out = ROOT / "cache" / "dead_verify.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    prev = json.loads(out.read_text()) if out.exists() else {}
    result = {}
    unknown = 0
    with ThreadPoolExecutor(max_workers=20) as ex:
        for host, res in ex.map(check, hosts):
            if res != "unknown":
                result[host] = res
            elif host in prev:
                result[host] = prev[host]
            else:
                unknown += 1
    dead = sum(1 for v in result.values() if v is None)
    alive = len(result) - dead
    out.write_text(json.dumps(result))
    print(f"rechecked {len(result)}: {dead} no-address, {alive} still resolving, {unknown} unknown (assumed alive)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
