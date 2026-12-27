# bank-registry

Static GitHub Pages site: **https://bankregistry.cashlessconsumer.in/** (repo `CCAgentOrg/bank-registry`, branch `main`, Pages root).

Birth & death census of India's `.bank.in` namespace, rebuilt daily (snapshot date in `data/stats.json`; currently ~18,125 hosts across ~1,609 apex banks). Daily refresh: `scripts/refresh.sh`, also invoked from `../bank-in-domains/scripts/zo_refresh.sh` after the bank-in-domains push (08:00 IST automation).

## Layout

- `index.html` — shell with primary objective tabs (Overview dashboard · Find your bank · Security checks · Email trust · Changes · About) plus a Detailed records row (Census · Active banks · Timeline · Death registry · States · Trivia); links to `review.html`, `regulatory.html`, `monthly/`. Every technical check has a `?` help popover (glossary in `assets/app.js` `HELP`; kundli pages carry a `title` tooltip + glossary `<details>`)
- `assets/style.css`, `assets/app.js` — no-dependency frontend; fetches JSON at load (`data/stats.json`, `banks.json`, `hosts.json`, `reports.json`, `changes.json`, `ifsc_states.json`, `alerts.json`, `data/probes/{dmarc,spf,dkim,mail}.json`, `data/lookup.json`). Find your bank tab renders the Bank Kundli inline from `data/lookup.json` (life record, trust signals, facts, estate hosts from `state.byBank`) with A–Z letter browse + search over active banks and `others`; no separate kundli index link in nav. Permalink state in the query string (`?tab=bank&bank=<id>&apex=<apex>`, `?tab=bank&apex=<apex>`, `?tab=bank&q=`, `?tab=census&view=&q=&status=&sort=&page=&expanded=`, `?tab=states&state=`, `?tab=master&mq=&mcat=&msort=&mpage=&mexpanded=`) via `parseBankRegistryUrl`/`applyUrlState`/`syncUrl`, with popstate support and 🔗 Copy link buttons (`data-copyurl`)
- `assets/kundli.css` — style for per-bank Kundli pages (incl. `.kp.warn` status pill + `.kincbadge` incident badge)
- `bank/<apex>.html` + `scripts/build_kundli.py` — static standalone Bank Kundli page per apex (Contact block — website, email, support numbers; life record, trust signals, cyber incidents when present, IFSC identity, facts, estate table); `bank/index.html` is a generated static A–Z searchable index (master banks → kundli links + incident badge links + unmatched apexes). The primary UI is the inline kundli in the Find your bank tab (`incidentKsecHtml` + `loadIncidents()` in `assets/app.js`); these pages are the permalink/SEO copies and sitemap targets.
- `bank/incidents/<apex>.html` + `bank/incidents/index.html` + `bank/incidents/timeline.html` + `scripts/build_incidents.py` — cyber-incident subpage for EVERY .bank.in apex (1616 pages; bank apexes + unmatched others) plus the incidents-by-bank index and a cross-bank chronological `timeline.html` (all incident rows newest first, grouped by year, year jump-nav; empty-apex banks link to primary source): banks with recorded incidents (ALL-TIME public record per `docs/deep-research.md`) list them with claim status (bank-confirmed / regulator-confirmed / verified by our bench / defacement verified / reported / under verification / claim unverified) and claimbook level (L0–L4); banks with none get an explicit clean page showing their deep-sweep status (`noindex,follow`, excluded from sitemap). Seed: `data/incidents-source.json` (hand-curated — edit to add incidents; includes `status_keys`); build_incidents validates bank ids/apexes against `data/lookup.json`, writes `data/incidents.json` (index grouped by bank/apex, counts, status classes) and the pages + index + `timeline.html`, deleting stale ones. Runs BEFORE build_kundli.py in refresh order.
- `monthly/<YYYY-MM>.{html,md}` + `monthly/index.html` + `scripts/build_monthly.py` — monthly reports (births, discoveries, change events)
- `regulatory.html` — regulatory mapping (RBI `.bank.in` circular, RBI 2026 cybersecurity directions, CERT-In 2022 directions) with RTI hooks; live numbers from `data/reports.json`
- `review.html` + `assets/review.js` — Review → PR page: browse `master/review-queue.json`, decide (ignore apex, flag legacy/nonbank/active, create bank), decisions in localStorage, Raise PR via fine-grained GitHub token or download `decisions.json`
- `scripts/review_submit.py DECISIONS.json [--pr]` — merges decisions into `master/overrides.json`, rebuilds master, optionally branch/commit/push/`gh pr create`
- `scripts/research_unmapped.py run --limit N` / `apply [--dry-run]` — TokenRouter research agent maps queued apexes (`apex_review`/`apex_unmatched`) to IFSC candidates or flags new banks; decisions validate against `data/ifsc_dir.json`, write `master/overrides.json`, audit trail in `master/research-log.json` (state in gitignored `cache/research_results.json`)
- `master/` — active-bank master register (goal, schema, sources in `master/README.md`): `active-banks.json/csv`, `banks-index.json`, `legacy.json`, `review-queue.json`, `summary.json`; `overrides.json` is the only hand-edited file. Queue 2026-12-16: 512 apex_review + 39 apex_unmatched + 8 rbi_bank_unmatched + 1 ifsc_orphan; 1,291 active banks (157 RBI-listed)
- `data/tickers.json` — NSE stock tickers (symbol + ISIN) for the 41 listed banks in the registry, keyed by active-bank master id (source: NSE EQUITY_L.csv); read by `build_lookup.py` (adds `ticker`/`isin`), `build_incidents.py`, `build_kundli.py` and `assets/app.js` (ticker pills on incident pages/index, kundli facts and bank index; unlisted banks show "Not listed on NSE")
- `data/contacts.json` — standard bank contact directory (one record per active bank: `website`, `emails[{value,label,source}]`, `phones[{value,label,source}]`, `sources`, `fetched_at`, `status`); harvested read-only from the bank's own website by `scripts/build_contacts.py`
- `data/incidents-source.json` — hand-curated all-time incident ledger seed (static; grown by the deep-research sweep, 45 incidents across 35 banks at sweep start 2026-12-26); `data/sweep-state.json` — per-bank sweep state (swept date/tier/batch/searches/findings) driving clean-page and kundli sweep-status lines; `data/incidents.json` — derived incident index validated against lookup bank ids, grouped `by_bank`/`by_apex` with claim-status labels/classes. Claim-status transparency is a hard rule: leak-site listing ≠ proof of breach; never upgrade a status without published evidence (CyberOpsec ethics). Backfill sources: public reporting Dec 2023–Dec 2026, exchange filings, RBI orders, UpGuard/breach trackers.
- `data/hosts.json`, `data/banks.json`, `data/stats.json`, `data/reports.json` — core built artifacts (committed; abbreviated keys — host `{d,a,s,f,t,c,fl}`, bank `{d,reg,del,sig,created,first,ourfirst,h,a,dl,s,ht,nsc,inz,regr,ic,ifn,ift,ifb,ifs}`)
- `data/ifsc_dir.json` — IFSC bank directory: code → {name, type, sample, branches} (razorpay/ifsc v2.0.62 + ifsc.razorpay.com name lookup); `data/ifsc_map.json` — apex → IFSC identity (threshold 0.7, 1,055/1,606 matched)
- `data/ifsc_states.json` — state-level IFSC coverage (42 states, 183,208 branches; from razorpay/ifsc IFSC.csv + ifsc_dir/ifsc_map)
- `data/probes/` — probe outputs: `dmarc`, `spf`, `dkim`, `mail`, `dnssec`, `caa`, `mx`, `ns`, `ipv6`, `securitytxt`, `cname` (bankprobe.py) + `web.json` (webprobe.py), `exposed.json` (exposed.py), `benchmark.json` (benchmarks.py), `cname-hosts.json`
- `data/changes.json` — daily change feed (rolling 60 days: new_hosts, deaths, revived, new_banks, cert_expiring, grade_drops)
- `data/alerts.json` — automated signals (exposed_path, admin_hostname, cert_expiring, grade_drop, new_bank, new_host)
- `data/exports/{banks,hosts,reports,summary,contacts}.csv` — flat downloads; `data/badges/<apex>.json` — shields.io endpoint badge per bank
- `data/catalog.json` + `scripts/check_catalog.py` — manifest of every `data/` file (static/upstream/derived/probe, producer, cadence); check runs in refresh.sh + GHA
- `data/upstream/` — raw captn3m0/bank.in files (domains.csv, hostnames.txt, hostnames-live.txt, domains.txt) + `rbi-banklist.json`
- `cache/` — regenerated intermediates (gitignored): `lifecycle.json`, `dead_verify.json`, `ifsc_review.json`, `IFSC.csv` (35 MB, razorpay/ifsc)

## Scripts

- `scripts/build.py` — builds `hosts.json`, `banks.json`, `stats.json` from upstream files + bank-in-domains master CSV + cache/
- `scripts/reports.py` — builds `data/reports.json` (DNSSEC gap, test/UAT estates, HTTPS gap, default hosting hostnames, hygiene scoreboard, email trust dmarc/spf/dkim/mail/dormant, dnssec_probe, caa, ipv6, ns, cname, securitytxt, web, exposed, comparison, hall_of_fame/shame, benchmark); section logic lives in `scripts/probe_reports.py`
- `scripts/build_lookup.py` — builds `data/lookup.json` (schema 3: active banks + their `.bank.in` apexes with full kundli fields — life dates, trust checks, IFSC identity/states, host counts, and a compact `contact` block — plus `others` = 544 unmatched apexes; only `.bank.in` apexes, non-.bank.in master websites skipped)
- `scripts/build_master.py` — rebuilds `master/` (IFSC groups, RBI bank matching under same-category constraint, apexes/hosts/ifsc_states, legacy split, review queue, overrides)
- `scripts/fetch_rbi_banklist.py` — parses RBI List of Banks in India → `data/upstream/rbi-banklist.json`
- `scripts/fetch_ifsc.py` / `scripts/map_ifsc.py` — IFSC directory download (/ cache) and apex↔IFSC matching
- `scripts/build_ifsc_states.py` — IFSC.csv STATE aggregation → `data/ifsc_states.json` (skipped if cache/IFSC.csv missing)
- `scripts/fetch_upstream.py` — refresh captn3m0/bank.in snapshots → `data/upstream/`
- `scripts/extract_history.py` — recomputes `cache/lifecycle.json` from bank-in-domains git history
- `scripts/recheck_deaths.py` — DNS re-check of suspect deaths → `cache/dead_verify.json` (dead only on NXDOMAIN or NOERROR-without-address, AAAA-checked)
- `scripts/build_llms.py` — regenerates `llms.txt`, `llms-full.txt`, `sitemap.xml` (incl. bank/, monthly/, regulatory.html)
- `scripts/changes.py` — diffs today's data against git HEAD → appends/replaces today's entry in `data/changes.json`
- `scripts/alerts.py` — reads changes.json + probes → `data/alerts.json`
- `scripts/build_exports.py` — CSV exports + shields.io badges
- `scripts/build_contacts.py` — read-only crawl of each active bank's public website → `data/contacts.json` (standard website/email/support-number record for every bank; `--refresh`, `--limit`, `--only`, `--max-age-days`, `--from-cache`)
- `scripts/build_incidents.py` — incident seed → `data/incidents.json` + `bank/incidents/<apex>.html` + `index.html` + `timeline.html` (validates against `data/lookup.json`; run before build_kundli.py)
- `scripts/build_kundli.py` — per-bank pages → `bank/` (includes the Contact block from `data/contacts.json` and the incidents section from `data/incidents.json`; bank/index.html carries incident badge links)
- `scripts/build_monthly.py` — monthly report pages → `monthly/`
- `scripts/bankprobe.py` — probe CLI: `probe KIND` (dmarc, spf, dkim, mail, dnssec, caa, mx, ns, ipv6, securitytxt, cname; `--vantage local|ocitwo`) → `data/probes/<kind>.json`; `pr --branch --title --path` opens a PR via gh; `catalog` checks the catalog
- `scripts/webprobe.py` — HTTP/TLS estate probe over alive hosts → `data/probes/web.json` (headers grade, HSTS, redirect, cert expiry/issuer/chain/SAN, TLS version, cookies, trackers, server/CDN); `scripts/exposed.py` → `exposed.json` (well-known path checks, GET only); `scripts/benchmarks.py` → `benchmark.json` (control groups: banks_main, gov_in)
- `scripts/refresh.sh` — daily rebuild entrypoint: upstream → history → death recheck → rbi list → build → reports → master → ifsc_states → exports → changes → alerts → incidents → kundli → monthly → llms → catalog → commit/push
- `.github/workflows/refresh.yml` — daily auto-refresh (04:00 UTC), same pipeline
- `scripts/check_catalog.py` — catalog validation (`--list` prints table)

## Rebuild

```bash
python3 scripts/fetch_ifsc.py   # optional: refresh IFSC directory (network, ~2 min)
python3 scripts/map_ifsc.py     # re-match apexes → IFSC identity
python3 scripts/build.py        # needs ../bank-in-domains/data/bank_domains_status.csv
bash scripts/refresh.sh         # full daily pipeline + commit/push
```

Preview locally: `python3 -m http.server 8127` from project root. Snapshot date is dynamic (`date.today()`).

## Conventions

- Status codes: `a` alive, `s` silent, `d` dead (see README definitions).
- Host flags bitmask `fl`: 1 our probe DNS, 2 upstream live, 4 our HTTPS, 8 verified dead, 16 in our ledger.
- IFSC search: a query matching `^[a-z]{4}0[a-z0-9]{6}$` is reduced to its 4-letter bank prefix and matched against `ic`/`ifn`/domain/registrant/hosts.
- Disclose exposed-path hits via CyberOpsec/Narasimha rules — publish aggregates only.
