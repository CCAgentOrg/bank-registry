# bank.in — Birth & Death Registry

Static census of India's `.bank.in` namespace: every apex bank, every host, alive or gone. Live at **https://ccagentorg.github.io/bank-registry/**.

Snapshot: 2026-12-15 · 18,054 hosts across 1,606 banks.

## What it shows

- **Census** — searchable, filterable registry of 1,606 banks (WHOIS `created` birth dates, DNSSEC, registrant, host-count) and 18,054 hosts (status, first-seen date, page title). Expand a bank to see its hosts.
- **Timeline** — births by month (WHOIS registration dates), census discoveries by month, top hostname prefixes, top registrants.
- **Death registry** — 171 hosts verified dead (resolved in our ledger, NXDOMAIN at the 2026-12-15 recheck), plus banks whose every host is silent.
- **Trivia** — oldest/newest bank, biggest estate, longest hostname, median estate, default-cPanel silhouettes, unregistered ghosts, census-only apexes.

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

## Rebuild

```bash
python3 scripts/build.py
```

Inputs (see `scripts/build.py` header): `../bank-in-domains/data/bank_domains_status.csv`, `cache/lifecycle.json`, `cache/dead_verify.json`, `data/upstream/*`. Outputs `data/hosts.json`, `data/banks.json`, `data/stats.json`.

`cache/` is gitignored (regenerated intermediates); `data/upstream/` holds the raw upstream files for provenance.

## Hosting

GitHub Pages, branch `main`, root. Static files only: `index.html`, `assets/` (CSS + JS), `data/` (JSON).
