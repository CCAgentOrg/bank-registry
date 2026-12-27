# bank-registry — agent notes

Static GitHub Pages site: **https://bankregistry.cashlessconsumer.in/** — the `.bank.in` Birth & Death Registry (every Indian bank's `.bank.in` apex, host estate, trust checks, contacts, and all-time public cyber-incident record).

- Repo `CCAgentOrg/bank-registry`, branch `main`, Pages root (`CNAME` → `bankregistry.cashlessconsumer.in`). Deploy lag after push ≈ 100 s — verify live only after waiting.
- Work in the session's checkout; check `git status` / `git rev-parse --short HEAD` first. There may be stale `bank-registry-wt` worktrees elsewhere — don't assume one is current or switch to it.
- Push flow: `git fetch origin main && git rebase origin/main && git push origin HEAD:main` (local branch may not be `main`, HEAD may be detached; always push `HEAD:main`).
- Daily refresh: `scripts/refresh.sh` and `.github/workflows/refresh.yml` (04:00 UTC); also invoked from `../bank-in-domains/scripts/zo_refresh.sh` at 08:00 IST. Snapshot date is dynamic (`date.today()` in `build.py`).
- **`scripts/refresh.sh` is destructive**: starts with `git fetch origin main && git reset --hard origin/main`, hardcodes `/home/workspace/Projects/...` paths, and commits/pushes. Never run with uncommitted work; run individual scripts instead.
- **Manual-only builders**: `refresh.sh`/GHA do not run `fetch_ifsc.py`, `map_ifsc.py`, `build_contacts.py`, or `build_legal.py`. After master changes run `build_master.py`, then `build_contacts.py`/`build_legal.py` if the active-bank set or sites changed, then `build_lookup.py` → `build_incidents.py` → `build_kundli.py` → `build_exports.py` → `build_llms.py`. (`build_incidents.py` validates ids/apexes against `lookup.json`, so lookup must be rebuilt first when master/apex mapping changed.)
- **Catalog gate / no tests**: any added/removed `data/` file needs a `data/catalog.json` entry (`scripts/check_catalog.py` fails otherwise). No test suite or package manifest exists; verify by rebuilding affected artifacts, `check_catalog.py`, and `node --check assets/app.js`. Python scripts are stdlib-only except `requests` in `build_contacts.py`, `webprobe.py`, `exposed.py`.

## Current state (2026-12-27)

- Snapshot **2026-12-27** (counts move daily; trust `data/stats.json`): 18,494 hosts across **1,616 apex banks** (1,581 registered); 10,617 alive / 198 dead / 7,679 silent.
- `data/lookup.json`: **1,610 active banks** + 43 unmatched `others` apexes. Master register (`master/active-banks.json`): **1,610 active banks** (157 RBI-listed; 1,574 apexes assigned).
- **Cyber-incident ledger: 235 incidents across 128 banks / 142 apexes** (all-time public record; `docs/deep-research.md` is the running log).
- **Deep-research sweep COMPLETE (T1–T4)**: all 1,610 banks swept (50 T1 + 141 T2 + 360 T3 + 1,059 T4), 212 T4 batches. Remaining work is follow-ups only — see `## Open items`.

## Layout & architecture

### SPA (`index.html` + `assets/app.js` + `assets/style.css`)

No-dependency frontend; fetches JSON at load (`data/stats.json`, `lookup.json`, `banks.json`, `hosts.json`, `reports.json`, `changes.json`, `ifsc_states.json`, `alerts.json`, `incidents.json`, `data/probes/{dmarc,spf,dkim,mail}.json`).

- Primary tabs: **Overview** (default) · **Find your bank** · **Security checks** (`reports`) · **Email trust** · **Changes** · **About**; right-side links: **Cyber incidents** (`bank/incidents/timeline.html`), **RBI rules** (`regulatory.html`), **Monthly** (`monthly/`), **Review → PR** (`review.html`).
- Sub-tabs (Detailed records): Census explorer · Active-bank master · Timeline · Death registry · States · Trivia.
- Overview: hero with search and links to **Cyber incidents timeline**, RBI rules and method; interactive persona chooser (`.ov-persona`, `PERSONAS` + `renderPersonaPanel()`; Bank customer → `?tab=bank`; Journalist · researcher → timeline; Policymaker · regulator → `regulatory.html`; Data · developer → `?tab=about`; choice persisted in `localStorage`), seven objective cards, **Latest cyber incidents pulse** (`#ov-latest`, `renderOverviewLatest()` — newest 6 incidents; populated by `loadIncidents()`), and links to monthly/review. Masthead also carries primary actions for Find your bank and the timeline.
- Find your bank: renders the Bank Kundli inline from `data/lookup.json` (contact, legal & listing, life record, trust signals, facts, estate hosts). **"In plain English" verdict card** (`renderBankProfile()`): counts of red flags/warnings, plain-language list (uses each check's plain-language `issue` label, not the check title), links to incident page/timeline/About; classes `bank-verdict v-bad|v-warn|v-ok`; status-coloured `.count-pill.ok|.warn|.bad`. Incident blocks via `incidentKsecHtml`. Kundli has two renderers: `assets/app.js` uses compact shapes from `lookup.json`; `scripts/build_kundli.py` renders static pages from `data/contacts.json`/`data/legal.json` — update `build_lookup.py` compaction, both renderers, and `build_exports.py` when adding fields. Static estate `<table class="khosts">` is wrapped in `.ktable-wrap` (keyboard-focusable scroll region, swipe hint under 640px) so wide tables never cause page overflow; `.kfacts` labels narrow to 84px on mobile.
- About: includes **Cyber incidents** bullet and **Data & downloads** card (`#data`) linking CSV exports, JSON datasets, `llms.txt`, `sitemap.xml`.
- Accessibility/browsing conventions: `<a class="skip-link" href="#main">` at top of `index.html`, `<main id="main">`; `aria-live="polite"` on overview latest block; `.sr-only` utility in `kundli.css`; every technical check has a `?` help popover (`HELP` in `app.js`). Text links are underlined (`.khead nav.knav a`, contact/legal `.kfacts td a`, `regulatory.html` footer inside `.foot`). `--muted` is `#6d6452` and `.kp.warn` `#7a6114` to clear 4.5:1 on paper/tinted rows; don't lighten without re-running axe. `.tabs-main` keeps all primary tabs + right links on one row at 1280px; `.copy-label` hides below 1240px leaving the 🔗 icon button.
- Permalink state in query string via `parseBankRegistryUrl`/`applyUrlState`/`syncUrl` + popstate + 🔗 Copy link buttons (`data-copyurl`): `?tab=bank&bank=<id>&apex=`, `?tab=bank&q=`, `?tab=census&view=&q=&status=&sort=&page=&expanded=`, `?tab=states&state=`, `?tab=master&mq=&mcat=&msort=&mpage=&mexpanded=`.

### Static pages (generated)

- `bank/<apex>.html` + `bank/index.html` — `scripts/build_kundli.py`. Standalone Bank Kundli per apex (Contact block, legal & listing block, life record, trust signals, cyber incidents when present, IFSC identity, facts, estate, ticker). `bank/index.html` is a static A–Z searchable index with incident badges.
- `bank/incidents/<apex>.html` + `bank/incidents/index.html` + `bank/incidents/timeline.html` — `scripts/build_incidents.py`. A subpage for EVERY apex (1,616): banks with incidents list them with status + level; banks with none get an explicit swept-clean page (`noindex,follow`, not in sitemap). `index.html` is the by-bank incident index. `timeline.html` is the cross-bank chronological timeline (all 235 entries, newest first, grouped by year, "Jump to year" nav, client-side `#tl-q` search + `#tl-st` status filter + `#tl-count-out` count, back-to-top). Empty-apex banks link to the primary source instead of a bank page.
- All three builders emit a shared top nav `<nav class="knav" aria-label="Site">` — Find your bank · Incidents timeline · RBI rules (relative paths vary per depth: `../`, `../../`, `./` within `bank/incidents/`).
- `monthly/<YYYY-MM>.{html,md}` + `monthly/index.html` — `scripts/build_monthly.py`; same `.khead` + `.knav` header.
- `regulatory.html` — regulatory mapping (RBI `.bank.in` circular, RBI 2026 cybersecurity directions, CERT-In 2022 directions) with RTI hooks; masthead links to Find your bank + incidents timeline. Live numbers from `data/reports.json`.
- `review.html` + `assets/review.js` — Review → PR page for `master/review-queue.json` (localStorage decisions; GitHub token PR or `decisions.json` download); masthead links to incidents timeline.
- `assets/kundli.css` — styles shared by kundli/incidents/monthly pages, including `.khead nav.knav`, `.tl-filters`, `.ktimeline`/`.tldate`/`.tltxt`, `.ktable-wrap`/`.table-hint`, `.kmeta`, `.sr-only`, `.kp.warn`, `.kincbadge`.
- `llms.txt`, `llms-full.txt`, `sitemap.xml` — `scripts/build_llms.py` (sitemap includes `bank/incidents/timeline.html`).

### Other top-level files

- `master/` — active-bank master register (schema, sources in `master/README.md`): `active-banks.json/csv`, `banks-index.json`, `legacy.json`, `review-queue.json`, `summary.json`; `overrides.json` is the only hand-edited decision file. `legal-seed.json` (source-cited CIN/listing) and `gstin-registry.json` (GSTIN harvest) are curated sources for `build_legal.py`.
- `docs/deep-research.md` — running sweep log, tier table, method, claim-status rules, progress entries, scope honesty.
- `assets/review.js`, `robots.txt`, `.nojekyll` as present.

## Data files (`data/`)

- `stats.json`, `banks.json`, `hosts.json`, `reports.json` — core built artifacts. Abbreviated host keys `{d,a,s,f,t,c,fl}`; bank keys `{d,reg,del,sig,created,first,ourfirst,h,a,dl,s,ht,nsc,inz,regr,ic,ifn,ift,ifb,ifs}`.
- `lookup.json` — schema 3: active banks (full kundli fields + compact `contact` and `legal` blocks) + `others` (43 unmatched apexes).
- `incidents-source.json` — hand-curated seed. Dict `{schema, updated, description, status_keys, incidents, window}`; `incidents` list of seed entries (edit this to add incidents). `sweep_merge.py` maintains it.
- `incidents.json` — derived (`build_incidents.py`). Dict `{schema, updated, window:{from,to}, snapshot, counts:{incidents, banks, apexes}, status_labels, status_classes, incidents:{<id>: record}, by_apex, by_bank, bank_tickers}`. Record keys: `id, banks[], apexes[], date, date_label, actor, type, title, claim, status, status_label, level, verdict, page, sources[], updated`. `apexes` may be `[]` (bank has no confirmed `.bank.in` domain).
- `sweep-state.json` — `{schema, updated, description, banks:{<bank id>:{swept, tier, batch, searches, findings}}}`; consumed by `build_incidents.py` (clean-page line) and `build_kundli.py` (zero-state). An entry means the bank's public-record sweep is done.
- `tickers.json` — NSE symbol + ISIN for the 41 listed banks keyed by master id; used by `build_lookup`, `build_incidents`, `build_kundli`, `app.js`.
- `contacts.json` — one record per active bank (`website`, `emails[{value,label,source}]`, `phones[...]`, `sources`, `fetched_at`, `status`); from `scripts/build_contacts.py` (manual read-only crawl, cache in `cache/contacts_harvest.json`).
- `legal.json` — per-active-bank `cin` (`found`/`not_applicable`/`not_found` + note/source_url), `gstin` (representative + state-wise values or `not_found`/`ambiguous`), `listed` + `listing` (NSE symbol, BSE code, ISIN, listing date, NSE/BSE/SEBI links); from `scripts/build_legal.py`, which validates CIN/GSTIN formats and seed bank ids.
- `ifsc_dir.json`, `ifsc_map.json`, `ifsc_states.json` — IFSC directory, apex→IFSC identity (threshold 0.7), state coverage (42 states, 183,208 branches).
- `probes/` — `dmarc`, `spf`, `dkim`, `mail`, `dnssec`, `caa`, `mx`, `ns`, `ipv6`, `securitytxt`, `cname` (bankprobe.py), `web.json` (webprobe.py), `exposed.json` (exposed.py), `benchmark.json`, `cname-hosts.json`.
- `changes.json` (rolling 60 days), `alerts.json`, `exports/{banks,hosts,reports,summary,contacts,legal}.csv`, `badges/<apex>.json` (shields.io endpoint).
- `catalog.json` + `scripts/check_catalog.py` — every `data/` file classified static/upstream/derived/probe with producer/cadence; runs in refresh.sh + GHA.
- `upstream/` — raw captn3m0/bank.in files + `rbi-banklist.json`. `cache/` — gitignored intermediates (`lifecycle.json`, `dead_verify.json`, `ifsc_review.json`, `IFSC.csv`).

## Cyber-incident ledger — schema & editorial bar

Claim statuses (`status` → label, UI class): `verified` → "Verified by our bench" (ok) · `defacement-verified` → "Defacement verified" (ok) · `bank-confirmed` → "Bank-confirmed" (ok) · `regulator-confirmed` → "Regulator-confirmed" (ok) · `reported` → "Reported (media / filings)" (warn) · `under-verification` → "Under verification" (warn) · `claim-unverified` → "Claim unverified" (bad). Levels: **L4** for bank/regulator-confirmed, bench-verified, defacement-verified, and credibly reported events; **L1** for leak-site-only/aggregator-only claims.

Binding editorial rules:

- Leak-site listing ≠ proof of breach; never upgrade a status without published evidence. A claim from an aggregator/monitor without samples/press/bank/regulator corroboration is below the bar (e.g. Kurla Nagrik Telegram claim, Virudhunagar malware-feed blacklist).
- Every entry needs `page` (primary source URL) plus `sources[]`. Single-source regional press is acceptable as `reported` L4 only when directly fetched and verified; otherwise drop or mark `under-verification`/`claim-unverified` accordingly.
- **RBI penalty bar**: a penalty enters only when the order cites a cyber-security-framework violation (Basic/Comprehensive CSF, incident reporting, VA/PT, IT governance) OR actual unauthorised e-transactions are documented. SMS-Reply-channel-only, KYC, audit, deposit/lending penalties are dropped (precedents: Progressive Mercantile, Ranuj Nagrik, Chanasma Nagrik, Panchsheel Mercantile, Textile Traders, Co-operative Bank of Rajkot).
- Comparitech rule: never file on a Comparitech listing alone — fetch its `/data/incidents/<slug>.json` and chase the underlying press article (iTWire-class); file `reported` L4 only when the press source verifies by direct fetch (Nav Jeevan precedent).
- Foreign banks: India-nexus only (Indian entity, Indian operations/customers/data, or RBI/CERT-In action on the Indian entity); parent-group overseas events excluded.
- Shared-apex infrastructure (e.g. Rajasthan State Co-operative Bank's FIG/Gateway affecting 29 DCCBs) is filed at apex-bank level, not copied to each member bank without per-bank evidence.
- PII-free: use "Rs" not `₹`; no customer/employee names, account numbers, or amounts that identify individuals. Aggregators publish aggregates only.
- `window` remains the "public record" window label; `page` of an incident may be external if the bank has no apex. Dates: `YYYY-MM-DD`, `date_label` human-readable. Sort seed incidents date desc.
- Exposed-path / vulnerability findings: follow CyberOpsec/Narasimha disclosure rules; publish aggregates only.

## Deep-research sweep (COMPLETE)

- Tiers completed 2026-12-27: T1 50 scheduled commercial; T2 141 foreign + scheduled UCB + state co-op; T3 360 DCCB/RRB; T4 1,059 non-scheduled UCB/LAB (212 batches; light 2-search pass). All 1,610 banks swept; `docs/deep-research.md` is the authoritative running log and scope/claim-status record.
- The sweep runner/manifests/state lived in the original conversation workspace, not in this repo. Do not rerun a sweep for a follow-up: curate new entries into `data/incidents-source.json` and merge via `python3 scripts/sweep_merge.py <batch.json>`, then rebuild the chain.

## Scripts

- `scripts/build.py` — builds `hosts.json`, `banks.json`, `stats.json` from upstream + bank-in-domains master CSV + cache/.
- `scripts/reports.py` + `scripts/probe_reports.py` — `data/reports.json` (DNSSEC gap, test/UAT estates, HTTPS gap, hosting, hygiene scoreboard, DMARC/SPF/DKIM/mail/dormant, probes, comparison, hall of fame/shame, benchmark).
- `scripts/build_master.py` — `master/` (IFSC groups, RBI bank matching, legacy split, review queue, overrides).
- `scripts/build_lookup.py` — `data/lookup.json`.
- `scripts/build_incidents.py` — seed → `data/incidents.json` + `bank/incidents/<apex>.html` + `index.html` + `timeline.html`; validates bank ids/apexes against lookup; deletes stale pages. Run BEFORE `build_kundli.py`.
- `scripts/build_kundli.py` — `bank/<apex>.html` + `bank/index.html`.
- `scripts/build_monthly.py` — `monthly/<YYYY-MM>.{html,md}` + `monthly/index.html`.
- `scripts/build_llms.py` — `llms.txt`, `llms-full.txt`, `sitemap.xml`.
- `scripts/build_exports.py`, `build_contacts.py`, `build_legal.py`, `build_ifsc_states.py`, `changes.py`, `alerts.py`.
- `scripts/fetch_upstream.py`, `fetch_rbi_banklist.py`, `fetch_ifsc.py`, `map_ifsc.py`, `extract_history.py`, `recheck_deaths.py`.
- `scripts/bankprobe.py` — probe CLI (`probe KIND [--vantage local|ocitwo]`, `pr`, `catalog`); `webprobe.py`, `exposed.py`, `benchmarks.py` — estate-scale probes.
- `scripts/review_submit.py DECISIONS.json [--pr]` — merge decisions into `master/overrides.json`, rebuild master, optional branch/commit/PR.
- `scripts/research_unmapped.py run --limit N` / `apply [--dry-run]` — TokenRouter research agent for queued apexes → `master/overrides.json`, audit `master/research-log.json`.
- `scripts/sweep_merge.py <batch.json>` — merge a curated sweep batch into `data/incidents-source.json` + `data/sweep-state.json`.
- `scripts/refresh.sh` — daily pipeline (order matters): upstream → history → death recheck → RBI list → build → reports → master → ifsc_states → exports → changes → alerts → incidents → kundli → lookup → monthly → llms → catalog → commit/push.
- `scripts/check_catalog.py` — catalog validation (`--list` prints table); runs in refresh.sh + GHA.

## Build & verification workflow

```bash
python3 scripts/build_master.py            # after master/overrides.json edits
python3 scripts/build_contacts.py          # manual; when active-bank set/sites change
python3 scripts/build_legal.py             # manual; after legal-seed.json or gstin-registry.json edits
python3 scripts/build_lookup.py            # first if bank ids/apexes changed
python3 scripts/build_incidents.py
python3 scripts/build_kundli.py
python3 scripts/build_exports.py
python3 scripts/build_llms.py
python3 scripts/check_catalog.py           # must print "catalog check OK"
node --check assets/app.js                 # JS syntax gate
bash scripts/refresh.sh                    # full daily refresh (destructive; only when needed)
```

- Local preview: `python3 -m http.server 8127 --bind 127.0.0.1` from the repo root.
- Screenshots: `agent-browser open <url>`, `agent-browser screenshot <ABS path> --full` (flag is `--full`, never `--full-page`; options order matters; always an absolute output path inside the conversation workspace).
- Live verify after push: wait ≈100 s, fetch `https://bankregistry.cashlessconsumer.in/...` to confirm deploy.
- Review at desktop width (1280) and mobile (`.khead nav.knav` wraps to full-width row under 640px). Check mobile page overflow with `document.documentElement.scrollWidth === clientWidth`; run `agent-browser a11y --json` on overview, a SPA bank profile, a static `bank/<apex>.html`, timeline, `regulatory.html`, `review.html` — expect 0 violations. `data/changes.json` days are newest-first; `renderOverview()` reads `days[0]` and `renderChanges()` displays in file order.

## Conventions & guardrails

- Status codes: `a` alive, `s` silent, `d` dead. Host flags bitmask `fl`: 1 our probe DNS, 2 upstream live, 4 our HTTPS, 8 verified dead, 16 in our ledger.
- IFSC search: `^[a-z]{4}0[a-z0-9]{6}$` reduced to 4-letter bank prefix, matched against `ic`/`ifn`/domain/registrant/hosts.
- Do not blank the homepage or overwrite live routes; static pages are regenerated, never hand-edit `bank/`, `monthly/`, `llms*`, `sitemap.xml`.
- Workspace `/home/workspace/AGENTS.md` is a routing index only — repo detail stays here.
- Any change to page structure should be reflected in `README.md` (what it shows / permalinks) and this file.
- Do not push without first `git fetch origin main && git rebase origin/main`; resolve conflicts by rebuilding.

## Open items (post-sweep follow-ups)

- **Wardha Nagari Sahakari Adhikosh Bank** — fresh Maharashtra IT adjudicating officer order after TDSAT remand (order 29 May 2026; TDSAT set aside the Feb 2025 Yes Bank reimbursement order); watch for the new order and update `wardha-...` entry.
- **Gudivada Co-operative Urban Bank** — Global Secret Group Sep 2026 ransomware listing (41.3 GB / 125,988 files claim): verify target domain maps to the bank before filing (watch-list trap flagged repeatedly).
- **Rajasthan State Co-operative Bank (RSCB)** — check whether its T2 sweep captured the Dec 2026 Financial Inclusion Gateway shutdown affecting 29 co-op banks / ~30 lakh farmers; patch if not (shared-apex item).
- **jskbraipur.bank.in** — live pages showed `TEST_NEWS_INJECTION`/test-SQL strings in indexed content: Narasimha A0/A1 passive check before any claim.
- **NACH S3-leak entry** — could attach the T1 banks named in press (SBI, BoB, Axis, HDFC, PNB, Unity SFB, Muthoot) after per-bank verification.
- **Bijnor DCCB** (`dcbbijnor.bank.in`) — SEO-spam injection: re-check in later pass.
- **C-Edge Jul 2024 entry** — currently 12 documented client banks; can be extended when new documented clients are found.
- **ocitwo vantage** — needed for India-blocked fetches (cbi.gov.in, some regional sites, Akamai-blocked Hindi news).
