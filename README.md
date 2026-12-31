# bank.in — Birth & Death Registry

Static census of India's `.bank.in` namespace: every apex bank, every host, alive or gone. Live at **https://bankregistry.cashlessconsumer.in/**.

Snapshot: the date in `data/stats.json` (rebuilt daily; currently 18,494 hosts across 1,616 banks).

## What it shows

The portal is organised for four browsing personas — a bank customer, a journalist/researcher, a policymaker/regulator and a data developer — with persona entry points on the Overview, consistent top navigation (Find your bank · Incidents timeline · RBI rules) on every static page, a skip-to-content link, and plain-language explanations throughout. Primary tabs are objective dashboards; every technical check carries a `?` button that explains it in plain English; the full records sit behind them. The layout is checked at desktop (1280px) and mobile (390px): navigation stays on one row, wide static estate tables scroll inside their card instead of overflowing the page, links are underlined, and status text/pills meet WCAG AA contrast.

- **Overview** (default tab) — persona-led dashboard: masthead actions for **Find your bank** and the **Cyber incidents timeline**, a "Check your bank" search box with direct links to the timeline, RBI rules map and method, an interactive four-persona chooser (Bank customer, Journalist · researcher, Policymaker · regulator, Data · developer) that swaps a focused panel of live stats and task links, seven objective cards (email spoofing, HTTPS, DNS hijack, public test portals, exposed files, domain life, RBI mandate), each with the headline number, a plain-language line and a link to the detailed evidence, plus a **Latest cyber incidents** pulse showing the newest six entries from the all-bank record with links to the timeline.
- **Find your bank** — per-bank lookup and the Bank Kundli in one tab: search by bank name, IFSC code (full code or 4-letter prefix) or `.bank.in` domain, or browse the A–Z index of active banks and other `.bank.in` domains. A selected bank opens with an **In plain English** verdict card (status-coloured pass count, plain-language red flags/warnings such as "Email spoofing protection missing", links to the bank's incident page and the About method) followed by the plain-language trust checklist (email spoofing protection, SPF, DKIM, DNSSEC, website security, public test portals, exposed files) and the full Bank Kundli inline — reviewed bank profile facts (when available; see `docs/bank-facts.md`), contact details (website, email, support numbers), legal & listing (CIN, GSTINs on record by state, and for listed banks NSE/BSE ticker, ISIN and links to NSE/BSE and SEBI filings), life record, trust signals, cyber incidents (when the bank has any), facts, estate hosts. Backed by `data/lookup.json` (1,610 active banks + 43 other apexes). Standalone per-apex pages remain at `bank/<apex>.html`, with a cyber-incidents subpage at `bank/incidents/<apex>.html` for banks with recorded incidents.
- **Census** — searchable, filterable registry of every apex bank (WHOIS `created` birth dates, DNSSEC, registrant, host-count) and 18,494 hosts (status, first-seen date, page title). Expand a bank to see its hosts.
- **Timeline** — births by month (WHOIS registration dates), census discoveries by month, top hostname prefixes, top registrants.
- **Death registry** — hosts verified dead (resolved in our ledger, then answered with no address — NXDOMAIN or empty answer — at the latest daily recheck), plus banks whose every host is silent.
- **Trivia** — oldest/newest bank, biggest estate, longest hostname, median estate, default-cPanel silhouettes, unregistered ghosts, census-only apexes.
- **Reports** — consumer/regulatory reading of the same data:
  - *DNSSEC gap* — signed share on registered apexes (17%) and coverage by institution type (Private 79%, PSB 71%, SFB 77% vs DCCB 2%, SCB 3%), plus the largest unsigned estates.
  - *Public test estates* — alive hosts whose DNS label carries a UAT/test/staging/QA/dev token, by bank.
  - *HTTPS gap* — hosts in our probe ledger that resolve but did not complete an HTTPS request.
  - *Default hosting hostnames* — alive hosts on cPanel/mail furniture (cpanel, webmail, autodiscover…), by bank.
  - *Hygiene scoreboard* — banks carrying multiple independent warnings at once.
- **About & method** — how to read the portal, help glossary of every check, why the registry exists (from the published `.bank.in` audit), how it is built, and what it measures. Includes a **Data & downloads** section linking the CSV exports, JSON datasets (`incidents.json`, `lookup.json`, `banks.json`, `stats.json`, `master/active-banks.json`), `llms.txt` and `sitemap.xml`.
- **Email trust** — DMARC policies (spoofable leaderboard), SPF strictness, DKIM selectors, MTA-STS / TLS-RPT / DANE / BIMI, and dormant-apex lockdown, from `data/probes/*.json`.
- **Changes** — daily change feed, newest day first (new hosts, deaths, revivals, new banks, cert expiry, grade drops; rolling 60 days in `data/changes.json`) plus automated alerts (`data/alerts.json`: exposed admin paths, admin-like new hostnames, soon-expiring certs).
- **States** — IFSC branch coverage by state (42 states, 183,208 branch records from razorpay/ifsc), joined to `.bank.in` apexes — largest banks per state, co-op/DCCB vs PSB mix.
- **Bank Kundli** — rendered inline in the Find your bank tab for every bank/apex (contact block in a standard format — website, email addresses and support numbers harvested from the bank's own public website pages; legal & listing block — CIN, GSTINs on record by state, and for listed banks NSE/BSE ticker, ISIN and links to NSE/BSE filings and SEBI pages; life record: WHOIS created, first seen, dead hosts; trust signals: DNSSEC, DMARC, SPF, DKIM, MTA-STS, DANE, BIMI, CAA, IPv6, security.txt, web grade; IFSC identity; facts; estate hosts) plus A–Z letter-filtered browsing of all active banks and other unmatched `.bank.in` domains. A static standalone copy per apex remains at `bank/<apex>.html` (contact block, legal & listing block, life record, trust signals, cyber incidents, IFSC identity, estate table), and `bank/` is a generated static A–Z index. **Cyber incidents** — every `.bank.in` apex in the lookup gets a subpage at `bank/incidents/<apex>.html`, linked from its kundli and listed in the index at `bank/incidents/`, with a cross-bank chronological timeline at `bank/incidents/timeline.html` (newest first, grouped by year, jump-to-year nav, free-text search and status filter, result count). Banks with recorded incidents (all-time public record) list them with claim status and verification level; banks with none show an explicit swept-clean page (noindex, kept out of the sitemap). The seed is hand-curated (`data/incidents-source.json`); `scripts/build_incidents.py` validates bank ids/apexes against `data/lookup.json` and writes the normalized index `data/incidents.json` plus the pages. Every row carries a claim status (bank-confirmed / regulator-confirmed / verified by our bench / defacement verified / reported / under verification / claim unverified) and an L0–L4 claimbook level — a leak-site listing is never treated as proof of a breach.
- **Monthly reports** — `monthly/<YYYY-MM>.html` + `.md` per month (births, discoveries, change events), index at `monthly/`.
- **Regulatory mapping** — `regulatory.html`: each registry signal mapped to the RBI / CERT-In obligation it bears on (`.bank.in` migration circular, 2026 cybersecurity framework directions, CERT-In 2022 directions) with RTI hooks.
- **Data quality & verification** — `quality.html`: generated by `scripts/build_quality.py` from the probes plus bank-fact and incident verification status, written alongside `data/quality.json` and refreshed in the daily pipeline.
- **Change intel** — `intel/`: curated blog of explainer posts on what changed in the `.bank.in` registry (index `intel/index.html`, posts `intel/<slug>.html`, posters `intel/posters/<slug>.png`, feed `intel/feed.xml`, machine index `data/intel/index.json`). Generated by `scripts/build_intel_blog.py` from `data/intel/posts/<slug>.json`; posts publish only after human approval of a preview poster via `scripts/intel_publish.py` (see [`docs/change-intel.md`](docs/change-intel.md)). Linked from the top tabs and every static page nav.
- **About & credits** — `about.html`: who publishes the registry, how the daily pipeline builds it, sources credited, corrections/reuse notes, and the **Support by Jarvislabs** card. Jarvislabs Token Factory inference (`jarvislabs/deepseek-v4.1-flash-1214`) powers the bank-facts scout/verifier/reviewer agent chain and the hourly source-freshness watch. The card follows the Jarvislabs brand guidelines (one-word name with capital J, approved stats only, Geist/Geist Mono, dark surface `#0a0a0f` with `#4477e0` accent, logo at ≥24px height). Linked from every site footer, `llms.txt` and `sitemap.xml`.
- **Downloads & badges** — `data/exports/{banks,hosts,reports,summary,contacts,legal}.csv`, `data/badges/<apex>.json` (shields.io endpoint badges), and the raw JSON files under `data/` and `master/`.
- **IFSC identity** — each bank's row shows its IFSC bank code (e.g. `icici.bank.in` → `ICIC`) and the expandable detail carries the official IFSC bank name, bank type and branch count from the razorpay/ifsc directory. Search accepts a full IFSC (the 4-letter bank prefix is matched, e.g. `HDFC0000001` → HDFC Bank's apexes). 1,228 of 1,574 active-bank apexes match an IFSC bank code.
- **Active banks** (tab) / **Active-bank master** — [`master/`](master/README.md) holds the canonical register of active Indian banks (1,291 records: RBI-listed commercial/RRB/SCB banks + IFSC-directory co-operatives, with IFSC codes, branch counts by state, `.bank.in` apexes, websites and host counts). Open gaps are queued for human/agent review in [`review.html`](https://bankregistry.cashlessconsumer.in/review.html): pick a candidate, search the bank index, flag a legacy code, then raise a PR straight from the page (fine-grained GitHub token) or export decisions and run `scripts/review_submit.py`.

## Permalinks

Every view is deep-linkable and the address bar tracks what you're looking at (browser back/forward works; the nav and section headers carry a **Copy link** button). Scheme:

| URL | Opens |
| --- | --- |
| `/` or `?tab=overview` | Overview dashboard |
| `?tab=bank&bank=<id>` | A bank's consumer profile (e.g. `?tab=bank&bank=hdfc-bank-limited`) |
| `?tab=bank&q=<query>` | Find-your-bank search (name, IFSC, domain) |
| `?tab=census&view=banks\|hosts&q=&status=&sort=&page=&expanded=<apex>` | Census explorer with filters, page and expanded bank row |
| `?tab=states&state=<state>` | States tab with that state selected |
| `?tab=master&mq=&mcat=&msort=&mpage=&mexpanded=<id>` | Active-bank master with search/category/sort/page/expanded row |
| `?tab=reports\|email\|changes\|about\|timeline\|deaths\|trivia` | Any other tab |
| `bank/<apex>.html` | Static per-bank Kundli page (permanent URL) |
| `bank/incidents/<apex>.html` | Per-bank cyber-incidents subpage (permanent URL; every apex) |
| `bank/incidents/` | Index of banks with recorded cyber incidents |
| `bank/incidents/timeline.html` | Cross-bank chronological timeline of all recorded cyber incidents (newest first, by year) |
| `intel/` | Change intel blog index (generated; `intel/<slug>.html` posts, `intel/feed.xml` RSS) |

Legacy `#<tab>` hash links and bare `?q=` links still resolve. Implemented in `assets/app.js` (`parseBankRegistryUrl` / `syncUrl` / `wirePermalinks`).

## Definitions

| Status | Meaning |
|---|---|
| **Alive** | Resolves now (captn3m0 live DNS, 2026-12-15) or in our probe ledger |
| **Silent** | In the ever-seen corpus, no live address at the latest recheck |
| **Dead** | Probed resolving in our ledger, now answers with no address (NXDOMAIN or empty answer) at the latest recheck |

DNS has no death certificates; the recheck tombstones are the closest thing. Our probe ledger freezes each row's probe result at first discovery — it is a discovery ledger, not a liveness time-series.

## Sources

- `CCAgentOrg/bank-in-domains` — daily probe ledger (`data/bank_domains_status.csv`)
- `captn3m0/bank.in` — WHOIS/delegation registry (`domains.csv`), passive hostname corpus (`hostnames.txt`), live DNS (`hostnames-live.txt`)
- Our census first-seen dates come from `bank-in-domains` git history (Jun–Dec 2026)
- Death recheck: fresh DNS re-check of suspect deaths, run daily (`scripts/recheck_deaths.py`); a host is only called dead on NXDOMAIN or NOERROR-without-address (verified against AAAA), and SERVFAIL/timeouts keep the prior verdict
- IFSC identity: `razorpay/ifsc` release v2.0.62 — bank directory (`banks.json`, `sublet.json`, `IFSC-list.json`) and bank names resolved via `ifsc.razorpay.com`; 1,389 named IFSC bank codes, 183,214 branch records. Matching is by WHOIS registrant name (weighted token score, threshold 0.7); unmatched/ambiguous results stay in `cache/ifsc_review.json` (512 review + 39 no-registrant apexes). The IFSC directory has no entry for some banks (e.g. Slice SFB, several state/district co-ops), so not every apex is anchored.- RBI *List of Banks in India* — `data/upstream/rbi-banklist.json`, fetched daily (`scripts/fetch_rbi_banklist.py`); 157 active banks across PSB, private, foreign, SFB, PB, RRB, SCB and LAB categories, with website apexes.
- Bank contact details — `data/contacts.json`, built by `scripts/build_contacts.py`: a read-only crawl of each active bank's own public website (official RBI-list website, else its `.bank.in` apex; home page plus up to four contact/grievance pages). Every active bank has a standard record — website, email(s), support number(s), source pages, fetched date and status. Missing/unreachable values stay explicitly empty rather than guessed.
- Bank legal & listing details — `data/legal.json`, built by `scripts/build_legal.py` from `master/legal-seed.json` (source-cited CIN and listing data) and `master/gstin-registry.json` (cleaned GSTIN harvest from the public GSTIN directory). Every active bank has a standard record: CIN (value + source, or `not_applicable` with reason for co-operatives, RRBs, foreign branches and nationalised PSBs; SBI has a CIN), GSTINs on record (representative value + full state-wise list, or `not_found`/`ambiguous`), and for NSE/BSE-listed banks the NSE symbol, BSE scrip code, ISIN, listing date and links to NSE/BSE announcements and SEBI filings/SCORES.
- Reviewed bank profile facts — `data/bank-facts.json`, derived by `scripts/build_bank_facts.py` from `master/bank-facts/<bank-id>.json`. A Scout, two blind Verifiers and a Reviewer check profile fields (legal name, establishment, HQ, ownership, parent/sponsor, MD/CEO, co-op registration, DICGC cover, former names); only reviewer-accepted claims with fetched sources are published, with basis and review dates. See `docs/bank-facts.md` and the generated `docs/bank-facts-census.md`.

## Daily refresh

A GitHub Actions workflow (`.github/workflows/refresh.yml`) rebuilds the registry every day at 04:00 UTC (09:30 IST), after the bank-in-domains daily refresh has pushed its updated probe ledger. It refreshes the captn3m0/bank.in upstream snapshot, regenerates first-seen dates from bank-in-domains git history, re-checks suspect deaths, and rebuilds the JSON + reports. If nothing changed it does not commit.

A local equivalent is `scripts/refresh.sh` (also hooked at the end of `../bank-in-domains/scripts/zo_refresh.sh`).

## Incident watch (automated)

The all-time cyber-incident ledger (`data/incidents-source.json`) is reviewed periodically by the scheduled incident-watch agent (daily 11:00 IST via a Zo automation; runbook in [`docs/incident-watch.md`](docs/incident-watch.md)). The agent discovers and directly verifies candidates, writes a batch, and runs the deterministic gate/apply helper:

```bash
python3 scripts/incident_watch.py context --lookback-days 4
python3 scripts/incident_watch.py resolve "Saraswat Co-operative Bank"
python3 scripts/incident_watch.py validate cache/incident-watch/2026-12-28.json
python3 scripts/incident_watch.py apply cache/incident-watch/2026-12-28.json --commit --push
```

`scripts/incident_watch.py` enforces the binding editorial bar (sources required, status/level coherence, no leak-site-only upgrades, PII-free wording, canonical bank ids/apexes), dedupes idempotently against the existing ledger, rebuilds `build_incidents.py` → `build_kundli.py` → `build_exports.py` → `build_quality.py` → `build_llms.py` → `check_catalog.py`, records each applied run in `master/incident-watch-log.json`, and commits/pushes only incident-related paths (including `data/quality.json` and `quality.html`) (`AGENTS.md` and `archive/` are never touched). Open follow-up items live in `master/incident-watch.json`.

## Change intel (daily 10:00 IST)

The generated blog at `/intel/` carries curated change-intel posts (`docs/change-intel.md`). The daily 10:00 IST Telegram automation collects (`scripts/change_intel.py collect`), analyses (`scripts/intel_agent.py analyze`) and sends a digest; candidates stay in gitignored `cache/change-intel/`. A preview poster (`scripts/change_poster.py render --id <id>` → gitignored `assets/change-posters/<date>-<slug>/renders/poster.png`) is rendered on request; only after explicit human approval of that poster does `scripts/intel_publish.py publish --id <id> --approve --push` write `data/intel/posts/<slug>.json`, copy the poster to `intel/posters/`, run `scripts/build_intel_blog.py` and commit/push the intel paths. `build_intel_blog.py` also runs in the daily refresh after `build_quality.py` and before `build_llms.py`, and `intel/` + `data/intel/` are tracked commit paths.

## Rebuild

```bash
python3 scripts/fetch_ifsc.py   # downloads razorpay/ifsc release → cache/, resolves names, writes data/ifsc_dir.json (rarely needed; monthly)
python3 scripts/map_ifsc.py     # matches apexes by registrant → data/ifsc_map.json (+ cache/ifsc_review.json)
python3 scripts/build_contacts.py  # harvest bank contact directory → data/contacts.json (read-only bank website crawl; --refresh, --limit, --max-age-days)
python3 scripts/build_legal.py      # rebuild legal & listing records → data/legal.json (from master sources)
bash scripts/refresh.sh         # full daily rebuild: upstream fetch → history → death recheck → build → reports → commit/push
```

`scripts/refresh.sh` is the daily entrypoint. It runs `fetch_upstream.py` (captn3m0 snapshots), `extract_history.py` (first-seen from bank-in-domains git), `recheck_deaths.py`, `build.py`, `reports.py`, commits `data/` and pushes. The `bank-in-domains` daily pipeline (`zo_refresh.sh`, 08:00 IST automation) calls it as its final step after pushing the day's probe ledger — so the site refreshes every day automatically. `SNAPSHOT` in `build.py` is `date.today()`; no date strings are hand-maintained.

First-time setup also needs `data/ifsc_dir.json` and `data/ifsc_map.json` (both committed).

Inputs (see `scripts/build.py` header): `../bank-in-domains/data/bank_domains_status.csv`, `cache/lifecycle.json`, `cache/dead_verify.json`, `data/upstream/*`. Outputs `data/hosts.json`, `data/banks.json`, `data/stats.json`.

`cache/` is gitignored (regenerated intermediates); `data/upstream/` holds the raw upstream files for provenance.

## Probe CLI (`scripts/bankprobe.py`)

Read-only DNS/HTTP probes over the `.bank.in` apexes, runnable from the local sandbox or the ocitwo Mumbai vantage, plus a PR helper:

```bash
python3 scripts/bankprobe.py probe dmarc --vantage ocitwo            # → data/probes/dmarc.json (all registered apexes)
python3 scripts/bankprobe.py probe spf --limit 20                    # quick local sample
python3 scripts/bankprobe.py probe securitytxt --vantage ocitwo      # HTTP probes: use ocitwo (Indian vantage)
python3 scripts/bankprobe.py pr --branch probe/dmarc-baseline \
    --title "probe: DMARC baseline" --body-file body.md --path data/probes/dmarc.json
python3 scripts/bankprobe.py catalog --list                          # data catalog table
```

For estate-scale HTTP/TLS and exposed-path sweeps, `scripts/probe_sweep.py` maintains a resumable cursor over all alive hosts (`s == "a"` in `data/hosts.json`), running one bounded slice at a time (`--kind auto --slice-size 1600 --workers 96 --commit --push`) and merging into `data/probes/{web,exposed}.json`; it wraps and increments a cycle count at the end so repeated runs keep the estate fresh. Scheduled OpenCode automations and the remaining surface-sweep backlog are listed in [`docs/automation-backlog.md`](docs/automation-backlog.md).

Probe kinds: `dmarc`, `spf`, `dkim`, `mail` (MX/STS/TLS-RPT/DANE/BIMI), `dnssec` (chain), `caa`, `ns`, `ipv6`, `securitytxt`, `cname` (dangling candidates). Plus estate-scale probe scripts: `scripts/webprobe.py` (HTTP/TLS: headers grade, HSTS, redirect, cert expiry/chain/SAN, TLS version, cookies, trackers, server/CDN → `data/probes/web.json`), `scripts/exposed.py` (well-known exposed-path checks on alive hosts → `data/probes/exposed.json`), `scripts/benchmarks.py` (control-group comparison → `data/probes/benchmark.json`). Output JSON: `{probe, schema, generated_at, vantage, apex_count, summary, results}` (results keyed by apex; sums stay deterministic so unchanged runs don't rewrite the file). Default apex list = `reg: true` apexes in `data/banks.json`; `--apex-list FILE` / `--limit N` override. `--vantage ocitwo` uploads the script + apex list to the Mumbai VM, runs the same code there, pulls the JSON back and labels the vantage. The `pr` subcommand creates a branch, stages the named paths, commits, pushes and opens a GitHub PR with `gh`.

## Active-bank master (`master/`)

[`master/`](master/README.md) is the canonical register of active Indian banks (one record per bank: category, IFSC codes, branch footprint by state, `.bank.in` apexes, websites, host counts), built by `scripts/build_master.py` from the RBI List of Banks in India + the razorpay/ifsc directory + the `.bank.in` census. Legacy/merged IFSC codes go to `master/legacy.json`; unmatched apexes and unbound banks go to `master/review-queue.json`.

Review gaps at **https://bankregistry.cashlessconsumer.in/review.html** (source `review.html` + `assets/review.js`): pick a candidate, search the bank index, flag a legacy code — then **Raise PR** from the page (bring a fine-grained GitHub token; nothing else needs a backend) or download `decisions.json` and run the CLI:

```bash
python3 scripts/review_submit.py decisions.json        # merge → master/overrides.json + rebuild master/
python3 scripts/review_submit.py decisions.json --pr   # + branch, commit, push, open PR with gh
```

Human/agent decisions live in `master/overrides.json`; everything else in `master/` is rebuilt daily.


## Data catalog

`data/catalog.json` classifies every file under `data/` as **static** (manual refresh: IFSC reference) or **moving** (daily `upstream` snapshots, daily `derived` JSON, `probe/*.json` outputs), with role, source, producer, cadence, consumer and schema per file. `scripts/check_catalog.py` (also run by `refresh.sh` and the daily workflow) fails when a data file is uncataloged, a catalog entry is missing, or an entry is malformed. Run `python3 scripts/check_catalog.py --list` for the table.

## Builders and outputs

Daily (in order, wired into `scripts/refresh.sh` and `.github/workflows/refresh.yml`):

| Script | Output |
|---|---|
| `scripts/build.py` | `data/hosts.json`, `data/banks.json`, `data/stats.json` |
| `scripts/reports.py` + `scripts/probe_reports.py` | `data/reports.json` (DNSSEC gap, test/UAT, HTTPS gap, hosting, hygiene scoreboard, DMARC/SPF/DKIM/mail/dormant, DNSSEC probe, CAA, IPv6, NS, CNAME, security.txt, web, exposed, comparison, hall of fame/shame, benchmark) |
| `scripts/build_master.py` | `master/` (active-bank register) |
| `scripts/build_ifsc_states.py` | `data/ifsc_states.json` (state-level coverage) |
| `scripts/build_exports.py` | `data/exports/*.csv`, `data/badges/<apex>.json` |
| `scripts/changes.py` | `data/changes.json` (daily diff vs last committed snapshot, rolling 60 days) |
| `scripts/alerts.py` | `data/alerts.json` |
| `scripts/build_lookup.py` | `data/lookup.json` (consumer bank lookup index: master banks + plain-language trust facts + contact block) |
| `scripts/build_incidents.py` | `data/incidents.json` + `bank/incidents/<apex>.html` + `index.html` + `timeline.html` (cyber-incident index, subpages, chronological timeline) |
| `scripts/build_contacts.py` | `data/contacts.json` (standard contact directory: website, email, support numbers for every active bank) |
| `scripts/build_legal.py` | `data/legal.json` (CIN, GSTINs, listing ticker and SEBI/exchange filing links for every active bank) |
| `scripts/build_bank_facts.py` (manual/agent-gated) | `data/bank-facts.json` (reviewed bank profile facts; rebuilt after `scripts/fact_ops.py apply`) |
| `scripts/build_kundli.py` | `bank/<apex>.html` (one per apex; includes reviewed Bank profile block when facts exist) |
| `scripts/build_monthly.py` | `monthly/<YYYY-MM>.{html,md}` + `monthly/index.html` |
| `scripts/build_quality.py` | `quality.html` + `data/quality.json` (data quality & verification page, generated from probes + fact/incident verification status) |
| `scripts/build_intel_blog.py` | `intel/index.html`, `intel/<slug>.html`, `intel/feed.xml` + `data/intel/index.json` (Change intel blog from `data/intel/posts/*.json`; posts published via `scripts/intel_publish.py publish --id <id> --approve --push`) |
| `scripts/build_llms.py` | `llms.txt`, `llms-full.txt`, `sitemap.xml` (includes `/intel/` and posts when present) |

## Hosting

GitHub Pages, branch `main`, root. Static files only: `index.html`, `review.html`, `regulatory.html`, `about.html`, `quality.html`, `bank/`, `monthly/`, `assets/` (CSS + JS + brand marks), `data/` (JSON/CSV/badges), `master/`. Generated do-not-hand-edit paths: `quality.html`, `data/quality.json`, `bank/`, `bank/incidents/`, `monthly/`, `intel/` (`intel/index.html`, `intel/<slug>.html`, `intel/posters/`, `intel/feed.xml`), `data/intel/index.json`, `llms.txt`, `llms-full.txt`, `sitemap.xml`.

## AEO / GEO (AI-engine surfaces)

Generated daily by `scripts/build_llms.py` (wired into `refresh.sh` and the GHA workflow, committed with the data):

- `llms.txt` — concise LLM-friendly map per https://llmstxt.org (snapshot numbers, pages, dataset links, definitions, sources)
- `llms-full.txt` — expanded plain-text digest: totals, report tables, master categories, trivia, catalog, method
- `sitemap.xml` — both public pages with snapshot `lastmod`
- `robots.txt` — static; explicitly allows AI crawlers (GPTBot, OAI-SearchBot, ClaudeBot, PerplexityBot, Google-Extended, …)
- `index.html` / `review.html` carry JSON-LD (`WebSite` + `SearchAction`, `Dataset` with distributions, `FAQPage`, `WebPage`, `BreadcrumbList`), OG/Twitter meta, `rel=alternate` link to `llms.txt`
- Search deep links: `/?q=axis` and `/?tab=reports` (handled in `assets/app.js`)

### AEO / GEO (machine-readable surfaces)

Generated by `scripts/build_llms.py` on every refresh from the live snapshot (wired into `refresh.sh` and the daily workflow):

- `llms.txt` — concise map following the [llmstxt.org](https://llmstxt.org) spec: snapshot totals, key findings, dataset links, definitions, sources.
- `llms-full.txt` — expanded plain-text digest (all totals, DNSSEC by type, test/UAT estates, HTTPS gap, hosting prefixes, hygiene scoreboard, master counts, trivia, catalog).
- `sitemap.xml` — both public pages with snapshot `lastmod`.
- `robots.txt` — all crawlers allowed; AI crawlers (GPTBot, OAI-SearchBot, ClaudeBot, PerplexityBot, Google-Extended, CCBot, …) explicitly listed; points at the sitemap.

`index.html` and `review.html` carry JSON-LD (`WebSite` + `SearchAction`, `Dataset` with distributions, `WebPage`, `FAQPage` / `BreadcrumbList`), Open Graph / Twitter meta, `rel=alternate` to `llms.txt`, and meta robots (`max-snippet:-1,max-image-preview:large`). `?q=<term>` deep-links into the census search; `?tab=<name>` opens a tab.
