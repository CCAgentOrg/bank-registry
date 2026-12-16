#!/usr/bin/env python3
"""Generate per-bank 'Bank Kundli' pages: bank/<apex>.html (static, ~1,611 pages).

Each page is self-contained server-rendered HTML pulling facts from the
committed datasets: banks.json, hosts.json, master/active-banks.json and
data/probes/*.json. Read-only, no JS required.
"""
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = ROOT / "bank"
BASE = "https://bankregistry.cashlessconsumer.in"

esc = html.escape


def load(rel, default):
    try:
        return json.loads((DATA / rel).read_text())
    except Exception:
        return default


def probe(name):
    return load(f"probes/{name}.json", {}).get("results", {}) or {}


GRADE_LETTER = lambda g: "A" if g >= 80 else "B" if g >= 60 else "C" if g >= 40 else "D" if g >= 20 else "F"


def badge_cls(status):
    return {"a": "st-a", "s": "st-s", "d": "st-d"}.get(status, "")


PILL_TIPS = [
    ("DNSSEC", "DNSSEC signs the domain's DNS answers so resolvers can verify they were not tampered with."),
    ("DMARC", "DMARC tells mail services what to do when mail claiming to be from this domain fails authentication: reject = block, quarantine = spam, none = watch only."),
    ("SPF", "SPF lists which servers may send mail for this domain. Strict (-all) rejects all others."),
    ("DKIM", "DKIM adds a digital signature to outgoing mail so receivers can verify it came from the bank's server."),
    ("MTA-STS", "MTA-STS asks other mail servers to deliver mail to this domain only over an encrypted connection."),
    ("DANE", "DANE publishes the mail server's certificate in DNS so senders can verify they reached the right server."),
    ("BIMI", "BIMI displays a verified logo next to the sender name in supporting inboxes."),
    ("CAA", "CAA records list which certificate authorities may issue HTTPS certificates for this domain."),
    ("IPv6", "IPv6 apex = the domain itself has an IPv6 (AAAA) address in DNS."),
    ("security.txt", "security.txt is a standard file where security researchers find a contact to report flaws."),
    ("HTTPS", "HTTPS responses = our probe received an HTTPS response from the domain or its www host."),
]


def pill_tip(label):
    for k, v in PILL_TIPS:
        if label.startswith(k):
            return v
    return ""


def pill(label, ok):
    tip = pill_tip(label)
    ta = f' title="{esc(tip)}"' if tip else ""
    if ok is True:
        return f'<span class="kp ok"{ta}>{esc(label)} ✓</span>'
    if ok is False:
        return f'<span class="kp bad"{ta}>{esc(label)} ✗</span>'
    return f'<span class="kp"{ta}>{esc(label)} ·</span>'


def main() -> int:
    banks = load("banks.json", [])
    hosts = load("hosts.json", [])
    stats = load("stats.json", {})
    snapshot = stats.get("snapshot", "")

    dnssec = probe("dnssec")
    dmarc = probe("dmarc")
    spf = probe("spf")
    dkim = probe("dkim")
    mail = probe("mail")
    caa = probe("caa")
    ipv6 = probe("ipv6")
    ns = probe("ns")
    sectxt = probe("securitytxt")
    web = probe("web")
    exposed = probe("exposed")
    ifsc_states = load("ifsc_states.json", {})

    master = load("../master/active-banks.json", {})
    apex_master = {}
    for b in master.get("banks", []) if isinstance(master, dict) else []:
        for a in b.get("apexes", []) or []:
            apex_master[a] = b

    by_apex = {}
    for h in hosts:
        by_apex.setdefault(h.get("a", ""), []).append(h)

    OUT.mkdir(exist_ok=True)
    (OUT / "index.html").write_text(
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta http-equiv="refresh" content="0;url=../?tab=bank">'
        f'<link rel="canonical" href="{BASE}/">'
        "<title>Bank Kundli — bank.in Birth &amp; Death Registry</title></head>"
        '<body><p><a href="../">bank.in Birth &amp; Death Registry</a></p></body></html>\n'
    )

    written = 0
    for b in banks:
        d = b.get("d", "")
        if not d:
            continue
        hs = by_apex.get(d, [])
        m = apex_master.get(d) or {}
        wb_apex = web.get(d) or {}
        wb_www = web.get("www." + d) or {}
        wb = wb_apex if (wb_apex.get("s") is not None) else wb_www
        grade = ""
        if wb and wb.get("s") is not None:
            grade = GRADE_LETTER(wb.get("g", 0))

        dn = dnssec.get(d) or {}
        dm = dmarc.get(d) or {}
        sp = spf.get(d) or {}
        dk = dkim.get(d) or {}
        ml = mail.get(d) or {}
        ca = caa.get(d) or {}
        ip = ipv6.get(d) or {}
        nsv = (ns.get(d) or {}).get("ns") or []
        st = sectxt.get(d) or {}
        ex = exposed.get(d) or {}
        ex_hit = sum(1 for v in ex.values() if isinstance(v, dict) and v.get("m")) if isinstance(ex, dict) else 0

        name = m.get("name") or b.get("ifn") or ""
        cat = m.get("category_label") or m.get("category") or b.get("ift") or ""
        ifsc = b.get("ic") or ""
        ifsc_branches = b.get("ifb") or 0
        ifsc_sample = b.get("ifs") or ""

        title = f"{d} — Bank Kundli · bank.in Birth & Death Registry"
        desc = (f"{d}: {b.get('h', 0)} hosts ({b.get('a', 0)} alive, {b.get('s', 0)} silent, "
                f"{b.get('dl', 0)} dead). DNSSEC {dn.get('state', 'unknown')}; DMARC {dm.get('policy', 'none') or 'none'}; "
                f"IFSC {ifsc or '—'}.")
        if name:
            desc = f"{name} ({d}): " + desc

        # Host table rows (alive first, then by first seen)
        order = {"a": 0, "s": 1, "d": 2}
        hsorted = sorted(hs, key=lambda h: (order.get(h.get("s"), 3), h.get("f", ""), h.get("d", "")))
        hrows = []
        for h in hsorted[:50]:
            w = web.get(h.get("d")) or {}
            g = GRADE_LETTER(w.get("g", 0)) if w.get("s") is not None else ""
            hrows.append(
                f'<tr><td class="mono">{esc(h.get("d", ""))}</td>'
                f'<td><span class="dot {badge_cls(h.get("s"))}"></span>{esc({"a": "alive", "s": "silent", "d": "dead"}.get(h.get("s"), h.get("s") or ""))}</td>'
                f'<td>{esc(h.get("f", ""))}</td>'
                f'<td>{esc(g)}</td>'
                f'<td class="tcap">{esc((h.get("t") or "")[:60])}</td></tr>'
            )
        more = ""
        if len(hs) > 50:
            more = f'<p class="knote">+ {len(hs) - 50} more hosts — <a href="../?q={esc(d)}#panel-census">browse all in the census</a></p>'

        # Probe summary
        dkim_sel = dk.get("selectors") or (list((dk.get("records") or {}).keys()))
        ps = []
        ps.append(pill("DNSSEC signed", dn.get("state") == "signed"))
        ps.append(pill("DMARC " + (dm.get("policy") or "missing"),
                       dm.get("policy") in ("reject", "quarantine")))
        ps.append(pill("SPF strict", sp.get("qualifier") == "-"))
        ps.append(pill("DKIM", bool(dkim_sel)))
        ps.append(pill("MTA-STS", bool(ml.get("mta_sts"))))
        ps.append(pill("DANE", bool(ml.get("dane"))))
        ps.append(pill("BIMI", bool(ml.get("bimi"))))
        ps.append(pill("CAA", bool(ca.get("records"))))
        ps.append(pill("IPv6 apex", bool(ip.get("apex"))))
        ps.append(pill("security.txt", bool(st.get("found"))))
        ps.append(pill("HTTPS responses", True if (wb and wb.get("s") is not None) else None))

        st_rows = []
        if isinstance(ifsc_states.get("states"), list):
            for s in ifsc_states["states"][:0]:
                pass
        state_list = (ifsc_states.get("apex_states") or {}).get(d) or []
        if state_list:
            st_html = ", ".join(f"{esc(x[0])} ({x[1]})" for x in state_list[:8])
        else:
            st_html = ""

        kpis = [
            ("hosts", fmtint(b.get("h", 0))),
            ("alive", fmtint(b.get("a", 0))),
            ("silent", fmtint(b.get("s", 0))),
            ("dead", fmtint(b.get("dl", 0))),
            ("HTTPS hosts", fmtint(b.get("ht", 0))),
            ("web grade", grade or "—"),
        ]
        kpi_html = "".join(f'<div class="kpi"><span class="n">{v}</span><span class="l">{esc(k)}</span></div>' for k, v in kpis)

        facts = [
            ("Registrant", b.get("regr") or "—"),
            ("Born (WHOIS created)", b.get("created") or "—"),
            ("First seen", b.get("first") or "—"),
            ("Our first probe", b.get("ourfirst") or "—"),
            ("Registered", yn(b.get("reg"))),
            ("Delegated", yn(b.get("del"))),
            ("DNSSEC signed (WHOIS)", yn(b.get("sig"))),
            ("Nameservers", ", ".join(nsv[:4]) if nsv else f"{b.get('nsc', 0)} known"),
            ("In-zone NS", yn(b.get("inz"))),
            ("IFSC code", ifsc or "—"),
            ("IFSC bank", b.get("ifn") or "—"),
            ("IFSC type", b.get("ift") or "—"),
            ("IFSC branches", fmtint(ifsc_branches) if ifsc_branches else "—"),
            ("Sample IFSC", ifsc_sample or "—"),
            ("IFSC states", st_html or "—"),
            ("Active-bank master", m.get("name") or "—"),
            ("Category", m.get("category_label") or m.get("category") or "—"),
            ("RBI listed", yn(m.get("rbi_listed")) if m else "—"),
        ]
        facts_html = "".join(
            f'<tr><th>{esc(k)}</th><td>{esc(v) if v not in (None, "") else "—"}</td></tr>' for k, v in facts
        )

        timeline = []
        if b.get("created"):
            timeline.append(("Birth certificate (WHOIS created)", b["created"]))
        if b.get("first"):
            timeline.append(("First seen in corpus", b["first"]))
        if b.get("ourfirst"):
            timeline.append(("First live in our probe ledger", b["ourfirst"]))
        if b.get("dl"):
            timeline.append(("Dead hosts", str(b["dl"])))
        tl_html = "".join(f'<li><span class="tldate">{esc(dt)}</span><span>{esc(lbl)}</span></li>' for lbl, dt in timeline)

        canonical = f"{BASE}/bank/{esc(d)}.html"
        ld = {
            "@context": "https://schema.org",
            "@type": "WebPage",
            "name": f"{name or d} — Bank Kundli",
            "url": canonical,
            "isPartOf": {"@type": "WebSite", "name": "bank.in Birth & Death Registry", "url": BASE + "/"},
            "about": {"@type": "Organization", "name": name or d},
        }

        page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{canonical}">
<meta property="og:title" content="{esc(d)} — Bank Kundli">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{canonical}">
<meta property="og:type" content="website">
<meta name="robots" content="index,follow">
<link rel="alternate" type="text/markdown" title="LLM-friendly summary" href="{BASE}/llms.txt">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><rect width='100' height='100' rx='18' fill='%231e3a5f'/><text x='50' y='68' font-size='58' text-anchor='middle' fill='%23fff' font-family='Georgia'>B</text></svg>">
<link rel="stylesheet" href="../assets/kundli.css">
<script type="application/ld+json">{json.dumps(ld)}</script>
</head>
<body>
<header class="khead">
  <a href="../">← bank.in Birth &amp; Death Registry</a>
  <span class="snap">Snapshot {esc(snapshot)}</span>
</header>
<main class="kwrap">
  <p class="kicker">Bank Kundli</p>
  <h1>{esc(d)}</h1>
  <p class="ksub">{esc(name or "—")}{(" · " + esc(cat)) if cat else ""}</p>
  <div class="kgrid">{kpi_html}</div>
  <section class="kcard">
    <h2>Life record</h2>
    <ul class="ktimeline">{tl_html or '<li>No dates recorded</li>'}</ul>
  </section>
  <section class="kcard">
    <h2>Trust signals</h2>
    <div class="kpills">{''.join(ps)}</div>
    <details class="kgloss"><summary>What do these checks mean? (?)</summary><ul>{''.join(f'<li><b>{esc(k)}</b> — {esc(v)}</li>' for k, v in PILL_TIPS)}</ul></details>
    <p class="knote">Probes are read-only DNS/HTTP checks. Grade is the web-header grade (HSTS/CSP/XFO/XCTO/Referrer-Policy/Permissions-Policy).</p>
  </section>
  <section class="kcard">
    <h2>Facts</h2>
    <table class="kfacts">{facts_html}</table>
  </section>
  <section class="kcard">
    <h2>Estate ({len(hs)} hosts)</h2>
    <table class="khosts">
      <thead><tr><th>Host</th><th>Status</th><th>First seen</th><th>Grade</th><th>Title</th></tr></thead>
      <tbody>{''.join(hrows) or '<tr><td colspan="5">No hosts recorded</td></tr>'}</tbody>
    </table>
    {more}
  </section>
  <p class="kfoot">Generated from the daily bank.in registry — <a href="../">census</a> · <a href="../?q={esc(d)}">search {esc(d)}</a> · <a href="../review.html">review queue</a></p>
</main>
</body>
</html>
"""
        (OUT / f"{d}.html").write_text(page)
        written += 1

    print(f"wrote {written} kundli pages → bank/")
    return 0


def fmtint(n):
    try:
        return f"{int(n):,}"
    except Exception:
        return str(n)


def yn(v):
    if v is None or v == "":
        return "—"
    return "yes" if v else "no"


if __name__ == "__main__":
    raise SystemExit(main())
