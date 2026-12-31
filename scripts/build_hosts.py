#!/usr/bin/env python3
"""Build the Host scans hub (hosts/index.html) for the bank-registry site.

Reads committed data only (no network):
  data/stats.json, data/hosts.json, data/reports.json,
  data/probes/{dmarc,spf,dkim,mail,web}.json, data/quality.json

Writes:
  hosts/index.html

The hub has three parts: the trust-check ledger (apex-level DNS/mail/TLS
measurements from reports.json + probes), the host estate explorer (a table
fed client-side from data/hosts.json with the first 50 rows server-rendered as
a no-JS fallback), and the largest-gap tables from reports.json.

Deterministic: no timestamps are generated here; every date comes from the
data files. Re-running on unchanged inputs rewrites identical bytes.
"""
from __future__ import annotations

import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PROBES = DATA / "probes"
OUT = ROOT / "hosts"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from theme import document  # noqa: E402

PAGE_SIZE = 50
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

# Host status codes (last `s` value in data/hosts.json).
STATUS = {
    "a": ("alive", "ok"),
    "s": ("silent", "warn"),
    "d": ("dead", "bad"),
}

# Flag bitmask `fl` (scripts/build.py): bit, compact label, tag class, title.
FLAGS = (
    (1, "our DNS", "info",
     "Our probe DNS: a DNS answer was seen in our probe ledger"),
    (2, "up live", "ok",
     "Upstream live: resolving in the upstream live-DNS snapshot"),
    (4, "our HTTPS", "ok",
     "Our HTTPS: answered an HTTPS request in our probe ledger"),
    (8, "dead", "bad",
     "Verified dead: probed resolving in our ledger, now answers with no address"),
    (16, "ledger", "",
     "In our ledger: present in the bank-in-domains probe ledger"),
)


def esc(value):
    return html.escape(str(value), quote=True)


def load(rel, default):
    try:
        return json.loads((DATA / rel).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def fmt(n):
    if n is None:
        return "\u2014"
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return esc(n)


def share(part, whole):
    """Return (percent_float_or_None, display_string)."""
    try:
        part, whole = int(part), int(whole)
    except (TypeError, ValueError):
        return None, "\u2014"
    if whole <= 0:
        return None, "\u2014"
    pct = part * 100.0 / whole
    return pct, f"{pct:.1f}%"


def human_date(iso):
    """'2026-12-16' -> '16 Dec 2026' (empty string when unreadable)."""
    try:
        y, m, d = str(iso)[:10].split("-")
        return f"{int(d)} {MONTHS[int(m) - 1]} {y}"
    except (ValueError, IndexError):
        return ""


def apex_link(apex):
    return f'<a href="../bank/{esc(apex)}.html">{esc(apex)}</a>'


def flag_tags(fl):
    parts = []
    for bit, label, cls, title in FLAGS:
        if fl & bit:
            tag_cls = f"br-tag {cls}".strip()
            parts.append(
                f'<span class="{tag_cls}" title="{esc(title)}">{esc(label)}</span>'
            )
    if not parts:
        return '<span class="hs-none">\u2014</span>'
    return '<span class="hs-flags">' + "".join(parts) + "</span>"


def host_row(h):
    d = h.get("d", "")
    apex = h.get("a", "")
    label, cls = STATUS.get(h.get("s", ""), (h.get("s", "unknown") or "unknown", ""))
    fl = h.get("fl", 0) or 0
    seen = h.get("f", "") or "\u2014"
    tag_cls = f"br-tag {cls}".strip()
    return (
        f'<tr><td class="hs-host"><span class="mono">{esc(d)}</span></td>'
        f'<td class="hs-apex">{apex_link(apex)}</td>'
        f'<td><span class="{tag_cls}">{esc(label)}</span></td>'
        f'<td class="mono hs-date">{esc(seen)}</td>'
        f"<td>{flag_tags(fl)}</td></tr>"
    )


def trust_row(title, meaning, part, whole, detail, pct=None, zero_ok=False):
    """One trust-check ledger row, or None when the source data is missing."""
    if part is None or whole is None:
        return None
    try:
        part_i, whole_i = int(part), int(whole)
    except (TypeError, ValueError):
        return None
    if whole_i <= 0 or (part_i <= 0 and not zero_ok):
        return None
    if pct is None:
        pct, _ = share(part_i, whole_i)
    if pct is None:
        return None
    pct = max(0.0, min(100.0, float(pct)))
    bar = ""
    if part_i > 0:
        bar = f'<span style="width:{pct:.1f}%"></span>'
    fig = f"{pct:.1f}%"
    return (
        '<li class="hs-check">'
        f'<div class="hs-check-main"><h3>{esc(title)}</h3><p>{esc(meaning)}</p></div>'
        '<div class="hs-measure">'
        f'<p class="hs-figure"><strong>{esc(fig)}</strong><span>{esc(detail)}</span></p>'
        f'<div class="hs-bar" aria-hidden="true">{bar}</div>'
        "</div></li>"
    )


def build_trust(reports, probes, quality, web_probe):
    dnssec = reports.get("dnssec") or {}
    dmarc = reports.get("dmarc") or {}
    spf = reports.get("spf") or {}
    dkim = reports.get("dkim") or {}
    mail = reports.get("mail") or {}
    webr = reports.get("web") or {}
    ipv6 = reports.get("ipv6") or {}
    sec = reports.get("securitytxt") or {}

    rows = []

    def add(row):
        if row:
            rows.append(row)

    add(trust_row(
        "DNSSEC",
        "The zone is signed and the chain of trust from the root validates.",
        dnssec.get("signed"), dnssec.get("registered"),
        f"signed of {fmt(dnssec.get('registered'))} registered zones",
        pct=dnssec.get("pct"),
    ))
    add(trust_row(
        "DMARC",
        "Tells receiving mail servers what to do with mail that fails SPF and "
        "DKIM. Enforcing means a p=reject policy.",
        dmarc.get("enforced"), dmarc.get("total"),
        f"p=reject of {fmt(dmarc.get('total'))} apexes probed",
        pct=dmarc.get("enforced_pct"),
    ))
    add(trust_row(
        "SPF",
        "Authorises the servers that may send mail for the domain. Strict means "
        "the record ends in -all.",
        spf.get("strict"), spf.get("total"),
        f"end in -all of {fmt(spf.get('total'))} apexes",
    ))
    add(trust_row(
        "DKIM",
        "At least one probed selector publishes a signing key for the domain.",
        dkim.get("apexes_with_selector"), dkim.get("total"),
        f"at least one selector found of {fmt(dkim.get('total'))} apexes",
    ))
    mta_detail = (
        f"publish a policy of {fmt(mail.get('total'))} apexes "
        f"({fmt(mail.get('mta_sts_enforce'))} enforce, "
        f"{fmt(mail.get('mta_sts_testing'))} testing)"
    )
    add(trust_row(
        "MTA-STS",
        "Publishes a policy requiring TLS and certificate checks for inbound mail.",
        mail.get("mta_sts"), mail.get("total"), mta_detail,
    ))
    add(trust_row(
        "DANE",
        "Publishes TLSA records so sending servers can pin the mail TLS certificate.",
        mail.get("dane"), mail.get("total"),
        f"publish TLSA records of {fmt(mail.get('total'))} apexes",
    ))
    add(trust_row(
        "BIMI",
        "Publishes a BIMI record so supporting mailbox providers can show a brand mark.",
        mail.get("bimi"), mail.get("total"),
        f"publish a BIMI record of {fmt(mail.get('total'))} apexes",
    ))
    add(trust_row(
        "security.txt",
        "A security contact and disclosure policy at /.well-known/security.txt.",
        sec.get("found"), sec.get("total"),
        f"reachable of {fmt(sec.get('total'))} apexes",
        pct=sec.get("pct"),
    ))
    grades = webr.get("grades") or {}
    add(trust_row(
        "HTTPS/TLS",
        "An HTTPS request completes and the response carries a letter grade "
        "A\u2013F from its security headers (HSTS, CSP, frame, referrer and "
        "permissions headers).",
        webr.get("responded"), webr.get("hosts"),
        f"answered HTTPS of {fmt(webr.get('hosts'))} hosts probed; "
        f"grade A {fmt(grades.get('A'))}, F {fmt(grades.get('F'))}",
    ))
    ipv6_any = None
    if ipv6.get("any_pct") is not None:
        counts = ipv6.get("counts") or {}
        try:
            ipv6_any = int(counts.get("both") or 0) + int(counts.get("apex_only") or 0) \
                + int(counts.get("www_only") or 0)
        except (TypeError, ValueError):
            ipv6_any = None
    add(trust_row(
        "IPv6",
        "Publishes AAAA records for the apex, www or both, not only IPv4.",
        ipv6_any, ipv6.get("total"),
        f"AAAA on apex or www of {fmt(ipv6.get('total'))} apexes "
        f"(both: {fmt((ipv6.get('counts') or {}).get('both'))})",
        pct=ipv6.get("any_pct"),
    ))

    # Probe-run dates and freshness from the committed data.
    email_dates = [
        str((probes.get(n) or {}).get("generated_at") or "")[:10]
        for n in ("dmarc", "spf", "dkim", "mail")
    ]
    email_date = human_date(max(d for d in email_dates if d)) if any(email_dates) else ""
    web_date = human_date(str(web_probe.get("generated_at") or "")[:10])
    notes = []
    if email_date:
        notes.append(f"Apex email-trust probes last run {esc(email_date)}")
    if web_date:
        notes.append(f"HTTP/TLS sweep last run {esc(web_date)}")
    files = ((quality.get("probes") or {}).get("files")) or []
    fresh_n = sum(1 for f in files if f.get("status") == "fresh")
    ref = (quality.get("probes") or {}).get("reference_date") or quality.get("snapshot") or ""
    if files and ref:
        notes.append(
            f"{fresh_n} of {len(files)} probe files are fresh on {esc(human_date(ref))} "
            '(see <a href="../quality.html">Data quality</a>)'
        )
    note_html = " \u00b7 ".join(notes) + " \u00b7 Per-apex results: " \
        '<a href="../explore.html?tab=email">Email trust</a> and ' \
        '<a href="../explore.html?tab=reports">Security checks</a>.'

    head = (
        '<section class="hs-section" id="trust" aria-labelledby="trust-h">'
        '<div class="hs-sec-head">'
        '<h2 id="trust-h">Trust checks across every apex</h2>'
        f'<p class="hs-sec-note">{note_html}</p>'
        "</div>"
    )
    if not rows:
        return head + (
            '<div class="br-callout warn"><p>Trust-check figures are missing '
            "from the committed reports data, so this table is not shown.</p></div>"
            "</section>"
        )
    return head + '<ul class="hs-ledger">' + "".join(rows) + "</ul></section>"


def _cls_attr(cls):
    return f' class="{cls}"' if cls else ""


def mini_table(caption, head_cells, rows):
    """Small scrollable table. ``rows`` is a list of lists of cell HTML."""
    thead = "".join(
        f'<th scope="col"{_cls_attr(cls)}>{label}</th>' for label, cls in head_cells
    )
    body = []
    for cells in rows:
        tds = "".join(
            f"<td{_cls_attr(cls)}>{cell}</td>"
            for (_, cls), cell in zip(head_cells, cells)
        )
        body.append(f"<tr>{tds}</tr>")
    return (
        '<div class="br-table-wrap hs-list-wrap" tabindex="0" role="region" '
        f'aria-label="{esc(caption)}">'
        '<table class="br-table">'
        f'<caption class="sr-only">{esc(caption)}</caption>'
        f"<thead><tr>{thead}</tr></thead>"
        f"<tbody>{''.join(body)}</tbody>"
        "</table></div>"
    )


def build_gaps(reports):
    """Largest-gap mini tables from reports.json; skip any section without data."""
    cards = []

    httpsgap = reports.get("httpsgap") or {}
    top = httpsgap.get("top") or []
    if top:
        rows = [[apex_link(r.get("d", "")), fmt(r.get("n"))] for r in top[:10]]
        cards.append(
            '<div class="br-card hs-list">'
            "<h3>HTTPS gap</h3>"
            '<p class="hs-list-note">'
            f"{fmt(httpsgap.get('gap'))} hosts across {fmt(httpsgap.get('banks'))} banks "
            "resolve but do not complete an HTTPS request "
            f"(of {fmt(httpsgap.get('probed'))} hosts probed).</p>"
            + mini_table(
                "Apex banks with the most hosts that resolve but do not serve HTTPS",
                [("Apex", ""), ("Hosts", "num")],
                rows,
            )
            + "</div>"
        )

    dnssec = reports.get("dnssec") or {}
    unsigned = dnssec.get("largest_unsigned") or []
    if unsigned:
        rows = [[apex_link(r.get("d", "")), fmt(r.get("h"))] for r in unsigned[:10]]
        cards.append(
            '<div class="br-card hs-list">'
            "<h3>Unsigned DNSSEC estates</h3>"
            '<p class="hs-list-note">'
            f"{fmt(dnssec.get('unsigned_banks'))} of {fmt(dnssec.get('registered'))} "
            "registered zones are unsigned. Largest estates first.</p>"
            + mini_table(
                "Apex banks with the most hosts and no DNSSEC-signing zone",
                [("Apex", ""), ("Hosts", "num")],
                rows,
            )
            + "</div>"
        )

    dmarc = reports.get("dmarc") or {}
    spoofable = dmarc.get("spoofable_top") or []
    if spoofable:
        rows = [
            [apex_link(r.get("d", "")), fmt(r.get("h")),
             esc(r.get("policy", "") or "\u2014")]
            for r in spoofable[:10]
        ]
        cards.append(
            '<div class="br-card hs-list">'
            "<h3>Spoofable DMARC estates</h3>"
            '<p class="hs-list-note">'
            f"{fmt(dmarc.get('spoofable'))} apexes ({fmt(dmarc.get('spoofable_pct'))}% "
            "of those probed) have no enforcing DMARC policy. Largest estates first.</p>"
            + mini_table(
                "Apex banks with the most hosts and no enforcing DMARC policy",
                [("Apex", ""), ("Hosts", "num"), ("DMARC policy", "")],
                rows,
            )
            + "</div>"
        )

    testestates = reports.get("testestates") or {}
    top = testestates.get("top") or []
    if top:
        rows = [[apex_link(r.get("d", "")), fmt(r.get("n"))] for r in top[:10]]
        cards.append(
            '<div class="br-card hs-list">'
            "<h3>Public test estates</h3>"
            '<p class="hs-list-note">'
            f"{fmt(testestates.get('hosts'))} alive hosts across "
            f"{fmt(testestates.get('banks'))} banks carry a test/UAT-style label "
            "in public DNS.</p>"
            + mini_table(
                "Apex banks with the most alive test/UAT-style hostnames",
                [("Apex", ""), ("Test hosts", "num")],
                rows,
            )
            + "</div>"
        )

    if not cards:
        return ""
    rdate = human_date(str(reports.get("date") or "")[:10])
    date_note = f" Report date {esc(rdate)}." if rdate else ""
    return (
        '<section class="hs-section" id="gaps" aria-labelledby="gaps-h">'
        '<div class="hs-sec-head">'
        '<h2 id="gaps-h">Where the gaps are</h2>'
        '<p class="hs-sec-note">Largest estates first, from the hygiene report '
        f'(<a href="../data/reports.json">reports.json</a>).{date_note}</p>'
        "</div>"
        f'<div class="hs-lists">{"".join(cards)}</div>'
        "</section>"
    )


def build_onward():
    links = (
        ("../bank/", "Bank Kundli",
         "Per-apex profile: contact, legal and listing records, reviewed facts, "
         "trust signals and estate hosts."),
        ("../bank/incidents/", "Cyber incidents",
         "The all-time public record of bank cyber incidents, with claim status "
         "and verification level."),
        ("../quality.html", "Data quality",
         "Probe coverage and freshness, plus verification status for bank facts "
         "and the incident ledger."),
        ("../docs/data.html", "Data &amp; agents",
         "The dataset catalog, CSV exports, URL patterns and machine-readable "
         "entry points."),
        ("../docs/methodology.html", "Methodology",
         "How a host gets its status and flags, and what each trust check "
         "measures."),
        ("../explore.html?tab=reports", "Security checks",
         "Detailed security checks in the Registry explorer: DNSSEC gap, public "
         "test estates, HTTPS gap and default hosting."),
        ("../explore.html?tab=email", "Email trust",
         "Detailed email-trust tables in the Registry explorer: DMARC, SPF, "
         "DKIM, MTA-STS, DANE and BIMI by apex."),
    )
    cards = "".join(
        f'<li><h2><a href="{href}">{label}</a></h2><p>{esc(desc)}</p></li>'
        for href, label, desc in links
    )
    return (
        '<section class="hs-section" id="onward" aria-labelledby="onward-h">'
        '<div class="hs-sec-head">'
        '<h2 id="onward-h">Follow a host through the registry</h2>'
        "</div>"
        f'<ul class="br-index-grid">{cards}</ul>'
        "</section>"
    )


def build_estate(hosts):
    ordered = sorted(hosts, key=lambda h: str(h.get("d", "")))
    total = len(ordered)
    first = ordered[:PAGE_SIZE]
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    rows = "".join(host_row(h) for h in first)
    count_text = f"Showing 1\u2013{len(first)} of {fmt(total)} hosts" if total else "No hosts"
    prev_disabled = " disabled"
    next_disabled = " disabled" if pages <= 1 else ""

    return (
        '<section class="hs-section" id="hosts" aria-labelledby="hosts-h">'
        '<div class="hs-sec-head">'
        '<h2 id="hosts-h">Host estate explorer</h2>'
        '<p class="hs-sec-note">Every hostname in '
        f'<a href="../data/hosts.json">data/hosts.json</a> ({fmt(total)} rows), '
        'sorted by hostname. Also available as '
        '<a href="../data/exports/hosts.csv">hosts.csv</a>.</p>'
        "</div>"
        '<div class="hs-controls" id="host-controls" hidden>'
        '<div class="hs-field">'
        '<label for="host-search">Search hosts</label>'
        '<input class="br-search" id="host-search" type="search" '
        'placeholder="Host or apex, e.g. icici" autocomplete="off" '
        'spellcheck="false" aria-controls="host-rows">'
        "</div>"
        '<div class="hs-field hs-field-status">'
        '<label for="host-status">Status</label>'
        '<select class="hs-select" id="host-status" aria-controls="host-rows">'
        '<option value="">All statuses</option>'
        '<option value="a">Alive</option>'
        '<option value="s">Silent</option>'
        '<option value="d">Dead</option>'
        "</select>"
        "</div>"
        "</div>"
        "<noscript>"
        '<p class="br-callout warn">Searching, filtering and paging all '
        f"{fmt(total)} hosts needs JavaScript. The first {len(first)} hosts by "
        "name are listed below; the full list is in "
        '<a href="../data/hosts.json">hosts.json</a> and '
        '<a href="../data/exports/hosts.csv">hosts.csv</a>.</p>'
        "</noscript>"
        f'<p class="hs-count" id="host-count" role="status" aria-live="polite">{count_text}</p>'
        '<div class="br-table-wrap hs-table-wrap" tabindex="0" role="region" '
        'aria-label="Host estate table, scrollable">'
        '<table class="br-table hs-table" id="host-table">'
        '<caption class="sr-only">Hosts in the .bank.in estate, sorted by '
        "hostname. Columns: host, apex bank, status, first seen, and probe flags "
        "(our DNS, upstream live, our HTTPS, verified dead, in our ledger).</caption>"
        "<thead><tr>"
        '<th scope="col">Host</th>'
        '<th scope="col">Apex</th>'
        '<th scope="col">Status</th>'
        '<th scope="col">First seen</th>'
        '<th scope="col">Flags</th>'
        "</tr></thead>"
        f'<tbody id="host-rows">{rows}</tbody>'
        "</table>"
        "</div>"
        '<nav class="hs-pager" id="host-pager" aria-label="Host list pages" hidden>'
        f'<button class="br-btn secondary" id="host-prev" type="button"{prev_disabled}>'
        "Previous</button>"
        f'<span class="hs-page" id="host-page">Page 1 of {fmt(pages)}</span>'
        f'<button class="br-btn secondary" id="host-next" type="button"{next_disabled}>'
        "Next</button>"
        "</nav>"
        "</section>"
    )


def build_body(stats, hosts, reports, probes, quality, web_probe):
    totals = stats.get("totals") or {}
    dmarc = reports.get("dmarc") or {}

    hosts_n = totals.get("hosts", len(hosts))
    banks_n = totals.get("banks")
    alive = totals.get("alive")
    silent = totals.get("silent")
    dead = totals.get("dead")
    https = totals.get("https")

    dmarc_pct = dmarc.get("enforced_pct")
    if dmarc_pct is None:
        dmarc_pct, _ = share(dmarc.get("enforced"), dmarc.get("total"))

    stats_html = (
        '<div class="br-grid hs-stats">'
        '<div class="br-stat"><span class="n">' + fmt(hosts_n) + "</span>"
        '<span class="l">Hostnames in the registry</span></div>'
        '<div class="br-stat"><span class="n">' + fmt(banks_n) + "</span>"
        '<span class="l">Apex banks with a <code>.bank.in</code> estate</span></div>'
        '<div class="br-stat"><span class="n">' + fmt(alive) + "</span>"
        '<span class="l">Hosts alive \u00b7 ' + fmt(silent) + " silent \u00b7 "
        + fmt(dead) + " dead" + (
            f" \u00b7 {fmt(https)} answered HTTPS in our ledger" if https is not None else ""
        ) + "</span></div>"
        '<div class="br-stat"><span class="n">'
        + (f"{float(dmarc_pct):.1f}%" if dmarc_pct is not None else "\u2014")
        + "</span>"
        '<span class="l">DMARC enforcing (p=reject) \u00b7 '
        + fmt(dmarc.get("enforced")) + " of " + fmt(dmarc.get("total"))
        + " apexes</span></div>"
        "</div>"
    )

    hero = (
        '<header class="hs-hero">'
        "<h1>Host scans</h1>"
        '<p class="hs-lede">What the registry measures across every '
        "<code>.bank.in</code> host: whether it resolves, who answers, and how "
        "its mail and web trust is configured. Figures come from the daily "
        "census and the committed probe ledgers.</p>"
        '<nav class="br-subnav" aria-label="On this page">'
        '<a href="#trust">Trust checks</a>'
        '<a href="#hosts">Host estate</a>'
        '<a href="#gaps">Gaps</a>'
        '<a href="#onward">Elsewhere</a>'
        "</nav>"
        "</header>"
    )

    return "".join([
        hero,
        stats_html,
        build_trust(reports, probes, quality, web_probe),
        build_estate(hosts),
        build_gaps(reports),
        build_onward(),
        '<script src="../assets/hosts.js" defer></script>',
    ])


def main() -> int:
    stats = load("stats.json", {}) or {}
    hosts = load("hosts.json", []) or []
    if not isinstance(hosts, list):
        hosts = []
    reports = load("reports.json", {}) or {}
    quality = load("quality.json", {}) or {}
    probes = {}
    for name in ("dmarc", "spf", "dkim", "mail", "web"):
        probes[name] = load(f"probes/{name}.json", {}) or {}

    snapshot = stats.get("snapshot", "")
    body = build_body(stats, hosts, reports, probes, quality, probes.get("web") or {})
    page = document(
        title="Host scans \u2014 bank.in Birth & Death Registry",
        description=(
            "Host scans across India's .bank.in estate: every hostname with its "
            "lifecycle status and probe flags, and DNS, email and HTTPS trust "
            "checks across every apex bank."
        ),
        prefix="../",
        active="hosts",
        crumbs=[("Bankregistry", ""), ("Host scans", None)],
        snapshot=snapshot,
        extra_css=("hosts.css",),
        body=body,
    )
    OUT.mkdir(exist_ok=True)
    (OUT / "index.html").write_text(page + "\n", encoding="utf-8")
    print(f"wrote hosts/index.html ({len(page.splitlines())} lines, "
          f"{len(hosts)} hosts, snapshot {snapshot})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
