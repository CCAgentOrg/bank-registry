#!/usr/bin/env python3
"""Build consumer/regulatory hygiene reports from the registry dataset.

Reads data/banks.json + data/hosts.json and writes data/reports.json:
  dnssec        DNSSEC signing coverage overall and by institution type
  testestates   DNS-resolving hosts named as test/UAT/staging environments
  httpsgap      DNS-resolving hosts with no successful HTTPS probe
  hosting       Default hosting/mail hostnames still resolving (cPanel, webmail…)
  scoreboard    Banks ranked by combined hygiene signals

Usage: python3 scripts/reports.py
"""
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from probe_reports import build as probe_sections

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"

UAT_RE = re.compile(r"uat")
TEST_RE = re.compile(
    r"(?:^|[-_])(?:test(?:ing)?|stage|staging|qa|sit|dev|demo|sandbox|sbx|preprod|pre-prod)(?:[-_0-9]|$)"
)
HOST_DEFAULTS = {"cpanel", "whm", "webmail", "webdisk", "cpcontacts", "cpcalendars",
                 "autoconfig", "autodiscover"}
MAIL_DEFAULTS = {"mail", "mx", "smtp", "imap", "pop", "pop3", "mailgw", "mailhost"}


def top(pairs, n=12):
    return [{"d": d, "n": c} for d, c in pairs.most_common(n)]


def main() -> int:
    banks = json.loads((DATA / "banks.json").read_text())
    hosts = json.loads((DATA / "hosts.json").read_text())
    stats = json.loads((DATA / "stats.json").read_text())
    by_apex = defaultdict(list)
    for h in hosts:
        by_apex[h["a"]].append(h)

    alive = [h for h in hosts if h["s"] == "a"]

    # ---- DNSSEC ------------------------------------------------------------
    registered = [b for b in banks if b.get("reg")]
    signed = [b for b in registered if b.get("sig")]
    by_type = defaultdict(lambda: {"n": 0, "signed": 0})
    for b in registered:
        t = b.get("ift") or "unmapped"
        by_type[t]["n"] += 1
        if b.get("sig"):
            by_type[t]["signed"] += 1
    type_rows = sorted(
        ({"type": t, **v, "pct": round(100 * v["signed"] / v["n"], 1)} for t, v in by_type.items()),
        key=lambda r: -r["n"],
    )
    unsigned = sorted((b for b in registered if not b.get("sig")), key=lambda b: -b["h"])
    dnssec = {
        "registered": len(registered),
        "signed": len(signed),
        "pct": round(100 * len(signed) / len(registered), 1) if registered else 0,
        "by_type": type_rows,
        "largest_unsigned": [
            {"d": b["d"], "h": b["h"], "t": b.get("ift") or ""} for b in unsigned[:15]
        ],
        "unsigned_banks": len(unsigned),
    }

    # ---- test / UAT estates -------------------------------------------------
    def is_test(h):
        labels = h["d"].split(".")[:-2]
        return any(UAT_RE.search(l) for l in labels) or any(TEST_RE.search(l) for l in labels)

    test_hosts = [h for h in alive if is_test(h)]
    test_banks = Counter(h["a"] for h in test_hosts)
    testestates = {
        "hosts": len(test_hosts),
        "banks": len(test_banks),
        "top": top(test_banks, 15),
    }

    # ---- HTTPS gap ------------------------------------------------------------
    FLAG_OUR_DNS = 1
    FLAG_OUR_HTTPS = 4
    probed = [h for h in hosts if h["fl"] & FLAG_OUR_DNS]
    nohttps = [h for h in probed if not (h["fl"] & FLAG_OUR_HTTPS)]
    nhttps_banks = Counter(h["a"] for h in nohttps)
    httpsgap = {
        "probed": len(probed),
        "https": len(probed) - len(nohttps),
        "gap": len(nohttps),
        "banks": len(nhttps_banks),
        "top": top(nhttps_banks, 15),
    }

    # ---- hosting / mail default residue --------------------------------------
    def first_label(d):
        return d.split(".")[0]

    hosting_hosts = [h for h in alive
                     if first_label(h["d"]) in HOST_DEFAULTS or first_label(h["d"]) in MAIL_DEFAULTS]
    hb = Counter(h["a"] for h in hosting_hosts)
    hp = Counter(first_label(h["d"]) for h in hosting_hosts)
    hosting = {
        "hosts": len(hosting_hosts),
        "banks": len(hb),
        "top": top(hb, 15),
        "prefixes": [{"p": p, "n": c} for p, c in hp.most_common(10)],
    }

    # ---- bank-level scorecard --------------------------------------------------
    uat_by = Counter(h["a"] for h in test_hosts)
    host_by = Counter(h["a"] for h in hosting_hosts)
    nh_by = Counter(h["a"] for h in nohttps)
    rows = []
    for b in banks:
        if not b.get("reg") or b["h"] == 0:
            continue
        signals = []
        if not b.get("sig"):
            signals.append("no DNSSEC")
        if uat_by.get(b["d"]):
            signals.append(f"{uat_by[b['d']]} test hosts")
        if nh_by.get(b["d"]):
            signals.append(f"{nh_by[b['d']]} no HTTPS")
        if host_by.get(b["d"]):
            signals.append(f"{host_by[b['d']]} default hostnames")
        if not signals:
            continue
        rows.append({
            "d": b["d"], "h": b["h"], "t": b.get("ift") or "",
            "n": len(signals), "signals": signals,
        })
    rows.sort(key=lambda r: (-r["n"], -r["h"]))
    scoreboard = rows[:25]

    out = {
        "date": stats.get("snapshot", ""),
        "dnssec": dnssec,
        "testestates": testestates,
        "httpsgap": httpsgap,
        "hosting": hosting,
        "scoreboard": scoreboard,
        "method": {
            "testestates": "alive (DNS-resolving) hosts with a label containing 'uat' or a label whose token is test/testing/stage/staging/qa/sit/dev/demo/sandbox/sbx/preprod/pre-prod",
            "httpsgap": "hosts probed by our bank-in-domains ledger where dns_resolves=true and https_works=false",
            "hosting": "alive hosts whose first label is a default hosting/mail name (cpanel, whm, webmail, webdisk, cpcontacts, cpcalendars, autoconfig, autodiscover, mail, mx, smtp, imap, pop, pop3, mailgw, mailhost)",
        },
    }
    out.update(probe_sections(banks, hosts))
    (DATA / "reports.json").write_text(json.dumps(out, separators=(",", ":")))
    print(f"reports: dnssec {dnssec['signed']}/{dnssec['registered']} · test {testestates['hosts']} hosts/{testestates['banks']} banks"
          f" · https gap {httpsgap['gap']}/{httpsgap['probed']} · hosting {hosting['hosts']} · scoreboard {len(scoreboard)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
