#!/usr/bin/env python3
"""Build the consumer-facing bank lookup index (data/lookup.json).

One record per active bank from master/active-banks.json, joined to the
daily census (data/banks.json, data/hosts.json) and the read-only DNS/HTTP
probe results (data/probes/*.json). The lookup page uses this instead of
loading the heavy probe files.

Each bank carries its .bank.in apexes with the full Bank Kundli record:
life dates, lifecycle counts, trust checks (DNSSEC, DMARC, SPF, DKIM,
MTA-STS, DANE, BIMI, CAA, IPv6, security.txt, web grade), IFSC identity
and state mix. Apexes not yet tied to an active bank are emitted under
"others" with the same shape so the Find your bank tab can show their
kundli too.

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
    ifsc_states = load("ifsc_states.json", {})
    by_d = {b["d"]: b for b in banks}

    dnssec = probe("dnssec")
    dmarc = probe("dmarc")
    spf = probe("spf")
    dkim = probe("dkim")
    mail = probe("mail")
    web = probe("web")
    exposed = probe("exposed")
    caa = probe("caa")
    ipv6 = probe("ipv6")
    ns = probe("ns")
    sectxt = probe("securitytxt")
    apex_states = ifsc_states.get("apex_states") or {}

    # alive hosts whose name carries a test/staging-style label, per apex
    test_hosts = defaultdict(int)
    for h in load("hosts.json", []):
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

    def apex_record(d):
        rec = by_d.get(d, {})
        dn = dnssec.get(d, {})
        dm = dmarc.get(d, {})
        sp = spf.get(d, {})
        dk = dkim.get(d, {})
        ml = mail.get(d, {})
        ca = caa.get(d, {})
        ip = ipv6.get(d, {})
        st = sectxt.get(d, {})
        nsv = (ns.get(d) or {}).get("ns") or []
        wb_apex = web.get(d) or {}
        wb_www = web.get("www." + d) or {}
        wb = wb_apex if wb_apex.get("s") is not None else wb_www
        dk_sel = dk.get("selectors") or list((dk.get("records") or {}).keys())
        grade = grade_letter(wb.get("g")) if wb and wb.get("s") is not None else ""
        states = apex_states.get(d) or []
        return {
            "d": d,
            "h": rec.get("h", 0),
            "a": rec.get("a", 0),
            "s": rec.get("s", 0),
            "dl": rec.get("dl", 0),
            "ht": rec.get("ht", 0),
            "created": rec.get("created") or "",
            "first": rec.get("first") or "",
            "ourfirst": rec.get("ourfirst") or "",
            "reg": rec.get("reg"),
            "del": rec.get("del"),
            "sig": rec.get("sig"),
            "regr": rec.get("regr") or "",
            "nsc": rec.get("nsc", 0),
            "inz": rec.get("inz"),
            "nsv": nsv[:4],
            "ic": rec.get("ic") or "",
            "ifn": rec.get("ifn") or "",
            "ift": rec.get("ift") or "",
            "ifb": rec.get("ifb") or 0,
            "ifs": rec.get("ifs") or "",
            "states": states[:8],
            "dnssec": dn.get("state") or "",
            "dmarc": dm.get("policy") or ("missing" if not dm else ""),
            "spf": sp.get("qualifier") or "",
            "dkim": len(dk_sel) if isinstance(dk_sel, list) else 0,
            "mta": bool(ml.get("mta_sts")),
            "dane": bool(ml.get("dane")),
            "bimi": bool(ml.get("bimi")),
            "caa": bool(ca.get("records")),
            "ipv6": bool(ip.get("apex")),
            "sectxt": bool(st.get("found")),
            "https": bool(wb and wb.get("s") is not None),
            "grade": grade,
            "hsts": bool((wb.get("h") or {}).get("m")),
            "test": test_hosts.get(d, 0),
            "exposed": exposed_hosts.get(d, 0),
        }

    out_banks = []
    claimed = set()
    contacts = (load("contacts.json", {}) or {}).get("banks", {}) or {}
    tickers = (load("tickers.json", {}) or {}).get("tickers", {}) or {}
    legals = (load("legal.json", {}) or {}).get("banks", {}) or {}

    def compact_contact(c):
        if not isinstance(c, dict):
            return None
        return {
            "website": c.get("website", "") or "",
            "emails": c.get("emails", []) or [],
            "phones": c.get("phones", []) or [],
            "status": c.get("status", "") or "",
            "fetched_at": c.get("fetched_at", "") or "",
        }

    def compact_legal(l):
        if not isinstance(l, dict):
            return None
        cin = l.get("cin") or {}
        gst = l.get("gstin") or {}
        return {
            "cin": {
                "status": cin.get("status", "") or "",
                "value": cin.get("value", "") or "",
                "source": cin.get("source", "") or "",
                "source_url": cin.get("source_url", "") or "",
                "note": cin.get("note", "") or "",
            },
            "gstin": {
                "status": gst.get("status", "") or "",
                "count": gst.get("count", 0) or 0,
                "states": gst.get("state_count", 0) or 0,
                "representative": gst.get("representative", "") or "",
                "note": gst.get("note", "") or "",
                "source_url": gst.get("source_url", "") or "",
                "values": [
                    [v.get("value", ""), v.get("state", ""), v.get("registered_name", "")]
                    for v in (gst.get("values") or [])
                ],
            },
            "listed": bool(l.get("listed")),
            "listing": l.get("listing"),
            "listing_note": l.get("listing_note", "") or "",
        }

    for b in master.get("banks", []):
        apexes = []
        for d in b.get("apexes", []) or []:
            if not str(d).endswith(".bank.in"):
                continue
            claimed.add(d)
            apexes.append(apex_record(d))
        rec = {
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
            "contact": compact_contact(contacts.get(b.get("id", ""))),
            "legal": compact_legal(legals.get(b.get("id", ""))),
            "apexes": apexes,
        }
        tk = tickers.get(b.get("id", ""))
        if tk:
            rec["ticker"] = tk.get("symbol", "")
            rec["isin"] = tk.get("isin", "")
        out_banks.append(rec)

    others = []
    for rec in banks:
        d = rec.get("d", "")
        if not d or d in claimed:
            continue
        ar = apex_record(d)
        ar["name"] = rec.get("ifn") or rec.get("regr") or d
        ar["cat"] = rec.get("ift") or ""
        others.append(ar)
    others.sort(key=lambda x: x["d"])

    out = {
        "schema": 3,
        "snapshot": stats.get("snapshot") or master.get("snapshot") or "",
        "banks": out_banks,
        "others": others,
    }
    dest = DATA / "lookup.json"
    dest.write_text(json.dumps(out, separators=(",", ":")))
    n_ap = sum(len(b["apexes"]) for b in out_banks)
    print(f"wrote lookup.json: {len(out_banks)} banks, {n_ap} apexes, {len(others)} others, {dest.stat().st_size // 1024}KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
