# Incident watch — periodic cyber-incident ledger agent

Status: **ACTIVE**. Scheduled Zo automation: daily 11:00 IST (after the 04:00 UTC
registry refresh). The runner is `scripts/incident_watch.py`; the audit log is
`master/incident-watch-log.json`; open follow-ups live in
`master/incident-watch.json`.

## What it does

Every run performs four stages:

1. **Discover** recent public bank cyber incidents and material updates since the
   last run (default lookback: 4 days, deliberately overlapping to catch late
   coverage and corrections). Open follow-ups in `master/incident-watch.json` are
   checked only for genuinely new developments.
2. **Verify** every candidate against the primary source by direct fetch (bank
   disclosure/order/filing, regulator press release or order, credible press
   article). Search snippets and aggregator/leak-site listings are leads, never
   evidence.
3. **Curate** a batch JSON in the schema below and pass it through
   `scripts/incident_watch.py validate`; the gate enforces the binding editorial
   bar, canonical bank ids/apexes, dates, sources, status/level coherence and
   PII-free wording. Fix or drop candidates until there are zero errors.
4. **Apply** with `scripts/incident_watch.py apply ... --commit --push`. The
   script writes `data/incidents-source.json` (idempotent dedupe by id),
   appends an audit record to `master/incident-watch-log.json`, rebuilds
   `build_incidents.py` → `build_kundli.py` → `build_exports.py` →
   `build_quality.py` (producing `data/quality.json` + `quality.html`) →
   `build_llms.py` → `check_catalog.py`, and commits/pushes only the
   incident-related paths (including `data/quality.json` and `quality.html`).
   No changes = no seed write, no commit.

Manual run (same commands the agent uses):

```bash
cd /home/workspace/Projects/bank-registry
git fetch origin main && git rebase --autostash origin/main   # preserves AGENTS.md/archive/
python3 scripts/incident_watch.py context --lookback-days 4
python3 scripts/incident_watch.py resolve "Saraswat Co-operative Bank"
python3 scripts/incident_watch.py validate cache/incident-watch/$(date +%F).json
python3 scripts/incident_watch.py apply cache/incident-watch/$(date +%F).json \
    --commit --push
```

`cache/` is gitignored, so the candidate batch/working files never enter the
repo. Never edit `data/incidents-source.json`, `data/incidents.json`, `bank/`,
`llms.txt`, `llms-full.txt` or `sitemap.xml` by hand for an agent update; the
script owns the write and the rebuild. Never run `scripts/refresh.sh` from the
incident-watch agent — it is destructive (`git reset --hard origin/main`).

## Editorial bar (binding)

These are the repo rules from `AGENTS.md` / `docs/deep-research.md`, enforced or
verified by the watch agent:

- **Statuses**: `verified`, `defacement-verified`, `bank-confirmed`,
  `regulator-confirmed`, `reported`, `under-verification`, `claim-unverified`.
- **Levels**: `L4` for bank/regulator-confirmed, bench-verified,
  defacement-verified and credibly reported events; `L1` for leak-site-only or
  aggregator-only claims. Strong statuses require `L4`; `claim-unverified`
  requires `L1`. Never upgrade a status without new published evidence cited as
  a new source URL.
- **Every entry** needs `page` (primary source URL) plus a non-empty `sources[]`.
  Single-source regional press is acceptable as `reported` L4 only when the
  article was directly fetched and verified; otherwise drop it or file
  `under-verification`/`claim-unverified` at the appropriate level.
- **Leak-site listing ≠ proof of breach.** Aggregator/monitor claims without
  samples, press, bank or regulator corroboration are below the bar (Kurla
  Nagrik, Virudhunagar malware-feed precedents).
- **RBI penalty bar**: a penalty enters only when the order cites a
  cyber-security-framework violation (Basic/Comprehensive CSF, incident
  reporting, VA/PT, IT governance) **or** actual unauthorised e-transactions are
  documented. SMS-Reply-channel-only, KYC, audit, deposit/lending penalties are
  dropped (Progressive Mercantile, Ranuj Nagrik, Chanasma Nagrik, Panchsheel
  Mercantile, Textile Traders, Co-operative Bank of Rajkot precedents).
- **Comparitech rule**: never file on a Comparitech listing alone — fetch its
  `/data/incidents/<slug>.json` and chase the underlying press article
  (iTWire-class); file `reported` L4 only when the press source verifies by
  direct fetch (Nav Jeevan precedent).
- **Foreign banks**: India-nexus only (Indian entity, operations, customers,
  data, or RBI/CERT-In action on the Indian entity); parent-group overseas
  events are excluded.
- **Shared-apex infrastructure** (e.g. Rajasthan State Co-operative Bank's
  FIG/Gateway affecting 29 DCCBs) is filed at apex-bank level, not copied to
  member banks without per-bank evidence.
- **PII-free**: use `Rs`, never `₹`; no customer/employee names, account
  numbers or identifying amounts. Aggregators publish aggregates only.
- **Identity first**: resolve bank ids and apexes with
  `python3 scripts/incident_watch.py resolve "<name>"` and check for
  name-conflation traps (e.g. Bharat Co-op Mumbai vs registry ghost; Gudivada
  watch-list trap). Do not invent ids, apexes or IFSC codes.
- **Dates** are `YYYY-MM-DD`; `date_label` is human-readable (`27 Dec 2026`);
  sort order is date-descending; `updated` is set by the script to the run date.
  `window` remains the public-record window label; `page` may be external when
  the bank has no apex.
- **Exposed-path/vulnerability findings** follow CyberOpsec/Narasimha
  disclosure rules; publish aggregates only.

## Candidate batch schema

Write to `cache/incident-watch/<YYYY-MM-DD>.json`:

```json
{
 "schema": 1,
 "generated_at": "2026-12-28T05:30:00Z",
 "window": {"from": "2026-12-24", "to": "2026-12-28"},
 "notes": "optional short run note",
 "dropped": [
  {"title": "optional candidate title", "reason": "why it did not clear the bar"}
 ],
 "incidents": [
  {
   "op": "add",
   "id": "lowercase-slug-unique-across-ledger",
   "banks": ["canonical-bank-id"],
   "apexes": ["example.bank.in"],
   "date": "2026-12-28",
   "date_label": "28 Dec 2026",
   "actor": "Not attributed",
   "type": "outage (security-related)",
   "title": "Short specific headline",
   "claim": "PII-free factual summary with dates, figures and what the source says; distinguish confirmed facts from claims.",
   "status": "reported",
   "level": "L4",
   "verdict": "One-line desk verdict on what the evidence supports.",
   "page": "https://primary-source.example/article",
   "sources": ["https://primary-source.example/article", "https://second.example/..."],
   "updated": "2026-12-28"
  },
  {
   "op": "update",
   "id": "existing-incident-id",
   "changes": {
    "claim": "Rewritten full claim text including the new development.",
    "verdict": "Updated desk verdict.",
    "status": "bank-confirmed"
   },
   "add_sources": ["https://new-primary-source.example/update"],
   "reason": "Bank posted restoration/arrest/order update on 28 Dec; direct fetch verified."
  }
 ]
}
```

Update rules:

- `id` must already exist; `changes` accepts only `date`, `date_label`, `actor`,
  `type`, `title`, `claim`, `status`, `level`, `verdict`, `page`, `banks`,
  `apexes`. `sources` are appended with `add_sources` (deduped).
- A non-empty `reason` is required. A **status change** requires at least one
  new source URL not already cited by the entry; an exact re-run/identical
  duplicate is treated as a no-op and is not written twice.
- `note` additions or new open-item context belong in `notes`/`dropped` or
  `master/incident-watch.json`; they are never inserted into the seed schema.

An empty batch (`"incidents": []`) is valid and is a no-op.

## Run checklist for the scheduled agent

1. **Sync safely first** (preserve `AGENTS.md` and `archive/`):
   ```bash
   cd /home/workspace/Projects/bank-registry
   git status --short
   git fetch origin main && git rebase --autostash origin/main
   ```
   Never reset, check out over, stage or modify `AGENTS.md` or `archive/`.
2. Run `python3 scripts/incident_watch.py context --lookback-days 4` and read the
   recent entries, lookback-touched entries, open watch items and search leads.
3. Use `web_search` for independent queries (bank cyber incident/cutoff, mobile/
   internet banking suspension, cyber heist/unauthorised transactions, RBI
   cyber-framework penalties, defacements/leak-site claims, exchange filings).
   Follow leads with direct fetches (`read_webpage`/`open_webpage`) of the
   primary article, bank notice/X post, RBI press release/order or filing. If a
   source is India-blocked, use the India vantage or mark the item accordingly;
   never fabricate verification.
4. Resolve entity ids/apexes with `resolve`; write the batch JSON; run
   `validate`; fix/drop until zero errors. Validate warnings too (long digit
   runs, duplicate page URLs, angle brackets).
5. Run `apply cache/incident-watch/<date>.json --commit --push` (add
   `--message "..."` if a clearer commit subject is useful). The script aborts
   on errors, refuses to commit unexpected paths/staged changes, does not run
   when there are no changes, and rebases with `--autostash` if `origin/main`
   moved.
6. If pushed, wait ≈100 s and verify live `https://bankregistry.cashlessconsumer.in/bank/incidents/timeline.html`
   returns 200 and contains any new ids/titles; check `llms.txt` reflects the new
   count if entries were added. If push/rebase/build fails, stop, keep the batch
   in `cache/`, do not force-push, and report the failing step.
7. Report concisely (Telegram): added/updated ids with status/level and why,
   dropped notable candidates, pushed commit + live check, any watch-item
   follow-up. If nothing cleared the bar, say "No new bank cyber incidents" and
   mention any notable leads/updates checked.

## Schedule & maintenance

- **Intraday companion:** `docs/outage-watch.md` (Zo automation "Bank Downtime &
  Cyber Outage Watch", every 3h 07:00–22:00 IST) runs
  `scripts/outage_watch.py run` — an RSS outage/cyber lead scan plus a bounded
  verification agent on JarvisLabs DeepSeek — and applies through the same
  `incident_watch.py validate/apply` gate. It files cyber-linked outages only
  and stays silent unless it adds or updates an entry. This daily 11:00 IST
  sweep remains the deeper lookback-4-day pass and owns follow-up watch items.
- The Zo automation "Daily Bank Cyber Incident Watch"
  (`bb436dbd-478f-43d1-bf80-01eb49b9a8e5`) runs daily at 11:00 IST with
  Telegram delivery. It reads this file as the authoritative procedure; update
  this file and `master/incident-watch.json` if the workflow changes.
- `scripts/incident_watch.py apply` refuses to write if incident/generated
  paths already have uncommitted changes, so a previous failed run cannot be
  silently folded into the next one.
- `master/incident-watch-log.json` is the committed run audit (applied adds/
  updates, sources added, reason, dropped candidates, batch hash). No-op runs
  don't rewrite it.
- Resolved/obsolete follow-ups should be removed from
  `master/incident-watch.json` in the same commit as the resolving entry.
- Manual dry run against the current ledger (no writes):
  ```bash
  python3 scripts/incident_watch.py --help
  python3 scripts/incident_watch.py context --lookback-days 4
  python3 scripts/incident_watch.py validate /tmp/opencode/incident-batch.json
  python3 scripts/incident_watch.py apply /tmp/opencode/incident-batch.json --dry-run
  ```
- The existing sweep merge (`scripts/sweep_merge.py`) remains for historical
  sweep batches; future periodic updates should use this watch pipeline.
