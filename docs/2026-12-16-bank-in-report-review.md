# Review — published `.bank.in Security Audit` report

Reviewed 2026-12-16. Target: `Projects/cyber/pages/bank-in-report.html` (live at
https://cyber.cashlessconsumer.in/pages/bank-in-report.html), page stamp "Reviewed 2026-12-04".
Context: adding the About page to `bank-registry` and citing this report as the motivation.

## Verdict

The narrative holds up — `.bank.in` as the de-facto banking namespace, no public registry of
what lives in it, UAT/test exposure, `.bank` fTLD collisions. All links resolve (report, IDRBT
report, bank-domains-ui, bank-registry = 200). Two numbers are wrong/outdated and one dataset
link still points at the stale UI. The page presents June-snapshot numbers as "Current master
snapshot" without an as-of date.

## Verified against source

| Claim in report | Check | Result |
|---|---|---|
| 4,199 `*.bank.in` probed · 1,680 resolving · 941 HTTP 200 | matches `bank_domains_status.csv` at commit `ace1cae` (2026-06-09): 4,201 lines incl. header, 1,680 `dns_resolves=true`, 941 `200` | accurate for 2026-06-09 snapshot, not "current" on 2026-12-04 |
| 1025/1349 initial audit / "four-fifths live" | `bank-in-research/README.md` (2026-06-07) | consistent with the earlier study |
| >80 bank UAT environments | current reports.py: 2,011 test/UAT hosts across 126 banks (2026-12-16) | direction holds; number now stale |
| `.bank` fTLD collisions (`sbi.bank` etc.) | `bank-in-research/README.md` | accurate |
| CERT-In confirmed fixed 26 June 2026 | IDRBT timeline (`Jun 25, 2026 CERT-In confirmation`), executive summary ("June 25, 2026"), site (`June 25, 2026`) | **wrong date** — only `IDRBT/report/github-repo/README.md` says June 26. Fix to 25 June 2026 |
| 40% of namespace without DMARC | `IDRBT/angular-app/.bank.in-ANALYSIS.md` (June 2026) | sourced but not re-measured; our registry has no DMARC check yet |
| 33+ unauth endpoints, 5,576 records, bcrypt hashes | `IDRBT/report/executive-summary/executive-summary.md` | accurate |
| TLS cert landscape (DigiCert 1,591 …) | no reproducible source found in repo; likely one-off CT pull | label the source/as-of or drop the table |
| Data & reproductions → "Searchable live UI: ccagentorg.github.io/bank-domains-ui" | repo last commit 2026-07-21 ("docs: deployment links"); successor site bank-registry is daily | **stale link** — point at https://ccagentorg.github.io/bank-registry/ |
| Sources line "Wayback Machine CDX, HackerTarget certificate-transparency" | discovery sources are Wayback CDX, urlscan, HackerTarget hostsearch, crt.sh CT, subfinder | **mislabel** — HackerTarget is hostsearch, CT is crt.sh |

## Numbers if refreshed today (registry, 2026-12-16)

- ledger rows: **17,864** (was 4,199) · DNS-resolving: **4,517** (was 1,680) · HTTP 200: **2,284** (was 941)
- census universe: **18,090 hosts / 1,609 banks** (1,569 registered apexes, 266 DNSSEC-signed = 17%)
- test/UAT: **2,011 hosts / 126 banks** · HTTPS gap: **984 hosts / 225 banks** · default hosting: **861 hosts / 434 banks**
- top banks by host count: icici 1,064 · hdfc 683 · axis 660 · hdfcuat 629 · indusind 534 · sbi 409 · idfcfirst 392 · federal 375 · idbi 346 · bankofindia 342 (old top table: Axis 421, SBI 291, HDFC 169; ICICI absent)

## Fixes for the report page

1. Date-stamp the table ("snapshot 2026-06-09") or replace with today's numbers from `bank-registry/data/stats.json`.
2. CERT-In fix date 26 → 25 June 2026 (three IDRBT sources say 25).
3. Replace the bank-domains-ui mention with `https://ccagentorg.github.io/bank-registry/` (and make the three dataset bullets real links, they are plain `span.mono` today).
4. Fix the discovery-sources line (urlscan, crt.sh, subfinder; HackerTarget = hostsearch).
5. Either source/date the TLS cert table or drop it.
6. Say "as measured June 2026" on the DMARC 40% line; the registry DMARC check is still a P0 gap.
