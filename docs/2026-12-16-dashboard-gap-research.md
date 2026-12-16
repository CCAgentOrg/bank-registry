# Security-audit dashboard gap research — 2026-12-16

Question: what do comparable domain-security dashboards measure that the bank.in Birth & Death Registry does not, and what can we add (passively, at our scale)?

## What we publish today (Reports tab)

- DNSSEC signing coverage (apex signed flag from captn3m0), by institution type, largest unsigned
- Test/UAT estates (alive hosts whose labels say test/stage/uat…)
- HTTPS gap (alive hosts with no successful HTTPS probe)
- Default hosting hostnames still resolving (cPanel, webmail, autodiscover…)
- Hygiene scoreboard combining the four signals
- (Plus Census / Timeline / Deaths / Trivia / IFSC map)

Sibling `bankin-scorecard` does HTTPS/TLS, HSTS, 3 headers, DMARC/SPF/MX, DNSSEC presence, .git/.env/phpinfo/cPanel checks on 1,497 apex domains — but its data files are dated 2026-06-16 and it covers apexes only, not the 18k-host estate.

## Comparable dashboards

| Dashboard | Scope & categories | Notes |
|---|---|---|
| internet.nl (NL gov / NLnet Labs) | web + email + connection tests: IPv6, DNSSEC, HTTPS, HTTP security headers + security.txt, DMARC/DKIM/SPF, STARTTLS/DANE, RPKI; 100% badge, Hall of Fame, bulk test | Category-scored per domain; plain-language verdicts |
| Hardenize / Red Sift national dashboards (.ch by SWITCH, .hu by NCSC-Hungary, global top sites) | per-host matrix: nameservers, DNSSEC, TLS, DANE, SPF, DMARC, cookies, mixed content, HSTS, CSP, security headers | Exactly "TLD resilience report" framing — we already have the corpus for a .bank.in equivalent |
| NODA (MarinaDNS) | 41 checks, 5 categories (infrastructure, security, mail authentication, reliability, operations), dual axes Health vs Best Practice; sector research reports (gov, universities) | Separates "does it work" from "is it done right" |
| MDN HTTP Observatory | headers, cookies, SRI, CORS, redirect, grade A+–F | de facto header grade |
| SSL Labs (Qualys) | TLS protocols, ciphers, chain, OCSP, HSTS | TLS reference |
| securityheaders.com | header letter grade | one dimension |
| DMARC observatories (dmarc.com French banks, Scrutex Indian BFSI, EasyDMARC) | DMARC policy split, SPF strictness, DKIM, dormant/defensive domains | Indian BFSI: ~61% at p=reject, ~40% of .bank.in co-op banks have no DMARC record |
| DNSViz / Verisign DNSSEC Analyzer | DNSSEC chain validation | chain validity, not just signed flag |
| SecurityStatus / IntoDNS-style | typo-squatting, blacklist, WHOIS health, grade scale | adjacent territory |

Common weakness these tools share: one domain at a time, snapshot with no memory. Our edge is registry-scale (1,609 apexes, 18,090 hosts) + daily history.

## Things we can add (all read-only: DNS TXT + handshake/GET-HEAD only)

### P0 — Email trust (likely the single biggest consumer-facing report)
1. **DMARC map**: parse `_dmarc.<apex>` TXT → none/quarantine/reject, pct, sp, rua; coverage by bank type; "can someone spoof this bank's email today?" leaderboard.
2. **SPF strictness**: `v=spf1` qualifier (-all / ~all / +all), >10 lookup limit.
3. **DKIM selectors**: common selector probes (default, google, s1, 2048, mail, dkim…).
4. **MX + MTA-STS + TLS-RPT + DANE/TLSA** (`_25._tcp.<mx>`); BIMI as a fun extra.
5. Dormant/defensive-domain lockdown: apexes whose bank owns them but sends no mail — ideally `p=reject` + `v=spf1 -all`.

### P0 — DNS hygiene (cheap DNS reads)
6. **DNSSEC chain validity** (DS → DNSKEY → RRSIG), algorithm, "signed but bogus" zones — not just a signed flag.
7. **CAA records** (present, restrictive, `;` wildcard deny).
8. **IPv6 readiness** (AAAA on apex/www).
9. **NS diversity / concentration**: NS count, same-ASN or in-zone nameservers, IPv6 NS; "who hosts India's banking DNS" market share.
10. **Dangling CNAME / subdomain-takeover candidates** across the 18k-host estate.

### P1 — Web & TLS hygiene (probe alive hosts we already have)
11. **HTTP security headers grade** per host/bank: HSTS, CSP, X-Frame-Options, X-Content-Type-Options, Referrer-Policy, Permissions-Policy (Observatory-style letter grade).
12. **HSTS preload** + correct HTTP→HTTPS redirect.
13. **Certificate health**: expiry (30/14/7 days), issuer distribution, self-signed/wildcard/SAN mismatch, chain issues.
14. **TLS grade**: TLS 1.0/1.1 still enabled, cipher strength (SSL Labs-lite).
15. **Cookie flags** on bank pages (Secure/HttpOnly/SameSite) + **third-party trackers/scripts** inventory — consumer-privacy angle.
16. **security.txt** (RFC 9116) presence, contact validity, freshness — vulnerability-disclosure readiness.
17. Server/CDN/WAF fingerprint and hosting concentration.

### P1 — Estate-level checks (our scale advantage)
18. **Exposed files** (.git, .env, phpinfo, directory listing, source maps) — repeat bankin-scorecard's checks on the full 18k estate, daily.
19. **Change feed / diff**: new host, death, new cert, grade regression — daily digest + per-bank history.
20. Fold `bankin-scorecard`'s rubric (fresh daily) into the registry reports rather than maintaining two datasets.

### P2 — Consumer product / framing
21. **Bank Kundli** per-bank page: born date, host census/lifecycle, IFSC identity + branch count, security matrix, change history; shareable, searchable.
22. **State-level view**: join IFSC branch states → co-op/DCCB coverage by state.
23. **Hall of fame / shame** and bank-type comparisons (PSB vs SFB vs UCB vs DCCB).
24. **Monthly "State of .bank.in"** report (markdown/PDF), CSV/JSON downloads, public API, embeddable badge.
25. **Alerts** (Telegram/Discord): new .bank.in births, deaths, cert expiries, grade drops.
26. **Regulatory mapping**: tie findings to RBI cyber/IT-governance directions and CERT-In; RTI/follow-up hooks.
27. **Benchmark** vs global (Cloudflare Radar / Google HTTPS transparency stats) and vs .gov.in.
