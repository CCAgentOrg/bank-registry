# Outage watch — intraday bank downtime & cyber-outage sweep

Status: **ACTIVE** (since 2026-12-31). Companion to the daily incident watch
(`docs/incident-watch.md`). Scheduled Zo automation "Bank Downtime & Cyber
Outage Watch" runs every 3 hours 07:00–22:00 IST (6×/day: 07, 10, 13, 16, 19,
22 IST), so same-day app/netbanking/UPI/ATM outages and exchange filings are
caught hours before the next 11:00 IST daily sweep. It pings Telegram only when
it adds or updates a ledger entry; silent runs leave no message.

The deterministic scanner and runner is `scripts/outage_watch.py`; the
read-only verification agent is `agents/outage-watch.md` +
`.opencode/agents/outage-watch.md`. The shared gate/apply remains
`scripts/incident_watch.py` (same batch schema, same audit log).

## How a run works

```bash
cd /home/workspace/Projects/bank-registry
python3 scripts/outage_watch.py run --hours 12 --commit --push
```

1. **collect** — `outage_watch.py collect` fetches Google News RSS search feeds
   (English + Hindi queries for bank app/netbanking/UPI outages, cyber
   incidents, breaches/ransomware, RBI cyber-framework penalties and fraud),
   keeps items from the last `--hours` (default 12, overlapping 3-hour runs),
   matches headlines to banks in `data/lookup.json` (names, aliases, apexes) and
   cross-references `data/incidents-source.json` for ledger entries on the same
   bank within ±4 days. It writes a compact packet to
   `cache/outage-watch/<date>/<HHMM>.json` (gitignored) and prints the
   bank-matched leads.
2. **run** — if the packet has no bank-matched items the script exits without
   calling a model (`OUTAGE_WATCH_NO_CANDIDATES`). Otherwise it asks the
   read-only `outage-watch` agent to verify the top 5 candidates and return one
   JSON object `{"notes", "dropped", "incidents"}`. The agent run uses the
   project's JarvisLabs routing — `opencode run --agent outage-watch --model
   jarvislabs/deepseek-v4.1-flash-1214` — with
   `opencode-go/deepseek-v4.1-flash` as fallback on non-quota failures only.
   The agent is read-only (no edit/shell/git); it fetches primary sources and
   returns JSON only.
3. **apply** — the orchestrator wraps the agent output in the incident-watch
   batch schema at `cache/incident-watch/outage-<date>-<HHMM>.json`, runs
   `scripts/incident_watch.py validate` (one bounded repair retry if the gate
   rejects it), and only when the plan has adds or updates runs
   `scripts/incident_watch.py apply <batch> --commit --push` (which rebuilds
   incidents → kundli → exports → quality → llms → catalog and commits only
   incident paths). An empty validated plan prints `OUTAGE_WATCH_NO_CHANGES` and
   stops. The last line on success is `OUTAGE_WATCH_RESULT: {...}` with the
   added/updated ids, model and commit sha.

Exit codes: `0` clean (including nothing to do), `1` a fetch/agent/validation/
apply failure — the batch is kept in `cache/`, nothing is force-pushed, and the
scheduled wrapper reports the failing step.

## Editorial bar — cyber-linked outages only

The ledger stays a **cyber-incident** record. The owner decision of 2026-12-31:
the outage-watch agent files an outage event only when

- a cyber cause is confirmed or credibly suspected/claimed with a cited
  published source (normal status ladder); **or**
- the bank or press acknowledge a service outage whose cause is undisclosed or
  ambiguous — file `under-verification` · `L4` (precedents: Bank of Baroda
  16 Dec 2026, UPGB 27 Dec 2026, ICICI Bank 31 Dec 2026).

Put in `dropped` with a reason: bank-declared technical glitches, scheduled
maintenance or purely mechanical outages with no cyber nexus (e.g. SBI 28–29
Dec 2026 technical outage); Downdetector/aggregator complaint spikes with no
credible press or bank statement (leads only); and leak-site-only claims with
no new development. All other binding rules from `docs/incident-watch.md`
apply unchanged: page + non-empty sources[], status/level coherence, no status
upgrades without new published evidence on a new source URL, RBI
cyber-framework-only penalties, India nexus, apex-level shared infrastructure,
PII-free `Rs` wording, resolve ids via canonical `data/lookup.json` data.

## Manual run & dry run

```bash
python3 scripts/outage_watch.py collect --hours 12          # leads only, no model
python3 scripts/outage_watch.py run --hours 12 --dry-run    # agent + validate, no apply
python3 scripts/outage_watch.py run --hours 12 --commit --push
```

`cache/` is gitignored; never hand-edit `data/incidents-source.json`,
`data/incidents.json`, `bank/`, `llms*.txt` or `sitemap.xml`. Never run
`scripts/refresh.sh` from the watch agent. Never reset, checkout over, stage,
edit or delete `AGENTS.md` or `archive/`. If the daily 11:00 watch already
filed an id, treat a re-add as a no-op; only an `update` with new evidence is
allowed. After a push, wait ≈100 s and verify
`https://bankregistry.cashlessconsumer.in/bank/incidents/timeline.html`
returns 200 and contains any new ids.

## Schedule

- Zo automation "Bank Downtime & Cyber Outage Watch": `FREQ=DAILY;BYHOUR=7,10,13,16,19,22;BYMINUTE=0`
  (Asia/Calcutta), model `byok:6a4df637-4c1d-40be-8732-9b5a184ce916` for the thin
  wrapper; the research run itself is JarvisLabs DeepSeek via `opencode run`.
  It executes the `outage_watch.py run --hours 12 --commit --push` command above
  and messages Telegram only when `OUTAGE_WATCH_RESULT` reports adds/updates
  (or a failure).
- The daily 11:00 IST incident watch (`docs/incident-watch.md`) stays the deeper
  lookback-4-day sweep with follow-up watch items.
