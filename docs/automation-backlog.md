# Automation backlog — remaining surface sweeps

Scheduled OpenCode automations currently active on this project:

| Automation | Cadence | Scope | Go allowance |
|---|---|---|---|
| `bank-facts paced batches` | hourly, :01 | 12 banks/run with 4 parallel workers over the 1,610-bank profile-fact backlog; sealed 4-role chain | all 4 roles on JarvisLabs DeepSeek (`jarvislabs/deepseek-v4.1-flash-1214`, with jittered transient 429 retry); Go fallback on non-quota failures only; cumulative rate-limit stop |
| `full-estate probe swarm` | every 12 min | 1,600 alive hosts/run with 96 workers, alternating `webprobe.py` / `exposed.py`, resumable cursor over 10,617 hosts | none |
| `fact source freshness watch` | hourly, :50 | 200 monitored fact-source URLs/run; triggers bounded `--retry-due --limit 6 --workers 6` on changes | JarvisLabs DeepSeek check and primary re-verification; Go fallback on non-quota failures only |
| Incident watch (Zo runbook, `docs/incident-watch.md`) | daily 11:00 IST | all-time cyber-incident ledger + `master/incident-watch.json` follow-ups | Zo-side |
| Bank downtime & cyber-outage watch (Zo runbook, `docs/outage-watch.md`) | every 3h, 07:00–22:00 IST (6×/day) | `outage_watch.py run` — Google News RSS outage/cyber lead scan → read-only `outage-watch` agent (JarvisLabs DeepSeek, Go fallback non-quota only) → `incident_watch.py validate/apply`; cyber-linked outages only; Telegram only on adds/updates | JarvisLabs DeepSeek `jarvislabs/deepseek-v4.1-flash-1214` (Go fallback) |
| Daily change intel + poster/Telegram approval (`docs/change-intel.md`) | daily 10:00 IST Telegram | `change_intel.py collect` → `intel_agent.py analyze` → Telegram digest → `change_poster.py render --id <id>` preview only → human approval → `intel_publish.py publish --id <id> --approve --push` writes post + rebuilds `/intel/` and pushes intel paths | Zo-side |

Backlog items below are **not scheduled yet**. All must use bounded batches, resumable state under gitignored `cache/`, the shared `cache/.git-pipeline.lock` (serialized with `scripts/refresh.sh`), `scripts/check_catalog.py` after any `data/` write, JarvisLabs DeepSeek
(`jarvislabs/deepseek-v4.1-flash-1214`) for every role, and Go strictly as
last-resort fallback on role failure.

## P1 — Unmatched apex / review-queue triage

- **Surface:** 43 unmatched `others` apexes in `data/lookup.json`; 9 items in `master/review-queue.json` (8 `rbi_bank_unmatched`, 1 `ifsc_orphan`).
- **Proposed run:** bounded agent (free model) researches 2–3 apexes per run, writes decisions through `scripts/review_submit.py` / `master/overrides.json`, then `build_master.py` → `build_lookup.py` → `build_exports.py` → `build_llms.py` → `check_catalog.py`.
- **Note:** `scripts/research_unmapped.py` targets `apex_review` / `apex_unmatched` queue kinds; update its `KINDS` or the queue mapping before reuse.

## P1 — Open follow-up recheck

- **Surface:** the named open items in `AGENTS.md` and `master/incident-watch.json` (Wardha remand order, Gudivada domain trap, RSCB FIG restoration, jskbraipur passive check, NACH S3 T1 banks, Bijnor DCCB SEO spam, C-Edge Jul 2024 client list).
- **Proposed run:** every 2 days, passive checks only; curate to `cache/incident-watch/<date>.json` → `incident_watch.py validate` → `apply --commit --push`. Complements the 11:00 IST incident watch; never hand-edit `data/incidents*`.

## P2 — Failed-bank recovery

- **Surface:** 19 banks marked `failed` (`agent chain failed`) in `cache/fact-batch/state.json`.
- **Proposed run:** weekly `python3 scripts/fact_batch.py --retry-failed --limit 3 --commit --push` with the same free-roles/Go-scout routing. Low cost; avoid retrying banks that consistently fail until their source/agent issue is understood.

## P2 — ocitwo vantage probe pass

- **Surface:** India-blocked or vantage-sensitive hosts; `data/probes/{dmarc,spf,dkim,mail,securitytxt}.json` were last generated at `ocitwo`/`local` on 2026-12-16.
- **Proposed run:** `scripts/probe_sweep.py --kind auto --vantage ocitwo --slice-size 200 --commit --push` (writes separate `*-ocitwo.json` files), plus `scripts/bankprobe.py probe KIND --vantage ocitwo` for apex-level DNS/email-trust kinds. Requires the Mumbai (`ocitwo`) vantage.

## P2 — Site QA / drift gate

- **Surface:** all live routes, `data/catalog.json`, accessibility and mobile layout.
- **Proposed run:** daily after refresh — `check_catalog.py`, `test_bank_facts.py`, `node --check assets/app.js`, `agent-browser a11y --json` on overview / SPA bank / static bank / timeline / `regulatory.html` / `review.html`, plus `document.documentElement.scrollWidth === clientWidth` at 390 px; log to `cache/qa/` and alert on failure. Zero Go.

## P3 — Legal / GSTIN enrichment (pilot first)

- **Surface:** `data/legal.json` has 784 GSTINs and 43 CINs across 1,610 banks; 824 banks have no GSTIN.
- **Proposed run:** after a 10-bank accuracy pilot, a bounded free-model agent researches 5 banks/run, appends verified records to `master/gstin-registry.json`, then `build_legal.py` → `build_lookup.py` → `build_exports.py` → `build_llms.py` → `check_catalog.py`.
