# bank-registry

Static GitHub Pages site: **https://bankregistry.cashlessconsumer.in/** (repo `CCAgentOrg/bank-registry`, branch `main`, Pages root).

Birth & death census of India's `.bank.in` namespace, rebuilt daily (snapshot date in `data/stats.json`; currently ~18,090 hosts across ~1,609 apex banks). Daily refresh: `scripts/refresh.sh`, invoked from `../bank-in-domains/scripts/zo_refresh.sh` step 14 after the bank-in-domains push (08:00 IST automation).

## Layout

- `index.html` — shell with tabs (Census, Timeline, Death registry, Trivia, Reports)
- `assets/style.css`, `assets/app.js` — no-dependency frontend; fetches JSON at load
- `data/hosts.json`, `data/banks.json`, `data/stats.json`, `data/reports.json` — built artifacts (committed)
- `scripts/reports.py` — consumer/regulatory reports → `data/reports.json` (DNSSEC gap by type, test/UAT estates, HTTPS gap, hosting hostnames, hygiene scoreboard)
- `scripts/fetch_upstream.py` — refresh captn3m0/bank.in snapshots → `data/upstream/`; `scripts/recheck_deaths.py` — DNS re-check (dig; NXDOMAIN or NOERROR-without-address = dead) → `cache/dead_verify.json`
- `scripts/refresh.sh` — local full rebuild (fetch_upstream → extract_history → recheck_deaths → build → reports → commit/push); called from `../bank-in-domains/scripts/zo_refresh.sh`
- `.github/workflows/refresh.yml` — **the daily auto-refresh** (04:00 UTC): checks out both repos, rebuilds, pushes if data changed
- `data/ifsc_dir.json` — IFSC bank directory (code → name/type/sample/branches), from razorpay/ifsc v2.0.62; `data/ifsc_map.json` — apex → IFSC bank code map (threshold 0.7 on registrant-name match, 1,055/1,606 mapped)
- `scripts/fetch_ifsc.py` — downloads razorpay/ifsc release assets (`cache/`), resolves 1,389 bank names via ifsc.razorpay.com, writes `data/ifsc_dir.json`
- `scripts/map_ifsc.py` — WHOIS registrant → IFSC bank matching → `data/ifsc_map.json`, review list in `cache/ifsc_review.json`
- `data/upstream/` — raw captn3m0/bank.in files (domains.csv, hostnames.txt, hostnames-live.txt, domains.txt)
- `data/ifsc_dir.json` — IFSC bank directory: code → {name, type, sample, branches} (from razorpay/ifsc v2.0.62 + ifsc.razorpay.com name lookup)
- `data/ifsc_map.json` — apex → IFSC identity {code, name, type, branches, sample, score}, 1,055 of 1,606 apexes matched
- `scripts/fetch_ifsc.py` — downloads razorpay/ifsc release, resolves bank names via API → `data/ifsc_dir.json` (cache in `cache/`)
- `scripts/map_ifsc.py` — matches apex registrant names to IFSC bank names (weighted token score, threshold 0.7) → `data/ifsc_map.json`; review list → `cache/ifsc_review.json`
- `scripts/build.py` — builds the three JSON artifacts from the upstream files + bank-in-domains master CSV + cache/
- `scripts/reports.py` — builds `data/reports.json` (DNSSEC gap, public test estates, HTTPS gap, default hosting hostnames, hygiene scoreboard)
- `scripts/fetch_upstream.py` — refreshes `data/upstream/` from captn3m0/bank.in raw files
- `scripts/recheck_deaths.py` — DNS re-check of suspects (our ledger resolved them, captn3m0 live list no longer has them) → `cache/dead_verify.json`; dead only on NXDOMAIN or NOERROR-without-address (AAAA-checked); SERVFAIL/timeouts keep prior verdict
- `scripts/extract_history.py` — recomputes `cache/lifecycle.json` from bank-in-domains git history
- `scripts/refresh.sh` — daily rebuild entrypoint: upstream → history → death recheck → build → reports → commit/push
- `scripts/bankprobe.py` — probe CLI: `probe KIND` (dmarc, spf, caa, mx, ns, ipv6, securitytxt; `--vantage local|ocitwo`; default apexes = registered in data/banks.json) → `data/probes/<kind>.json`; `pr --branch --title --path` opens a PR via gh; `catalog` checks the catalog
- `master/` — **active-bank master** (canonical register of active Indian banks; goal, schema, sources in `master/README.md`): `scripts/build_master.py` merges RBI List of Banks in India (`scripts/fetch_rbi_banklist.py` → `data/upstream/rbi-banklist.json`) + razorpay/ifsc directory + `.bank.in` census → `master/active-banks.{json,csv}`, `banks-index.json`, `legacy.json`, `review-queue.json`, `summary.json`; `master/overrides.json` is the only hand-written file (apex_assignments, apex_flags, bank_ifsc, ifsc_merges, ifsc_flags, new_banks). Queue 2026-12-16: 512 apex_review + 39 apex_unmatched + 8 rbi_bank_unmatched + 1 ifsc_orphan; 1,291 active banks (157 RBI-listed).
- `review.html` + `assets/review.js` — Review → PR page (GH Pages `/review.html`): browse `master/review-queue.json`, pick/search candidate bank, ignore apex, flag legacy/nonbank/active, create new bank; decisions in localStorage; **Raise PR** with a fine-grained GitHub token (contents+PR rw) or download `decisions.json`.
- `scripts/review_submit.py` — CLI for exported decisions: merge `master/overrides.json` → rebuild `build_master.py`; `--pr` branches, commits, pushes, `gh pr create`.
- `data/catalog.json` + `scripts/check_catalog.py` — manifest of every `data/` file (class static/moving, producer, cadence); check runs in refresh.sh + GHA; `--list` prints table
- AEO/GEO surfaces (root): `scripts/build_llms.py` regenerates `llms.txt`, `llms-full.txt`, `sitemap.xml` from the snapshot (run after `build_master.py` in refresh.sh + GHA); `robots.txt` static; JSON-LD + OG/Twitter meta + `rel=alternate` llms link in `index.html` and `review.html`; `?q=` / `?tab=` deep links in `assets/app.js`
- `data/probes/` — probe outputs from bankprobe.py (moving; one JSON per probe kind)
- `master/` — the active-bank master register (goal: definitive list of active banks + complete base data; see `master/README.md`): `active-banks.json/csv`, `banks-index.json`, `legacy.json`, `review-queue.json`, `summary.json` (built daily by `scripts/build_master.py`) + `overrides.json` (reviewed decisions, the only hand-edited file)
- `scripts/fetch_rbi_banklist.py` — parses RBI List of Banks in India → `data/upstream/rbi-banklist.json` (157 banks across psb/private/foreign/sfb/pb/rrb/lab/scb; since 2026-12-16 includes LABs from the address table + Jio PB)
- `scripts/build_master.py` — rebuilds `master/`: groups IFSC codes, matches RBI banks to groups under same-category constraint (apex → name score ≥ 0.7 → override), attaches apexes/hosts/ifsc_states, splits legacy/non-bank, builds review queue, applies `overrides.json` (incl. `new_banks`)
- `review.html` + `assets/review.js` — Review → PR web UI: acts on `master/review-queue.json`, keeps decisions in localStorage, raises a PR via GitHub API with a fine-grained PAT (contents + pull requests rw), or downloads decisions JSON
- `scripts/review_submit.py DECISIONS.json [--pr]` — agentic path: merges decisions into `master/overrides.json`, rebuilds master, optionally branch/commit/push/`gh pr create`
- `cache/` — regenerated intermediates (gitignored): `lifecycle.json` (first-seen per host from bank-in-domains git history), `dead_verify.json` (latest death recheck), `ifsc_review.json`

## Rebuild

```bash
python3 scripts/fetch_ifsc.py   # optional: refresh IFSC directory (network, ~2 min)
python3 scripts/map_ifsc.py     # re-match apexes → IFSC identity
python3 scripts/build.py        # needs ../bank-in-domains/data/bank_domains_status.csv
```

Daily refresh: `bash scripts/refresh.sh` (pulls, fetches upstream, rebuilds, pushes). Snapshot date is dynamic (`date.today()`); no dates are hand-maintained in the site.

## Conventions

- Status codes: `a` alive, `s` silent, `d` dead (see README definitions).
- Host flags bitmask `fl`: 1 our probe DNS, 2 upstream live, 4 our HTTPS, 8 verified dead, 16 in our ledger.
- Frontend keys are abbreviated for size: host `{d,a,s,f,t,c,fl}`, bank `{d,reg,del,sig,created,first,ourfirst,h,a,dl,s,ht,nsc,inz,regr,ic,ifn,ift,ifb,ifs}` (`ic` IFSC bank code, `ifn` IFSC bank name, `ift` type, `ifb` branch count, `ifs` sample IFSC).
- IFSC search: a query matching `^[a-z]{4}0[a-z0-9]{6}$` is reduced to its 4-letter bank prefix and matched against `ic`/`ifn`/domain/registrant/hosts.
- Preview locally: `python3 -m http.server 8127` from project root.
