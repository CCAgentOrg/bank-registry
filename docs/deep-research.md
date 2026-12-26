# Deep research sweep — exhaustive per-bank cyber record

Status: **ACTIVE** (started 2026-12-26). Supersedes the 3-year-window framing of the
incident ledger: the ledger is now an all-time public record, built tier by tier.

## Goal

Every bank in `data/lookup.json` (1,610 active) gets an exhaustive historical public
record of: data breaches and exposures, defacements, DDoS/bot outages, cyber heists
and unauthorised transfers, ransomware/leak/extortion claims, and RBI enforcement
penalties with a cyber/IT-security nexus — any year, each with claim status,
verification level and sources. Banks with nothing found get an explicit, dated
"swept clean" fact instead of silence.

## Tiers

| Tier | Population | Depth | Batches (5 banks/commit) |
|---|---|---|---|
| T1 | 50 scheduled-commercial banks (12 PSB + 22 private + 11 SFB + 5 payments) | deep, 5–8 searches/bank | 10 |
| T2 | 44 foreign banks + 63 scheduled UCBs (ucb-s) + 34 state co-op banks | deep | ~29 |
| T3 | 332 DCCBs + 28 RRBs | standard, 3–4 searches/bank | ~72 |
| T4 | ~1,056 non-scheduled UCBs + labs/other | light, 2 searches/bank | ~212 |

## Method

1. One research agent per bank (parallel, 5 per batch): web searches covering
   RBI enforcement (`site:rbi.org.in <bank> penalty`), breach/ransomware/defacement
   reporting, leak-claim trackers, and exchange disclosures for listed banks.
   Returns strict JSON: findings with `tag/date/category/status/summary/sources`,
   PII-free, plus the list of searches run.
2. Curator (main session) reviews every finding: drops out-of-scope items
   (KYC/AML/lending penalties, non-cyber fraud), dedupes against the ledger,
   fixes dates and levels, writes seed entries.
3. `sweep/merge_batch.py` merges the batch into `data/incidents-source.json`
   (re-sorted by date desc) and updates `data/sweep-state.json`.
4. Rebuild: `build_tickers` → `build_incidents` → `build_kundli` → `build_lookup`
   → `build_llms` → `check_catalog`. Commit (`incidents: sweep T<n> batch <k> —
   <banks>`) and `git push origin HEAD:main`. Verify live.

## Claim-status rules (unchanged, binding)

- Statuses: `bank-confirmed | regulator-confirmed | verified | reported |
  defacement-verified | under-verification | claim-unverified`.
- Levels: L4 for bank/regulator-confirmed and credibly reported events; L1 for
  leak-site-only claims. A leak-site listing is never proof of a breach.
- Penalties included only with a cyber/IT nexus (Cyber Security Framework,
  incident reporting, VA/PT, IT governance). Pure KYC/lending/deposit penalties out.
- PII-free summaries only. Sources required for every entry (`page` + `sources`).

## Sweep state

`data/sweep-state.json` — `{updated, banks: {<bank id>: {swept, tier, batch,
searches, findings}}}`. Consumed by `build_incidents.py` (clean-page status line)
and `build_kundli.py` (incidents card zero-state). Adding a bank entry = that
bank's public-record sweep done; re-sweep dates when material news suggests a recheck.

## Scope honesty
## Progress

- 2026-12-26: **T1 complete** — all 50 scheduled-commercial banks swept; ledger at 154 incidents across 54 banks when T1 closed.
- 2026-12-26: **T2 complete** — all 141 foreign / scheduled UCB / state co-op banks swept across 29 batches. Foreign-bank scoping rule: entries carry an India nexus (Indian entity, Indian operations/customers/data, or RBI/CERT-In action on the Indian entity); parent-group events at overseas parents/subsidiaries are excluded. Ledger at 202 incidents across 90 banks; 191 banks swept in total (50 T1 + 141 T2). Also fixed: AP Mahesh apex override (apmahesh.bank.in reassigned APMC via master/overrides.json), UPSCB heist date corrected to 2022-10-15, C-Edge July 2024 entry extended to the named client banks (Surat People's, Meghalaya Apex, West Bengal StCB). Next: T3 (332 DCCB + 28 RRB), T4 (~1,056 non-scheduled UCBs, light).
- 2026-12-26: **T3 wave A complete** (batches 1-6, 30 banks: first 28 RRBs + first 2 DCCBs). +10 entries: KVGB Sindagi 2007 insider password-misuse fraud (Rs 66.50 lakh, Karnataka HC WP 84077/2009); Tripura Gramin 'Expect us' outage claim Dec 2024 (claim-unverified); Haryana Gramin in the UpGuard NACH S3-bucket exposure (273,160 PDFs, 38 institutions; Nupay-attributed); WBGB/PBGB Killsec leak-site claims Mar 2024 + Nov 2026; Bihar Gramin x4 (OpIcarus 2016 journalist-observed DDoS, Sylhet Gang 2023 claim, UBGB 2021 CBS wrongful-credit glitch, DBGB Nawada AEPS fraud); Assam Gramin Lahorijan Finacle heist Rs 7.28 crore (ED PMLA). C-Edge Jul 2024 entry extended to Meghalaya Rural Bank (client per Inc42) and Mizoram Rural Bank (bank-confirmed disruption). 22 of 30 banks clean. Ledger 212 incidents / 98 banks; 221 banks swept. One deviation: batches 4-6 (all clean) share one commit; per-batch commits resume from batch 7. Open patch candidate: NACH S3 leak event could later be attached to the T1 banks named in press (SBI, BoB, Axis, HDFC, PNB, Unity SFB, Muthoot) after per-bank verification.
- 2026-12-26: **T3 wave B complete** (batches 7-12, 30 banks). 0 new entries; C-Edge Jul 2024 entry extended with three more documented clients: Maharashtra Gramin Bank (first RRB on UPI via C-Edge, Dec 2023), Amreli Jilla Madhyastha Sahakari Bank (chairman publicly confirmed deducted-but-not-credited transactions), Ahmedabad District Co-operative Bank (CEO confirmed shutdown to ET). Sindhudurg DCCB's 'C-SOC averted breach' (Jun 2025) dropped - target bank unnamed in reporting, attribution is inference only. 27 of 30 banks clean. Ledger still 212 incidents / 98 banks; 251 banks swept (60 T3).- 2026-12-26: **T3 wave C complete** (batches 13-18, 30 banks: DCCBs across Bihar/TN/UP/Karnataka/Haryana/Rajasthan/MP/CG/Gujarat/WB/Odisha/Karnataka + Rajasthan/Arunachal/Chhattisgarh RRBs). +3 entries: Rajasthan Gramin Bank — CBI Mundawar 2013 core-banking user-ID misuse fraud (Rs 5,68,795.50; chargesheet 2015, conviction 10yr SI May 2019, regulator-confirmed via cbi.gov.in); Uttar Pradesh Gramin Bank — 2011 Ballia-Etawah Gramin Bank website defacement (police-confirmed, UP ATS case, lineage Ballia-Etawah→Purvanchal→Baroda UP→UPGB); Chhattisgarh Gramin Bank — Feb 2024 insider extraction of customer statements at Baikunthpur 'Patna' branch, circulated on phones, no action after a month (single regional daily, reported). NACH S3-leak entry extended with Rajasthan Gramin Bank (predecessor Baroda Rajasthan Kshetriya Gramin Bank: 461 mentions, 0.84% in UpGuard's 55K sample — verified on the UpGuard page). C-Edge Jul 2024 entry extended to 10 banks with Chikmagalur DCC Bank and Mehsana DCCB (both documented clients via CedgeTechno-published Play apps; TOI Ahmedabad carries NCUI chairman Sanghani's '17 Gujarat DCCBs hit' statement). Dropped: Bhavnagar registrar-removal order (Oct 2026) — only an Instagram reel citing Divya Bhaskar, article unretrievable, below the L1 bar (heist already in ledger). 24 of 30 banks clean. Ledger 215 incidents / 106 banks; 281 banks swept (90 T3). Open item for Narasimha A0/A1: jskbraipur.bank.in live pages render 'TEST_NEWS_INJECTION' and test-SQL strings in indexed content — verify passively before any claim.
- 2026-12-26: **T3 wave D complete** (batches 19-24, 30 banks: DCCBs across Maharashtra/Gujarat/Haryana/MP/Bihar/TN/UP/Karnataka + Punjab/Haryana RRB territory). +2 entries: Panna DCCB (dccbpanna.bank.in) — ex-chief clerk Pushpendra Singh Bundela arrested 23 Dec 2026 for Rs 1,85,09,028 embezzlement 2017-2023 via core-banking maker/checker IDs and fake entries in BGL/Sundry Creditors accounts, collusion with a fellow accountant, Rs 71.41 lakh deposited back (India Today; reported L4). Bijnor DCCB (dcbbijnor.bank.in) — live SEO-spam injection: MEGA888/D2FUN casino keywords inside genuine nav menus (24,453-byte page; 37 'mega888' + 20 'd2fun' + 22 'casino' hits reproduced in this session's independent fetch), vendor Country Softech Pvt Ltd / Anaysha Group — filed defacement-verified L4, date anchored to observation 2026-12-26 with date_label noting injection date unknown. Dropped per Mathura precedent: Panchmahal DCCB HC order R/CR.MA/22040/2026 on mule accounts at Shahera branch with officer connivance (Rs 3.27 crore cyber-fraud proceeds) — insider-enabled mule accounts without compromise of the bank's own systems. 27 of 30 banks clean. Ledger 217 incidents / 108 banks; 311 banks swept (120 T3).
- 2026-12-26: **T3 wave E complete** (batches 25-30, 30 banks: DCCBs across Rajasthan/AP/Karnataka/Gujarat/MP/Maharashtra/TN/WB/Jharkhand/Bihar + Nagaland RRB). +2 entries: Rajasthan DCCB CBS test-transactions (rajasthan-cbs-one-rupee-test-transactions-2026-12-21) — shared entry for Ajmer, Bikaner and Baran central co-operative banks (ajmerccb/dccbbikaner/baranccb .bank.in): Re 1 debit + Re 1 credit transactions at two branches each (six branches) in the week before 24 Dec 2026, probing the shared TCS-hosted CBS + FIG stack controlled by Rajasthan State Co-operative Bank (apex); no loss; managements reported to apex + TCS, neither commented (First India News, named reporter, verified in this session's fetch incl. Devanagari bank names, two-branches-each, TCS/FIG/apex control); reported L4. Karimnagar DCCB (karimnagardccb.bank.in) — SEO-spam posts (German ghostwriting 27 Feb 2025, French casino 29 Apr 2025) indexed on the bank's own former official domain karimnagardccb.org, rendered inside the bank's genuine Mavensoft WordPress theme and menus; bank's own Facebook (Nov 2024) listed the domain; spam now 404, domain parked, cause (compromise vs lapse-squatting) unestablished; re-verified via search-index captures in this session; verified L4. 28 of 30 banks clean. Open item noted: the same story's state-level aftermath — Rajasthan apex bank shutting the Financial Inclusion Gateway (online banking down at 29 co-op banks, ~30 lakh farmers affected) — belongs to Rajasthan State Co-operative Bank (T2); check whether its T2 sweep captured it, patch if not. Ledger 219 incidents / 112 banks; 341 banks swept (150 T3).
- 2026-12-26: **T3 wave F complete** (batches 31-36, 30 banks: DCCBs across Maharashtra/TN/Telangana/UP/Haryana/Odisha/Karnataka/Rajasthan/WB/Uttarakhand/Kerala/AP + Nagaland RRB territory). +1 entry: Yavatmal DCCB (yavatmaldcc.bank.in) — FIR 5 Dec 2026 at Pusad Rural PS: nine current/former Jamb Bazar branch employees misused the bank's computerised loan system to create fake loan accounts and record loans without actual cash deposits, diverting Rs 6,89,28,690 over Apr 2017-Mar 2024; EOW arrested eight on 6 Dec 2026, one absconding; four contract staff dismissed, five regular staff suspended (Esakal verified in this session; reported L4). Dropped: Virudhunagar DCCB third-party malware-feed signal on vrdccbank.com — AdGuard community blacklist (Jun 2026) + urlscan submissions of /favour4.exe and /000111333.exe both returning 404 at scan time, no bank/regulator/news corroboration, aggregator itself disclaims compromise; community-blacklist noise below the ledger bar (extends the 'listing is not breach' precedent to blacklist feeds). Batch 33's Baran child re-found the Rajasthan Re 1 test-transaction story — no double-add, already covered by the shared batch-25 entry. 29 of 30 banks clean. Ledger 220 incidents / 113 banks; 371 banks swept (180 T3).
- 2026-12-26: **T3 wave G complete** (batches 37-42, 30 banks: UP DCCBs, Rajasthan/Haryana, Karnataka/WB, MP cluster). +1 entry: Jalaun DCCB (jdcbl.bank.in) — two unverified Dec 2023 claims filed as one combined L1 claim-unverified entry: sechub.in alleged-database-leak alert dated 3 Dec 2023 (sechub link and original unsafe.sh item verified in this session) and the Anonymous Algeria 'infiltrated the bank / access to all bank accounts' claim inside its documented early-Dec 2023 campaign against Indian portals, amplified on LinkedIn by a CISA-certified professional; no samples, no bank or regulator confirmation; the bank's Jun 2024 GeM cyber-audit tender (GEM/2024/B/5074907) noted as circumstantial hardening only. Not filed per-bank: Ganganagar Kendriya Sahakari Bank's reported FIG disruption — the Dec 2026 Rajasthan state-cyberattack aftermath (Bhamashah SDC, FIG run by apex RSCB for all 29 DCCBs offline 3+ days, ~30 lakh farmers affected, 100+ govt sites down) is shared-apex-infrastructure impact reported collectively with no per-bank evidence; the incident belongs at Rajasthan State Co-operative Bank (T2) level — the existing open item to check/patch RSCB's T2 entry covers it. 29 of 30 banks clean. Ledger 221 incidents / 114 banks; 401 banks swept (210 T3).
- 2026-12-26: **T3 wave H complete** (batches 43-48, 30 banks: MP DCCB cluster — narsinghpur/ratlam/rewa/sehore/ujjain/jabalpur/dewas/seoni/raisen — plus Haryana, TN-Kanyakumari, Bihar, Karnataka-Kolar, Kerala, UP, WB, Maharashtra-Satara, Gujarat-Sabarkantha, Rajasthan). +1 entry: Ujjain DCCB (dccbujn.bank.in) — Khachrod branch burglary, night of 3-4 May 2026: intruders cut CCTV cables, damaged computer cabling, stole a CPU with the branch's digital data plus the CCTV DVR and (per follow-up) network/server equipment, while lockers holding ~Rs 85 lakh were untouched; cash-avoiding, digital-only targeting flagged as a planned scheme; Khachrod police with cyber team investigating; Naidunia verified in this session (CCTV destroyed, server equipment taken, lockers safe), CPU/DVR details from NDTV India/News18 Hindi (both Akamai-blocked to sandbox); reported L4 as a data-theft vector. 29 of 30 banks clean. Ledger 222 incidents / 115 banks; 431 banks swept (240 T3).
- 2026-12-26: **T3 wave I complete** (batches 49-54, 30 banks: Rajasthan-Sikar/Sirohi-Udaipur, Bihar, TN, UP zila banks cluster, Gujarat-Surat, J&K-Anantnag, Karnataka-Bengaluru, WB-Berhampore, Telangana-Nizamabad, Maharashtra-Wardha, Uttarakhand x2). All 30 banks clean — zero qualifying findings in the wave (each child ran 9-16 searches; the usual non-cyber RBI penalties and wrong-entity disambiguations were excluded per scope). Ledger 222 incidents / 115 banks; 461 banks swept (270 T3).



"Exhaustive" = exhaustive over the *public record* we can reach with web sources
(news, regulator orders, exchange filings, claim trackers). Absence of an entry is
not proof that no incident occurred; swept-clean pages say so explicitly.
