# bank.in — Birth & Death Registry

Static census of India's `.bank.in` namespace: every apex bank, every host, alive or gone. Live at **https://ccagentorg.github.io/bank-registry/**.

Snapshot: 2026-12-15 · 18,054 hosts across 1,606 banks.

## What it shows

- **Census** — searchable, filterable registry of 1,606 banks (WHOIS `created` birth dates, DNSSEC, registrant, host-count) and 18,054 hosts (status, first-seen date, page title). Expand a bank to see its hosts.
- **Timeline** — births by month (WHOIS registration dates), census discoveries by month, top hostname prefixes, top registrants.
- **Death registry** — 171 hosts verified dead (resolved in our ledger, NXDOMAIN at the 2026-12-15 recheck), plus banks whose every host is silent.
- **Trivia** — oldest/newest bank, biggest estate, longest hostname, median estate, default-cPanel silhouettes, unregistered ghosts, census-only apexes.
- **IFSC identity** — each bank's row shows its IFSC bank code (e.g. `icici.bank.in` → `ICIC`) and the expandable detail carries the official IFSC bank name, bank type and branch count from the razorpay/ifsc directory. Search accepts a full IFSC (the 4-letter bank prefix is matched, e.g. `HDFC0000001` → HDFC Bank's apexes). 1,055 of 1,606 apexes match an IFSC bank code.

## Definitions

| Status | Meaning |
|---|---|
| **Alive** | Resolves now (captn3m0 live DNS, 2026-12-15) or in our probe ledger |
| **Silent** | In the ever-seen corpus, NXDOMAIN on the 2026-12-15 recheck |
| **Dead** | Probed resolving in our ledger, now NXDOMAIN at the 2026-12-15 recheck |

DNS has no death certificates; the recheck tombstones are the closest thing. Our probe ledger freezes each row's probe result at first discovery — it is a discovery ledger, not a liveness time-series.

## Sources

- `CCAgentOrg/bank-in-domains` — daily probe ledger (`data/bank_domains_status.csv`)
- `captn3m0/bank.in` — WHOIS/delegation registry (`domains.csv`), passive hostname corpus (`hostnames.txt`), live DNS (`hostnames-live.txt`)
- Our census first-seen dates come from `bank-in-domains` git history (Jun–Dec 2026)
- Death recheck: fresh DNS re-check of suspect deaths, 2026-12-15
- IFSC identity: `razorpay/ifsc` release v2.0.62 — bank directory (`banks.json`, `sublet.json`, `IFSC-list.json`) and bank names resolved via `ifsc.razorpay.com`; 1,389 named IFSC bank codes, 183,214 branch records. Matching is by WHOIS registrant name (weighted token score, threshold 0.7); unmatched/ambiguous results stay in `cache/ifsc_review.json` (512 review + 39 no-registrant apexes). The IFSC directory has no entry for some banks (e.g. Slice SFB, several state/district co-ops), so not every apex is anchored.

## Rebuild

```bash
python3 scripts/fetch_ifsc.py   # downloads razorpay/ifsc release → cache/, resolves names, writes data/ifsc_dir.json
python3 scripts/map_ifsc.py     # matches apexes by registrant → data/ifsc_map.json (+ cache/ifsc_review.json)
python3 scripts/build.py        # merges IFSC fields into data/banks.json + stats.json
```

First-time setup also needs `data/ifsc_dir.json` and `data/ifsc_map.json` (both committed).

Inputs (see `scripts/build.py` header): `../bank-in-domains/data/bank_domains_status.csv`, `cache/lifecycle.json`, `cache/dead_verify.json`, `data/upstream/*`. Outputs `data/hosts.json`, `data/banks.json`, `data/stats.json`.

`cache/` is gitignored (regenerated intermediates); `data/upstream/` holds the raw upstream files for provenance.

## Hosting

GitHub Pages, branch `main`, root. Static files only: `index.html`, `assets/` (CSS + JS), `data/` (JSON).
