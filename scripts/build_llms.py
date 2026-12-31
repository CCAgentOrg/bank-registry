#!/usr/bin/env python3
"""Generate AEO/GEO surfaces for the static site from the live registry data.

Writes to the repo root (all served by GitHub Pages):
  llms.txt        — concise LLM-friendly map (https://llmstxt.org spec)
  llms-full.txt   — expanded plain-text digest of every headline dataset
  sitemap.xml     — sitemap for the public pages, bank/monthly pages and /intel/ posts

Run after build.py / reports.py / build_master.py (and build_intel_blog.py) so numbers and
intel posts match the snapshot. Intel sources (data/intel/index.json or
data/intel/posts/*.json) are optional: with none present the intel surfaces degrade to
the static /intel/ entry point when intel/index.html exists and never fail.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://bankregistry.cashlessconsumer.in"


def fmt(n):
    return f"{n:,}"


def load(rel):
    p = ROOT / rel
    if not p.exists():
        return None
    return json.loads(p.read_text())


def load_intel_posts():
    """Return intel posts newest-first: [{slug, url, title, date}].

    Reads data/intel/index.json when present (posts list or slug-keyed map); falls
    back to data/intel/posts/*.json. Missing/partial intel data yields [] — never
    raises.
    """
    def norm(post, slug_hint=None):
        if not isinstance(post, dict):
            return None
        slug = post.get("slug") or slug_hint
        if not slug:
            return None
        title = post.get("headline") or post.get("title") or str(slug)
        date = str(post.get("published_at") or post.get("date") or post.get("date_iso") or "")[:10]
        url = post.get("url") or f"{BASE}/intel/{slug}.html"
        if isinstance(url, str) and url.startswith("/"):
            url = BASE + url
        return {"slug": str(slug), "url": url, "title": str(title), "date": date}

    posts = []
    idx_path = ROOT / "data/intel/index.json"
    raw = None
    if idx_path.exists():
        try:
            raw = json.loads(idx_path.read_text())
        except Exception:  # noqa: BLE001
            raw = None
    items = raw.get("posts") if isinstance(raw, dict) else raw
    if isinstance(items, list):
        for p in items:
            n = norm(p)
            if n:
                posts.append(n)
    elif isinstance(items, dict):
        for k, p in items.items():
            n = norm(p, k)
            if n:
                posts.append(n)
    if not posts:
        posts_dir = ROOT / "data/intel/posts"
        if posts_dir.exists():
            for p in sorted(posts_dir.glob("*.json")):
                try:
                    n = norm(json.loads(p.read_text()), p.stem)
                except Exception:  # noqa: BLE001
                    n = None
                if n:
                    posts.append(n)
    seen = set()
    uniq = []
    for p in posts:
        if p["slug"] in seen:
            continue
        seen.add(p["slug"])
        uniq.append(p)
    uniq.sort(key=lambda p: (p["date"] or "", p["slug"]), reverse=True)
    return uniq


def main():
    stats = load("data/stats.json")
    reports = load("data/reports.json")
    master = load("master/summary.json")
    catalog = load("data/catalog.json")
    inc = load("data/incidents.json") or {}
    intel_posts = load_intel_posts()
    intel_index_html = (ROOT / "intel/index.html").exists()
    intel_index_json = (ROOT / "data/intel/index.json").exists()
    if not stats:
        print("build_llms: data/stats.json missing", file=sys.stderr)
        return 1

    snap = stats["snapshot"]
    t = stats["totals"]
    triv = stats.get("trivia", {})
    ifsc = stats.get("ifsc", {})
    r = reports or {}
    dn = r.get("dnssec", {})
    te = r.get("testestates", {})
    hg = r.get("httpsgap", {})
    ho = r.get("hosting", {})
    m = master or {}

    def pct(x, total):
        return round(100.0 * x / total, 1) if total else 0.0

    lines = []
    A = lines.append

    A("# bank.in Birth & Death Registry")
    A("")
    A("> Daily census of India's .bank.in namespace — every apex bank and every host, alive or gone — with WHOIS birth dates, DNSSEC signing, lifecycle status (alive/silent/dead), registrant, IFSC bank identity, and consumer/regulatory hygiene reports. Published by CashlessConsumer.")
    A("")
    A(f"Snapshot: {snap}. {fmt(t['hosts'])} hosts across {fmt(t['banks'])} apex banks "
      f"({fmt(t['banks_registered'])} registered, {fmt(t['banks_delegated'])} delegated, "
      f"{fmt(t['banks_signed'])} DNSSEC-signed). "
      f"Alive: {fmt(t['alive'])} · Silent: {fmt(t['silent'])} · Dead: {fmt(t['dead'])}. "
      f"Sites: {BASE}/")
    A("")
    A("## Key findings (current snapshot)")
    A("")
    if te:
        A(f"- Public test/UAT estates: {fmt(te.get('hosts', 0))} hosts resolving in public DNS across {fmt(te.get('banks', 0))} banks.")
    if hg:
        A(f"- HTTPS gap: {fmt(hg.get('gap', 0))} hosts across {fmt(hg.get('banks', 0))} banks resolve but do not serve HTTPS "
          f"(of {fmt(hg.get('probed', 0))} hosts probed).")
    if dn:
        A(f"- DNSSEC gap: {fmt(dn.get('signed', 0))} of {fmt(dn.get('registered', 0))} registered .bank.in zones are signed "
          f"({dn.get('pct', 0)}%).")
    if ho:
        A(f"- Default hosting hostnames: {fmt(ho.get('hosts', 0))} hosts across {fmt(ho.get('banks', 0))} banks match "
          "default hosting prefixes (cPanel, webmail, autodiscover, etc.).")
    if ifsc:
        A(f"- IFSC identity: {fmt(ifsc.get('mapped_banks', 0))} apex banks mapped to {fmt(ifsc.get('distinct_codes', 0))} IFSC bank codes "
          f"covering {fmt(ifsc.get('branches', 0))} branch records (razorpay/ifsc).")
    if m:
        A(f"- Active-bank master: {fmt(m.get('banks', 0))} active banks ({fmt(m.get('rbi_listed', 0))} RBI-listed, "
          f"{fmt(m.get('with_ifsc', 0))} with IFSC, {fmt(m.get('with_apex', 0))} with a .bank.in apex).")
    if triv.get("oldest"):
        A(f"- Oldest .bank.in registration: {triv['oldest']['d']} ({triv['oldest']['c']}).")
    if triv.get("newest"):
        A(f"- Newest .bank.in registration: {triv['newest']['d']} ({triv['newest']['c']}).")
    if triv.get("biggest_estate"):
        A(f"- Largest estate: {triv['biggest_estate']['d']} with {fmt(triv['biggest_estate']['n'])} hosts.")
    A("")
    A("## Pages")
    A("")
    A(f"- [Birth & Death Registry]({BASE}/): plain-language homepage — search any Indian bank by name, IFSC code or .bank.in domain, with the four hubs (Bank Kundli, Host scans, Cyber incidents, Docs), the latest recorded cyber incidents, and the Jarvislabs support note. The full interactive dashboard lives at [{BASE}/explore.html]({BASE}/explore.html) — Overview, Find your bank, Security checks, Email trust, Changes, About, plus census explorer, active-bank master, timeline, death registry, states and trivia. `?tab=` deep links remain valid on `{BASE}/explore.html` (for example `{BASE}/explore.html?tab=reports`).")
    A(f"- [Find your bank]({BASE}/bank/): search the Bank Kundli index by bank name, IFSC code or .bank.in domain; each bank opens its static page with plain-language results (email spoofing protection, DNSSEC, HTTPS, public test portals, exposed files). Try `{BASE}/bank/?q=HDFC`. The interactive inline lookup is at `{BASE}/explore.html?tab=bank`.")
    A(f"- [Host scans]({BASE}/hosts/): host estate and trust-check hub — DNSSEC, DMARC, SPF, DKIM, MTA-STS, DANE, BIMI, security.txt, HTTPS/TLS coverage; searchable host explorer with status and flags; links to the per-bank Kundli, Data quality and the explorer's [email trust]({BASE}/explore.html?tab=email) and [security checks]({BASE}/explore.html?tab=reports) tables.")
    A(f"- [Docs]({BASE}/docs/): how the registry is built — [about]({BASE}/about.html), [agents we use]({BASE}/docs/agents.html), [sources]({BASE}/docs/sources.html), [methodology & editorial bar]({BASE}/docs/methodology.html), [data & agents]({BASE}/docs/data.html), [data quality]({BASE}/quality.html), [RBI rules]({BASE}/regulatory.html).")
    A(f"- [Review → PR]({BASE}/review.html): review queue for the active-bank master (apex↔bank matching, IFSC binding) that raises PRs.")
    A(f"- [Find your bank — Bank Kundli]({BASE}/explore.html?tab=bank): search or browse every active bank A–Z by name, IFSC code or .bank.in domain. Each bank opens its Bank Kundli inline in the tab — life record, trust signals, cyber incidents, IFSC identity, facts, estate hosts — plus other unmatched .bank.in domains. A standalone static page per bank exists at `{BASE}/bank/<bank-id>.html` (e.g. `{BASE}/bank/state-bank-of-india.html`), with each of its .bank.in domains anchored at `#apex-<apex>`; legacy apex URLs (`{BASE}/bank/<apex>.html`) redirect to the bank page. The static A–Z index is at `{BASE}/bank/`.")
    inc_counts = inc.get("counts") or {}
    n_inc = inc_counts.get("incidents", len(inc.get("incidents") or {}))
    n_banks = inc_counts.get("banks", len(inc.get("by_bank") or {}))
    inc_updated = inc.get("updated") or snap
    A(f"- [Cyber incidents per bank]({BASE}/bank/incidents/): index of banks with recorded cyber incidents (all-time public record; {fmt(n_inc)} incidents across {fmt(n_banks)} banks as of {inc_updated}), with a chronological cross-bank timeline at `{BASE}/bank/incidents/timeline.html` (newest first, grouped by year). Every .bank.in apex has its own incident subpage (`{BASE}/bank/incidents/<apex>.html`, e.g. `{BASE}/bank/incidents/sbi.bank.in.html`); banks with no recorded incident show an explicit clean-for-window page. Each incident carries a claim status and claimbook verification level. Linked from every Bank Kundli and the bank index.")
    A(f"- [About & credits]({BASE}/about.html): who publishes the registry, how it is built, sources, and the support from Jarvislabs (Token Factory inference for the bank-facts and source-watch agents).")
    A(f"- [Regulatory map]({BASE}/regulatory.html): each registry signal mapped to the RBI / CERT-In / SEBI obligation it bears on.")
    A(f"- [Data quality & verification]({BASE}/quality.html): probe coverage and freshness, plus the verification status of reviewed bank facts and the incident ledger, with links to `{BASE}/data/quality.json`.")
    A(f"- [Change intel]({BASE}/intel/): curated explainer posts on what changed in the .bank.in registry (editorial, evidence-backed, published only after human approval). Feed at `{BASE}/intel/feed.xml`, machine index at `{BASE}/data/intel/index.json`.")
    for p in intel_posts[:20]:
        A(f"  - [{p['title']}]({p['url']})" + (f" — {p['date']}" if p["date"] else ""))
    A(f"- [Monthly reports]({BASE}/monthly/): monthly births, deaths and first-seen report pages.")
    A("")
    A("## Datasets (JSON/CSV, same origin)")
    A("")
    A(f"- [data/banks.json]({BASE}/data/banks.json): one row per apex bank (d, reg, del, sig, created, first, h, a, dl, s, ht, nsc, inz, regr, ic, ifn, ift, ifb, ifs).")
    A(f"- [data/hosts.json]({BASE}/data/hosts.json): one row per host (d, a=apex, s=status a/s/d, f=first, l=last, t=title, c=cert, fl=flags).")
    A(f"- [data/stats.json]({BASE}/data/stats.json): snapshot totals, births/discoveries by month, top prefixes/registrants, status codes, IFSC stats, trivia.")
    A(f"- [data/reports.json]({BASE}/data/reports.json): DNSSEC gap by institution type, test/UAT estates, HTTPS gap, default hosting hostnames, hygiene scoreboard.")
    A(f"- [data/catalog.json]({BASE}/data/catalog.json): catalog of every data file, its class (static/upstream/derived/probe), producer and cadence.")
    A(f"- [data/changes.json]({BASE}/data/changes.json): rolling daily change feed (new hosts, deaths, revivals, new banks, expiring certs, grade drops).")
    A(f"- [data/ifsc_states.json]({BASE}/data/ifsc_states.json): state-level bank/branch coverage from razorpay/ifsc.")
    A(f"- [data/lookup.json]({BASE}/data/lookup.json): consumer lookup index — active banks with their .bank.in apexes, plain-language trust checks (DMARC, SPF, DKIM, DNSSEC, HTTPS, test hosts, exposed files, web grade), standard contact details (website, email, support numbers), and legal & listing details (CIN, GSTINs, NSE/BSE ticker, ISIN, exchange/SEBI filing links).")
    A(f"- [data/incidents-source.json]({BASE}/data/incidents-source.json): hand-curated seed of bank cyber incidents (breach claims, defacements, extortion listings, bank-confirmed disclosures) with claim status and verification level.")
    A(f"- [data/incidents.json]({BASE}/data/incidents.json): normalised incident index grouped by bank and .bank.in apex, with claim-status labels (a leak-site listing is never treated as proof of breach).")
    if intel_index_json:
        A(f"- [data/intel/index.json]({BASE}/data/intel/index.json): change-intel post index (slug, url, title, headline, published_at); per-post source records at `{BASE}/data/intel/posts/<slug>.json`, RSS at `{BASE}/intel/feed.xml`.")
    A(f"- [data/contacts.json]({BASE}/data/contacts.json): bank contact directory — one record per active bank in standard form: website, emails[{{value,label,source}}], phones[{{value,label,source}}], status, fetched_at.")
    A(f"- [data/legal.json]({BASE}/data/legal.json): per-bank legal and listing record — CIN (value or not_applicable/not_found with note), GSTINs on record by state, and for listed banks NSE symbol, BSE scrip code, ISIN and links to NSE/BSE filings and SEBI pages.")
    A(f"- [data/exports/banks.csv]({BASE}/data/exports/banks.csv) · [hosts.csv]({BASE}/data/exports/hosts.csv) · [reports.csv]({BASE}/data/exports/reports.csv) · [summary.csv]({BASE}/data/exports/summary.csv) · [contacts.csv]({BASE}/data/exports/contacts.csv) · [legal.csv]({BASE}/data/exports/legal.csv): flat downloads.")
    A(f"- [data/badges/<apex>.json]({BASE}/data/badges/sbi.bank.in.json): shields.io endpoint badge per bank.")
    A(f"- [master/active-banks.json]({BASE}/master/active-banks.json): canonical active-bank master joined to RBI list, IFSC codes and .bank.in apexes.")
    A(f"- [master/active-banks.csv]({BASE}/master/active-banks.csv): same master as CSV.")
    A(f"- [master/summary.json]({BASE}/master/summary.json): master counts by bank category, IFSC codes, legacy codes, review queue sizes.")
    A(f"- [master/review-queue.json]({BASE}/master/review-queue.json): open matching questions for human/agent review.")
    A("")
    A("## Definitions")
    A("")
    A("- **Apex bank**: a registered `X.bank.in` domain (e.g. `sbi.bank.in`).")
    A("- **Alive**: resolves now (captn3m0 live DNS) or in our probe ledger.")
    A("- **Silent**: in the ever-seen hostname corpus, no live address at the latest recheck.")
    A("- **Dead**: probed resolving earlier, now answers with no address (NXDOMAIN or empty answer after an AAAA check) at the daily recheck.")
    A("- **DNSSEC-signed**: the zone publishes signed DNS records (DNSKEY/DS).")
    A("- **Test/UAT estate**: hostnames on test/staging/UAT-like labels visible in public DNS.")
    A("")
    A("## Sources & method")
    A("")
    A("- [CCAgentOrg/bank-in-domains](https://github.com/CCAgentOrg/bank-in-domains): daily DNS + HTTPS probe ledger of .bank.in subdomains.")
    A("- [captn3m0/bank.in](https://github.com/captn3m0/bank.in): WHOIS/delegation snapshots, passive hostname corpus, live DNS list.")
    A("- [razorpay/ifsc](https://github.com/razorpay/ifsc): IFSC bank-code directory used for bank identity.")
    A("- [CCAgentOrg/bank-registry](https://github.com/CCAgentOrg/bank-registry): source of this site; rebuilt daily at 04:00 UTC.")
    A("- Method: passive and read-only — public DNS queries and single GET/HEAD probes. No auth bypassed, no data modified, no personal data published.")
    A("")
    A("## Related reading")
    A("")
    A("- [.bank.in Security Audit](https://cyber.cashlessconsumer.in/pages/bank-in-report.html)")
    A("- [IDRBT registry investigation](https://bankin-report.cashlessconsumer.in/)")
    A("")
    A("## Optional")
    A("")
    A(f"- [llms-full.txt]({BASE}/llms-full.txt): expanded digest with full report tables and trivia.")
    A(f"- [sitemap.xml]({BASE}/sitemap.xml)")
    A(f"- [robots.txt]({BASE}/robots.txt)")
    A("")

    (ROOT / "llms.txt").write_text("\n".join(lines), encoding="utf-8")

    # ---- full digest ----
    F = []
    B = F.append
    B("bank.in Birth & Death Registry — full digest")
    B("=" * 46)
    B("")
    B(f"Snapshot: {snap}")
    B(f"Site: {BASE}/")
    B("Publisher: CashlessConsumer (https://cashlessconsumer.in/)")
    B("Source repo: https://github.com/CCAgentOrg/bank-registry")
    B("")
    B("TOTALS")
    B(f"  apex banks: {fmt(t['banks'])}")
    B(f"  registered: {fmt(t['banks_registered'])}")
    B(f"  delegated: {fmt(t['banks_delegated'])}")
    B(f"  DNSSEC-signed: {fmt(t['banks_signed'])} ({pct(t['banks_signed'], t['banks_registered'])}% of registered)")
    B(f"  hosts: {fmt(t['hosts'])}")
    B(f"  alive: {fmt(t['alive'])}")
    B(f"  silent: {fmt(t['silent'])}")
    B(f"  dead: {fmt(t['dead'])}")
    B(f"  https: {fmt(t['https'])}")
    B(f"  our_dns: {fmt(t['our_dns'])}")
    B(f"  up_live: {fmt(t['up_live'])}")
    B("")
    if r:
        B("REPORTS")
        if dn:
            B(f"  DNSSEC: {fmt(dn.get('signed', 0))}/{fmt(dn.get('registered', 0))} signed ({dn.get('pct', 0)}%)")
            B("  Signed by institution type:")
            for row in dn.get("by_type", []):
                B(f"    {row['type']}: {row['signed']}/{row['n']} ({row['pct']}%)")
            if dn.get("largest_unsigned"):
                B("  Largest unsigned zones:")
                for row in dn["largest_unsigned"][:10]:
                    B(f"    {row.get('d')} — {row.get('h', row.get('n', ''))} hosts ({row.get('t', '')})")
        if te:
            B(f"  Test/UAT estates: {fmt(te.get('hosts', 0))} hosts across {fmt(te.get('banks', 0))} banks")
            B("  Top banks:")
            for row in te.get("top", [])[:12]:
                B(f"    {row['d']}: {row['n']}")
        if hg:
            B(f"  HTTPS gap: {fmt(hg.get('gap', 0))} of {fmt(hg.get('probed', 0))} probed hosts across {fmt(hg.get('banks', 0))} banks")
            B("  Top banks:")
            for row in hg.get("top", [])[:12]:
                B(f"    {row['d']}: {row['n']}")
        if ho:
            B(f"  Default hosting hostnames: {fmt(ho.get('hosts', 0))} hosts across {fmt(ho.get('banks', 0))} banks")
            if ho.get("prefixes"):
                B("  Top prefixes:")
                for row in ho["prefixes"][:20]:
                    B(f"    {row.get('p') or row.get('prefix') or row}: {row.get('n', '') if isinstance(row, dict) else ''}")
            B("  Top banks:")
            for row in ho.get("top", [])[:12]:
                B(f"    {row['d']}: {row['n']}")
        if r.get("scoreboard"):
            B("  Hygiene scoreboard (most signals):")
            for row in r["scoreboard"][:15]:
                B(f"    {row['d']} ({row.get('t', '')}, {row.get('h', '')} hosts): " + "; ".join(row.get("signals", [])))
        B("")
    if m:
        B("ACTIVE-BANK MASTER")
        B(f"  banks: {fmt(m.get('banks', 0))} · RBI-listed: {m.get('rbi_listed', 0)} · with IFSC: {m.get('with_ifsc', 0)} · with apex: {m.get('with_apex', 0)}")
        B(f"  IFSC codes: {m.get('ifsc_codes', 0)} · legacy codes: {m.get('legacy_codes', 0)} · apexes assigned: {m.get('apexes_assigned', 0)}")
        B("  By category:")
        for k, v in (m.get("by_category") or {}).items():
            B(f"    {k}: {v}")
        if m.get("queue"):
            B("  Review queue: " + ", ".join(f"{k}={v}" for k, v in m["queue"].items()))
        B("")
    B("TRIVIA")
    for k in ("oldest", "newest", "biggest_estate", "longest_hostname"):
        if triv.get(k):
            B(f"  {k}: {json.dumps(triv[k])}")
    for k in ("median_hosts_per_bank", "single_host_banks", "silent_banks", "in_zone_ns", "known_created", "known_created_missing"):
        if k in triv:
            B(f"  {k}: {triv[k]}")
    for k in ("ghost_apexes", "ours_only_apexes", "up_only_apexes"):
        v = triv.get(k)
        if isinstance(v, list):
            B(f"  {k} ({len(v)}): " + ", ".join(map(str, v[:20])))
        elif v is not None:
            B(f"  {k}: {v}")
    B("")
    if stats.get("top_prefixes"):
        B("TOP HOSTNAME PREFIXES")
        for row in stats["top_prefixes"][:30]:
            if isinstance(row, dict):
                B(f"  {row.get('p') or row.get('prefix') or row.get('name')}: {row.get('n', '')}")
            else:
                B(f"  {row}")
        B("")
    if stats.get("top_registrants"):
        B("TOP REGISTRANTS")
        for row in stats["top_registrants"][:20]:
            if isinstance(row, dict):
                B(f"  {row.get('r') or row.get('name')}: {row.get('n', '')}")
            else:
                B(f"  {row}")
        B("")
    if catalog:
        B("DATA CATALOG (data/)")
        for f in catalog.get("files", []):
            B(f"  {f['path']} [{f.get('class')}] — {f.get('role')} (producer: {f.get('producer')}; cadence: {f.get('cadence')})")
        B("")
    if intel_posts:
        B("CHANGE INTEL (intel/)")
        B(f"  index: {BASE}/intel/ · feed: {BASE}/intel/feed.xml · machine index: {BASE}/data/intel/index.json")
        for p in intel_posts:
            B(f"  {p['date'] or 'undated'} — {p['title']} — {p['url']}")
        B("")
    B("DEFINITIONS")
    B("  Apex bank: a registered X.bank.in domain.")
    B("  Alive: resolves now or in our probe ledger.")
    B("  Silent: in the ever-seen corpus, no live address at the latest recheck.")
    B("  Dead: probed resolving earlier, now no address (NXDOMAIN / empty after AAAA) at the daily recheck.")
    B("  DNSSEC-signed: zone publishes signed DNS records.")
    B("")
    B("METHOD")
    B("  Passive and read-only: public DNS queries and single GET/HEAD probes.")
    B("  No authentication bypassed, no data modified, no personal data collected or published.")
    B("")
    B("SOURCES")
    B("  https://github.com/CCAgentOrg/bank-in-domains")
    B("  https://github.com/captn3m0/bank.in")
    B("  https://github.com/razorpay/ifsc")
    B("  https://github.com/CCAgentOrg/bank-registry")
    B("")
    B("RELATED")
    B("  https://cyber.cashlessconsumer.in/pages/bank-in-report.html")
    B("  https://bankin-report.cashlessconsumer.in/")
    B("")
    (ROOT / "llms-full.txt").write_text("\n".join(F), encoding="utf-8")

    # ---- sitemap ----
    sm = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>{BASE}/</loc>
    <lastmod>{snap}</lastmod>
    <changefreq>daily</changefreq>
    <priority>1.0</priority>
  </url>
  <url>
    <loc>{BASE}/explore.html</loc>
    <lastmod>{snap}</lastmod>
    <changefreq>daily</changefreq>
    <priority>0.8</priority>
  </url>
  <url>
    <loc>{BASE}/review.html</loc>
    <lastmod>{snap}</lastmod>
    <changefreq>daily</changefreq>
    <priority>0.6</priority>
  </url>
  <url>
    <loc>{BASE}/quality.html</loc>
    <lastmod>{snap}</lastmod>
    <changefreq>daily</changefreq>
    <priority>0.6</priority>
  </url>
  <url>
    <loc>{BASE}/regulatory.html</loc>
    <lastmod>{snap}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>0.7</priority>
  </url>
  <url>
    <loc>{BASE}/about.html</loc>
    <lastmod>{snap}</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.5</priority>
  </url>
  <url>
    <loc>{BASE}/monthly/</loc>
    <lastmod>{snap}</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.6</priority>
  </url>
  <url>
    <loc>{BASE}/bank/</loc>
    <lastmod>{snap}</lastmod>
    <changefreq>daily</changefreq>
    <priority>0.5</priority>
  </url>
  <url>
    <loc>{BASE}/hosts/</loc>
    <lastmod>{snap}</lastmod>
    <changefreq>daily</changefreq>
    <priority>0.7</priority>
  </url>
  <url>
    <loc>{BASE}/docs/</loc>
    <lastmod>{snap}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>0.6</priority>
  </url>
  <url>
    <loc>{BASE}/docs/agents.html</loc>
    <lastmod>{snap}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>0.5</priority>
  </url>
  <url>
    <loc>{BASE}/docs/sources.html</loc>
    <lastmod>{snap}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>0.5</priority>
  </url>
  <url>
    <loc>{BASE}/docs/methodology.html</loc>
    <lastmod>{snap}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>0.5</priority>
  </url>
  <url>
    <loc>{BASE}/docs/data.html</loc>
    <lastmod>{snap}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>0.5</priority>
  </url>
__BANK_URLS__
</urlset>
"""
    bank_urls = []
    master_doc = load("master/active-banks.json") or {}
    lookup_doc = load("data/lookup.json") or {}
    for b in sorted(master_doc.get("banks") or [], key=lambda x: x.get("id") or ""):
        bid = b.get("id")
        if bid:
            bank_urls.append(f"  <url><loc>{BASE}/bank/{bid}.html</loc><lastmod>{snap}</lastmod></url>")
    for o in sorted(lookup_doc.get("others") or [], key=lambda x: x.get("d") or ""):
        d = o.get("d")
        if d:
            bank_urls.append(f"  <url><loc>{BASE}/bank/{d}.html</loc><lastmod>{snap}</lastmod></url>")
    for apex in sorted((inc.get("by_apex") or {}).keys()):
        bank_urls.append(f"  <url><loc>{BASE}/bank/incidents/{apex}.html</loc><lastmod>{snap}</lastmod></url>")
    bank_urls.append(f"  <url><loc>{BASE}/bank/incidents/</loc><lastmod>{snap}</lastmod></url>")
    bank_urls.append(f"  <url><loc>{BASE}/bank/incidents/timeline.html</loc><lastmod>{snap}</lastmod></url>")
    for p in sorted((ROOT / "monthly").glob("2*.html")) if (ROOT / "monthly").exists() else []:
        bank_urls.append(f"  <url><loc>{BASE}/monthly/{p.name}</loc><lastmod>{snap}</lastmod><changefreq>monthly</changefreq></url>")
    if intel_index_html or intel_posts:
        latest_intel = max((p["date"] for p in intel_posts if p["date"]), default=snap)
        bank_urls.append(f"  <url><loc>{BASE}/intel/</loc><lastmod>{latest_intel}</lastmod><changefreq>daily</changefreq><priority>0.7</priority></url>")
        for p in intel_posts:
            bank_urls.append(f"  <url><loc>{p['url']}</loc><lastmod>{p['date'] or snap}</lastmod><changefreq>weekly</changefreq><priority>0.6</priority></url>")
    sm = sm.replace("__BANK_URLS__", "\n".join(bank_urls))
    (ROOT / "sitemap.xml").write_text(sm, encoding="utf-8")

    print(f"wrote llms.txt ({len(lines)} lines), llms-full.txt ({len(F)} lines), sitemap.xml (snapshot {snap})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
