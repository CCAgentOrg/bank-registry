#!/usr/bin/env python3
"""Benchmark .bank.in hygiene against two control groups.

Control groups:
  banks_main   — the big Indian banks' primary commercial domains (.com/.co.in/.sbi)
  gov_in       — Indian government / regulator domains (.gov.in, .org.in, .nic.in)

For every domain we run the same cheap DNS probes as bankprobe (DMARC policy,
SPF qualifier, DNSSEC chain, CAA presence, IPv6 AAAA, MTA-STS) and then compute
group percentages side by side with the .bank.in census (from data/probes/*.json).

Output: data/probes/benchmark.json
    {probe, schema, generated_at, groups: {name: [domains]}, results: {...},
     summary: {group: {n, dmarc_reject, spf_strict, dnssec_signed, caa, ipv6, mta_sts}},
     bank_in: {...same keys...}}

Read-only DNS lookups only.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from bankprobe import (probe_caa, probe_dmarc, probe_dnssec, probe_ipv6, probe_mail,
                       probe_spf)

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
PROBES = DATA / "probes"

GROUPS = {
    "banks_main": [
        "hdfcbank.com", "icicibank.com", "axisbank.com", "sbi.co.in", "onlinesbi.sbi",
        "kotak.com", "indusind.com", "yesbank.in", "idfcfirstbank.com", "federalbank.co.in",
        "bandhanbank.com", "bankofbaroda.in", "canarabank.com", "unionbankofindia.co.in",
        "bankofindia.co.in", "centralbankofindia.co.in", "rblbank.com", "aubank.in",
        "equitasbank.com", "ujjivansfb.in",
    ],
    "gov_in": [
        "india.gov.in", "rbi.org.in", "cert-in.org.in", "uidai.gov.in", "nic.in",
        "income.gov.in", "incometax.gov.in", "mca.gov.in", "epfindia.gov.in",
        "digilocker.gov.in", "mygov.in", "meity.gov.in", "sebi.gov.in", "irdai.gov.in",
        "npci.org.in",
    ],
}


def pct(n, d):
    return round(100 * n / d, 1) if d else 0.0


def probe_group(domains):
    out = {}
    for d in domains:
        dm = probe_dmarc(d)
        sp = probe_spf(d)
        dn = probe_dnssec(d)
        ca = probe_caa(d)
        ip = probe_ipv6(d)
        ml = probe_mail(d)
        out[d] = {
            "dmarc": dm.get("policy"),
            "spf": sp.get("qualifier"),
            "dnssec": dn.get("state"),
            "caa": bool(ca.get("records")),
            "ipv6": bool(ip.get("apex") or ip.get("www")),
            "mta_sts": bool(ml.get("mta_sts")),
        }
    return out


def summarize_group(results):
    n = len(results)
    return {
        "n": n,
        "dmarc_reject": pct(sum(1 for r in results.values() if r.get("dmarc") == "reject"), n),
        "spf_strict": pct(sum(1 for r in results.values() if r.get("spf") == "-"), n),
        "dnssec_signed": pct(sum(1 for r in results.values() if r.get("dnssec") == "signed"), n),
        "caa": pct(sum(1 for r in results.values() if r.get("caa")), n),
        "ipv6": pct(sum(1 for r in results.values() if r.get("ipv6")), n),
        "mta_sts": pct(sum(1 for r in results.values() if r.get("mta_sts")), n),
    }


def _load(name):
    p = PROBES / f"{name}.json"
    if not p.exists():
        return None
    try:
        d = json.loads(p.read_text())
    except Exception:  # noqa: BLE001
        return None
    return d.get("results") if isinstance(d, dict) and "results" in d else d


def bankin_summary():
    dm = _load("dmarc") or {}
    sp = _load("spf") or {}
    dn = _load("dnssec") or {}
    ca = _load("caa") or {}
    ip = _load("ipv6") or {}
    ml = _load("mail") or {}
    n = len(dm) or len(sp) or len(dn) or 0
    if not n:
        return None
    return {
        "n": n,
        "dmarc_reject": pct(sum(1 for r in dm.values() if r.get("policy") == "reject"), n),
        "spf_strict": pct(sum(1 for r in sp.values() if r.get("qualifier") == "-"), n),
        "dnssec_signed": pct(sum(1 for r in dn.values() if r.get("state") == "signed"), n),
        "caa": pct(sum(1 for r in ca.values() if r.get("records")), n),
        "ipv6": pct(sum(1 for r in ip.values() if r.get("apex") or r.get("www")), n),
        "mta_sts": pct(sum(1 for r in ml.values() if r.get("mta_sts")), n),
    }


def main():
    results = {}
    summary = {}
    for g, domains in GROUPS.items():
        res = probe_group(domains)
        results.update(res)
        summary[g] = summarize_group(res)
    out = {
        "probe": "benchmark",
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "vantage": "local",
        "groups": GROUPS,
        "summary": summary,
        "bank_in": bankin_summary(),
        "results": results,
    }
    (PROBES / "benchmark.json").write_text(json.dumps(out, separators=(",", ":"), sort_keys=True) + "\n")
    print("benchmark:", json.dumps({"summary": summary, "bank_in": out["bank_in"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
