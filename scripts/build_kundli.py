#!/usr/bin/env python3
"""Generate the Bank Kundli static pages.

One page per active bank at bank/<bank-id>.html: bank-level profile, contact,
legal & listing, cyber incidents and facts, then one section per .bank.in apex
(id="apex-<apex>") with its KPI grid, trust signals, domain facts, life record
and host estate. bank/<apex>.html stays as a tiny noindex redirect stub for
every apex owned by a bank; unmatched apexes keep single-domain pages there.
bank/index.html is the A–Z index of all active banks.

Each page is self-contained server-rendered HTML pulling facts from the
committed datasets: banks.json, hosts.json, lookup.json, master/active-banks.json
and data/probes/*.json. Read-only, no JS required.
"""
import argparse
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import theme  # noqa: E402

DATA = ROOT / "data"
OUT = ROOT / "bank"
BASE = "https://bankregistry.cashlessconsumer.in"

esc = html.escape

GOAT = (
    '<script data-goatcounter="https://stats.cashlessconsumer.in/bankregistry/count" '
    'async src="https://stats.cashlessconsumer.in/bankregistry/count.js"></script>'
)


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


CONTACT_STATUS_NOTE = {
    "no_website": "No public website is on record for this bank yet.",
    "unreachable": "We could not reach the bank's website at the last check, so no contact details were extracted.",
    "website_only": "The bank's website was reached, but no email address or support number was found on its public pages.",
}


def tel_href(value: str) -> str:
    s = str(value or "").strip()
    digits = re.sub(r"\D", "", s)
    if not digits:
        return "#"
    return "tel:" + ("+" if s.startswith("+") else "") + digits


def contact_rows(c) -> tuple[str, str]:
    """Standard Contact block: Website, Email, Support numbers (always all three rows)."""
    c = c if isinstance(c, dict) else {}
    website = (c.get("website") or "").strip()
    if website and not re.match(r"^https?://", website, re.I):
        website = "https://" + website
    web_cell = (
        f'<a href="{esc(website)}" target="_blank" rel="noopener">{esc(website)}</a>'
        if website and website.lower().startswith(("http://", "https://")) else "—"
    )
    e_lines = []
    for e in (c.get("emails") or [])[:8]:
        v = str(e.get("value") or "").strip()
        if not v:
            continue
        lbl = e.get("label") or "Email"
        e_lines.append(f'<a href="mailto:{esc(v)}">{esc(v)}</a> <span class="klbl">{esc(lbl)}</span>')
    email_cell = "<br>".join(e_lines) or "—"
    p_lines = []
    for p in (c.get("phones") or [])[:8]:
        v = str(p.get("value") or "").strip()
        if not v:
            continue
        lbl = p.get("label") or "Phone"
        p_lines.append(f'<a href="{esc(tel_href(v))}">{esc(v)}</a> <span class="klbl">{esc(lbl)}</span>')
    phone_cell = "<br>".join(p_lines) or "—"
    rows = (
        f'<tr><th>Website</th><td>{web_cell}</td></tr>'
        f'<tr><th>Email</th><td>{email_cell}</td></tr>'
        f'<tr><th>Support numbers</th><td>{phone_cell}</td></tr>'
    )
    status = c.get("status") or ""
    fetched = c.get("fetched_at") or ""
    parts = []
    if not c:
        parts.append("This domain is not yet linked to an active bank in the master register, so no bank contact details are recorded.")
    elif status in CONTACT_STATUS_NOTE:
        parts.append(esc(CONTACT_STATUS_NOTE[status]))
    elif fetched:
        parts.append(f"Contact details as published on the bank's own website (fetched {esc(fetched)}).")
    sources = c.get("sources") or []
    if sources:
        src = sources[0]
        parts.append(f'Source: <a href="{esc(src)}" target="_blank" rel="noopener">{esc(src)}</a>')
    note = f'<p class="knote">{" · ".join(parts)}</p>' if parts else ""
    return rows, note


def _fact_value(field, value):
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) or "—"
    if field == "ownership":
        return str(value or "").replace("-", " ").capitalize()
    return str(value if value not in (None, "") else "—")


def profile_block(bf, bank_id):
    """Reviewed bank-profile facts: shown once on the bank's page."""
    rec = ((bf.get("banks") or {}).get(bank_id) or {})
    facts = rec.get("facts") or {}
    if not facts:
        return ""
    defs = bf.get("fields") or {}
    rows = []
    for field, meta in defs.items():
        fact = facts.get(field)
        if not fact:
            continue
        val = esc(_fact_value(field, fact.get("value")))
        basis = fact.get("basis") or ""
        badge = "Independently confirmed" if basis == "independently-confirmed" else "Official source checked"
        meta_bits = [esc(badge)]
        if fact.get("as_of"):
            meta_bits.append("as of " + esc(str(fact["as_of"])))
        if fact.get("stale"):
            meta_bits.append("review due")
        links = []
        seen = set()
        for src in (fact.get("sources") or [])[:3]:
            url = src.get("url") or ""
            if not url or url in seen:
                continue
            seen.add(url)
            label = src.get("publisher") or src.get("title") or "source"
            links.append(f'<a href="{esc(url)}" target="_blank" rel="noopener">{esc(label)} ↗</a>')
        src_html = f'<div class="knote">Source: {" · ".join(links)}</div>' if links else ""
        rows.append(
            f'<tr><th>{esc(meta.get("label") or field)}</th><td><span class="kval">{val}</span> '
            f'<span class="klbl">{esc(" · ".join(meta_bits))}</span>{src_html}</td></tr>'
        )
    if not rows:
        return ""
    note = (
        '<p class="knote">Bank-level facts checked by a Scout, two blind Verifiers and a Reviewer. '
        '“Independently confirmed” means at least one verifier reproduced the claim from its own fetched source; '
        '“Official source checked” is a weaker label for a directly inspected primary register. '
        'Held or conflicting claims are not shown.</p>'
    )
    return (
        '  <section class="kcard kprofile">\n'
        '    <h2>Bank profile</h2>\n'
        f'    <table class="kfacts">{"".join(rows)}</table>\n'
        f'    {note}\n'
        '  </section>\n'
    )


def kpi_grid(pairs):
    cells = "".join(
        f'<div class="kpi"><span class="n">{v}</span><span class="l">{esc(k)}</span></div>'
        for k, v in pairs
    )
    return f'<div class="kgrid">{cells}</div>'


def facts_table(rows):
    return '<table class="kfacts">' + "".join(
        f'<tr><th>{esc(k)}</th><td>{esc(v) if v not in (None, "") else "—"}</td></tr>'
        for k, v in rows
    ) + '</table>'


def glossary_html():
    items = ''.join(f'<li><b>{esc(k)}</b> — {esc(v)}</li>' for k, v in PILL_TIPS)
    return (
        f'<details class="kgloss"><summary>What do these checks mean? (?)</summary><ul>{items}</ul></details>\n'
        '    <p class="knote">Probes are read-only DNS/HTTP checks. Grade is the web-header grade '
        '(HSTS/CSP/XFO/XCTO/Referrer-Policy/Permissions-Policy).</p>'
    )


def timeline_html(rec):
    timeline = []
    if rec.get("created"):
        timeline.append(("Birth certificate (WHOIS created)", rec["created"]))
    if rec.get("first"):
        timeline.append(("First seen in corpus", rec["first"]))
    if rec.get("ourfirst"):
        timeline.append(("First live in our probe ledger", rec["ourfirst"]))
    if rec.get("dl"):
        timeline.append(("Dead hosts", str(rec["dl"])))
    items = "".join(
        f'<li><span class="tldate">{esc(dt)}</span><span>{esc(lbl)}</span></li>'
        for lbl, dt in timeline
    )
    return f'<ul class="ktimeline">{items or "<li>No dates recorded</li>"}</ul>'


def estate_table_html(d, hs, web):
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
        more = f'<p class="knote">+ {len(hs) - 50} more hosts — <a href="../explore.html?tab=census&amp;view=hosts&amp;q={esc(d)}">browse all in the census</a></p>'
    return (
        f'    <div class="ktable-wrap" tabindex="0" role="region" aria-label="Hosts of {esc(d)}">\n'
        '      <table class="khosts">\n'
        '        <thead><tr><th>Host</th><th>Status</th><th>First seen</th><th>Grade</th><th>Title</th></tr></thead>\n'
        f'        <tbody>{"".join(hrows) or "<tr><td colspan=\"5\">No hosts recorded</td></tr>"}</tbody>\n'
        '      </table>\n'
        '    </div>\n'
        '    <p class="table-hint">Swipe the table sideways for more columns →</p>\n'
        f'    {more}'
    )


def apex_view(d, rec, ctx):
    web = ctx["web"] or {}
    wb_apex = web.get(d) or {}
    wb_www = web.get("www." + d) or {}
    wb = wb_apex if (wb_apex.get("s") is not None) else wb_www
    grade = GRADE_LETTER(wb.get("g", 0)) if (wb and wb.get("s") is not None) else ""
    return {
        "d": d,
        "rec": rec,
        "wb": wb,
        "grade": grade,
        "dn": (ctx["dnssec"] or {}).get(d) or {},
        "dm": (ctx["dmarc"] or {}).get(d) or {},
        "sp": (ctx["spf"] or {}).get(d) or {},
        "dk": (ctx["dkim"] or {}).get(d) or {},
        "ml": (ctx["mail"] or {}).get(d) or {},
        "ca": (ctx["caa"] or {}).get(d) or {},
        "ip": (ctx["ipv6"] or {}).get(d) or {},
        "nsv": ((ctx["ns"] or {}).get(d) or {}).get("ns") or [],
        "st": (ctx["sectxt"] or {}).get(d) or {},
    }


def pills_html(view):
    dn, dm, sp, dk = view["dn"], view["dm"], view["sp"], view["dk"]
    ml, ca, ip, st, wb = view["ml"], view["ca"], view["ip"], view["st"], view["wb"]
    dkim_sel = dk.get("selectors") or (list((dk.get("records") or {}).keys()))
    ps = [
        pill("DNSSEC signed", dn.get("state") == "signed"),
        pill("DMARC " + (dm.get("policy") or "missing"), dm.get("policy") in ("reject", "quarantine")),
        pill("SPF strict", sp.get("qualifier") == "-"),
        pill("DKIM", bool(dkim_sel)),
        pill("MTA-STS", bool(ml.get("mta_sts"))),
        pill("DANE", bool(ml.get("dane"))),
        pill("BIMI", bool(ml.get("bimi"))),
        pill("CAA", bool(ca.get("records"))),
        pill("IPv6 apex", bool(ip.get("apex"))),
        pill("security.txt", bool(st.get("found"))),
        pill("HTTPS responses", True if (wb and wb.get("s") is not None) else None),
    ]
    return "".join(ps)


def apex_kpis(view):
    rec = view["rec"]
    return [
        ("hosts", fmtint(rec.get("h", 0))),
        ("alive", fmtint(rec.get("a", 0))),
        ("silent", fmtint(rec.get("s", 0))),
        ("dead", fmtint(rec.get("dl", 0))),
        ("HTTPS hosts", fmtint(rec.get("ht", 0))),
        ("web grade", view["grade"] or "—"),
    ]


def apex_facts_rows(rec, nsv):
    return [
        ("Registrant", rec.get("regr") or "—"),
        ("Born (WHOIS created)", rec.get("created") or "—"),
        ("First seen", rec.get("first") or "—"),
        ("Our first probe", rec.get("ourfirst") or "—"),
        ("Registered", yn(rec.get("reg"))),
        ("Delegated", yn(rec.get("del"))),
        ("DNSSEC signed (WHOIS)", yn(rec.get("sig"))),
        ("Nameservers", ", ".join(nsv[:4]) if nsv else f"{rec.get('nsc', 0)} known"),
        ("In-zone NS", yn(rec.get("inz"))),
    ]


def _sweep_sentence(bank_id, ctx):
    sw = ((ctx["sweep"] or {}).get("banks") or {}).get(bank_id)
    if sw:
        return (
            f"deep public-record sweep completed {esc(sw.get('swept', ''))} "
            f"({esc(str(sw.get('searches', '?')))} search rounds)"
        )
    return "not yet deep-swept"


def incidents_card_html(recs, status_html, full_link_html, inc_classes):
    if not recs:
        return (
            '  <section class="kcard kincidents-card">\n'
            '    <h2>Cyber incidents (0)</h2>\n'
            '    <p class="knote">No cyber incidents recorded against this bank in the public record '
            f'({status_html}). Absence of an entry is not proof of safety. '
            f'{full_link_html}<a href="incidents/timeline.html">All incidents timeline →</a></p>\n'
            '  </section>\n'
        )
    inc_classes = inc_classes or {}
    rows = "".join(
        f'<li><span class="tldate">{esc(r.get("date_label") or r.get("date", ""))}</span>'
        f'<span>{esc(r.get("title", ""))} <span class="kp {inc_classes.get(r.get("status"), "warn")}">'
        f'{esc(r.get("status_label") or r.get("status", ""))} · {esc(r.get("level", ""))}</span></span></li>'
        for r in recs
    )
    return (
        '  <section class="kcard kincidents-card">\n'
        f'    <h2>Cyber incidents ({len(recs)})</h2>\n'
        f'    <ul class="ktimeline">{rows}</ul>\n'
        '    <p class="knote">A leak-site listing is never proof of a breach — every row carries our claim status '
        '(bank-confirmed / verified by our bench / under verification / unverified claim). '
        f'{full_link_html}<a href="incidents/timeline.html">All incidents timeline →</a></p>\n'
        '  </section>\n'
    )


def bank_incident_records(bank_id, apexes, ctx):
    inc_recs = ctx["inc_recs"] or {}
    ids = []
    seen = set()

    def add(i):
        if i in inc_recs and i not in seen:
            seen.add(i)
            ids.append(i)

    for i in (ctx["inc_by_bank"] or {}).get(bank_id) or []:
        add(i)
    for a in apexes:
        for i in (ctx["inc_by_apex"] or {}).get(a) or []:
            add(i)
    recs = [inc_recs[i] for i in ids]
    recs.sort(key=lambda r: (r.get("date") or "", r.get("id") or ""), reverse=True)
    return recs


def bank_incidents_html(bank_id, apexes, recs, ctx):
    if not recs:
        full = ""
        if apexes:
            full = f'<a href="incidents/{esc(apexes[0])}.html">Full incident page →</a> · '
        return incidents_card_html([], _sweep_sentence(bank_id, ctx), full, ctx["inc_classes"])
    link_apexes = []
    for r in recs:
        for a in r.get("apexes") or []:
            if a and a not in link_apexes:
                link_apexes.append(a)
    if not link_apexes:
        link_apexes = apexes[:1]
    if len(link_apexes) == 1:
        full = f'<a href="incidents/{esc(link_apexes[0])}.html">Full incident page →</a> · '
    elif link_apexes:
        full = "Full incident pages: " + " · ".join(
            f'<a href="incidents/{esc(a)}.html">{esc(a)} →</a>' for a in link_apexes[:4]
        ) + " · "
    else:
        full = ""
    return incidents_card_html(recs, "", full, ctx["inc_classes"])


def other_incidents_html(d, ctx):
    inc_recs = ctx["inc_recs"] or {}
    ids = (ctx["inc_by_apex"] or {}).get(d) or []
    recs = [inc_recs[i] for i in ids if i in inc_recs]
    full = f'<a href="incidents/{esc(d)}.html">Full incident page →</a> · '
    return incidents_card_html(recs, "not yet deep-swept", full, ctx["inc_classes"])


def legal_rows(l) -> tuple[str, str]:
    """Standard Legal & listing block: CIN, GSTIN, Listing (ticker + filings links)."""
    l = l if isinstance(l, dict) else {}
    cin = l.get("cin") or {}
    cstat = cin.get("status") or ""
    if cstat == "found":
        ccell = f'<span class="kval">{esc(cin.get("value") or "")}</span>'
        if cin.get("source_url"):
            ccell += f' <a class="klbl" href="{esc(cin["source_url"])}" target="_blank" rel="noopener">source ↗</a>'
        if cin.get("note"):
            ccell += f'<div class="knote">{esc(cin["note"])}</div>'
    elif cstat == "not_applicable":
        ccell = '<span class="klbl">Not applicable</span>'
        if cin.get("source_url"):
            ccell += f' <a class="klbl" href="{esc(cin["source_url"])}" target="_blank" rel="noopener">source ↗</a>'
        if cin.get("note"):
            ccell += f'<div class="knote">{esc(cin["note"])}</div>'
    elif cstat == "not_found":
        ccell = '<span class="klbl">Not found</span>'
        if cin.get("note"):
            ccell += f'<div class="knote">{esc(cin["note"])}</div>'
    else:
        ccell = "—"

    gst = l.get("gstin") or {}
    vals = gst.get("values") or []
    gstat = gst.get("status") or ""
    if gstat == "found":
        rep = gst.get("representative") or (vals[0].get("value", "") if vals else "")
        gcount = int(gst.get("count") or len(vals))
        gcell = f'<span class="kval">{esc(rep)}</span><div class="kmeta">{esc(str(gcount))} GSTIN{"s" if gcount != 1 else ""} on record'
        if gst.get("state_count"):
            gcell += f' · {esc(str(gst["state_count"]))} states'
        gcell += "</div>"
        if len(vals) > 1:
            items = "".join(
                f'<li><code>{esc(v.get("value", ""))}</code> <span class="klbl">{esc(v.get("state", ""))}</span>'
                + (f' · {esc(v.get("registered_name", ""))}' if v.get("registered_name") else "")
                + "</li>"
                for v in vals
            )
            gcell += f'<details class="kgst-details"><summary>All {len(vals)} GSTINs</summary><ul class="kgst-list">{items}</ul></details>'
        elif len(vals) == 1:
            v = vals[0]
            gcell += f'<div class="knote">{esc(v.get("state", ""))}' + (f' · {esc(v.get("registered_name", ""))}' if v.get("registered_name") else "") + "</div>"
        if gst.get("note"):
            gcell += f'<div class="knote">{esc(gst["note"])}</div>'
        if gst.get("source_url"):
            gcell += f'<div class="knote"><a href="{esc(gst["source_url"])}" target="_blank" rel="noopener">GSTIN directory source ↗</a></div>'
    elif gstat == "ambiguous":
        gcell = '<span class="klbl">Ambiguous</span>'
        if gst.get("note"):
            gcell += f'<div class="knote">{esc(gst["note"])}</div>'
    elif gstat == "not_found":
        gcell = '<span class="klbl">Not found</span>'
        if gst.get("note"):
            gcell += f'<div class="knote">{esc(gst["note"])}</div>'
    else:
        gcell = "—"

    if l.get("listed") and l.get("listing"):
        li = l["listing"] or {}
        links = li.get("links") or {}
        lcell = f'<div class="kval">NSE: <b>{esc(li.get("nse_symbol") or "")}</b> · BSE: <b>{esc(li.get("bse_code") or "")}</b>'
        if li.get("isin"):
            lcell += f' · ISIN: {esc(li["isin"])}'
        lcell += "</div>"
        if li.get("listing_date"):
            lcell += f'<div class="knote">Listed {esc(li["listing_date"])}</div>'
        link_items = [
            ("NSE quote", links.get("nse_company")),
            ("NSE announcements", links.get("nse_announcements")),
            ("NSE annual reports", links.get("nse_annual_reports")),
            ("BSE announcements", links.get("bse_announcements")),
            ("SEBI filings", links.get("sebi_filings")),
            ("SEBI corporate filings", links.get("sebi_corporate_filings")),
            ("SEBI SCORES", links.get("sebi_scores")),
        ]
        links_html = " · ".join(
            f'<a href="{esc(u)}" target="_blank" rel="noopener">{esc(lbl)}</a>'
            for lbl, u in link_items if u
        )
        if links_html:
            lcell += f'<div class="kfilings">{links_html}</div>'
    else:
        lcell = '<span class="klbl">Not listed on NSE/BSE (equity)</span>'

    rows = (
        f'<tr><th>CIN</th><td>{ccell}</td></tr>'
        f'<tr><th>GSTIN</th><td>{gcell}</td></tr>'
        f'<tr><th>Listing</th><td>{lcell}</td></tr>'
    )
    note = (
        '<p class="knote">CIN from official annual reports, bank disclosures or MCA-derived '
        'records. GSTINs from the public GSTIN directory (name/PAN search), filtered against '
        "the bank's legal name. Listing details matched to the official NSE equity list and "
        "BSE scrip codes. Missing values are shown with their status, not guessed.</p>"
    )
    return rows, note


def _uniq(values):
    out = []
    for v in values:
        if v and v not in out:
            out.append(v)
    return out


def merged_ifsc_states(apexes, lb, ifsc_states):
    counts = {}

    def add_rows(rows):
        for x in rows or []:
            if not isinstance(x, (list, tuple)) or len(x) < 2:
                continue
            try:
                n = int(x[1])
            except (TypeError, ValueError):
                continue
            state = str(x[0])
            counts[state] = max(counts.get(state, 0), n)

    apex_states = (ifsc_states or {}).get("apex_states") or {}
    for a in apexes:
        add_rows(apex_states.get(a))
    if not counts:
        for ap in (lb or {}).get("apexes") or []:
            add_rows(ap.get("states"))
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return ", ".join(f"{esc(s)} ({n})" for s, n in ordered[:8])


def bank_facts_rows(mb, lb, recs, apexes, ctx):
    bid = mb.get("id") or lb.get("id") or ""
    name = mb.get("name") or lb.get("name") or bid
    category = mb.get("category_label") or mb.get("category") or lb.get("cat") or ""
    rbi = bool(mb.get("rbi_listed")) if "rbi_listed" in (mb or {}) else bool(lb.get("rbi"))
    tk = (ctx["tickers"] or {}).get(bid)
    if not tk and lb.get("ticker"):
        tk = {"symbol": lb.get("ticker"), "isin": lb.get("isin") or ""}
    stock = f"NSE: {tk.get('symbol')} · ISIN {tk.get('isin', '')}" if tk else "Not listed on NSE"

    codes = _uniq(list(mb.get("ifsc_codes") or lb.get("ifsc") or []) + [r.get("ic") for r in recs])
    ifsc_dir = ctx.get("ifsc_dir") or {}
    meta = ifsc_dir.get(codes[0]) if codes and isinstance(ifsc_dir.get(codes[0]), dict) else {}
    banks = _uniq([r.get("ifn") for r in recs]) or ([meta.get("name")] if meta.get("name") else [])
    types = _uniq([r.get("ift") for r in recs]) or ([meta.get("type")] if meta.get("type") else [])
    branches = mb.get("ifsc_branches") or lb.get("branches") or 0
    if not branches:
        branches = next((r.get("ifb") for r in recs if r.get("ifb")), 0) or meta.get("branches") or 0
    sample = next((r.get("ifs") for r in recs if r.get("ifs")), "") or meta.get("sample") or ""
    states = merged_ifsc_states(apexes, lb, ctx.get("ifsc_states") or {})
    webs = [w for w in (lb.get("web") or mb.get("websites") or []) if w]
    web_str = " · ".join(str(w) for w in webs) or "—"

    return [
        ("Active-bank master", name),
        ("Bank id", bid),
        ("Category", category or "—"),
        ("RBI listed", yn(rbi) if rbi is not None else "—"),
        ("Stock listing", stock),
        ("IFSC code(s)", ", ".join(codes) or "—"),
        ("IFSC bank", ", ".join(banks) or "—"),
        ("IFSC type", ", ".join(types) or "—"),
        ("IFSC branches", fmtint(branches) if branches else "—"),
        ("Sample IFSC", sample or "—"),
        ("IFSC states", states or "—"),
        ("Website(s)", web_str),
        ("Primary apex", apexes[0] if apexes else "—"),
        ("Apex count", str(len(apexes))),
    ]


def apex_section_html(apex, bank_id, view, hs, other_owners, ctx):
    rec = view["rec"]
    sub_parts = []
    if rec.get("regr"):
        sub_parts.append(esc(rec["regr"]))
    if rec.get("ic"):
        sub_parts.append("IFSC " + esc(rec["ic"]))
    if rec.get("ifn"):
        sub_parts.append("IFSC bank " + esc(rec["ifn"]))
    for o in other_owners:
        oid = o.get("id") or ""
        oname = o.get("name") or oid
        if oid and oid != bank_id:
            sub_parts.append(
                f'Also listed under <a href="{esc(oid)}.html#apex-{esc(apex)}">{esc(oname)}</a>'
            )
    sub = " · ".join(sub_parts) or "—"
    return (
        f'  <section class="kcard kdomain" id="apex-{esc(apex)}">\n'
        f'    <h2><span class="mono">{esc(apex)}</span> '
        f'<a class="kapexlink" href="#apex-{esc(apex)}" aria-label="Permalink to {esc(apex)}">#</a></h2>\n'
        f'    <p class="ksub" style="margin-bottom:12px">{sub}</p>\n'
        f'    {kpi_grid(apex_kpis(view))}\n'
        '    <h3>Trust signals</h3>\n'
        f'    <div class="kpills">{pills_html(view)}</div>\n'
        '    <h3>Domain facts</h3>\n'
        f'    {facts_table(apex_facts_rows(rec, view["nsv"]))}\n'
        '    <h3>Life record</h3>\n'
        f'    {timeline_html(rec)}\n'
        f'    <h3>Estate ({len(hs)} hosts)</h3>\n'
        f'{estate_table_html(apex, hs, ctx["web"] or {})}\n'
        '  </section>\n'
    )


def build_bank_page(mb, lb, apex_owners, ctx):
    bid = mb.get("id") or lb.get("id") or ""
    name = mb.get("name") or lb.get("name") or bid
    category = mb.get("category_label") or mb.get("category") or lb.get("cat") or ""
    rbi = bool(mb.get("rbi_listed")) if "rbi_listed" in (mb or {}) else bool(lb.get("rbi"))
    tk = (ctx["tickers"] or {}).get(bid)
    if not tk and lb.get("ticker"):
        tk = {"symbol": lb.get("ticker"), "isin": lb.get("isin") or ""}
    apexes = [a.get("d") for a in (lb.get("apexes") or []) if a.get("d")]
    lb_apex_map = {a.get("d"): a for a in (lb.get("apexes") or []) if a.get("d")}
    recs = []
    for d in apexes:
        rec = (ctx["banks_by_d"] or {}).get(d) or lb_apex_map.get(d) or {}
        recs.append(rec)

    ifsc_codes = _uniq(list(mb.get("ifsc_codes") or lb.get("ifsc") or []) + [r.get("ic") for r in recs])
    sub_parts = []
    if category:
        sub_parts.append(esc(category))
    if rbi:
        sub_parts.append("RBI-listed")
    if tk:
        sub_parts.append("NSE: " + esc(tk.get("symbol", "")))
    if ifsc_codes:
        sub_parts.append("IFSC " + esc(", ".join(ifsc_codes)))
    sub = " · ".join(sub_parts)

    totals = {
        "h": sum(int(r.get("h") or 0) for r in recs),
        "a": sum(int(r.get("a") or 0) for r in recs),
        "s": sum(int(r.get("s") or 0) for r in recs),
        "dl": sum(int(r.get("dl") or 0) for r in recs),
        "ht": sum(int(r.get("ht") or 0) for r in recs),
    }
    kpi_pairs = [
        ("domains", str(len(apexes))),
        ("hosts", fmtint(totals["h"])),
        ("alive", fmtint(totals["a"])),
        ("silent", fmtint(totals["s"])),
        ("dead", fmtint(totals["dl"])),
        ("HTTPS hosts", fmtint(totals["ht"])),
    ]

    title = f"{name} — Bank Kundli · bank.in Birth & Death Registry"
    desc = (
        f"{name}: {len(apexes)} .bank.in domain{'s' if len(apexes) != 1 else ''}, "
        f"{fmtint(totals['h'])} hosts ({fmtint(totals['a'])} alive, "
        f"{fmtint(totals['s'])} silent, {fmtint(totals['dl'])} dead)."
        + (f" IFSC {', '.join(ifsc_codes)}." if ifsc_codes else "")
    )
    canonical = f"{BASE}/bank/{bid}.html"
    ld = {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": f"{name} — Bank Kundli",
        "url": canonical,
        "isPartOf": {"@type": "WebSite", "name": "bank.in Birth & Death Registry", "url": BASE + "/"},
        "about": {"@type": "Organization", "name": name},
    }
    extra_head = (
        f'<link rel="canonical" href="{esc(canonical)}">\n'
        f'<meta property="og:title" content="{esc(name)} — Bank Kundli">\n'
        f'<meta property="og:description" content="{esc(desc)}">\n'
        f'<meta property="og:url" content="{esc(canonical)}">\n'
        '<meta property="og:type" content="website">\n'
        '<meta name="robots" content="index,follow">'
    )

    contact = (ctx["contacts"] or {}).get(bid) or {}
    contact_facts_html, contact_note_html = contact_rows(contact)
    legal_facts_html, legal_note_html = legal_rows((ctx["legals"] or {}).get(bid) or {})
    profile_html = profile_block(ctx["bank_facts"] or {}, bid)
    recs_inc = bank_incident_records(bid, apexes, ctx)
    inc_html = bank_incidents_html(bid, apexes, recs_inc, ctx)
    facts_html = facts_table(bank_facts_rows(mb, lb, recs, apexes, ctx))

    callout = ""
    if not apexes:
        callout = (
            '  <section class="kcard kempty">\n'
            '    <h2>No .bank.in apex yet</h2>\n'
            '    <p class="knote">No .bank.in apex is assigned in the active-bank master yet. '
            'The estate is empty. If this bank operates a .bank.in domain, bind it in the '
            '<a href="../review.html">active-bank master review</a>.</p>\n'
            '  </section>\n'
        )

    domains_html = []
    for d, rec in zip(apexes, recs):
        view = apex_view(d, rec, ctx)
        owners = apex_owners.get(d) or [lb]
        domains_html.append(
            apex_section_html(d, bid, view, ctx["hosts_by_apex"].get(d, []), owners, ctx)
        )
    glossary_card = ""
    if apexes:
        glossary_card = (
            '  <section class="kcard">\n'
            '    <h2>Trust signals</h2>\n'
            f'    {glossary_html()}\n'
            '  </section>\n'
        )

    body = (
        '  <p class="kicker">Bank Kundli</p>\n'
        f'  <h1>{esc(name)}</h1>\n'
        f'  <p class="ksub">{sub or "—"}</p>\n'
        f'  {kpi_grid(kpi_pairs)}\n'
        f'{profile_html}'
        '  <section class="kcard kcontact">\n'
        '    <h2>Contact</h2>\n'
        f'    <table class="kfacts">{contact_facts_html}</table>\n'
        f'    {contact_note_html}\n'
        '  </section>\n'
        '  <section class="kcard klegal">\n'
        '    <h2>Legal &amp; listing</h2>\n'
        f'    <table class="kfacts">{legal_facts_html}</table>\n'
        f'    {legal_note_html}\n'
        '  </section>\n'
        f'{inc_html}'
        f'{callout}'
        '  <section class="kcard">\n'
        '    <h2>Bank facts</h2>\n'
        f'    {facts_html}\n'
        '  </section>\n'
        f'{"".join(domains_html)}'
        f'{glossary_card}'
        '  <p class="kfoot">Cookieless analytics: GoatCounter (self-hosted by CashlessConsumer) counts aggregate page visits only — no cookies, IP addresses, user agents or individual pageviews. No advertising or cross-site trackers.</p>'
    )

    page = theme.document(
        title,
        desc,
        prefix="../",
        active="bank",
        crumbs=[("Bankregistry", ""), ("Bank Kundli", "bank/"), (name, None)],
        snapshot=ctx["snapshot"],
        extra_css=("kundli.css",),
        extra_head=extra_head,
        jsonld=ld,
        body=body,
        main_class="kwrap",
    )
    return page.replace("</body>", GOAT + "\n</body>")


def build_other_page(o, ctx):
    d = o.get("d") or ""
    rec = (ctx["banks_by_d"] or {}).get(d) or o
    view = apex_view(d, rec, ctx)
    name = rec.get("ifn") or rec.get("regr") or ""
    cat = rec.get("ift") or o.get("cat") or ""
    ifsc = rec.get("ic") or ""
    title = f"{d} — Bank Kundli · bank.in Birth & Death Registry"
    desc = (
        f"{d}: {rec.get('h', 0)} hosts ({rec.get('a', 0)} alive, {rec.get('s', 0)} silent, "
        f"{rec.get('dl', 0)} dead). DNSSEC {view['dn'].get('state', 'unknown')}; "
        f"DMARC {view['dm'].get('policy', 'none') or 'none'}; IFSC {ifsc or '—'}."
    )
    if name:
        desc = f"{name} ({d}): " + desc

    canonical = f"{BASE}/bank/{d}.html"
    ld = {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": f"{name or d} — Bank Kundli",
        "url": canonical,
        "isPartOf": {"@type": "WebSite", "name": "bank.in Birth & Death Registry", "url": BASE + "/"},
        "about": {"@type": "Organization", "name": name or d},
    }
    extra_head = (
        f'<link rel="canonical" href="{esc(canonical)}">\n'
        f'<meta property="og:title" content="{esc(d)} — Bank Kundli">\n'
        f'<meta property="og:description" content="{esc(desc)}">\n'
        f'<meta property="og:url" content="{esc(canonical)}">\n'
        '<meta property="og:type" content="website">\n'
        '<meta name="robots" content="index,follow">'
    )

    state_list = ((ctx["ifsc_states"] or {}).get("apex_states") or {}).get(d) or []
    st_html = ", ".join(f"{esc(x[0])} ({x[1]})" for x in state_list[:8]) if state_list else ""
    nsv = view["nsv"]
    facts = apex_facts_rows(rec, nsv) + [
        ("IFSC code", ifsc or "—"),
        ("IFSC bank", rec.get("ifn") or "—"),
        ("IFSC type", rec.get("ift") or "—"),
        ("IFSC branches", fmtint(rec.get("ifb") or 0) if rec.get("ifb") else "—"),
        ("Sample IFSC", rec.get("ifs") or "—"),
        ("IFSC states", st_html or "—"),
        ("Active-bank master", "—"),
        ("Category", "—"),
        ("RBI listed", "—"),
        ("Stock listing", "—"),
    ]
    sub = f'{esc(name or "—")}{(" · " + esc(cat)) if cat else ""}{(" · IFSC " + esc(ifsc)) if ifsc else ""}'
    hs = ctx["hosts_by_apex"].get(d, [])

    body = (
        '  <p class="kicker">Bank Kundli · Unmatched .bank.in domain</p>\n'
        f'  <h1>{esc(d)}</h1>\n'
        f'  <p class="ksub">{sub}</p>\n'
        f'  {kpi_grid(apex_kpis(view))}\n'
        '  <section class="kcard">\n'
        '    <h2>Trust signals</h2>\n'
        f'    <div class="kpills">{pills_html(view)}</div>\n'
        f'    {glossary_html()}\n'
        '  </section>\n'
        '  <section class="kcard">\n'
        '    <h2>Facts</h2>\n'
        f'    {facts_table(facts)}\n'
        '  </section>\n'
        '  <section class="kcard">\n'
        '    <h2>Life record</h2>\n'
        f'    {timeline_html(rec)}\n'
        '  </section>\n'
        f'{other_incidents_html(d, ctx)}'
        '  <section class="kcard">\n'
        f'    <h2>Estate ({len(hs)} hosts)</h2>\n'
        f'{estate_table_html(d, hs, ctx["web"] or {})}\n'
        '  </section>\n'
        '  <p class="kfoot">Cookieless analytics: GoatCounter (self-hosted by CashlessConsumer) counts aggregate page visits only — no cookies, IP addresses, user agents or individual pageviews. No advertising or cross-site trackers.</p>'
    )
    page = theme.document(
        title,
        desc,
        prefix="../",
        active="bank",
        crumbs=[("Bankregistry", ""), ("Bank Kundli", "bank/"), (d, None)],
        snapshot=ctx["snapshot"],
        extra_css=("kundli.css",),
        extra_head=extra_head,
        jsonld=ld,
        body=body,
        main_class="kwrap",
    )
    return page.replace("</body>", GOAT + "\n</body>")


def build_redirect_stub(apex, owner):
    bid = owner.get("id") or ""
    href = f"{bid}.html#apex-{apex}"
    name = owner.get("name") or bid
    canonical = f"{BASE}/bank/{bid}.html"
    return (
        '<!DOCTYPE html>\n'
        '<html lang="en">\n'
        '<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
        f'<title>Moved: {esc(apex)} — Bank Kundli</title>\n'
        '<meta name="robots" content="noindex,follow">\n'
        f'<link rel="canonical" href="{esc(canonical)}">\n'
        f'<meta http-equiv="refresh" content="0; url={esc(href)}">\n'
        '</head>\n'
        '<body>\n'
        f'<p>The Bank Kundli moved to <a href="{esc(href)}">{esc(name)}</a>.</p>\n'
        f'<script>location.replace({json.dumps(href)});</script>\n'
        '</body>\n'
        '</html>\n'
    )


def stub_owner(owners):
    return sorted(
        owners,
        key=lambda lb: (
            "subsidiary" in (str(lb.get("id", "")) + " " + str(lb.get("name", ""))).lower(),
            lb.get("id") or "",
        ),
    )[0]


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate Bank Kundli pages (one per bank).")
    ap.add_argument(
        "--bank-id", action="append", default=[],
        help="only rebuild bank/<bank-id>.html for this master bank id (repeatable); skips the index",
    )
    args = ap.parse_args()
    only_ids = set(args.bank_id)

    banks_list = load("banks.json", [])
    banks_by_d = {b.get("d"): b for b in banks_list if b.get("d")}
    hosts = load("hosts.json", [])
    stats = load("stats.json", {})
    snapshot = stats.get("snapshot", "")

    master = load("../master/active-banks.json", {})
    lookup = load("lookup.json", {})
    master_banks = master.get("banks") or [] if isinstance(master, dict) else []
    lookup_banks = lookup.get("banks") or [] if isinstance(lookup, dict) else []
    master_ids = {b.get("id") for b in master_banks if b.get("id")}
    lookup_ids = {b.get("id") for b in lookup_banks if b.get("id")}
    if master_ids != lookup_ids:
        print(
            "build_kundli: bank id sets differ between master/active-banks.json and data/lookup.json "
            f"(master-only: {sorted(master_ids - lookup_ids)}; lookup-only: {sorted(lookup_ids - master_ids)})",
            file=sys.stderr,
        )
        return 1
    lookup_by_id = {b.get("id"): b for b in lookup_banks}

    apex_owners = {}
    for lb in lookup_banks:
        for a in lb.get("apexes") or []:
            d = a.get("d")
            if d:
                apex_owners.setdefault(d, []).append(lb)

    contacts = (load("contacts.json", {}) or {}).get("banks", {}) or {}
    incidents = load("incidents.json", {}) or {}
    inc_recs = incidents.get("incidents", {}) or {}
    inc_by_apex = incidents.get("by_apex", {}) or {}
    inc_by_bank = incidents.get("by_bank", {}) or {}
    inc_classes = incidents.get("status_classes", {}) or {}
    sweep = load("sweep-state.json", {}) or {}
    tickers = (load("tickers.json", {}) or {}).get("tickers", {}) or {}
    legals = (load("legal.json", {}) or {}).get("banks", {}) or {}
    bank_facts = load("bank-facts.json", {}) or {}
    ifsc_states = load("ifsc_states.json", {}) or {}
    ifsc_dir = load("ifsc_dir.json", {}) or {}

    by_apex = {}
    for h in hosts:
        by_apex.setdefault(h.get("a", ""), []).append(h)

    ctx = {
        "banks_by_d": banks_by_d,
        "hosts_by_apex": by_apex,
        "dnssec": probe("dnssec"),
        "dmarc": probe("dmarc"),
        "spf": probe("spf"),
        "dkim": probe("dkim"),
        "mail": probe("mail"),
        "caa": probe("caa"),
        "ipv6": probe("ipv6"),
        "ns": probe("ns"),
        "sectxt": probe("securitytxt"),
        "web": probe("web"),
        "ifsc_states": ifsc_states,
        "ifsc_dir": ifsc_dir,
        "contacts": contacts,
        "inc_recs": inc_recs,
        "inc_by_apex": inc_by_apex,
        "inc_by_bank": inc_by_bank,
        "inc_classes": inc_classes,
        "sweep": sweep,
        "tickers": tickers,
        "legals": legals,
        "bank_facts": bank_facts,
        "snapshot": snapshot,
    }

    OUT.mkdir(exist_ok=True)
    if only_ids:
        unknown = sorted(only_ids - master_ids)
        if unknown:
            print(f"build_kundli: unknown bank id(s): {', '.join(unknown)}", file=sys.stderr)

    written_bank = 0
    written_other = 0
    written_stub = 0

    for mb in master_banks:
        bid = mb.get("id")
        if not bid or (only_ids and bid not in only_ids):
            continue
        lb = lookup_by_id.get(bid) or {}
        page = build_bank_page(mb, lb, apex_owners, ctx)
        (OUT / f"{bid}.html").write_text(page)
        written_bank += 1
        if only_ids:
            for a in lb.get("apexes") or []:
                d = a.get("d")
                if not d:
                    continue
                stub_path = OUT / f"{d}.html"
                if not stub_path.exists():
                    owners = apex_owners.get(d) or [lb]
                    stub_path.write_text(build_redirect_stub(d, stub_owner(owners)))
                    written_stub += 1

    if not only_ids:
        for d, owners in sorted(apex_owners.items()):
            (OUT / f"{d}.html").write_text(build_redirect_stub(d, stub_owner(owners)))
            written_stub += 1
        others = [o for o in (lookup.get("others") or []) if o.get("d")]
        for o in others:
            (OUT / f"{o['d']}.html").write_text(build_other_page(o, ctx))
            written_other += 1
        expected = {"index.html"}
        expected.update(f"{b.get('id')}.html" for b in master_banks if b.get("id"))
        expected.update(f"{d}.html" for d in apex_owners)
        expected.update(f"{o['d']}.html" for o in others)
        for p in OUT.glob("*.html"):
            if p.name not in expected:
                p.unlink()

    print(
        f"wrote {written_bank} bank kundli pages, {written_other} other-domain pages, "
        f"{written_stub} redirect stubs → bank/"
    )
    if not only_ids:
        build_index(master, lookup, ctx, snapshot)
    return 0


def build_index(master, lookup, ctx, snapshot):
    """Write bank/index.html — an A–Z, searchable index of every active bank."""
    master_banks = master.get("banks", []) if isinstance(master, dict) else []
    lookup_by_id = {b.get("id"): b for b in (lookup.get("banks") or []) if b.get("id")}
    tickers = ctx["tickers"] or {}
    rows = []
    for b in master_banks:
        bid = b.get("id") or ""
        if not bid:
            continue
        lb = lookup_by_id.get(bid) or {}
        apexes = [a.get("d") for a in (lb.get("apexes") or []) if a.get("d")]
        inc_recs = bank_incident_records(bid, apexes, ctx)
        inc_link = ""
        if inc_recs:
            la = (inc_recs[0].get("apexes") or apexes or [""])[0]
            inc_link = f"incidents/{la}.html" if la else "incidents/"
        name = b.get("name") or lb.get("name") or bid
        tk = tickers.get(bid) or {}
        rows.append({
            "id": bid,
            "name": name,
            "cat": b.get("category_label") or b.get("category") or lb.get("cat") or "",
            "rbi": bool(b.get("rbi_listed")) if "rbi_listed" in b else bool(lb.get("rbi")),
            "ticker": tk.get("symbol") or lb.get("ticker") or "",
            "ifsc": b.get("ifsc_codes") or lb.get("ifsc") or [],
            "aliases": b.get("aliases") or lb.get("aliases") or [],
            "apexes": apexes,
            "inc_n": len(inc_recs),
            "inc_link": inc_link,
        })

    def letter(name):
        c = (name or "#").strip()[:1].upper()
        return c if "A" <= c <= "Z" else "#"

    rows.sort(key=lambda r: (letter(r["name"]) == "#", letter(r["name"]), r["name"].lower()))

    unmatched = sorted(
        [o for o in (lookup.get("others") or []) if o.get("d")],
        key=lambda o: (letter(o.get("d", "")) == "#", o.get("d", "").lower()),
    )

    groups = {}
    for r in rows:
        groups.setdefault(letter(r["name"]), []).append(r)

    letters = sorted(
        set(groups) | {letter(o.get("d", "")) for o in unmatched},
        key=lambda x: (x == "#", x),
    )

    def bank_item(r):
        q = " ".join(
            [r["name"]] + list(r["aliases"]) + list(r["ifsc"]) + list(r["apexes"])
            + ([r["ticker"]] if r.get("ticker") else [])
        ).lower()
        cat = f'<span class="kcat">{esc(r["cat"])}</span>' if r["cat"] else ""
        rbi = ' <span class="krbi">RBI-listed</span>' if r["rbi"] else ""
        tkb = f' <span class="kcat mono" title="NSE stock ticker (listed bank)">NSE: {esc(r["ticker"])}</span>' if r.get("ticker") else ""
        ifsc = f'<span class="kifsc">IFSC {esc(", ".join(r["ifsc"]))}</span>' if r["ifsc"] else ""
        if r["apexes"]:
            apexes = "".join(
                f'<a class="kapexlink" href="{esc(r["id"])}.html#apex-{esc(a)}">{esc(a)}</a>'
                for a in r["apexes"]
            )
        else:
            apexes = '<span class="kcat">no .bank.in apex</span>'
        inc = (
            f' <a class="kincbadge" href="{esc(r["inc_link"])}" title="Cyber incidents recorded for this bank">'
            f'⚠ {r["inc_n"]} incident{"s" if r["inc_n"] != 1 else ""}</a>'
        ) if r.get("inc_n") else ""
        return (
            f'<li class="kbank" data-q="{esc(q)}" data-letter="{letter(r["name"])}">'
            f'<div class="kbmain"><a class="kbname" href="{esc(r["id"])}.html">{esc(r["name"])}</a>{rbi}{tkb} {cat} {ifsc}{inc}</div>'
            f'<div class="kapex">{apexes}</div></li>'
        )

    def other_item(o):
        d = o.get("d", "")
        oname = o.get("name") or ""
        label = oname if oname and oname != d else (o.get("cat") or "")
        q = " ".join([d, oname, o.get("cat") or ""]).lower()
        meta = f'<span class="kcat">{esc(label)}</span>' if label else ""
        return (
            f'<li class="kbank" data-q="{esc(q)}" data-letter="{letter(d)}">'
            f'<div class="kbmain"><a class="kapexlink" href="{esc(d)}.html">{esc(d)}</a> {meta}</div></li>'
        )

    sections = []
    for L in sorted(groups, key=lambda x: (x == "#", x)):
        items = "".join(bank_item(r) for r in groups[L])
        sections.append(
            f'<section class="kgroup"><h2 class="kletter" id="l-{esc(L)}">{esc(L)}</h2>'
            f'<ul class="klist">{items}</ul></section>'
        )
    other_items = "".join(other_item(o) for o in unmatched)
    total_other = len(unmatched)
    other_section = (
        f'<section class="kgroup" id="ki-other-sec">'
        f'<h2 class="kletter" id="other">Unmatched .bank.in domains ({total_other})</h2>'
        f'<p class="ksub kother-sub">Domains with a kundli page not yet tied to an active bank in the master register.</p>'
        f'<ul class="klist" id="ki-other">{other_items}</ul></section>'
    ) if unmatched else ""

    chips = '<button type="button" class="on" data-letter="all">All</button>' + "".join(
        f'<button type="button" data-letter="{esc(L)}">{esc(L)}</button>' for L in letters
    )

    total_banks = len(rows)
    total_links = sum(len(r["apexes"]) for r in rows)

    canonical = f"{BASE}/bank/"
    desc = (
        f"A–Z index of Bank Kundli pages: {total_banks} banks, {total_links} .bank.in domains, "
        f"plus {total_other} unmatched .bank.in domains. One page per bank; search by bank name, "
        "IFSC code or domain."
    )
    ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": "All banks — Bank Kundli index",
        "url": canonical,
        "isPartOf": {"@type": "WebSite", "name": "bank.in Birth & Death Registry", "url": BASE + "/"},
        "numberOfItems": total_banks + total_other,
    }

    js = """
(function () {
  var q = document.getElementById('ki-q');
  var chips = Array.prototype.slice.call(document.querySelectorAll('.kletters button'));
  var groups = Array.prototype.slice.call(document.querySelectorAll('.kgroup'));
  var banks = Array.prototype.slice.call(document.querySelectorAll('.kbank[data-letter]')).filter(function (el) { return !el.closest('#ki-other'); });
  var others = Array.prototype.slice.call(document.querySelectorAll('#ki-other .kbank'));
  var count = document.getElementById('ki-count');
  var empty = document.getElementById('ki-empty');
  var letter = 'all';
  function apply() {
    var s = (q.value || '').trim().toLowerCase();
    var nb = 0, no = 0;
    banks.forEach(function (el) {
      var ok = (letter === 'all' || el.getAttribute('data-letter') === letter) && (!s || (el.getAttribute('data-q') || '').indexOf(s) !== -1);
      if (ok) { el.removeAttribute('hidden'); nb++; } else { el.setAttribute('hidden', ''); }
    });
    others.forEach(function (el) {
      var ok = (letter === 'all' || el.getAttribute('data-letter') === letter) && (!s || (el.getAttribute('data-q') || '').indexOf(s) !== -1);
      if (ok) { el.removeAttribute('hidden'); no++; } else { el.setAttribute('hidden', ''); }
    });
    groups.forEach(function (g) {
      var any = g.querySelector('.kbank:not([hidden])');
      if (any) { g.removeAttribute('hidden'); } else { g.setAttribute('hidden', ''); }
    });
    count.textContent = 'Showing ' + nb + ' of ' + banks.length + ' banks \u00b7 ' + no + ' of ' + others.length + ' other domains';
    if (empty) { if (nb + no === 0) { empty.removeAttribute('hidden'); } else { empty.setAttribute('hidden', ''); } }
  }
  chips.forEach(function (c) {
    c.addEventListener('click', function () {
      chips.forEach(function (x) { x.classList.remove('on'); });
      c.classList.add('on');
      letter = c.getAttribute('data-letter');
      apply();
    });
  });
  q.addEventListener('input', apply);
  var params = new URLSearchParams(window.location.search);
  var initial = params.get('q');
  if (initial) { q.value = initial; }
  apply();
})();
"""

    extra_head = (
        f'<link rel="canonical" href="{esc(canonical)}">\n'
        '<meta property="og:title" content="All banks — Bank Kundli index">\n'
        f'<meta property="og:description" content="{esc(desc)}">\n'
        f'<meta property="og:url" content="{esc(canonical)}">\n'
        '<meta property="og:type" content="website">\n'
        '<meta name="robots" content="index,follow">'
    )

    body = f"""  <p class="kicker">Bank Kundli · index</p>
  <h1>All banks, A to Z</h1>
  <p class="ksub">{total_banks:,} banks with a Bank Kundli · {total_links:,} .bank.in domains · {total_other:,} unmatched .bank.in domains. One page per bank; each of its .bank.in domains has its own section — birth date, hosts, trust checks, IFSC identity.</p>
  <div class="kcontrols">
    <input id="ki-q" name="q" type="search" autocomplete="off" spellcheck="false" placeholder="Search bank name, IFSC code or .bank.in domain…" aria-label="Search banks">
    <div class="kletters" id="ki-letters">{chips}</div>
  </div>
  <p class="kcount" id="ki-count"></p>
  <p class="ksub" id="ki-empty" hidden>No bank matched. Try a shorter name or the four-letter IFSC code (e.g. HDFC).</p>
  {''.join(sections)}
  {other_section}
  <p class="kfoot">Cookieless analytics: GoatCounter (self-hosted by CashlessConsumer) counts aggregate page visits only — no cookies, IP addresses, user agents or individual pageviews. No advertising or cross-site trackers.</p>
  <script>{js}</script>"""

    page = theme.document(
        "All banks — Bank Kundli index · bank.in Birth & Death Registry",
        desc,
        prefix="../",
        active="bank",
        crumbs=[("Bankregistry", ""), ("Bank Kundli", None)],
        snapshot=snapshot,
        extra_css=("kundli.css",),
        extra_head=extra_head,
        jsonld=ld,
        body=body,
        main_class="kwrap kindex",
    )
    page = page.replace("</body>", GOAT + "\n</body>")
    (OUT / "index.html").write_text(page)
    print(f"wrote bank/index.html — {total_banks} banks, {total_links} kundli links, {total_other} unmatched domains")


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
