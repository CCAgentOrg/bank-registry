#!/usr/bin/env python3
"""Build the consumer-facing bank lookup index (data/lookup.json).

One record per active bank from master/active-banks.json, joined to the
daily census (data/banks.json, data/hosts.json) and the read-only DNS/HTTP
probe results (data/probes/*.json). The lookup page uses this instead of
loading the heavy probe files.

Each bank carries its .bank.in apexes with consumer-readable trust facts:
host lifecycle counts, DNSSEC state, DMARC policy, SPF qualifier, DKIM
selectors, MTA-STS/BIMI, web header grade + HSTS, public test-host count and
exposed-file count.

Usage: python3 scripts/build_lookup.py
"""
import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
MASTER = ROOT / "master"

UAT_RE = re.compile(r"uat")
TEST_RE = re.compile(
    r"(?:^|[-_])(?:test(?:ing)?|stage|staging|qa|sit|dev|demo|sandbox|sbx|preprod|pre-prod)(?:[-_0-9]|$)"
)


def load(rel, default):
    try:
        return json.loads((DATA / rel).read_text())
    except Exception:
        return default


def probe(name):
    return load(f"probes/{name}.json", {}).get("results", {}) or {}


def apex_of(host: str) -> str:
    parts = host.split(".")
    if len(parts) >= 3 and parts[-2:] == ["bank", "in"]:
        return ".".join(parts[-3:])
    return host


def grade_letter(g) -> str:
    try:
        g = float(g or 0)
    except Exception:
        return ""
    return "A" if g >= 80 else "B" if g >= 60 else "C" if g >= 40 else "D" if g >= 20 else "F"


def main() -> int:
    master = json.loads((MASTER / "active-banks.json").read_text())
    stats = load("stats.json", {})
    banks = load("banks.json", [])
    hosts = load("hosts.json", [])
    by_d = {b["d"]: b for b in banks}

    dnssec = probe("dnssec")
    dmarc = probe("dmarc")
    spf = probe("spf")
    dkim = probe("dkim")
    mail = probe("mail")
    web = probe("web")
    exposed = probe("exposed")

    # alive hosts whose name carries a test/staging-style label, per apex
    test_hosts = defaultdict(int)
    for h in hosts:
        if h.get("s") != "a":
            continue
        labels = h.get("d", "").split(".")[:-2]
        if any(UAT_RE.search(l) for l in labels) or any(TEST_RE.search(l) for l in labels):
            test_hosts[h.get("a", "")] += 1

    # hosts (per apex) where an exposed-file probe matched file contents
    exposed_hosts = defaultdict(int)
    for host, res in exposed.items():
        if isinstance(res, dict) and any(
            isinstance(v, dict) and v.get("m") for v in res.values()
        ):
            exposed_hosts[apex_of(host)] += 1

    out_banks = []
    for b in master.get("banks", []):
        apexes = []
        for d in b.get("apexes", []) or []:
            rec = by_d.get(d, {})
            dn = dnssec.get(d, {})
            dm = dmarc.get(d, {})
            sp = spf.get(d, {})
            dk = dkim.get(d, {})
            ml = mail.get(d, {})
            wb_apex = web.get(d) or {}
            wb_www = web.get("www." + d) or {}
            wb = wb_apex if wb_apex.get("s") is not None else wb_www
            dk_sel = dk.get("selectors") or list((dk.get("records") or {}).keys())
            grade = grade_letter(wb.get("g")) if wb and wb.get("s") is not None else ""
            apexes.append({
                "d": d,
                "h": rec.get("h", 0),
                "a": rec.get("a", 0),
                "s": rec.get("s", 0),
                "dl": rec.get("dl", 0),
                "ht": rec.get("ht", 0),
                "created": rec.get("created") or "",
                "reg": rec.get("reg"),
                "dnssec": dn.get("state") or "",
                "dmarc": dm.get("policy") or ("missing" if not dm else ""),
                "spf": sp.get("qualifier") or "",
                "dkim": len(dk_sel) if isinstance(dk_sel, list) else 0,
                "mta": bool(ml.get("mta_sts")),
                "bimi": bool(ml.get("bimi")),
                "grade": grade,
                "hsts": bool((wb.get("h") or {}).get("m")),
                "test": test_hosts.get(d, 0),
                "exposed": exposed_hosts.get(d, 0),
            })

        out_banks.append({
            "id": b.get("id", ""),
            "name": b.get("name", ""),
            "aliases": b.get("aliases", []) or [],
            "cat": b.get("category_label") or b.get("category") or "",
            "catk": b.get("category") or "",
            "rbi": bool(b.get("rbi_listed")),
            "ifsc": b.get("ifsc_codes", []) or [],
            "branches": b.get("ifsc_branches", 0) or 0,
            "web": [w for w in (b.get("websites") or []) if re.match(r"^https?://", w)],
            "hosts": b.get("hosts", 0) or 0,
            "alive": b.get("hosts_alive", 0) or 0,
            "apexes": apexes,
        })

    out = {
        "schema": 1,
        "snapshot": stats.get("snapshot") or master.get("snapshot") or "",
        "banks": out_banks,
    }
    dest = DATA / "lookup.json"
    dest.write_text(json.dumps(out, separators=(",", ":")))
    n_ap = sum(len(b["apexes"]) for b in out_banks)
    print(f"wrote lookup.json: {len(out_banks)} banks, {n_ap} apexes, {dest.stat().st_size // 1024}KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
