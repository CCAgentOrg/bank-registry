# bank.in — Birth & Death Registry

Static census of India's `.bank.in` namespace: every apex bank, every host, alive or gone. Live at **https://ccagentorg.github.io/bank-registry/**.

Snapshot: the date in `data/stats.json` (rebuilt daily; currently 18,090 hosts across 1,609 banks).

## What it shows

- **Census** — searchable, filterable registry of every apex bank (WHOIS `created` birth dates, DNSSEC, registrant, host-count) and 18,054 hosts (status, first-seen date, page title). Expand a bank to see its hosts.
- **Timeline** — births by month (WHOIS registration dates), census discoveries by month, top hostname prefixes, top registrants.
- **Death registry** — hosts verified dead (resolved in our ledger, then answered with no address — NXDOMAIN or empty answer — at the latest daily recheck), plus banks whose every host is silent.
- **Reports** — consumer/regulatory hygiene reports: DNSSEC coverage by bank type (266 / 1,569 signed, 17%), public test/UAT estates (2,011 hosts, 126 banks), hosts without HTTPS from our probe (984), default hosting hostnames left in DNS (861), and a per-bank hygiene scoreboard.
- **Trivia** — oldest/newest bank, biggest estate, longest hostname, median estate, default-cPanel silhouettes, unregistered ghosts, census-only apexes.
- **Reports** — consumer/regulatory reading of the same data:
  - *DNSSEC gap* — signed share on registered apexes (17%) and coverage by institution type (Private 79%, PSB 71%, SFB 77% vs DCCB 2%, SCB 3%), plus the largest unsigned estates.
  - *Public test estates* — alive hosts whose DNS label carries a UAT/test/staging/QA/dev token, by bank.
  - *HTTPS gap* — hosts in our probe ledger that resolve but did not complete an HTTPS request.
  - *Default hosting hostnames* — alive hosts on cPanel/mail furniture (cpanel, webmail, autodiscover…), by bank.
  - *Hygiene scoreboard* — banks carrying multiple independent warnings at once.
- **IFSC identity** — each bank's row shows its IFSC bank code (e.g. `icici.bank.in` → `ICIC`) and the expandable detail carries the official IFSC bank name, bank type and branch count from the razorpay/ifsc directory. Search accepts a full IFSC (the 4-letter bank prefix is matched, e.g. `HDFC0000001` → HDFC Bank's apexes). 1,055 of 1,606 apexes match an IFSC bank code.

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
- IFSC identity: `razorpay/ifsc` release v2.0.62 — bank directory (`banks.json`, `sublet.json`, `IFSC-list.json`) and bank names resolved via `ifsc.razorpay.com`; 1,389 named IFSC bank codes, 183,214 branch records. Matching is by WHOIS registrant name (weighted token score, threshold 0.7); unmatched/ambiguous results stay in `cache/ifsc_review.json` (512 review + 39 no-registrant apexes). The IFSC directory has no entry for some banks (e.g. Slice SFB, several state/district co-ops), so not every apex is anchored.

## Daily refresh

A GitHub Actions workflow (`.github/workflows/refresh.yml`) rebuilds the registry every day at 04:00 UTC (09:30 IST), after the bank-in-domains daily refresh has pushed its updated probe ledger. It refreshes the captn3m0/bank.in upstream snapshot, regenerates first-seen dates from bank-in-domains git history, re-checks suspect deaths, and rebuilds the JSON + reports. If nothing changed it does not commit.

A local equivalent is `scripts/refresh.sh` (also hooked at the end of `../bank-in-domains/scripts/zo_refresh.sh`).

## Rebuild

```bash
python3 scripts/fetch_ifsc.py   # downloads razorpay/ifsc release → cache/, resolves names, writes data/ifsc_dir.json (rarely needed; monthly)
python3 scripts/map_ifsc.py     # matches apexes by registrant → data/ifsc_map.json (+ cache/ifsc_review.json)
bash scripts/refresh.sh         # full daily rebuild: upstream fetch → history → death recheck → build → reports → commit/push
```

`scripts/refresh.sh` is the daily entrypoint. It runs `fetch_upstream.py` (captn3m0 snapshots), `extract_history.py` (first-seen from bank-in-domains git), `recheck_deaths.py`, `build.py`, `reports.py`, commits `data/` and pushes. The `bank-in-domains` daily pipeline (`zo_refresh.sh`, 08:00 IST automation) calls it as its final step after pushing the day's probe ledger — so the site refreshes every day automatically. `SNAPSHOT` in `build.py` is `date.today()`; no date strings are hand-maintained.

First-time setup also needs `data/ifsc_dir.json` and `data/ifsc_map.json` (both committed).

Inputs (see `scripts/build.py` header): `../bank-in-domains/data/bank_domains_status.csv`, `cache/lifecycle.json`, `cache/dead_verify.json`, `data/upstream/*`. Outputs `data/hosts.json`, `data/banks.json`, `data/stats.json`.

`cache/` is gitignored (regenerated intermediates); `data/upstream/` holds the raw upstream files for provenance.

## Hosting

GitHub Pages, branch `main`, root. Static files only: `index.html`, `assets/` (CSS + JS), `data/` (JSON).
