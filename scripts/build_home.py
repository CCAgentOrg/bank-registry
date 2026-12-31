#!/usr/bin/env python3
"""Build the light, consumer-facing homepage (index.html) for the registry.

Reads committed data only (no network):
  data/stats.json, data/lookup.json, data/incidents.json, data/reports.json

Writes:
  index.html   — light front door: one search form, four hub entries, the five
                 newest recorded cyber incidents, a short method strip, quiet
                 counts and the Jarvislabs support card. The full interactive
                 dashboard lives at explore.html (hand-maintained). theme.head()
                 emits assets/theme.js, so the homepage does not add it again.

Deterministic: every number and date comes from the data files; re-running on
unchanged inputs rewrites identical bytes.
"""
from __future__ import annotations

import html
import json
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
MASTER = ROOT / "master"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from theme import BASE, document  # noqa: E402

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

QUICK_BANKS = ("SBI", "HDFC", "ICICI", "Axis", "PNB")

TAG_CLASSES = {"ok", "warn", "bad", "info"}

TITLE = "Bankregistry \u2014 check your bank"
DESCRIPTION = (
    "Every Indian bank's .bank.in website and email protection, and the public "
    "record of bank cyber incidents. Search by bank name, IFSC code or .bank.in "
    "domain. Free, public, no tracking."
)


def esc(value):
    return html.escape(str(value), quote=True)


def load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def fmt(n):
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return "\u2014"


def human_date(iso):
    """'2026-12-30' -> '30 Dec 2026' (empty string when unreadable)."""
    try:
        y, m, d = str(iso)[:10].split("-")
        return f"{int(d)} {MONTHS[int(m) - 1]} {y}"
    except (ValueError, IndexError):
        return ""


def jsonld():
    org = {
        "@type": "Organization",
        "@id": f"{BASE}/#publisher",
        "name": "CashlessConsumer",
        "url": "https://cashlessconsumer.in/",
    }
    return {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "WebSite",
                "@id": f"{BASE}/#website",
                "name": "Bankregistry \u2014 bank.in Birth & Death Registry",
                "url": f"{BASE}/",
                "description": DESCRIPTION,
                "inLanguage": "en",
                "publisher": {"@id": f"{BASE}/#publisher"},
                "potentialAction": {
                    "@type": "SearchAction",
                    "target": {
                        "@type": "EntryPoint",
                        "urlTemplate": f"{BASE}/bank/?q={{search_term_string}}",
                    },
                    "query-input": "required name=search_term_string",
                },
            },
            org,
            {
                "@type": "Dataset",
                "@id": f"{BASE}/#dataset",
                "name": "bank.in Birth & Death Registry",
                "description": DESCRIPTION,
                "url": f"{BASE}/",
                "creator": {"@id": f"{BASE}/#publisher"},
                "license": "https://github.com/CCAgentOrg/bank-registry",
                "isBasedOn": [
                    "https://github.com/CCAgentOrg/bank-in-domains",
                    "https://github.com/captn3m0/bank.in",
                    "https://github.com/razorpay/ifsc",
                ],
                "keywords": [
                    ".bank.in", "Indian banks", "DNS", "DNSSEC", "WHOIS",
                    "IFSC", "HTTPS", "email security", "cyber incidents",
                ],
                "distribution": [
                    {"@type": "DataDownload", "name": "Apex banks (JSON)",
                     "encodingFormat": "application/json",
                     "contentUrl": f"{BASE}/data/banks.json"},
                    {"@type": "DataDownload", "name": "Hosts (JSON)",
                     "encodingFormat": "application/json",
                     "contentUrl": f"{BASE}/data/hosts.json"},
                    {"@type": "DataDownload", "name": "Stats (JSON)",
                     "encodingFormat": "application/json",
                     "contentUrl": f"{BASE}/data/stats.json"},
                    {"@type": "DataDownload", "name": "Cyber incidents (JSON)",
                     "encodingFormat": "application/json",
                     "contentUrl": f"{BASE}/data/incidents.json"},
                ],
            },
        ],
    }


def incident_row(inc, names, labels, classes):
    iid = inc.get("id", "")
    apexes = inc.get("apexes") or []
    if apexes:
        link = f'href="bank/incidents/{esc(apexes[0])}.html#{esc(iid)}"'
    elif inc.get("page"):
        link = f'href="{esc(inc["page"])}" target="_blank" rel="noopener"'
    else:
        link = ""

    title = inc.get("title") or iid
    title_html = f"<a {link}>{esc(title)}</a>" if link else esc(title)

    bank_ids = inc.get("banks") or []
    bank_names = [
        names.get(bid) or str(bid).replace("-", " ").title()
        for bid in bank_ids
    ]
    banks_html = esc(", ".join(bank_names) or ", ".join(apexes) or "\u2014")

    status = inc.get("status") or ""
    status_label = inc.get("status_label") or labels.get(status) or status
    cls = classes.get(status, "")
    if cls not in TAG_CLASSES:
        cls = ""
    tag = ""
    if status_label:
        tag_cls = f"br-tag {cls}".strip()
        tag = f'<span class="{tag_cls}">{esc(status_label)}</span>'

    date_label = inc.get("date_label") or inc.get("date") or ""
    return (
        '<li class="hm-inc">'
        f'<span class="hm-inc-date">{esc(date_label)}</span>'
        '<div class="hm-inc-body">'
        f'<p class="hm-inc-head"><span class="hm-inc-bank">{banks_html}</span>{tag}</p>'
        f'<p class="hm-inc-title">{title_html}</p>'
        "</div></li>"
    )


def build_body(stats, lookup, inc_doc, reports):
    totals = stats.get("totals") or {}
    snapshot = stats.get("snapshot") or ""
    snap_human = human_date(snapshot) or snapshot

    lookup_banks = lookup.get("banks") or []
    banks_n = len(lookup_banks) if lookup_banks else 0
    if not banks_n:
        master = load(MASTER / "summary.json", {}) or {}
        banks_n = master.get("banks") or 0
    domains_n = totals.get("banks") or 0
    hosts_n = totals.get("hosts") or 0

    inc_map = inc_doc.get("incidents") or {}
    inc_list = list(inc_map.values()) if isinstance(inc_map, dict) else list(inc_map)
    inc_counts = inc_doc.get("counts") or {}
    inc_n = inc_counts.get("incidents", len(inc_list))
    labels = inc_doc.get("status_labels") or {}
    classes = inc_doc.get("status_classes") or {}

    names = {}
    for b in lookup_banks:
        if isinstance(b, dict) and b.get("id"):
            names[b["id"]] = b.get("name") or b["id"]

    newest = sorted(
        inc_list,
        key=lambda x: (str(x.get("date") or ""), str(x.get("id") or "")),
        reverse=True,
    )[:5]
    inc_rows = "".join(incident_row(i, names, labels, classes) for i in newest)
    inc_html = (
        f'<ol class="hm-inc-list">{inc_rows}</ol>'
        if inc_rows
        else '<p class="hm-hero-note">No bank cyber incidents recorded yet.</p>'
    )

    chips = "".join(
        f'<a class="hm-chip" href="bank/?q={esc(quote(name))}">{esc(name)}</a>'
        for name in QUICK_BANKS
    )

    dmarc = reports.get("dmarc") or {}
    dmarc_line = ""
    if isinstance(dmarc.get("enforced"), (int, float)) and dmarc.get("total"):
        dmarc_line = (
            f" Right now, {fmt(dmarc.get('enforced'))} of {fmt(dmarc.get('total'))} "
            "apex banks probed set DMARC to reject spoofed mail."
        )

    snap_html = (
        f'<time datetime="{esc(snapshot)}">{esc(snap_human)}</time>'
        if snapshot else esc(snap_human)
    )
    snap_mobile = f'<span class="hm-snap">Snapshot {snap_html} \u00b7 </span>' if snapshot else ""

    return f"""<section class="hm-hero" aria-labelledby="hm-title">
  <h1 id="hm-title">Check your bank.</h1>
  <p class="hm-lede">Every Indian bank's <code>.bank.in</code> website and email protection, and the public record of bank cyber incidents \u2014 in one place. Search by bank name, IFSC code or <code>.bank.in</code> domain.</p>
  <form class="hm-search" role="search" method="get" action="bank/">
    <label class="sr-only" for="hm-q">Bank name, IFSC code or .bank.in domain</label>
    <input class="hm-search-input" id="hm-q" type="search" name="q" placeholder="Bank name, IFSC code or .bank.in domain\u2026" autocomplete="off" spellcheck="false">
    <button class="hm-search-btn" type="submit">Check a bank</button>
  </form>
  <nav class="hm-quick" aria-label="Quick checks">
    <span class="hm-quick-label">Try</span>{chips}
  </nav>
  <p class="hm-hero-note">{snap_mobile}{fmt(banks_n)} banks \u00b7 {fmt(domains_n)} .bank.in domains checked daily. Free, public, no tracking.</p>
</section>

<dl class="hm-stats" aria-label="Registry at a glance">
  <div><dt>Active banks</dt><dd>{fmt(banks_n)}</dd></div>
  <div><dt>.bank.in domains</dt><dd>{fmt(domains_n)}</dd></div>
  <div><dt>Hostnames checked</dt><dd>{fmt(hosts_n)}</dd></div>
  <div><dt>Incidents recorded</dt><dd>{fmt(inc_n)}</dd></div>
</dl>

<section class="hm-sec" aria-labelledby="hm-hubs">
  <div class="hm-sec-head">
    <h2 id="hm-hubs">Where to look</h2>
  </div>
  <div class="hm-hubs">
    <a class="hm-hub" href="bank/">
      <h3>Bank Kundli</h3>
      <p>One page for each Indian bank: its <code>.bank.in</code> domains, email protection, website security and recorded incidents.</p>
    </a>
    <a class="hm-hub" href="hosts/">
      <h3>Host scans</h3>
      <p>Email, website and DNS checks across every <code>.bank.in</code> domain, and every hostname found under them.</p>
    </a>
    <a class="hm-hub" href="bank/incidents/">
      <h3>Cyber incidents</h3>
      <p>The public record of bank cyber incidents \u2014 breaches, outages and regulator findings, with how each one was verified.</p>
    </a>
    <a class="hm-hub" href="docs/">
      <h3>Docs</h3>
      <p>Where the records come from, how each check is measured, and the open data behind every number.</p>
    </a>
  </div>
</section>

<section class="hm-sec" aria-labelledby="hm-inc">
  <div class="hm-sec-head">
    <h2 id="hm-inc">Latest cyber incidents</h2>
    <a class="hm-more" href="bank/incidents/timeline.html">See the full incident record \u2192</a>
  </div>
  {inc_html}
</section>

<section class="hm-how" aria-labelledby="hm-how">
  <div class="hm-sec-head">
    <h2 id="hm-how">How this works</h2>
  </div>
  <div class="hm-how-grid">
    <div>
      <h3>Public data</h3>
      <p>Built from public WHOIS registrations, DNS answers, HTTPS responses and email records (DMARC, SPF, DKIM). No logins, no private data.{dmarc_line}</p>
    </div>
    <div>
      <h3>Rebuilt every day</h3>
      <p>Every check runs again each day and the whole registry is republished. Snapshot {snap_html}.</p>
    </div>
    <div>
      <h3>Open method</h3>
      <p>Read <a href="docs/methodology.html">how each check is measured</a> and <a href="docs/sources.html">where the data comes from</a>, or browse the open data on <a href="docs/data.html">Data &amp; agents</a>.</p>
    </div>
  </div>
</section>

<section class="jl-card hm-jl" aria-labelledby="jl-title">
  <img class="jl-logo" src="assets/brand/jarvislabs-logo-dark.png" alt="Jarvislabs" height="32" width="229">
  <p class="jl-kicker">Support</p>
  <h2 id="jl-title">Support by Jarvislabs</h2>
  <p>Jarvislabs Token Factory inference powers the automated bank-facts and source-watch agents behind the registry.</p>
  <p class="jl-links"><a href="about.html">About the support \u2192</a> <a href="https://jarvislabs.ai/" target="_blank" rel="noopener">jarvislabs.ai \u2192</a></p>
</section>

<p class="hm-explore">Prefer the full dashboard? <a href="explore.html">Open the Registry explorer</a></p>"""


def main() -> int:
    stats = load(DATA / "stats.json", {}) or {}
    lookup = load(DATA / "lookup.json", {}) or {}
    inc_doc = load(DATA / "incidents.json", {}) or {}
    reports = load(DATA / "reports.json", {}) or {}
    snapshot = stats.get("snapshot", "")

    body = build_body(stats, lookup, inc_doc, reports)
    extra_head = "\n".join([
        f'<link rel="canonical" href="{BASE}/">',
        f'<meta property="og:title" content="{esc(TITLE)}">',
        f'<meta property="og:description" content="{esc(DESCRIPTION)}">',
        f'<meta property="og:url" content="{BASE}/">',
        '<meta property="og:type" content="website">',
        '<meta property="og:site_name" content="Bankregistry">',
        '<meta name="robots" content="index,follow,max-snippet:-1,max-image-preview:large">',
        '<meta name="twitter:card" content="summary">',
        f'<meta name="twitter:title" content="{esc(TITLE)}">',
        f'<meta name="twitter:description" content="{esc(DESCRIPTION)}">',
        '<link href="https://fonts.googleapis.com/css2?family=Geist:wght@400;500;800&amp;family=Geist+Mono:wght@400;500&amp;display=swap" rel="stylesheet">',
    ])
    page = document(
        title=TITLE,
        description=DESCRIPTION,
        prefix="",
        active="",
        snapshot=snapshot,
        extra_css=("home.css",),
        extra_head=extra_head,
        jsonld=jsonld(),
        body=body,
        main_class="br-main hm-main",
    )
    (ROOT / "index.html").write_text(page + "\n", encoding="utf-8")

    totals = stats.get("totals") or {}
    lookup_banks = lookup.get("banks") or []
    banks_n = len(lookup_banks)
    if not banks_n:
        banks_n = (load(MASTER / "summary.json", {}) or {}).get("banks") or 0
    inc_map = inc_doc.get("incidents") or {}
    inc_n = (inc_doc.get("counts") or {}).get(
        "incidents", len(inc_map) if hasattr(inc_map, "__len__") else 0
    )
    print(
        f"wrote index.html \u2014 {banks_n} banks, {totals.get('hosts', 0)} hosts, "
        f"{inc_n} incidents, snapshot {snapshot}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
