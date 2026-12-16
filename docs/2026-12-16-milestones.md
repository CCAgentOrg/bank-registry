# Milestones — features to add (draft 2026-12-16)

Inputs: `docs/2026-12-16-dashboard-gap-research.md` (comparable dashboards),
`docs/2026-12-16-bank-in-report-review.md` (what the published report leaves open).
All checks read-only: DNS TXT/CAA lookups and GET/HEAD only. Every report gets a
method line + snapshot date, like the existing Reports tab.

## M1 — Email trust (consumer-facing headline)

The report cites "40% no DMARC" from the June IDRBT study and nobody has re-measured
it. This is the one a consumer can feel: can someone spoof my bank's email today?

- [ ] DMARC map: parse `_dmarc.<apex>` TXT → policy (none/quarantine/reject), pct, sp, rua; coverage by institution type; spoofable-now leaderboard
- [ ] SPF strictness: `v=spf1` terminal qualifier (-all / ~all / +all), >10 lookup-count flag
- [ ] DKIM selector probes: default, google, s1, s2, 2048, mail, dkim, k1 (report selector found / none)
- [ ] MX inventory + MTA-STS (`_mta-sts.<apex>`, `mta-sts.<apex>`) + TLS-RPT (`_smtp._tls.<apex>`)
- [ ] DANE/TLSA on MX hosts (`_25._tcp.<mx>`) and BIMI (`default._bimi.<apex>`) as extras
- [ ] Dormant/defensive apexes: owned but no MX → should be `p=reject` + `v=spf1 -all`; list those that are not
- [ ] Report card: "Email trust" with by-type bars + worst-offenders table + method

## M2 — DNS hygiene (cheap, pure DNS)

- [ ] DNSSEC chain validity (DS → DNSKEY → RRSIG; AD flag from resolver). Separate "signed" from "validates"; flag signed-but-bogus
- [ ] CAA records: present / restrictive / wildcard deny
- [ ] IPv6 readiness: AAAA on apex and www
- [ ] Nameserver concentration: NS count, in-zone NS, provider market share (who hosts India's banking DNS)
- [ ] Dangling CNAME / subdomain-takeover candidates across all 18k hosts (CNAME target NXDOMAIN / unclaimed)

## M3 — Web & TLS hygiene (probe the alive estate)

- [ ] HTTP security headers grade per host/bank (HSTS, CSP, X-Frame-Options, X-Content-Type-Options, Referrer-Policy, Permissions-Policy) — Observatory-style letter
- [ ] HSTS preload membership + HTTP→HTTPS redirect correctness
- [ ] Certificate health: expiry windows (30/14/7), issuer mix, self-signed, wildcard/SAN mismatch
- [ ] TLS grade-lite: TLS 1.0/1.1 still accepted, weak ciphers
- [ ] Cookie flags (Secure/HttpOnly/SameSite) + third-party tracker/script inventory (privacy angle)
- [ ] `security.txt` (RFC 9116) presence + freshness — vulnerability-disclosure readiness
- [ ] Server/CDN/WAF fingerprint and hosting concentration

## M4 — Estate checks + consumer products

- [ ] Exposed files on the full estate (.git, .env, phpinfo, directory listing, source maps) — fold in bankin-scorecard's rubric so there is one daily dataset
- [ ] Change feed / diff: new host, death, new cert, grade regression — daily digest + per-bank history
- [ ] Bank Kundli — shareable per-bank page: born date, host census/lifecycle, IFSC identity + branch count, security matrix, change history
- [ ] State-level view: join IFSC branch states → co-op/DCCB coverage by state
- [ ] Hall of fame / shame; bank-type comparisons (PSB vs SFB vs UCB vs DCCB)
- [ ] Monthly "State of .bank.in" report (md/PDF) + CSV/JSON downloads + public API + embeddable badge
- [ ] Alerts (Telegram/Discord): births, deaths, cert expiry, grade drops
- [ ] Regulatory mapping: tie findings to RBI cyber/IT-governance directions and CERT-In; RTI follow-up hooks
- [ ] Benchmark vs global (Cloudflare Radar / Google HTTPS transparency) and vs `.gov.in`

## Also this cycle (report fixes, small)

- [ ] Refresh `cyber/pages/bank-in-report.html`: as-of date, current tables, CERT-In date 25 Jun, source wording, clickable data links, point to bank-registry instead of stale bank-domains-ui
- [ ] Keep `bank-registry` About tab numbers live (already reads `state.stats`)
