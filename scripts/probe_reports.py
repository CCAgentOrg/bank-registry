#!/usr/bin/env python3
"""Derive report sections from data/probes/*.json for reports.json.

Reads whatever probe files exist (dmarc, spf, dkim, mail, dnssec, caa, ipv6,
ns, cname, web, exposed, securitytxt) and returns report sections joined to
bank types (IFSC bank directory type, fallback "unmapped").
"""
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
PROBES = DATA / "probes"

UNMAPPED = "unmapped"


def _load(name):
    p = PROBES / f"{name}.json"
    if not p.exists():
        return None
    try:
        d = json.loads(p.read_text())
    except Exception:  # noqa: BLE001
        return None
    return d.get("results") if isinstance(d, dict) and "results" in d else d


def _by_type(banks_by_apex, results, pred):
    agg = defaultdict(lambda: {"n": 0, "hit": 0})
    for apex, r in results.items():
        t = (banks_by_apex.get(apex) or {}).get("ift") or UNMAPPED
        agg[t]["n"] += 1
        if pred(r):
            agg[t]["hit"] += 1
    rows = [{"type": t, **v, "pct": round(100 * v["hit"] / v["n"], 1) if v["n"] else 0}
            for t, v in agg.items()]
    rows.sort(key=lambda x: -x["n"])
    return rows


def _types(banks_by_apex, results):
    agg = defaultdict(int)
    for apex in results:
        agg[(banks_by_apex.get(apex) or {}).get("ift") or UNMAPPED] += 1
    return dict(agg)


def email_section(banks):
    out = {}
    bba = {b["d"]: b for b in banks}
    dmarc = _load("dmarc")
    spf = _load("spf")
    dkim = _load("dkim")
    mail = _load("mail")

    if dmarc is not None:
        pol = Counter((r.get("policy") or "missing") for r in dmarc.values())
        spoofable = [a for a, r in dmarc.items() if (r.get("policy") not in ("reject", "quarantine"))]
        top = sorted(spoofable, key=lambda a: -(bba.get(a, {}).get("h", 0)))[:15]
        out["dmarc"] = {
            "total": len(dmarc),
            "policies": {k: pol.get(k, 0) for k in ("reject", "quarantine", "none", "missing")},
            "enforced": pol.get("reject", 0),
            "enforced_pct": round(100 * pol.get("reject", 0) / len(dmarc), 1) if dmarc else 0,
            "spoofable": len(spoofable),
            "spoofable_pct": round(100 * len(spoofable) / len(dmarc), 1) if dmarc else 0,
            "by_type": _by_type(bba, dmarc, lambda r: r.get("policy") == "reject"),
            "spoofable_top": [
                {"d": a, "h": bba.get(a, {}).get("h", 0), "t": bba.get(a, {}).get("ift") or "",
                 "policy": dmarc[a].get("policy") or "missing"} for a in top
            ],
        }
    if spf is not None:
        q = Counter()
        for r in spf.values():
            if r.get("record") is None:
                q["missing"] += 1
                continue
            qual = {"-": "minus_all", "~": "tilde_all", "+": "plus_all"}.get(r.get("qualifier"))
            q[qual or ("no_all" if not r.get("qualifier") else "other_all")] += 1
        weak = [a for a, r in spf.items() if r.get("record") is None or r.get("qualifier") != "-"]
        over10 = sum(1 for r in spf.values() if (r.get("lookups") or 0) > 10)
        out["spf"] = {
            "total": len(spf),
            "qualifiers": {k: q.get(k, 0) for k in ("minus_all", "tilde_all", "plus_all", "no_all", "missing", "other_all")},
            "strict": q.get("minus_all", 0),
            "weak": len(weak),
            "over10": over10,
            "by_type": _by_type(bba, spf, lambda r: r.get("qualifier") == "-"),
            "weak_top": [
                {"d": a, "h": bba.get(a, {}).get("h", 0), "spf": spf[a].get("qualifier") or ("missing" if spf[a].get("record") is None else "no_all")}
                for a in sorted(weak, key=lambda a: -(bba.get(a, {}).get("h", 0)))[:15]
            ],
        }
    if dkim is not None:
        has = sum(1 for r in dkim.values() if r.get("selectors"))
        by_sel = Counter()
        for r in dkim.values():
            for s in r.get("selectors", []):
                by_sel[s] += 1
        out["dkim"] = {
            "total": len(dkim),
            "apexes_with_selector": has,
            "none_found": len(dkim) - has,
            "by_selector": dict(sorted(by_sel.items(), key=lambda kv: -kv[1])),
            "by_type": _by_type(bba, dkim, lambda r: bool(r.get("selectors"))),
        }
    if mail is not None:
        summ = Counter()
        for r in mail.values():
            if r.get("mx"):
                summ["with_mx"] += 1
            else:
                summ["no_mx"] += 1
            for k in ("mta_sts", "tls_rpt", "dane", "bimi"):
                if r.get(k):
                    summ[k] += 1
            if r.get("mta_sts_mode") == "enforce":
                summ["mta_sts_enforce"] += 1
            elif r.get("mta_sts_mode") == "testing":
                summ["mta_sts_testing"] += 1
        out["mail"] = {
            "total": len(mail),
            "with_mx": summ.get("with_mx", 0),
            "no_mx": summ.get("no_mx", 0),
            "mta_sts": summ.get("mta_sts", 0),
            "mta_sts_enforce": summ.get("mta_sts_enforce", 0),
            "mta_sts_testing": summ.get("mta_sts_testing", 0),
            "tls_rpt": summ.get("tls_rpt", 0),
            "dane": summ.get("dane", 0),
            "bimi": summ.get("bimi", 0),
            "by_type": _by_type(bba, mail, lambda r: bool(r.get("mta_sts"))),
        }
    if mail is not None and dmarc is not None and spf is not None:
        dormant = [a for a, r in mail.items() if not r.get("mx")]
        with_hosts = [a for a in dormant if bba.get(a, {}).get("h", 0) > 0]

        def locked(a):
            d = dmarc.get(a, {})
            s = spf.get(a, {})
            return d.get("policy") == "reject" and s.get("qualifier") == "-"

        spoof = [a for a in with_hosts if not locked(a)]
        out["dormant"] = {
            "no_mx": len(dormant),
            "with_hosts": len(with_hosts),
            "locked": len(with_hosts) - len(spoof),
            "spoofable": len(spoof),
            "spoofable_top": [
                {"d": a, "h": bba.get(a, {}).get("h", 0), "t": bba.get(a, {}).get("ift") or "",
                 "dmarc": dmarc.get(a, {}).get("policy") or "missing",
                 "spf": spf.get(a, {}).get("qualifier") or ("missing" if spf.get(a, {}).get("record") is None else "no_all")}
                for a in sorted(spoof, key=lambda a: -(bba.get(a, {}).get("h", 0)))[:15]
            ],
        }
    return out


ALG_NAMES = {5: "RSASHA1", 7: "RSASHA1-NSEC3", 8: "RSASHA256", 10: "RSASHA512",
             13: "ECDSAP256SHA256", 14: "ECDSAP384SHA384", 15: "ED25519", 16: "ED448"}

NS_PROVIDERS = (
    (("cloudflare.com",), "Cloudflare"),
    (("awsdns", "amazonaws.com"), "AWS Route 53"),
    (("googledomains.com", "google.com"), "Google Cloud DNS"),
    (("azure-dns", "azure.com", "cloudapp.azure"), "Azure DNS"),
    (("domaincontrol.com", "godaddy.com"), "GoDaddy"),
    (("nsone.net",), "NS1"),
    (("akamai", "akamaiedge", "akamaitechnologies"), "Akamai"),
    (("ultradns", "ultradns.net", "ultradns.org", "ultradns.biz"), "UltraDNS"),
    (("dnsmadeeasy.com",), "DNS Made Easy"),
    (("ns.cloud", "cloudee"), "Cloud DNS"),
    (("cscdns", "cscglobal"), "CSC"),
    (("networksolutions.com",), "Network Solutions"),
    (("name.com",), "Name.com"),
    (("dnsimple.com",), "DNSimple"),
    (("digitalocean.com",), "DigitalOcean"),
    (("linode.com",), "Linode"),
    (("tatanet", "tatacommunications"), "Tata Communications"),
    (("reliance", "ril.com"), "Reliance"),
    (("sify", "sifycorp", "sify.net"), "Sify"),
    (("nic.in",), "NIC / gov"),
    (("zoho", "zohodns"), "Zoho"),
    (("hostinger",), "Hostinger"),
    (("bigrock", "resellerclub", "publicdomainregistry", "logicboxes"), "BigRock / PDR"),
)


def ns_provider(ns_host):
    h = ns_host.lower().rstrip(".")
    for pats, name in NS_PROVIDERS:
        if any(p in h for p in pats):
            return name
    return "other"


def dns_section(banks):
    bba = {b["d"]: b for b in banks}
    out = {}
    dnssec = _load("dnssec")
    if dnssec is not None:
        states = Counter(r.get("state") or "unknown" for r in dnssec.values())
        algs = Counter()
        for r in dnssec.values():
            for a in r.get("algs", []):
                algs[str(a)] += 1
        out["dnssec_probe"] = {
            "total": len(dnssec),
            "states": dict(sorted(states.items())),
            "signed": states.get("signed", 0),
            "signed_pct": round(100 * states.get("signed", 0) / len(dnssec), 1) if dnssec else 0,
            "algorithms": {ALG_NAMES.get(int(k), k): v for k, v in sorted(algs.items(), key=lambda kv: -kv[1])},
            "by_type": _by_type(bba, dnssec, lambda r: r.get("state") == "signed"),
        }
    caa = _load("caa")
    if caa is not None:
        present = sum(1 for r in caa.values() if r.get("records"))
        out["caa"] = {
            "total": len(caa),
            "present": present,
            "missing": len(caa) - present,
            "pct": round(100 * present / len(caa), 1) if caa else 0,
            "by_type": _by_type(bba, caa, lambda r: bool(r.get("records"))),
        }
    ipv6 = _load("ipv6")
    if ipv6 is not None:
        c = Counter()
        for r in ipv6.values():
            a, w = bool(r.get("apex")), bool(r.get("www"))
            c["both" if a and w else "apex_only" if a else "www_only" if w else "none"] += 1
        out["ipv6"] = {
            "total": len(ipv6),
            "counts": dict(c),
            "pct_both": round(100 * c.get("both", 0) / len(ipv6), 1) if ipv6 else 0,
            "any_pct": round(100 * (len(ipv6) - c.get("none", 0)) / len(ipv6), 1) if ipv6 else 0,
            "by_type": _by_type(bba, ipv6, lambda r: bool(r.get("apex") or r.get("www"))),
        }
    ns = _load("ns")
    if ns is not None:
        prov = Counter()
        counts = []
        for r in ns.values():
            names = r.get("ns", [])
            counts.append(len(names))
            seen = {ns_provider(n) for n in names}
            if not seen:
                seen = {"none"}
            for p in seen:
                prov[p] += 1
        counts.sort()
        out["ns"] = {
            "total": len(ns),
            "median": counts[len(counts) // 2] if counts else 0,
            "one_or_zero": sum(1 for c in counts if c <= 1),
            "providers": [{"provider": p, "n": n} for p, n in prov.most_common(12)],
        }
    cn = _load("cname-hosts") or _load("cname")
    if cn is not None:
        dangling = [(a, r) for a, r in cn.items() if r.get("cname") and r.get("target_resolves") is False]
        risky = [(a, r) for a, r in cn.items() if r.get("takeover_risk")]
        cnames = sum(1 for r in cn.values() if r.get("cname"))
        out["cname"] = {
            "hosts": len(cn),
            "cnames": cnames,
            "dangling": len(dangling),
            "takeover_risk": len(risky),
            "dangling_sample": [{"host": a, "cname": r.get("cname")} for a, r in dangling[:20]],
            "risky_sample": [{"host": a, "cname": r.get("cname")} for a, r in risky[:20]],
        }
    return out


def security_section(banks):
    bba = {b["d"]: b for b in banks}
    st = _load("securitytxt")
    if st is None:
        return {}
    found = [a for a, r in st.items() if r.get("found")]
    return {"securitytxt": {
        "total": len(st),
        "found": len(found),
        "pct": round(100 * len(found) / len(st), 1) if st else 0,
        "by_type": _by_type(bba, st, lambda r: bool(r.get("found"))),
        "found_list": [{"d": a, "h": bba.get(a, {}).get("h", 0),
                        "contacts": (st[a] or {}).get("contacts", 0),
                        "expires": (st[a] or {}).get("expires")} for a in found[:50]],
    }}


def web_section(banks, hosts):
    web = _load("web")
    if web is None:
        return {}
    host_apex = {h["d"]: h["a"] for h in hosts}
    grades = Counter()
    servers = Counter()
    cdn = Counter()
    trackers = Counter()
    weak_banks = Counter()
    missing_hsts = Counter()
    redirect = Counter()
    issuers = Counter()
    hsts = hsts_preload = cert_expired = cert_14 = cert_30 = chain_invalid = san_mismatch = 0
    weak_tls = cookies = cookies_unflagged = responded = 0

    def letter(g):
        if g is None:
            return "?"
        return "A" if g >= 80 else "B" if g >= 60 else "C" if g >= 40 else "D" if g >= 20 else "F"

    for host, r in web.items():
        if not r:
            continue
        g = r.get("g")
        if r.get("s"):
            responded += 1
            grades[letter(g)] += 1
            if g is not None and g < 60:
                weak_banks[host_apex.get(host, host)] += 1
        h = r.get("h") or {}
        if h.get("m", 0) > 0:
            hsts += 1
            if h.get("p"):
                hsts_preload += 1
        else:
            missing_hsts[host_apex.get(host, host)] += 1
        if r.get("c") is not None:
            c = r["c"]
            if c < 0:
                cert_expired += 1
            elif c < 14:
                cert_14 += 1
            if 0 <= c < 30:
                cert_30 += 1
        if r.get("cv") is False and r.get("s") is not None:
            chain_invalid += 1
        if r.get("cs") and r.get("c") is not None:
            san_mismatch += 1
        if r.get("w"):
            weak_tls += 1
        redirect[r.get("r") or "err"] += 1
        if r.get("ci"):
            issuers[r["ci"][:40]] += 1
        cookies += r.get("k", 0)
        cookies_unflagged += r.get("kb", 0)
        if r.get("sv"):
            servers[r["sv"][:40]] += 1
        if r.get("cd"):
            cdn[r["cd"][:40]] += 1
        for t in r.get("td", []):
            trackers[t] += 1
    return {
        "web": {
            "hosts": len(web),
            "responded": responded,
            "grades": dict(grades),
            "hsts": hsts,
            "hsts_preload": hsts_preload,
            "missing_hsts_top": [{"d": d, "n": n} for d, n in missing_hsts.most_common(15)],
            "redirect": dict(redirect),
            "cert_expired": cert_expired,
            "cert_within_14d": cert_14,
            "cert_within_30d": cert_30,
            "chain_invalid": chain_invalid,
            "san_mismatch": san_mismatch,
            "weak_tls": weak_tls,
            "cookies": cookies,
            "cookies_unflagged": cookies_unflagged,
            "issuers": [{"name": n, "n": c} for n, c in issuers.most_common(10)],
            "servers": [{"name": n, "n": c} for n, c in servers.most_common(10)],
            "cdn": [{"name": n, "n": c} for n, c in cdn.most_common(10)],
            "trackers": [{"host": h, "n": c} for h, c in trackers.most_common(12)],
            "weak_hosts_top": [{"d": d, "n": n} for d, n in weak_banks.most_common(15)],
        }
    }


def exposed_section(banks, hosts):
    ex = _load("exposed")
    if ex is None:
        return {}
    host_apex = {h["d"]: h["a"] for h in hosts}
    reg = {b["d"]: b for b in banks}
    PATHKEY = {"/.git/config": "git", "/.env": "env", "/phpinfo.php": "phpinfo",
               "/server-status": "server_status", "/.DS_Store": "ds_store",
               "/backup.zip": "backup", "/db.sql": "sql", "/cpanel": "cpanel", "/admin": "admin"}
    PATH_NO_MARKER = ("/backup.zip", "/db.sql", "/.DS_Store", "/cpanel", "/admin")
    counts = Counter()
    by_bank = defaultdict(Counter)
    any_hosts = []
    admin_present = 0
    for h, r in ex.items():
        if not r:
            continue
        keys = []
        for path, v in r.items():
            if not isinstance(v, dict):
                continue
            code = v.get("s")
            key = PATHKEY.get(path, path.strip("/"))
            hit = bool(v.get("m"))
            if key == "admin" and code in (200, 301, 302):
                admin_present += 1
            if hit:
                keys.append(key)
        if keys:
            any_hosts.append(h)
            a = host_apex.get(h, h)
            for k in keys:
                counts[k] += 1
                by_bank[a][k] += 1
    top = sorted(by_bank.items(), key=lambda kv: -sum(kv[1].values()))[:15]
    return {"exposed": {
        "hosts_probed": len(ex),
        "hosts_with_any": len(any_hosts),
        "counts": dict(counts),
        "admin_present": admin_present,
        "by_bank": [{"d": a, "h": reg.get(a, {}).get("h", 0), "t": reg.get(a, {}).get("ift") or "",
                     "signals": dict(v)} for a, v in top],
        "sample": any_hosts[:20],
    }}


def benchmark_section():
    p = PROBES / "benchmark.json"
    if not p.exists():
        return {}
    try:
        d = json.loads(p.read_text())
    except Exception:  # noqa: BLE001
        return {}
    summ = dict(d.get("summary") or {})
    if d.get("bank_in"):
        summ["bank_in"] = d["bank_in"]
    return {"benchmark": summ}


def build(banks, hosts):
    out = {}
    out.update(email_section(banks))
    out.update(dns_section(banks))
    out.update(security_section(banks))
    out.update(web_section(banks, hosts))
    out.update(exposed_section(banks, hosts))
    out.update(comparison_section(banks, hosts))
    out.update(benchmark_section())
    return out


def comparison_section(banks, hosts):
    """Bank-type comparison + hall of fame / shame across every signal we hold."""
    reg = [b for b in banks if b.get("reg")]
    dmarc = _load("dmarc") or {}
    spf = _load("spf") or {}
    mail = _load("mail") or {}
    dnssec = _load("dnssec") or {}
    caa = _load("caa") or {}
    ipv6 = _load("ipv6") or {}
    web = _load("web") or {}
    host_apex = {h["d"]: h["a"] for h in hosts}
    # per-apex web aggregates
    webh = defaultdict(list)
    for host, r in web.items():
        if r and r.get("s"):
            webh[host_apex.get(host, host)].append(r)

    def pct(num, den):
        return round(100 * num / den, 1) if den else 0.0

    by_type = defaultdict(lambda: {"n": 0, "dnssec": 0, "dmarc_reject": 0, "spf_strict": 0,
                                    "mta_sts": 0, "caa": 0, "ipv6": 0, "hsts_hosts": 0, "hosts": 0})
    for b in reg:
        t = b.get("ift") or UNMAPPED
        a = b["d"]
        row = by_type[t]
        row["n"] += 1
        if b.get("sig"):
            row["dnssec"] += 1
        if (dmarc.get(a) or {}).get("policy") == "reject":
            row["dmarc_reject"] += 1
        if (spf.get(a) or {}).get("qualifier") == "-":
            row["spf_strict"] += 1
        if (mail.get(a) or {}).get("mta_sts"):
            row["mta_sts"] += 1
        if (caa.get(a) or {}).get("records"):
            row["caa"] += 1
        if (ipv6.get(a) or {}).get("apex") or (ipv6.get(a) or {}).get("www"):
            row["ipv6"] += 1
        for r in webh.get(a, []):
            row["hosts"] += 1
            if r.get("h"):
                row["hsts_hosts"] += 1
    types = []
    for t, r in sorted(by_type.items(), key=lambda kv: -kv[1]["n"]):
        types.append({"type": t, "n": r["n"],
                      "dnssec": pct(r["dnssec"], r["n"]),
                      "dmarc_reject": pct(r["dmarc_reject"], r["n"]),
                      "spf_strict": pct(r["spf_strict"], r["n"]),
                      "mta_sts": pct(r["mta_sts"], r["n"]),
                      "caa": pct(r["caa"], r["n"]),
                      "ipv6": pct(r["ipv6"], r["n"]),
                      "hsts": pct(r["hsts_hosts"], r["hosts"])})

    # per-bank warning score
    def warnings(b):
        a = b["d"]
        w = []
        if not b.get("sig"):
            w.append("no DNSSEC")
        d = dmarc.get(a)
        if d is not None and d.get("policy") != "reject":
            w.append("DMARC " + (d.get("policy") or "missing"))
        if (mail.get(a) or {}).get("mx") and not (mail.get(a) or {}).get("mta_sts"):
            w.append("no MTA-STS")
        if spf.get(a) is not None and spf[a].get("qualifier") != "-":
            w.append("SPF weak")
        wh = webh.get(a, [])
        if any(r.get("g") is not None and r["g"] < 60 for r in wh):
            w.append("weak header grade")
        if any(r.get("c") is not None and r["c"] < 0 for r in wh):
            w.append("expired cert")
        return w

    scored = [(b, warnings(b)) for b in reg if b.get("h", 0) > 0]
    clean = [b for b, w in scored if not w]
    dirty = sorted(((b, w) for b, w in scored if w), key=lambda x: (-len(x[1]), -x[0].get("h", 0)))[:15]
    return {"comparison": types,
            "hall_of_fame": [{"d": b["d"], "h": b.get("h", 0), "t": b.get("ift") or ""} for b in clean[:12]],
            "hall_of_shame": [{"d": b["d"], "h": b.get("h", 0), "t": b.get("ift") or "", "n": len(w), "signals": w}
                              for b, w in dirty],
            "clean_count": len(clean), "scored_count": len(scored)}
