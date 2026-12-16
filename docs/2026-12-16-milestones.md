# Milestones — features to add (draft 2026-12-16)

Inputs: `docs/2026-12-16-dashboard-gap-research.md` (comparable dashboards),
`docs/2026-12-16-bank-in-report-review.md` (what the published report leaves open).
All checks read-only: DNS TXT/CAA lookups and GET/HEAD only. Every report gets a
method line + snapshot date, like the existing Reports tab.

## M1 — Email trust (consumer-facing headline)

The report cites "40% no DMARC" from the June IDRBT study and nobody has re-measured
it. This is the one a consumer can feel: can someone spoof my bank's email today?

- [x] DMARC map: parse `_dmarc.<apex>` TXT → policy (none/quarantine/reject), pct, sp, rua; coverage by institution type; spoofable-now leaderboard
- [x] SPF strictness: `v=spf1` terminal qualifier (-all / ~all / +all), >10 lookup-count flag
- [x] DKIM selector probes: default, google, s1, s2, 2048, mail, dkim, k1 (report selector found / none)
- [x] MX inventory + MTA-STS (`_mta-sts.<apex>`, `mta-sts.<apex>`) + TLS-RPT (`_smtp._tls.<apex>`)
- [x] DANE/TLSA on MX hosts (`_25._tcp.<mx>`) and BIMI (`default._bimi.<apex>`) as extras
- [x] Dormant/defensive apexes: owned but no MX → should be `p=reject` + `v=spf1 -all`; list those that are not
- [x] Report card: "Email trust" with by-type bars + worst-offenders table + method

## M2 — DNS hygiene (cheap, pure DNS)

- [x] DNSSEC chain validity (DS → DNSKEY → RRSIG; AD flag from resolver). Separate "signed" from "validates"; flag signed-but-bogus
- [x] CAA records: present / restrictive / wildcard deny
- [x] IPv6 readiness: AAAA on apex and www
- [x] Nameserver concentration: NS count, in-zone NS, provider market share (who hosts India's banking DNS)
- [x] Dangling CNAME / subdomain-takeover candidates across all 18k hosts (CNAME target NXDOMAIN / unclaimed)

## M3 — Web & TLS hygiene (probe the alive estate)

- [x] HTTP security headers grade per host/bank (HSTS, CSP, X-Frame-Options, X-Content-Type-Options, Referrer-Policy, Permissions-Policy) — Observatory-style letter
- [x] HSTS preload membership + HTTP→HTTPS redirect correctness
- [x] Certificate health: expiry windows (30/14/7), issuer mix, self-signed, wildcard/SAN mismatch
- [x] TLS grade-lite: TLS 1.0/1.1 still accepted, weak ciphers
- [x] Cookie flags (Secure/HttpOnly/SameSite) + third-party tracker/script inventory (privacy angle)
- [x] `security.txt` (RFC 9116) presence + freshness — vulnerability-disclosure readiness
- [x] Server/CDN/WAF fingerprint and hosting concentration

## M4 — Estate checks + consumer products

- [x] Exposed files on the full estate (.git, .env, phpinfo, directory listing, source maps) — fold in bankin-scorecard's rubric so there is one daily dataset
- [x] Change feed / diff: new host, death, new cert, grade regression — daily digest + per-bank history
- [x] Bank Kundli — shareable per-bank page: born date, host census/lifecycle, IFSC identity + branch count, security matrix, change history
- [x] State-level view: join IFSC branch states → co-op/DCCB coverage by state
- [x] Hall of fame / shame; bank-type comparisons (PSB vs SFB vs UCB vs DCCB)
- [x] Monthly "State of .bank.in" report (md/PDF) + CSV/JSON downloads + public API + embeddable badge
- [x] Alerts (Telegram/Discord): births, deaths, cert expiry, grade drops
- [x] Regulatory mapping: tie findings to RBI cyber/IT-governance directions and CERT-In; RTI follow-up hooks
- [x] Benchmark vs global (Cloudflare Radar / Google HTTPS transparency) and vs `.gov.in`

## Also this cycle (report fixes, small)

- [x] Refresh `cyber/pages/bank-in-report.html`: as-of date, current tables, CERT-In date 25 Jun, source wording, clickable data links, point to bank-registry instead of stale bank-domains-ui
- [x] Keep `bank-registry` About tab numbers live (already reads `state.stats`)


## Status (2026-12-16) — all items shipped

- Email trust: `data/probes/{dmarc,spf,dkim,mail}.json` + `data/reports.json` sections + **Email trust** tab + per-bank badges in census detail.
- DNS hygiene: `data/probes/{dnssec,caa,ipv6,ns,cname}.json` (cname also writes `cname-hosts.json`); reports + Kundli trust pills.
- Web & TLS hygiene: one estate probe `scripts/webprobe.py` → `data/probes/web.json` carries headers grade/HSTS/redirect/cert/TLS/cookies/trackers/server-CDN per host (the issue drafts named separate `headers.json`, `hsts.json`, `certs.json`, `tls.json`, `cookies.json`, `trackers.json` — one file keeps the daily run to a single pass over 10k hosts); `securitytxt.json` separate.
- Exposed files: `scripts/exposed.py` → `data/probes/exposed.json` (aggregates published; hits surfaced in Changes tab Alerts as signals, disclosure rules apply). bankin-scorecard archived (README points here).
- Change feed: `scripts/changes.py` → `data/changes.json` (rolling 60 days, diff vs git HEAD) + **Changes** tab; alerts in `data/alerts.json` (Changes tab; optional Discord push `alerts.py --notify` with `DISCORD_ALERTS_WEBHOOK`).
- Bank Kundli: `bank/<apex>.html` (1,609 pages) via `scripts/build_kundli.py`; linked from census detail, states, alerts; in sitemap.
- State view: `data/ifsc_states.json` + **States** tab.
- Hall of fame / shame + comparisons: `data/reports.json` (`comparison`, `hall_of_fame`, `hall_of_shame`, `benchmark`).
- Monthly report + downloads + badge: `monthly/<YYYY-MM>.{html,md}` (19 months), `data/exports/*.csv`, `data/badges/<apex>.json` (shields.io endpoint format); API = the static JSON/CSV files.
- Regulatory mapping: `regulatory.html` (RBI `.bank.in` circular Apr 2025, RBI Cybersecurity/Technology Risk Directions 2026 (RBI/DoS/2026-27/410, 31 Jul 2026; 2023 IT governance MD and 2016 CSF repealed), CERT-In Directions 28 Apr 2022) with RTI prompts.
- Benchmark: `scripts/benchmarks.py` → `data/probes/benchmark.json` (banks_main, gov_in, bank_in control groups).
- Report fixes: `cyber/pages/bank-in-report.html` refreshed; About tab reads live stats.
