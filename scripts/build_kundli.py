#!/usr/bin/env python3
"""Generate per-bank 'Bank Kundli' pages: bank/<apex>.html (static, ~1,611 pages).

Each page is self-contained server-rendered HTML pulling facts from the
committed datasets: banks.json, hosts.json, master/active-banks.json and
data/probes/*.json. Read-only, no JS required.
"""
import argparse
import html
import json
import re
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
    """Reviewed bank-profile facts: shared by apex pages for the same bank id."""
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


def incidents_section_html(d, master_row, inc_recs, inc_by_apex, inc_by_bank, inc_classes, sweep=None):
    """Short 'Cyber incidents' block for a kundli page; empty when the bank has none."""
    ids = inc_by_apex.get(d)
    if not ids and master_row:
        ids = inc_by_bank.get(master_row.get("id") or "")
    recs = [inc_recs[i] for i in (ids or []) if i in inc_recs]
    if not recs:
        sw = (sweep or {}).get("banks", {}).get(master_row.get("id") or "") if master_row else None
        status = (
            f"deep public-record sweep completed {esc(sw.get('swept', ''))} ({esc(str(sw.get('searches', '?')))} search rounds)"
            if sw else "not yet deep-swept"
        )
        return (
            f'  <section class="kcard kincidents-card">\n'
            f'    <h2>Cyber incidents (0)</h2>\n'
            f'    <p class="knote">No cyber incidents recorded against this bank in the public record '
            f'({status}). Absence of an entry is not proof of safety. '
            f'<a href="incidents/{esc(d)}.html">Full incident page →</a> · '
            f'<a href="incidents/timeline.html">All incidents timeline →</a></p>\n'
            f'  </section>\n'
        )
    rows = "".join(
        f'<li><span class="tldate">{esc(r.get("date_label") or r.get("date", ""))}</span>'
        f'<span>{esc(r.get("title", ""))} <span class="kp {inc_classes.get(r.get("status"), "warn")}">'
        f'{esc(r.get("status_label") or r.get("status", ""))} · {esc(r.get("level", ""))}</span></span></li>'
        for r in recs
    )
    link_apex = (recs[0].get("apexes") or [d])[0]
    return (
        f'  <section class="kcard kincidents-card">\n'
        f'    <h2>Cyber incidents ({len(recs)})</h2>\n'
        f'    <ul class="ktimeline">{rows}</ul>\n'
        f'    <p class="knote">A leak-site listing is never proof of a breach — every row carries our claim status '
        f'(bank-confirmed / verified by our bench / under verification / unverified claim). '
        f'<a href="incidents/{esc(link_apex)}.html">Full incident page →</a> · '
        f'<a href="incidents/timeline.html">All incidents timeline →</a></p>\n'
        f'  </section>\n'
    )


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


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate per-bank Bank Kundli pages.")
    ap.add_argument(
        "--bank-id", action="append", default=[],
        help="only rebuild bank/<apex>.html for this master bank id (repeatable); skips the index",
    )
    args = ap.parse_args()
    only_ids = set(args.bank_id)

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

    by_apex = {}
    for h in hosts:
        by_apex.setdefault(h.get("a", ""), []).append(h)

    OUT.mkdir(exist_ok=True)

    written = 0
    for b in banks:
        d = b.get("d", "")
        if not d:
            continue
        hs = by_apex.get(d, [])
        m = apex_master.get(d) or {}
        if only_ids and m.get("id") not in only_ids:
            continue
        tk = tickers.get(m.get("id") or "") if m else None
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
            ("Stock listing", (f"NSE: {tk.get('symbol')} · ISIN {tk.get('isin', '')}" if tk else "Not listed on NSE") if m else "—"),
        ]
        facts_html = "".join(
            f'<tr><th>{esc(k)}</th><td>{esc(v) if v not in (None, "") else "—"}</td></tr>' for k, v in facts
        )
        contact = contacts.get(m.get("id")) or {}
        contact_facts_html, contact_note_html = contact_rows(contact)
        inc_html = incidents_section_html(d, m, inc_recs, inc_by_apex, inc_by_bank, inc_classes, sweep)
        legal_facts_html, legal_note_html = legal_rows(legals.get(m.get("id")) or {})
        profile_html = profile_block(bank_facts, m.get("id") or "")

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
  <nav class="knav" aria-label="Site"><a href="../?tab=bank">Find your bank</a><a href="incidents/timeline.html">Incidents timeline</a><a href="../regulatory.html">RBI rules</a><a href="../quality.html">Data quality</a><a href="../intel/">Intel</a></nav>
  <span class="snap">Snapshot {esc(snapshot)}</span>
</header>
<main class="kwrap">
  <p class="kicker">Bank Kundli</p>
  <h1>{esc(d)}</h1>
  <p class="ksub">{esc(name or "—")}{(" · " + esc(cat)) if cat else ""}{(" · NSE: " + esc(tk.get("symbol", ""))) if tk else ""}</p>
  <div class="kgrid">{kpi_html}</div>
{profile_html}  <section class="kcard kcontact">
    <h2>Contact</h2>
    <table class="kfacts">{contact_facts_html}</table>
    {contact_note_html}
  </section>
  <section class="kcard klegal">
    <h2>Legal &amp; listing</h2>
    <table class="kfacts">{legal_facts_html}</table>
    {legal_note_html}
  </section>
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
{inc_html}  <section class="kcard">
    <h2>Facts</h2>
    <table class="kfacts">{facts_html}</table>
  </section>
  <section class="kcard">
    <h2>Estate ({len(hs)} hosts)</h2>
    <div class="ktable-wrap" tabindex="0" role="region" aria-label="Hosts of {esc(d)}">
      <table class="khosts">
        <thead><tr><th>Host</th><th>Status</th><th>First seen</th><th>Grade</th><th>Title</th></tr></thead>
        <tbody>{''.join(hrows) or '<tr><td colspan="5">No hosts recorded</td></tr>'}</tbody>
      </table>
    </div>
    <p class="table-hint">Swipe the table sideways for more columns →</p>
    {more}
  </section>
  <p class="kfoot">Generated from the daily bank.in registry — <a href="../">census</a> · <a href="../?q={esc(d)}">search {esc(d)}</a> · <a href="../review.html">review queue</a> · <a href="../quality.html">data quality</a> · <a href="../intel/">intel</a> · <a href="../about.html">about</a></p>
  <p class="kfoot">Cookieless analytics: GoatCounter (self-hosted by CashlessConsumer) counts aggregate page visits only — no cookies, IP addresses, user agents or individual pageviews. No advertising or cross-site trackers.</p>
</main>
<script data-goatcounter="https://stats.cashlessconsumer.in/bankregistry/count" async src="https://stats.cashlessconsumer.in/bankregistry/count.js"></script>
</body>
</html>
"""
        (OUT / f"{d}.html").write_text(page)
        written += 1

    print(f"wrote {written} kundli pages → bank/")
    if not only_ids:
        build_index(banks, master, snapshot, incidents)
    return 0


def build_index(banks, master, snapshot, incidents=None):
    """Write bank/index.html — an A–Z, searchable index of every bank and its kundli pages."""
    pages = {b.get("d") for b in banks if b.get("d")}
    master_banks = master.get("banks", []) if isinstance(master, dict) else []
    incidents = incidents or {}
    inc_recs = incidents.get("incidents", {}) or {}
    inc_by_bank = incidents.get("by_bank", {}) or {}
    tickers = (load("tickers.json", {}) or {}).get("tickers", {}) or {}
    rows = []
    covered = set()
    for b in master_banks:
        apexes = [a for a in (b.get("apexes") or []) if a in pages]
        if not apexes:
            continue
        covered.update(apexes)
        inc_ids = inc_by_bank.get(b.get("id") or "") or []
        inc_link = ""
        if inc_ids and inc_ids[0] in inc_recs:
            inc_link = f"incidents/{(inc_recs[inc_ids[0]].get('apexes') or apexes)[0]}.html"
        rows.append({
            "name": b.get("name") or apexes[0],
            "cat": b.get("category_label") or b.get("category") or "",
            "rbi": bool(b.get("rbi_listed")),
            "ticker": (tickers.get(b.get("id") or "") or {}).get("symbol", ""),
            "ifsc": b.get("ifsc_codes") or [],
            "aliases": b.get("aliases") or [],
            "apexes": apexes,
            "inc_n": len(inc_ids),
            "inc_link": inc_link,
        })

    def letter(name):
        c = (name or "#").strip()[:1].upper()
        return c if "A" <= c <= "Z" else "#"

    rows.sort(key=lambda r: (letter(r["name"]) == "#", letter(r["name"]), r["name"].lower()))
    unmatched = sorted(
        [b for b in banks if b.get("d") and b.get("d") not in covered],
        key=lambda b: (letter(b.get("d", "")) == "#", b.get("d", "").lower()),
    )

    groups = {}
    for r in rows:
        groups.setdefault(letter(r["name"]), []).append(r)

    letters = sorted(set(groups) | {letter(b.get("d", "")) for b in unmatched},
                     key=lambda x: (x == "#", x))

    def bank_item(r):
        q = " ".join([r["name"]] + list(r["aliases"]) + list(r["ifsc"]) + list(r["apexes"]) + ([r["ticker"]] if r.get("ticker") else [])).lower()
        cat = f'<span class="kcat">{esc(r["cat"])}</span>' if r["cat"] else ""
        rbi = ' <span class="krbi">RBI-listed</span>' if r["rbi"] else ""
        tkb = f' <span class="kcat mono" title="NSE stock ticker (listed bank)">NSE: {esc(r["ticker"])}</span>' if r.get("ticker") else ""
        ifsc = f'<span class="kifsc">IFSC {esc(", ".join(r["ifsc"]))}</span>' if r["ifsc"] else ""
        apexes = "".join(f'<a class="kapexlink" href="{esc(a)}.html">{esc(a)}</a>' for a in r["apexes"])
        inc = (f' <a class="kincbadge" href="{esc(r["inc_link"])}" title="Cyber incidents recorded for this bank">'
               f'⚠ {r["inc_n"]} incident{"s" if r["inc_n"] != 1 else ""}</a>') if r.get("inc_n") else ""
        return (
            f'<li class="kbank" data-q="{esc(q)}" data-letter="{letter(r["name"])}">'
            f'<div class="kbmain"><span class="kbname">{esc(r["name"])}</span>{rbi}{tkb} {cat} {ifsc}{inc}</div>'
            f'<div class="kapex">{apexes}</div></li>'
        )

    def other_item(b):
        d = b.get("d", "")
        label = b.get("ifn") or b.get("regr") or ""
        q = " ".join([d, label, b.get("ift") or ""]).lower()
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
    other_items = "".join(other_item(b) for b in unmatched)
    other_section = (
        f'<section class="kgroup" id="ki-other-sec"><h2 class="kletter" id="other">Other .bank.in domains</h2>'
        f'<p class="ksub kother-sub">Domains with a kundli page not yet tied to an active bank in the master register.</p>'
        f'<ul class="klist" id="ki-other">{other_items}</ul></section>'
    ) if unmatched else ""

    chips = '<button type="button" class="on" data-letter="all">All</button>' + "".join(
        f'<button type="button" data-letter="{esc(L)}">{esc(L)}</button>' for L in letters
    )

    total_banks = len(rows)
    total_links = sum(len(r["apexes"]) for r in rows)
    total_other = len(unmatched)

    canonical = f"{BASE}/bank/"
    desc = (f"A–Z index of Bank Kundli pages: {total_banks} banks, {total_links} .bank.in domains, "
            f"plus {total_other} other .bank.in domains. Search by bank name, IFSC code or domain.")
    ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": "All banks — Bank Kundli index",
        "url": canonical,
        "isPartOf": {"@type": "WebSite", "name": "bank.in Birth & Death Registry", "url": BASE + "/"},
        "numberOfItems": total_banks + total_other,
    }

    css = """
.kcontrols { position: sticky; top: 0; z-index: 5; background: var(--bg); padding: 10px 0 8px; border-bottom: 1px solid var(--line); }
#ki-q { width: 100%; padding: 11px 14px; font-size: 15px; border: 1.5px solid var(--ink); border-radius: 8px; background: var(--paper); color: var(--ink); font-family: var(--sans); }
#ki-q:focus { outline: 2px solid var(--navy); outline-offset: 1px; }
.kletters { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 8px; }
.kletters button { font-family: var(--mono); font-size: 11px; border: 1px solid var(--line); background: transparent; color: var(--muted); border-radius: 999px; padding: 3px 8px; cursor: pointer; }
.kletters button.on { background: var(--ink); color: var(--paper); border-color: var(--ink); }
.kcount { font-family: var(--mono); font-size: 11px; color: var(--muted); margin: 10px 0 0; }
.kletter { font-family: var(--serif); font-size: 30px; font-weight: 400; margin: 28px 0 8px; border-bottom: 2px solid var(--ink); padding-bottom: 2px; }
.klist { list-style: none; padding: 0; margin: 0; display: grid; gap: 6px; }
.kbank { background: var(--paper); border: 1px solid var(--line); border-radius: 8px; padding: 10px 14px; }
.kbmain { display: flex; flex-wrap: wrap; align-items: baseline; gap: 8px; }
.kbname { font-weight: 600; font-size: 15px; }
.kcat { font-family: var(--mono); font-size: 10px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); }
.krbi { font-family: var(--mono); font-size: 10px; background: rgba(28,107,61,.12); color: var(--green); border-radius: 999px; padding: 1px 7px; }
.kifsc { font-family: var(--mono); font-size: 11px; color: var(--navy); }
.kapex { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
.kapexlink { font-family: var(--mono); font-size: 12px; text-decoration: none; background: rgba(30,58,95,.07); padding: 3px 8px; border-radius: 6px; }
.kapexlink:hover { background: rgba(30,58,95,.16); }
.kindex [hidden] { display: none !important; }
.kother-sub { margin: 0 0 10px; font-size: 13px; }
@media (max-width: 600px) { .kletter { font-size: 24px; } }
"""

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
  apply();
})();
"""

    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>All banks — Bank Kundli index · bank.in Birth &amp; Death Registry</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{canonical}">
<meta property="og:title" content="All banks — Bank Kundli index">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{canonical}">
<meta property="og:type" content="website">
<meta name="robots" content="index,follow">
<link rel="alternate" type="text/markdown" title="LLM-friendly summary" href="{BASE}/llms.txt">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><rect width='100' height='100' rx='18' fill='%231e3a5f'/><text x='50' y='68' font-size='58' text-anchor='middle' fill='%23fff' font-family='Georgia'>B</text></svg>">
<link rel="stylesheet" href="../assets/kundli.css">
<style>{css}</style>
<script type="application/ld+json">{json.dumps(ld)}</script>
</head>
<body>
<header class="khead">
  <a href="../">← bank.in Birth &amp; Death Registry</a>
  <nav class="knav" aria-label="Site"><a href="../?tab=bank">Find your bank</a><a href="incidents/timeline.html">Incidents timeline</a><a href="../regulatory.html">RBI rules</a><a href="../quality.html">Data quality</a><a href="../intel/">Intel</a></nav>
  <span class="snap">Snapshot {esc(snapshot)}</span>
</header>
<main class="kwrap kindex">
  <p class="kicker">Bank Kundli · index</p>
  <h1>All banks, A to Z</h1>
  <p class="ksub">{total_banks:,} banks with a Bank Kundli · {total_links:,} .bank.in domains · {total_other:,} other .bank.in domains. One page per domain: birth date, hosts, trust checks, IFSC identity.</p>
  <div class="kcontrols">
    <input id="ki-q" type="search" autocomplete="off" spellcheck="false" placeholder="Search bank name, IFSC code or .bank.in domain…" aria-label="Search banks">
    <div class="kletters" id="ki-letters">{chips}</div>
  </div>
  <p class="kcount" id="ki-count"></p>
  <p class="ksub" id="ki-empty" hidden>No bank matched. Try a shorter name or the four-letter IFSC code (e.g. HDFC).</p>
  {''.join(sections)}
  {other_section}
  <p class="kfoot">Generated from the daily bank.in registry — <a href="../">census explorer</a> · <a href="../?tab=bank">find your bank</a> · <a href="../review.html">review queue</a> · <a href="../quality.html">data quality</a> · <a href="../intel/">intel</a> · <a href="../about.html">about</a></p>
  <p class="kfoot">Cookieless analytics: GoatCounter (self-hosted by CashlessConsumer) counts aggregate page visits only — no cookies, IP addresses, user agents or individual pageviews. No advertising or cross-site trackers.</p>
</main>
<script>{js}</script>
<script data-goatcounter="https://stats.cashlessconsumer.in/bankregistry/count" async src="https://stats.cashlessconsumer.in/bankregistry/count.js"></script>
</body>
</html>
"""
    (OUT / "index.html").write_text(page)
    print(f"wrote bank/index.html — {total_banks} banks, {total_links} kundli links, {total_other} other domains")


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
