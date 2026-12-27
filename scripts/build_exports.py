#!/usr/bin/env python3
"""Downloadable flat exports + per-bank shields.io endpoint badges.

Outputs (committed, served by GitHub Pages):
  data/exports/banks.csv     one row per apex bank (census + IFSC + probes)
  data/exports/hosts.csv     one row per host
  data/exports/reports.csv   tidy metric table from reports.json
  data/exports/summary.csv   headline totals
  data/badges/<apex>.json    shields.io endpoint badge (schemaVersion 1)
"""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = DATA / "exports"
BADGES = DATA / "badges"


def load(rel, default):
    try:
        return json.loads((DATA / rel).read_text())
    except Exception:  # noqa: BLE001
        return default


def probe(name):
    return load(f"probes/{name}.json", {}).get("results", {}) or {}


def yn(v):
    if v is None or v == "":
        return ""
    return "true" if v else "false"


def grade_letter(g):
    return "A" if g >= 80 else "B" if g >= 60 else "C" if g >= 40 else "D" if g >= 20 else "F"


GRADE_COLOR = {"A": "brightgreen", "B": "green", "C": "yellow", "D": "orange", "F": "red"}


def main() -> int:
    banks = load("banks.json", [])
    hosts = load("hosts.json", [])
    reports = load("reports.json", {})
    stats = load("stats.json", {})
    snapshot = stats.get("snapshot", "")
    OUT.mkdir(exist_ok=True)
    BADGES.mkdir(exist_ok=True)

    dnssec = probe("dnssec")
    dmarc = probe("dmarc")
    spf = probe("spf")
    mail = probe("mail")
    web = probe("web")
    sec = probe("securitytxt")

    master = load("../master/active-banks.json", {})
    apex_master = {}
    for b in (master.get("banks") or []) if isinstance(master, dict) else []:
        for a in b.get("apexes") or []:
            apex_master[a] = b

    web_apex_grade = {}
    for b in banks:
        d = b.get("d", "")
        wb = web.get(d) or {}
        if wb.get("s") is None:
            wb = web.get("www." + d) or {}
        if wb.get("s") is not None:
            web_apex_grade[d] = grade_letter(wb.get("g", 0))

    # ---- banks.csv ----
    bank_cols = [
        "apex", "registered", "delegated", "signed", "created", "first_seen", "our_first",
        "hosts", "alive", "silent", "dead", "https_hosts", "nameservers", "in_zone_ns",
        "registrant", "ifsc_code", "ifsc_name", "ifsc_type", "ifsc_branches", "ifsc_sample",
        "active_bank", "category", "rbi_listed", "dnssec", "dmarc_policy", "spf_pass",
        "mta_sts", "security_txt", "web_grade",
    ]
    with (OUT / "banks.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(bank_cols)
        for b in banks:
            d = b.get("d", "")
            dn = dnssec.get(d) or {}
            dm = dmarc.get(d) or {}
            sp = spf.get(d) or {}
            ml = mail.get(d) or {}
            st = sec.get(d) or {}
            m = apex_master.get(d) or {}
            w.writerow([
                d, yn(b.get("reg")), yn(b.get("del")), yn(b.get("sig")),
                b.get("created", ""), b.get("first", ""), b.get("ourfirst", ""),
                b.get("h", 0), b.get("a", 0), b.get("s", 0), b.get("dl", 0), b.get("ht", 0),
                b.get("nsc", 0), yn(b.get("inz")), b.get("regr", ""),
                b.get("ic", ""), b.get("ifn", ""), b.get("ift", ""), b.get("ifb", 0), b.get("ifs", ""),
                m.get("name", ""), m.get("category", ""), yn(m.get("rbi_listed")) if m else "",
                dn.get("state", ""), dm.get("policy") or "", "true" if sp.get("qualifier") == "-" else ("false" if sp else ""),
                yn(ml.get("mta_sts")) if ml else "", yn(st.get("found")) if st else "",
                web_apex_grade.get(d, ""),
            ])

    # ---- hosts.csv ----
    host_cols = [
        "host", "apex", "status", "first_seen", "title", "http_code",
        "our_dns", "upstream_live", "our_https", "verified_dead", "in_ledger",
    ]
    with (OUT / "hosts.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(host_cols)
        for h in hosts:
            fl = h.get("fl", 0) or 0
            w.writerow([
                h.get("d", ""), h.get("a", ""), h.get("s", ""), h.get("f", ""), h.get("t", ""),
                h.get("c", ""),
                "1" if fl & 1 else "0", "1" if fl & 2 else "0", "1" if fl & 4 else "0",
                "1" if fl & 8 else "0", "1" if fl & 16 else "0",
            ])

    # ---- reports.csv (tidy) ----
    rows = []

    def walk(prefix, obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                walk(f"{prefix}.{k}" if prefix else k, v)
        elif isinstance(obj, list):
            if all(isinstance(x, (int, float, str)) for x in obj):
                rows.append((prefix, ",".join(map(str, obj))))
            else:
                for i, v in enumerate(obj):
                    if isinstance(v, dict):
                        label = v.get("d") or v.get("type") or v.get("name") or v.get("p") or i
                        walk(f"{prefix}[{label}]", v)
        else:
            rows.append((prefix, obj))

    walk("reports", reports)
    with (OUT / "reports.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["metric", "value"])
        for k, v in rows:
            if k.startswith("reports.method"):
                continue
            w.writerow([k, v])

    # ---- summary.csv ----
    t = (stats.get("totals") or {})
    with (OUT / "summary.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["metric", "value"])
        w.writerow(["snapshot", snapshot])
        for k, v in t.items():
            if isinstance(v, (int, float, str)):
                w.writerow([k, v])

    # ---- contacts.csv ----
    contacts = (load("contacts.json", {}) or {}).get("banks", {}) or {}
    master_by_id = {}
    for mb in (master.get("banks") or []) if isinstance(master, dict) else []:
        master_by_id[mb.get("id", "")] = mb
    contact_cols = [
        "bank_id", "name", "category", "rbi_listed", "website",
        "emails", "phones", "status", "fetched_at", "source_url",
    ]
    with (OUT / "contacts.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(contact_cols)
        for bid, c in sorted(contacts.items()):
            mb = master_by_id.get(bid, {})
            emails = "; ".join(f"{e.get('value','')} ({e.get('label','Email')})" for e in c.get("emails") or [])
            phones = "; ".join(f"{p.get('value','')} ({p.get('label','Phone')})" for p in c.get("phones") or [])
            src = (c.get("sources") or [""])[0] if c.get("sources") else ""
            w.writerow([
                bid, c.get("name", ""), mb.get("category", ""), yn(mb.get("rbi_listed")) if mb else "",
                c.get("website", ""), emails, phones, c.get("status", ""),
                c.get("fetched_at", ""), src,
            ])

    # ---- legal.csv ----
    legal = (load("legal.json", {}) or {}).get("banks", {}) or {}
    legal_cols = [
        "bank_id", "name", "category", "rbi_listed",
        "cin", "cin_status", "cin_note",
        "gstin_representative", "gstin_count", "gstin_state_count", "gstin_values", "gstin_status",
        "listed", "nse_symbol", "bse_code", "isin", "listing_date", "sebi_filings_url",
    ]
    with (OUT / "legal.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(legal_cols)
        for bid, l in sorted(legal.items()):
            mb = master_by_id.get(bid, {})
            cin = l.get("cin") or {}
            gst = l.get("gstin") or {}
            li = l.get("listing") or {}
            links = li.get("links") or {}
            gvals = "; ".join(
                f"{v.get('value','')} ({v.get('state','')})"
                for v in (gst.get("values") or [])
            )
            w.writerow([
                bid, l.get("name", mb.get("name", "")), l.get("category", mb.get("category", "")),
                yn(l.get("rbi_listed")) if "rbi_listed" in l else (yn(mb.get("rbi_listed")) if mb else ""),
                cin.get("value", ""), cin.get("status", ""), cin.get("note", ""),
                gst.get("representative", ""), gst.get("count", 0), gst.get("state_count", 0),
                gvals, gst.get("status", ""),
                yn(l.get("listed")), li.get("nse_symbol", ""), li.get("bse_code", ""),
                li.get("isin", ""), li.get("listing_date", ""), links.get("sebi_filings", ""),
            ])

    # ---- badges (shields.io endpoint) ----
    for b in banks:
        d = b.get("d", "")
        if not d:
            continue
        g = web_apex_grade.get(d, "")
        if g:
            message = f"grade {g} · {b.get('h', 0)} hosts"
            color = GRADE_COLOR[g]
        else:
            message = f"{b.get('h', 0)} hosts"
            color = "lightgrey"
        badge = {"schemaVersion": 1, "label": d, "message": message, "color": color}
        (BADGES / f"{d}.json").write_text(json.dumps(badge, separators=(",", ":")))

    print(f"exports: banks={len(banks)} hosts={len(hosts)} reports_rows={len(rows)} legal={len(legal)} badges={len(banks)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
