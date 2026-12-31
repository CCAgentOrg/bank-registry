#!/usr/bin/env python3
"""Build the per-bank cyber-incident ledger and subpages from the curated seed.

Reads  data/incidents-source.json  (hand-curated, PII-free incident records
keyed to master bank ids and .bank.in apexes) and writes:

  data/incidents.json               — derived, compact: incidents by id,
                                      by apex and by bank id (consumed by the
                                      Find-your-bank kundli in assets/app.js)
  bank/incidents/<apex>.html        — standalone "Cyber incidents" subpage per
                                      affected apex, styled like the Bank
                                      Kundli pages (assets/kundli.css)
  bank/incidents/timeline.html      — cross-bank chronological timeline of every
                                      recorded incident (newest first, by year)

Run after build_master/build_lookup so bank ids resolve. Refresh order in
refresh.sh / .github/workflows/refresh.yml: before build_kundli.py (which
embeds a short incidents section in every affected kundli page).
"""
import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://bankregistry.cashlessconsumer.in"

STATUS_LABEL = {
    "verified": "Verified by our bench",
    "defacement-verified": "Defacement verified",
    "bank-confirmed": "Bank-confirmed",
    "regulator-confirmed": "Regulator-confirmed",
    "reported": "Reported (media / filings)",
    "under-verification": "Under verification",
    "claim-unverified": "Claim unverified",
}
STATUS_CLS = {
    "verified": "ok",
    "defacement-verified": "ok",
    "bank-confirmed": "ok",
    "regulator-confirmed": "ok",
    "reported": "warn",
    "under-verification": "warn",
    "claim-unverified": "bad",
}


def esc(s):
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def load(rel, default):
    p = ROOT / rel
    if not p.exists():
        return default
    return json.loads(p.read_text())


def bank_meta(lookup):
    out = {}
    for b in lookup.get("banks", []):
        out[b.get("id", "")] = {
            "name": b.get("name") or "",
            "apexes": [a.get("d") for a in (b.get("apexes") or []) if a.get("d")],
            "ifsc": b.get("ifsc") or [],
            "cat": b.get("cat") or "",
        }
    return out


def validate(incidents, meta, statuses):
    errs = []
    ids = set()
    for inc in incidents:
        iid = inc.get("id", "")
        if not iid:
            errs.append("incident missing id")
            continue
        if iid in ids:
            errs.append(f"duplicate incident id {iid}")
        ids.add(iid)
        for key in ("date", "actor", "type", "title", "claim", "status", "level", "verdict", "page"):
            if not inc.get(key):
                errs.append(f"{iid}: missing {key}")
        if inc.get("status") not in STATUS_LABEL:
            errs.append(f"{iid}: unknown status {inc.get('status')}")
        banks = inc.get("banks") or []
        if not banks:
            errs.append(f"{iid}: no banks listed")
        for bid in banks:
            if bid not in meta:
                errs.append(f"{iid}: bank id {bid} not in data/lookup.json")
        for apex in inc.get("apexes") or []:
            known = any(apex in m["apexes"] for m in meta.values())
            if not known:
                errs.append(f"{iid}: apex {apex} not linked to any bank in lookup.json")
    return errs


def incident_card(inc, bank_name, ticker=None):
    cls = STATUS_CLS.get(inc["status"], "warn")
    label = STATUS_LABEL.get(inc["status"], inc["status"])
    extra = [u for u in (inc.get("sources") or []) if u and u != inc["page"]]
    src_html = ""
    if extra:
        links = " · ".join(f'<a href="{esc(u)}" rel="noopener">source {n}</a>' for n, u in enumerate(extra, 2))
        src_html = f" · {links}"
    tk = ""
    if ticker:
        tk = f' · <span class="mono" title="Listed bank · NSE ticker">NSE: {esc(ticker.get("symbol", ""))}</span>'
        if ticker.get("isin"):
            tk += f' · <span class="mono">ISIN {esc(ticker.get("isin", ""))}</span>'
    return f"""  <article class="kcard kincident" id="{esc(inc["id"])}">
    <div class="kihead">
      <span class="kidate">{esc(inc.get("date_label") or inc["date"])}</span>
      <span class="kp {cls}">{esc(label)} · {esc(inc["level"])}</span>
      <span class="kcat">{esc(inc["type"])}</span>
    </div>
    <h2>{esc(inc["title"])}</h2>
    <p class="kimeta">Actor: {esc(inc["actor"])} · Entity: {esc(bank_name)}{tk}</p>
    <p class="kiclaim">{esc(inc["claim"])}</p>
    <p class="knote"><b>Our verdict:</b> {esc(inc["verdict"])} · <a href="{esc(inc["page"])}" rel="noopener">Primary source →</a>{src_html}</p>
  </article>"""


def _apex_index_page(meta, rec_by_bank, snapshot, seed_updated, window, tickers=None, sweep_state=None):
    tickers = tickers or {}
    rows = []
    for bid, incs in rec_by_bank.items():
        if not incs:
            continue
        m = meta.get(bid, {})
        apexes = m.get("apexes") or []
        primary = apexes[0] if apexes else ""
        name = m.get("name") or bid
        latest = max((i.get("date") or "") for i in incs)
        rows.append((latest, name, len(incs), primary, incs, bid))
    rows.sort(key=lambda r: (r[0], r[1]), reverse=True)
    total_banks = len(meta)
    items = []
    for latest, name, n, primary, incs, bid in rows:
        tk = tickers.get(bid) or {}
        tk_html = ""
        if tk.get("symbol"):
            tk_html = (f' · NSE: <span class="mono">{esc(tk["symbol"])}</span>'
                       + (f' · ISIN <span class="mono">{esc(tk.get("isin", ""))}</span>' if tk.get("isin") else ""))
        links = "".join(
            f'<li><span class="tldate">{esc(i.get("date_label") or i["date"])}</span>'
            f'<span><a href="{esc(primary)}.html#{esc(i["id"])}">{esc(i["title"])}</a> '
            f'<span class="kp {esc(incs and STATUS_CLS.get(i["status"], "warn") or "warn")}">'
            f'{esc(i.get("status_label") or STATUS_LABEL.get(i["status"], i["status"]))} · {esc(i.get("level", ""))}</span></span></li>'
            for i in incs
        )
        items.append(
            f'<section class="kcard kincident">'
            f'<h2><a href="{esc(primary)}.html">{esc(name)}</a> <span class="count-pill">{n}</span></h2>'
            f'<p class="kimeta">Latest recorded: {esc(latest)} · primary domain <span class="mono">{esc(primary)}</span>{tk_html}</p>'
            f'<ul class="ktimeline">{links}</ul><p class="knote">'
            f'<a href="{esc(primary)}.html">Full incident page →</a></p></section>'
        )
    body = "".join(items) if items else '<p class="kiclaim">No bank cyber incidents recorded yet.</p>'
    canonical = f"{BASE}/bank/incidents/"
    desc = ("Cyber incidents recorded against Indian banks: breach claims, ransomware, defacements, "
            "cyber heists, confirmed disclosures and regulatory findings in the all-time public record, each with claim status and verification level.")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Cyber incidents per bank — bank.in Birth &amp; Death Registry</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{canonical}">
<meta property="og:title" content="Cyber incidents per bank">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{canonical}">
<meta property="og:type" content="website">
<meta name="robots" content="index,follow">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><rect width='100' height='100' rx='18' fill='%239b2c2c'/><text x='50' y='68' font-size='58' text-anchor='middle' fill='%23fff' font-family='Georgia'>!</text></svg>">
<link rel="stylesheet" href="../../assets/kundli.css">
</head>
<body>
<header class="khead">
  <a href="../../">← bank.in Birth &amp; Death Registry</a>
  <nav class="knav" aria-label="Site"><a href="../../?tab=bank">Find your bank</a><a href="./timeline.html">Incidents timeline</a><a href="../../regulatory.html">RBI rules</a><a href="../../quality.html">Data quality</a><a href="../../intel/">Intel</a></nav>
  <span class="snap">Snapshot {esc(snapshot)}</span>
</header>
<main class="kwrap">
  <p class="kicker">Bank Kundli · Cyber incidents</p>
  <h1>Cyber incidents per bank</h1>
  <p class="ksub">{len(rows)} of {total_banks} active banks have a recorded cyber incident in the public record. Every bank has its own incident subpage — banks with no recorded incident carry their deep-sweep status. Ledger updated {esc(seed_updated)}.</p>
  <p class="ksub"><a href="timeline.html"><b>Chronological timeline — all {sum(len(v) for v in rec_by_bank.values())} incidents, newest first →</b></a></p>
  {body}
  <section class="kcard">
    <h2>What this index tracks</h2>
    <p class="kiclaim">Public cyber incidents tied to Indian banks: breach and extortion claims, ransomware, defacements, cyber heists, unauthorised digital transfers, bot/DDoS outages, confirmed disclosures and regulatory findings. Every row carries a claim-status pill and a claimbook verification level; a leak-site listing is never proof of a breach. Claims are summarised without personal data.</p>
    <p class="knote">Browse all <a href="../">bank kundli pages</a> · <a href="../../?tab=bank">Find your bank</a> · <a href="https://cyber.cashlessconsumer.in/pages/incidents.html" rel="noopener">our incident ledger</a>.</p>
  </section>
  <p class="kfoot">Generated from the daily bank.in registry — <a href="../../">census</a> · <a href="../">bank index</a> · <a href="../../quality.html">data quality</a> · <a href="../../intel/">intel</a> · <a href="../../about.html">about</a></p>
  <p class="kfoot">Cookieless analytics: GoatCounter (self-hosted by CashlessConsumer) counts aggregate page visits only — no cookies, IP addresses, user agents or individual pageviews. No advertising or cross-site trackers.</p>
</main>
<script data-goatcounter="https://stats.cashlessconsumer.in/bankregistry/count" async src="https://stats.cashlessconsumer.in/bankregistry/count.js"></script>
</body>
</html>
"""


def _timeline_page(meta, incidents, by_bank, snapshot, seed_updated):
    """Cross-bank chronological timeline of every recorded incident, newest first, grouped by year."""
    entries = []
    for iid, inc in incidents.items():
        bank_links, first_link = [], ""
        for bid in inc.get("banks") or []:
            m = meta.get(bid) or {}
            bname = m.get("name") or bid
            apexes = m.get("apexes") or []
            if apexes:
                href = f'{esc(apexes[0])}.html#{esc(iid)}'
                if not first_link:
                    first_link = href
                bank_links.append(f'<a href="{href}">{esc(bname)}</a>')
            else:
                bank_links.append(esc(bname))
        if not first_link:
            first_link = esc(inc["page"])
        cls = STATUS_CLS.get(inc["status"], "warn")
        label = inc.get("status_label") or STATUS_LABEL.get(inc["status"], inc["status"])
        entries.append((inc["date"], iid, inc, first_link, bank_links, cls, label))
    entries.sort(key=lambda e: (e[0], e[1]), reverse=True)
    years = {}
    for row in entries:
        years.setdefault(row[0][:4], []).append(row)
    year_order = sorted(years, reverse=True)
    nav = " · ".join(
        f'<a href="#y{esc(y)}">{esc(y)}</a> ({len(years[y])})' for y in year_order
    )
    sections = []
    for y in year_order:
        lis = []
        for date_, iid, inc, first_link, bank_links, cls, label in years[y]:
            plain = re.sub(r"<[^>]+>", "", " / ".join(bank_links))
            blob = f'{inc["title"]} {inc["type"]} {plain} {date_}'.lower()
            lis.append(
                f'<li data-s="{cls}" data-t="{esc(blob)}">'
                f'<span class="tldate">{esc(date_)}</span>'
                f'<span class="tltxt">'
                f'<a href="{first_link}">{esc(inc["title"])}</a> '
                f'<span class="kp {cls}">{esc(label)} · {esc(inc["level"])}</span>'
                f'<span class="tl-meta">{esc(inc["type"])} · {" / ".join(bank_links)}</span>'
                f'</span></li>'
            )
        n_y = len(years[y])
        sections.append(
            f'<section class="kcard">\n'
            f'  <h2 id="y{esc(y)}">{esc(y)} <span class="tl-count">{n_y} incident{"" if n_y == 1 else "s"}</span></h2>\n'
            f'  <ul class="ktimeline">{"".join(lis)}</ul>\n'
            f'</section>'
        )
    body = ("<div id=\"tl-body\">\n" + "\n".join(sections) + "\n</div>") if sections else '<p class="kiclaim">No incidents recorded yet.</p>'
    n = len(entries)
    n_banks = len(by_bank)
    canonical = f"{BASE}/bank/incidents/timeline.html"
    desc = (f"Chronological timeline of all {n} cyber incidents recorded against Indian banks — newest first, "
            "grouped by year, each with claim status, bank and source link.")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Cyber incidents timeline — bank.in Birth &amp; Death Registry</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{canonical}">
<meta property="og:title" content="Cyber incidents timeline">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{canonical}">
<meta property="og:type" content="website">
<meta name="robots" content="index,follow">
<link rel="alternate" type="text/markdown" title="LLM-friendly summary" href="{BASE}/llms.txt">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><rect width='100' height='100' rx='18' fill='%239b2c2c'/><text x='50' y='68' font-size='58' text-anchor='middle' fill='%23fff' font-family='Georgia'>!</text></svg>">
<link rel="stylesheet" href="../../assets/kundli.css">
<style>
.tl-years {{ font-family: var(--mono); font-size: 12px; color: var(--muted); margin: 0 0 18px; line-height: 1.9; }}
.tl-years a {{ color: var(--navy); }}
.tl-count {{ font-family: var(--mono); font-size: 11px; color: var(--muted); margin-left: 6px; }}
.tltxt {{ display: block; }}
.tltxt > a {{ text-decoration: none; }}
.tltxt > a:hover {{ text-decoration: underline; }}
.tl-meta {{ display: block; color: var(--muted); font-size: 12px; margin-top: 2px; }}
</style>
</head>
<body>
<header class="khead">
  <a href="../../">← bank.in Birth &amp; Death Registry</a>
  <nav class="knav" aria-label="Site"><a href="../../?tab=bank">Find your bank</a><a href="./timeline.html">Incidents timeline</a><a href="../../regulatory.html">RBI rules</a><a href="../../quality.html">Data quality</a><a href="../../intel/">Intel</a></nav>
  <span class="snap">Snapshot {esc(snapshot)}</span>
</header>
<main class="kwrap" id="main">
  <p class="kicker">Bank Kundli · Cyber incidents · Timeline</p>
  <h1>Cyber incidents timeline</h1>
  <p class="ksub">{n} recorded incidents across {n_banks} banks, newest first · all-time public record · ledger updated {esc(seed_updated)}. <a href="./">Browse by bank</a> · <a href="../">Bank kundli index</a>.</p>
  <div class="tl-filters" role="search">
    <label class="sr-only" for="tl-q">Filter incidents by bank, title or type</label>
    <input id="tl-q" type="search" autocomplete="off" spellcheck="false" placeholder="Filter by bank, title or type…">
    <label class="sr-only" for="tl-st">Filter by claim status</label>
    <select id="tl-st">
      <option value="">All claim statuses</option>
      <option value="ok">Verified / confirmed (green)</option>
      <option value="warn">Reported (amber)</option>
      <option value="bad">Unverified claim (red)</option>
    </select>
    <span class="tl-count-out" id="tl-count-out" role="status">Showing {n} of {n} incidents</span>
  </div>
  <p class="tl-years">Jump to year: {nav} · <a class="tl-backtop" href="#main">↑ top</a></p>
  {body}
  <section class="kcard">
    <h2>What this timeline tracks</h2>
    <p class="kiclaim">Public cyber incidents tied to Indian banks: breach and extortion claims, ransomware, defacements, cyber heists, unauthorised digital transfers, bot/DDoS outages, confirmed disclosures and regulatory findings. Every row carries a claim-status pill and a claimbook verification level; a leak-site listing is never proof of a breach. Claims are summarised without personal data. Absence of an entry records what the public record shows — it is not proof that no incident occurred.</p>
    <p class="knote">Curated by CashlessConsumer's security desk — <a href="./">all banks with incidents</a> · <a href="../">bank kundli pages</a> · <a href="https://cyber.cashlessconsumer.in/pages/incidents.html" rel="noopener">our incident ledger</a>.</p>
  </section>
  <p class="kfoot"><a href="#main">↑ Back to top</a> · Generated from the daily bank.in registry — <a href="../../">census</a> · <a href="../">bank index</a> · <a href="../../quality.html">data quality</a> · <a href="../../intel/">intel</a> · <a href="../../about.html">about</a></p>
  <p class="kfoot">Cookieless analytics: GoatCounter (self-hosted by CashlessConsumer) counts aggregate page visits only — no cookies, IP addresses, user agents or individual pageviews. No advertising or cross-site trackers.</p>
</main>
<script data-goatcounter="https://stats.cashlessconsumer.in/bankregistry/count" async src="https://stats.cashlessconsumer.in/bankregistry/count.js"></script>
<script>
(function () {{
  var q = document.getElementById("tl-q"), st = document.getElementById("tl-st"), out = document.getElementById("tl-count-out");
  var body = document.getElementById("tl-body");
  if (!q || !st || !body) return;
  var rows = Array.prototype.slice.call(body.querySelectorAll("li[data-s]"));
  var secs = Array.prototype.slice.call(body.querySelectorAll("section.kcard"));
  function apply() {{
    var needle = (q.value || "").trim().toLowerCase(), want = st.value || "", shown = 0;
    rows.forEach(function (li) {{
      var ok = (!want || li.getAttribute("data-s") === want) && (!needle || (li.getAttribute("data-t") || "").indexOf(needle) !== -1);
      li.hidden = !ok;
      if (ok) shown++;
    }});
    secs.forEach(function (sec) {{ sec.hidden = !sec.querySelector("li[data-s]:not([hidden])"); }});
    if (out) out.textContent = "Showing " + shown + " of " + rows.length + " incidents";
  }}
  q.addEventListener("input", apply);
  st.addEventListener("change", apply);
}})();
</script>
</body>
</html>
"""


def build_page(apex, bank_id, meta, incidents, snapshot, seed_updated, window, tickers=None, sweep_state=None):
    tickers = tickers or {}
    m = meta.get(bank_id, {}) if bank_id else {}
    name = m.get("name") or apex
    tk = tickers.get(bank_id) if bank_id else None
    incs = (incidents.get(bank_id) or []) if bank_id else []
    n = len(incs)
    sweep = ((sweep_state or {}).get("banks") or {}).get(bank_id or "") if bank_id else None
    sweep_note = ""
    if sweep:
        sweep_note = f"deep public-record sweep completed {esc(sweep.get('swept', ''))} ({esc(str(sweep.get('searches', '?')))} search rounds)"
    elif not incs:
        sweep_note = "not yet deep-swept"
    cards = "".join(incident_card(i, name, tk) for i in incs)
    updated = max((i.get("updated") or i.get("date") or "") for i in incs) if incs else seed_updated
    other_apexes = [a for a in m.get("apexes", []) if a != apex]
    cross = ""
    if other_apexes:
        links = " · ".join(
            f'<a href="{esc(a)}.html">{esc(a)}</a>' for a in other_apexes
        )
        cross = f'<p class="knote">Incident pages for the other domains of this bank: {links}</p>'
    if n:
        title = f"{apex} — Cyber incidents ({n})"
        desc = (
            f"Cyber incidents (breach claims, defacements, confirmed disclosures) recorded against "
            f"{name} and its .bank.in domain {apex}, with our verification status. Part of the "
            f"bank.in Birth & Death Registry's Bank Kundli."
        )
        tk_sub = (f' · NSE: <span class="mono">{esc(tk.get("symbol", ""))}</span>'
                  + (f' · ISIN <span class="mono">{esc(tk.get("isin", ""))}</span>' if tk.get("isin") else "")) if tk else ""
        sw = f" · {sweep_note}" if sweep else ""
        sub = f"{n} recorded incident{n if n == 1 else 's'} · domain <a href=\"../{esc(apex)}.html\">{esc(apex)}</a> (its <a href=\"../{esc(apex)}.html\">Bank Kundli</a>){tk_sub}{sw} · last updated {esc(updated)}"
        robots = "index,follow"
        body_cards = cards
    else:
        title = f"{apex} — Cyber incidents (none recorded)"
        desc = (
            f"No cyber incidents recorded against {name} and its .bank.in domain {apex} in the "
            f"public record swept by the bank.in Birth & Death Registry ({sweep_note}). "
            f"Part of the Bank Kundli."
        )
        sub = f"No cyber incidents recorded · {sweep_note} · domain <a href=\"../{esc(apex)}.html\">{esc(apex)}</a> (its <a href=\"../{esc(apex)}.html\">Bank Kundli</a>) · checked {esc(updated)}"
        robots = "noindex,follow"
        body_cards = f"""  <section class="kcard kempty">
    <h2>No cyber incidents recorded</h2>
    <p class="kiclaim">We found no publicly reported cyber incident tied to {esc(name)} and its .bank.in domain {esc(apex)} in the public record: regulator orders, news reporting, breach-claim trackers and exchange filings ({esc(sweep_note)}). Absence of an entry records what was publicly reported and verified — it is not proof that no incident occurred.</p>
    <p class="knote">Check the <a href="../{esc(apex)}.html">Bank Kundli</a> for day-to-day security posture (DNS, email authentication, TLS, exposed files), or browse <a href="./">banks with recorded incidents</a> · <a href="timeline.html">chronological timeline</a>.</p>
  </section>
"""
    canonical = f"{BASE}/bank/incidents/{apex}.html"
    ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": f"{name} — Cyber incidents",
        "url": canonical,
        "isPartOf": {"@type": "WebSite", "name": "bank.in Birth & Death Registry", "url": BASE + "/"},
        "about": {"@type": "Organization", "name": name},
    }
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{canonical}">
<meta property="og:title" content="{esc(name)} — Cyber incidents">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{canonical}">
<meta property="og:type" content="website">
<meta name="robots" content="{robots}">
<link rel="alternate" type="text/markdown" title="LLM-friendly summary" href="{BASE}/llms.txt">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><rect width='100' height='100' rx='18' fill='%239b2c2c'/><text x='50' y='68' font-size='58' text-anchor='middle' fill='%23fff' font-family='Georgia'>!</text></svg>">
<link rel="stylesheet" href="../../assets/kundli.css">
<script type="application/ld+json">{json.dumps(ld)}</script>
</head>
<body>
<header class="khead">
  <a href="../../">← bank.in Birth &amp; Death Registry</a>
  <nav class="knav" aria-label="Site"><a href="../../?tab=bank">Find your bank</a><a href="./timeline.html">Incidents timeline</a><a href="../../regulatory.html">RBI rules</a><a href="../../quality.html">Data quality</a><a href="../../intel/">Intel</a></nav>
  <span class="snap">Snapshot {esc(snapshot)}</span>
</header>
<main class="kwrap">
  <p class="kicker">Bank Kundli · Cyber incidents</p>
  <h1>{esc(name)}</h1>
  <p class="ksub">{sub}</p>
{body_cards}
  <section class="kcard">
    <h2>What this page tracks</h2>
    <p class="kiclaim">Public cyber incidents tied to this bank across the public record, all years: breach and extortion claims, ransomware, defacements, cyber heists, unauthorised digital transfers, bot/DDoS outages, incidents the bank itself disclosed and regulatory findings. Every row carries a claim-status pill — bank-confirmed, regulator-confirmed, verified by our bench, reported, under verification, or unverified claim — and links to the source. Claims are summarised without any personal data; a leak-site listing is never proof of a breach.</p>
    <p class="knote">Routine probe findings (exposed files, missing DNSSEC, weak headers) are not incidents; they live on the <a href="../{esc(apex)}.html">kundli's trust signals</a> and in the <a href="../../?tab=reports">reports</a>. Curated by CashlessConsumer's security desk — <a href="./">all banks with incidents</a> · <a href="timeline.html">chronological timeline</a> · <a href="https://cyber.cashlessconsumer.in/pages/incidents.html" rel="noopener">our incident ledger</a>.</p>
  </section>
  {cross}
  <p class="kfoot">Generated from the daily bank.in registry — <a href="../../">census</a> · <a href="../../?tab=bank&amp;apex={esc(apex)}">kundli</a> · <a href="./">incident index</a> · <a href="../../quality.html">data quality</a> · <a href="../../intel/">intel</a> · <a href="../../about.html">about</a></p>
  <p class="kfoot">Cookieless analytics: GoatCounter (self-hosted by CashlessConsumer) counts aggregate page visits only — no cookies, IP addresses, user agents or individual pageviews. No advertising or cross-site trackers.</p>
</main>
<script data-goatcounter="https://stats.cashlessconsumer.in/bankregistry/count" async src="https://stats.cashlessconsumer.in/bankregistry/count.js"></script>
</body>
</html>
"""


def main() -> int:
    seed = load("data/incidents-source.json", {})
    lookup = load("data/lookup.json", {})
    stats = load("data/stats.json", {})
    snapshot = (stats or {}).get("snapshot") or str(date.today())
    incidents_in = seed.get("incidents") or []
    meta = bank_meta(lookup)

    errs = validate(incidents_in, meta, seed.get("status_keys") or {})
    if errs:
        for e in errs:
            print(f"build_incidents: {e}", file=sys.stderr)
        return 1

    by_apex, by_bank = {}, {}
    incidents = {}
    for inc in incidents_in:
        iid = inc["id"]
        bank_ids = inc["banks"]
        incidents[iid] = {
            "id": iid,
            "banks": bank_ids,
            "apexes": inc.get("apexes") or [],
            "date": inc["date"],
            "date_label": inc.get("date_label") or inc["date"],
            "actor": inc["actor"],
            "type": inc["type"],
            "title": inc["title"],
            "claim": inc["claim"],
            "status": inc["status"],
            "status_label": STATUS_LABEL.get(inc["status"], inc["status"]),
            "level": inc["level"],
            "verdict": inc["verdict"],
            "page": inc["page"],
            "sources": [u for u in (inc.get("sources") or []) if u],
            "updated": inc.get("updated") or inc["date"],
        }
        for bid in bank_ids:
            by_bank.setdefault(bid, []).append(iid)
        for apex in inc.get("apexes") or []:
            by_apex.setdefault(apex, []).append(iid)

    for v in by_apex.values():
        v.sort(key=lambda i: incidents[i]["date"], reverse=True)
    for v in by_bank.values():
        v.sort(key=lambda i: incidents[i]["date"], reverse=True)

    window = seed.get("window") or {"from": "2023-12-25", "to": "2026-12-25"}
    seed_updated = seed.get("updated") or str(date.today())
    tickers_all = (load("data/tickers.json", {}) or {}).get("tickers", {}) or {}
    sweep_state = load("data/sweep-state.json", {}) or {}
    bank_tickers = {bid: tickers_all[bid] for bid in sorted(by_bank) if bid in tickers_all}
    out = {
        "schema": 1,
        "updated": seed_updated,
        "window": window,
        "snapshot": snapshot,
        "counts": {"incidents": len(incidents), "banks": len(by_bank), "apexes": len(by_apex)},
        "status_labels": STATUS_LABEL,
        "status_classes": STATUS_CLS,
        "incidents": incidents,
        "by_apex": by_apex,
        "by_bank": by_bank,
        "bank_tickers": bank_tickers,
    }
    (ROOT / "data" / "incidents.json").write_text(json.dumps(out, indent=1) + "\n")

    outdir = ROOT / "bank" / "incidents"
    outdir.mkdir(parents=True, exist_ok=True)
    # Every apex in the lookup (bank domains + unmatched bank-like domains) gets a
    # subpage, so every kundli links to a matching incident page; banks with no
    # recorded incident show an explicit clean-for-window state (noindex).
    apex_to_bank = {}
    for bid, m in meta.items():
        for a in m.get("apexes", []):
            apex_to_bank[a] = bid
    for o in lookup.get("others") or []:
        d = o.get("d")
        if d and d not in apex_to_bank:
            apex_to_bank[d] = None
    rec_by_bank = {
        bid: [incidents[i] for i in ids] for bid, ids in by_bank.items()
    }
    written = 0
    for apex, bid in sorted(apex_to_bank.items()):
        (outdir / f"{apex}.html").write_text(
            build_page(apex, bid, meta, rec_by_bank, snapshot, seed_updated, window, tickers_all, sweep_state)
        )
        written += 1
    (outdir / "index.html").write_text(
        _apex_index_page(meta, rec_by_bank, snapshot, seed_updated, window, tickers_all, sweep_state)
    )
    (outdir / "timeline.html").write_text(
        _timeline_page(meta, incidents, by_bank, snapshot, seed_updated)
    )

    expected = {f"{a}.html" for a in apex_to_bank} | {"index.html", "timeline.html"}
    stale = sorted(p.name for p in outdir.glob("*.html") if p.name not in expected)
    for name in stale:
        (outdir / name).unlink()

    print(
        f"build_incidents: {len(incidents)} incidents, {len(by_bank)} banks with incidents, "
        f"wrote {written} apex pages + index ({len(apex_to_bank)} apexes) → bank/incidents/"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
