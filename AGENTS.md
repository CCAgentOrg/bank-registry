# bank-registry — agent notes

Static GitHub Pages site: **https://bankregistry.cashlessconsumer.in/** — the `.bank.in` Birth & Death Registry (every Indian bank's `.bank.in` apex, host estate, trust checks, contacts, legal/listing records, and all-time public cyber-incident record). Repo `CCAgentOrg/bank-registry`, branch `main`, Pages root (`CNAME` → `bankregistry.cashlessconsumer.in`). Deploy lag after push ≈ 100 s — verify live only after waiting.

## Workflow & gotchas

- Check `git status` / `git rev-parse --short HEAD` first. The session checkout may be on a non-`main` branch or detached HEAD; don't assume another `bank-registry-wt` worktree is current or switch to it.
- Push with `git fetch origin main && git rebase origin/main && git push origin HEAD:main`. Resolve conflicts by rebuilding generated artifacts.
- **`scripts/refresh.sh` is destructive**: hardcodes `/home/workspace/Projects/...` paths, starts with `git fetch origin main && git reset --hard origin/main`, and commits/pushes. Never run with uncommitted work; run individual scripts instead.
- **Scheduled OpenCode automations**: hourly paced JarvisLabs-first (`jarvislabs/deepseek-v4.1-flash-1214`) bank-facts batches (`fact_batch.py --limit 8 --workers 3 --agent-timeout 600`, cumulative rate-limit stop, Go fallback on non-quota failures only), 20-min resumable full-estate probe slices (`probe_sweep.py --kind auto --slice-size 1600 --workers 96`), and hourly fact-source freshness checks (`fact_source_watch.py --limit 200 --verify-limit 6`). All use resumable `cache/` state and the shared `.git-pipeline.lock`; remaining surface sweeps are tracked in `docs/automation-backlog.md`.
- **Daily pipelines**: `.github/workflows/refresh.yml` runs 04:00 UTC and `scripts/refresh.sh` runs as the final step of `../bank-in-domains/scripts/zo_refresh.sh` (08:00 IST). Order: upstream → history → death recheck → RBI list → build → reports → master → ifsc_states → exports → changes → alerts → incidents → source-check (Zo only) → bank_facts → kundli → lookup → monthly → llms → catalog → commit/push. Snapshot date is dynamic (`date.today()` in `build.py`).
- **Manual-only builders** (not in `refresh.sh`/GHA): `fetch_ifsc.py`, `map_ifsc.py`, `build_contacts.py`, `build_legal.py`. After changing `master/` inputs/overrides run `build_master.py`; then `build_contacts.py`/`build_legal.py` if the active-bank set/sites changed; then `build_lookup.py` → `build_incidents.py` → `build_kundli.py` → `build_exports.py` → `build_llms.py`. (`build_incidents.py` validates ids/apexes against `data/lookup.json`, so rebuild lookup first when master/apex mapping changed.)
- **No package manifest exists.** Verify by rebuilding affected artifacts, `python3 scripts/check_catalog.py` (must print `catalog check OK`), and `node --check assets/app.js`. The reviewed bank-facts pipeline has its own stdlib suite: `python3 scripts/test_bank_facts.py`. Python is stdlib-only except `requests` in `build_contacts.py`, `webprobe.py`, `exposed.py`.
- **Catalog gate**: any added/removed file under `data/` needs a `data/catalog.json` entry or `check_catalog.py` fails.
- **Automated incident watch** (daily 11:00 IST Zo runbook, `docs/incident-watch.md`): never hand-edit `data/incidents-source.json`/`data/incidents.json` for a watch update. Curate a batch in `cache/incident-watch/<date>.json` and use `python3 scripts/incident_watch.py context --lookback-days 4` → `resolve "<bank>"` → `validate <batch>` → `apply <batch> --commit --push`. `apply` dedupes, enforces the editorial bar, rebuilds incidents → kundli → exports → llms → catalog, logs to `master/incident-watch-log.json`, and commits only incident paths. Open follow-ups live in `master/incident-watch.json`.
- Generated do-not-hand-edit paths: `bank/`, `bank/incidents/`, `monthly/`, `llms.txt`, `llms-full.txt`, `sitemap.xml`. `index.html`, `regulatory.html`, `review.html`, and `about.html` are hand-maintained. Don't blank the homepage or overwrite live routes. Page-structure changes must be reflected in `README.md` and this file.
- `about.html` is the About & credits page (who publishes the registry, build pipeline, source credits). It carries the **Jarvislabs support** card — follow the Jarvislabs brand guidelines (name written "Jarvislabs", approved stats only: 27,000+ AI developers, 50M+ GPU hours served, <90s instance launch; Geist/Geist Mono, dark `#0a0a0f` surface with `#4477e0` accent, logo `assets/brand/jarvislabs-logo-dark.png` at ≥24px height with 50% clearspace, never recolored/stretched). Site footers link to it (hand-maintained pages + builder templates in `build_kundli.py`, `build_incidents.py`, `build_monthly.py`); `build_llms.py` includes it in `llms.txt` and `sitemap.xml`.
- `archive/` is untracked preserved screening material (e.g. `archive/screening/`) — leave it alone; don't sweep it into commits.
- Workspace `/home/workspace/AGENTS.md` is only a routing index; repo detail belongs here.

## Current state (2026-12-27)

- Counts move daily; trust `data/stats.json`, `data/lookup.json`, `data/incidents.json`, `master/summary.json`. As of this snapshot: 18,494 hosts across 1,616 apex banks; 1,610 active banks (157 RBI-listed; 1,393 have an apex, 1,574 apex assignments) + 43 unmatched `others` apexes; 238 incidents / 129 banks / 143 apexes.
- **Deep-research sweep COMPLETE (T1–T4)**: all 1,610 banks swept; `docs/deep-research.md` is the authoritative log and scope record. `sweep/` holds historical T2–T4 batch manifests; the runner/outputs are not in this repo. Don't rerun a sweep for follow-ups — for recurring watch updates use `incident_watch.py` (see Workflow); `sweep_merge.py <batch.json>` is only for merging legacy sweep batch manifests into `data/incidents-source.json`.

## Architecture

- **SPA**: `index.html` + `assets/app.js` + `assets/style.css`, no dependencies; fetches `data/{stats,lookup,banks,hosts,reports,changes,ifsc_states,alerts,incidents}.json` and `data/probes/{dmarc,spf,dkim,mail}.json`. Primary tabs: Overview · Find your bank · Security checks (`reports`) · Email trust · Changes · About; right links: Cyber incidents (`bank/incidents/timeline.html`) · RBI rules (`regulatory.html`) · Monthly (`monthly/`) · Review → PR (`review.html`). Sub-tabs: Census explorer · Active-bank master · Timeline · Death registry · States · Trivia.
- **Overview**: masthead actions + hero search/timeline links + interactive persona chooser (`PERSONAS` / `renderPersonaPanel()`, `.ov-persona`, persisted in `localStorage`), seven objective cards, latest-incidents pulse (`renderOverviewLatest()` populated by `loadIncidents()`). Every technical check needs a plain-language entry in `HELP` (`?` popover).
- **Permalinks**: query-string state handled by `parseBankRegistryUrl`/`applyUrlState`/`syncUrl` + popstate + 🔗 Copy link (`data-copyurl`): `?tab=bank&bank=&apex=`, `?tab=bank&q=`, `?tab=census&view=&q=&status=&sort=&page=&expanded=`, `?tab=states&state=`, `?tab=master&mq=&mcat=&msort=&mpage=&mexpanded=`.
- **Bank Kundli has two renderers**: SPA `assets/app.js` reads compact shapes from `data/lookup.json`; `scripts/build_kundli.py` writes static `bank/<apex>.html` + `bank/index.html` from `contacts.json`/`legal.json` etc. Adding a field means updating `build_lookup.py` compaction, both renderers, and `build_exports.py`. Static estate tables are wrapped in `.ktable-wrap` (keyboard-focusable scroll region, swipe hint under 640px); `.kfacts` labels narrow to 84px on mobile.
- **Static builders/pages**: `build_incidents.py` → `data/incidents.json`, `bank/incidents/<apex>.html` for EVERY apex (clean pages `noindex,follow`, out of sitemap), `index.html`, `timeline.html`; run before `build_kundli.py`. `build_monthly.py` → `monthly/<YYYY-MM>.{html,md}` + index. `build_llms.py` → `llms*.txt` + `sitemap.xml`. All builders emit shared top nav `<nav class="knav" aria-label="Site">` with depth-appropriate relative paths. `assets/kundli.css` styles kundli/incidents/monthly pages.
- **Master/**: `master/active-banks.json/csv`, `banks-index.json`, `legacy.json`, `review-queue.json`, `summary.json`, `overrides.json` (only hand-edited decision file), `legal-seed.json` / `gstin-registry.json` (curated inputs to `build_legal.py`). Schema/sources in `master/README.md`.
- **Reviewed bank profile facts** (`docs/bank-facts.md`): new fields (HQ, establishment, ownership, MD/CEO, co-op registration, DICGC, parent/sponsor, former names) live in `master/bank-facts/<bank-id>.json`; schema and category applicability are in `master/bank-facts-schema.json`. Never hand-edit facts: agents are chartered in `agents/bank-facts/` and `.opencode/agents/fact-*.md`; run `python3 scripts/fact_agents.py run --bank ID --apply` or validate a sealed bundle (`scout.json`, `verifier-a.json`, `verifier-b.json`, `review.json`) with `scripts/fact_ops.py apply BUNDLE --rebuild`. For the backfill loop use `python3 scripts/fact_batch.py --commit --push` (one bank per commit; resumable state/log/PID under gitignored `cache/fact-batch/`, shared git lock with `refresh.sh`); `--dry-run`, `--bank`, `--fields`, `--retry-failed`, `--retry-due`, `--reset-state` are available. `build_bank_facts.py` derives `data/bank-facts.json`; both Kundli renderers show it; `build_kundli.py --bank-id ID` rebuilds only one bank's pages. `fact_ops.py` also provides `census`, `plan`, `packet`, `status`, `source-check` for maintenance. Holds/rejects are audit-logged; only the deterministic applier writes facts.
- **Data essentials**: `incidents-source.json` is the hand-curated seed (edit this to add incidents; `sweep_merge.py` maintains it); `incidents.json` is derived. `sweep-state.json` drives clean-page/zero-state wording. `lookup.json` schema 3 holds full kundli fields + compact `contact`/`legal` blocks + `others`. `tickers.json` maps listed-bank master ids to NSE/ISIN. `contacts.json`/`legal.json` come from the manual builders; `data/probes/` holds probe JSON; `data/catalog.json` maps every data file to producer/cadence; `cache/` is gitignored intermediates. Abbreviated core keys: hosts `{d,a,s,f,t,c,fl}`, banks `{d,reg,del,sig,created,first,ourfirst,h,a,dl,s,ht,nsc,inz,regr,ic,ifn,ift,ifb,ifs}`.
- **Scripts worth knowing**: `build.py` → core stats/banks/hosts; `reports.py` + `probe_reports.py` → `reports.json`; `build_master.py`, `build_lookup.py`, `build_exports.py`, `build_ifsc_states.py`, `changes.py`, `alerts.py` as named. `bankprobe.py` CLI: `probe KIND [--vantage local|ocitwo]`, `pr`, `catalog` (HTTP probes need ocitwo Indian vantage); plus `webprobe.py`, `exposed.py`, `benchmarks.py`. `review_submit.py DECISIONS.json [--pr]` merges review decisions into `master/overrides.json`; `research_unmapped.py run --limit N` / `apply [--dry-run]` runs the TokenRouter research agent over queued apexes.

## Cyber-incident ledger — binding editorial bar

Statuses (`status` → label, UI class): `verified` → "Verified by our bench" (ok) · `defacement-verified` → "Defacement verified" (ok) · `bank-confirmed` → "Bank-confirmed" (ok) · `regulator-confirmed` → "Regulator-confirmed" (ok) · `reported` → "Reported (media / filings)" (warn) · `under-verification` → "Under verification" (warn) · `claim-unverified` → "Claim unverified" (bad). Levels: **L4** for bank/regulator-confirmed, bench-verified, defacement-verified, and credibly reported events; **L1** for leak-site-only/aggregator-only claims.

- Leak-site listing ≠ proof of breach; never upgrade a status without published evidence. Aggregator/monitor claims without samples/press/bank/regulator corroboration are below the bar (e.g. Kurla Nagrik Telegram claim, Virudhunagar malware-feed blacklist).
- Every entry needs `page` (primary source URL) plus `sources[]`. Single-source regional press is acceptable as `reported` L4 only when directly fetched and verified; otherwise drop or mark `under-verification`/`claim-unverified`.
- **RBI penalty bar**: a penalty enters only when the order cites a cyber-security-framework violation (Basic/Comprehensive CSF, incident reporting, VA/PT, IT governance) OR actual unauthorised e-transactions are documented. SMS-Reply-channel-only, KYC, audit, deposit/lending penalties are dropped (precedents: Progressive Mercantile, Ranuj Nagrik, Chanasma Nagrik, Panchsheel Mercantile, Textile Traders, Co-operative Bank of Rajkot).
- **Comparitech rule**: never file on a Comparitech listing alone — fetch its `/data/incidents/<slug>.json` and chase the underlying press article (iTWire-class); file `reported` L4 only when the press source verifies by direct fetch (Nav Jeevan precedent).
- Foreign banks: India-nexus only (Indian entity/operations/customers/data, or RBI/CERT-In action on the Indian entity); parent-group overseas events excluded.
- Shared-apex infrastructure (e.g. Rajasthan State Co-operative Bank's FIG/Gateway affecting 29 DCCBs) is filed at apex-bank level, not copied to each member bank without per-bank evidence.
- PII-free: use "Rs" not `₹`; no customer/employee names, account numbers, or identifying amounts. Aggregators publish aggregates only. Dates `YYYY-MM-DD`, `date_label` human-readable; sort seed incidents date desc. `window` stays the "public record" label; `page` may be external if the bank has no apex.
- Exposed-path/vulnerability findings follow CyberOpsec/Narasimha disclosure rules; publish aggregates only.

## Build & verification

```bash
python3 scripts/build_master.py            # after master/overrides.json edits
python3 scripts/build_contacts.py          # manual; when active-bank set/sites change
python3 scripts/build_legal.py             # manual; after legal-seed.json or gstin-registry.json edits
python3 scripts/build_lookup.py            # first if bank ids/apexes changed
python3 scripts/build_incidents.py
python3 scripts/build_bank_facts.py         # after fact_ops.py apply; derives reviewed profile facts
python3 scripts/build_kundli.py
python3 scripts/build_exports.py
python3 scripts/build_llms.py
python3 scripts/fact_ops.py census --write docs/bank-facts-census.md
python3 scripts/test_bank_facts.py          # fact gate + source-change + eval harness tests
python3 scripts/fact_batch.py --dry-run     # batch queue preview; live run: --commit --push
python3 scripts/check_catalog.py           # must print "catalog check OK"
node --check assets/app.js                 # JS syntax gate
bash scripts/refresh.sh                    # full daily refresh (destructive; only when needed)
```

- Local preview: `python3 -m http.server 8127 --bind 127.0.0.1` from the repo root.
- Screenshots: `agent-browser open <url>`, `agent-browser screenshot <ABS path> --full` (flag is `--full`, never `--full-page`; options order matters; always an absolute output path inside the conversation workspace).
- Live verify after push: wait ≈100 s, then fetch `https://bankregistry.cashlessconsumer.in/...`.
- Review at desktop 1280 and mobile 390. Check mobile page overflow with `document.documentElement.scrollWidth === clientWidth`; run `agent-browser a11y --json` on overview, a SPA bank profile, a static `bank/<apex>.html`, timeline, `regulatory.html`, `review.html` — expect 0 violations. `.khead nav.knav` wraps to a full-width row under 640px. `data/changes.json` days are newest-first; `renderOverview()` reads `days[0]` while `renderChanges()` displays in file order.

## Conventions & guardrails

- Status codes: `a` alive, `s` silent, `d` dead. Host flags bitmask `fl`: 1 our probe DNS, 2 upstream live, 4 our HTTPS, 8 verified dead, 16 in our ledger.
- IFSC search: `^[a-z]{4}0[a-z0-9]{6}$` reduced to 4-letter bank prefix, matched against `ic`/`ifn`/domain/registrant/hosts.
- Accessibility/contrast: `<a class="skip-link" href="#main">` + `<main id="main">`; `aria-live="polite"` on overview latest block; `--muted` is `#6d6452` and `.kp.warn` `#7a6114` to clear 4.5:1 on paper/tinted rows — don't lighten without re-running axe. `.tabs-main` keeps all primary tabs + right links on one row at 1280px; `.copy-label` hides below 1240px leaving the 🔗 icon button.

## Open items (post-sweep follow-ups)

- **Wardha Nagari Sahakari Adhikosh Bank** — fresh Maharashtra IT adjudicating officer order after TDSAT remand (order 29 May 2026; TDSAT set aside the Feb 2025 Yes Bank reimbursement order); watch for the new order and update the `wardha-...` entry.
- **Gudivada Co-operative Urban Bank** — Global Secret Group Sep 2026 ransomware listing (41.3 GB / 125,988 files claim): verify target domain maps to the bank before filing (watch-list trap flagged repeatedly).
- **Rajasthan State Co-operative Bank (RSCB)** — check whether its T2 sweep captured the Dec 2026 Financial Inclusion Gateway shutdown affecting 29 co-op banks / ~30 lakh farmers; patch if not (shared-apex item).
- **jskbraipur.bank.in** — live pages showed `TEST_NEWS_INJECTION`/test-SQL strings in indexed content: Narasimha A0/A1 passive check before any claim.
- **NACH S3-leak entry** — could attach the T1 banks named in press (SBI, BoB, Axis, HDFC, PNB, Unity SFB, Muthoot) after per-bank verification.
- **Bijnor DCCB** (`dcbbijnor.bank.in`) — SEO-spam injection: re-check in later pass.
- **C-Edge Jul 2024 entry** — currently 12 documented client banks; can be extended when new documented clients are found.
- **ocitwo vantage** — needed for India-blocked fetches (cbi.gov.in, some regional sites, Akamai-blocked Hindi news).
