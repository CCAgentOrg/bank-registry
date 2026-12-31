# Bank profile facts — reviewed, then maintained

Bank Kundli already had contact, legal, listing and domain-estate data. This
layer adds the missing **bank-level profile facts** with explicit provenance and
an independent review gate. It is deliberately separate from the daily probe
pipeline: facts change on publication, not on every DNS/HTTP refresh.

## What can be published

`master/bank-facts-schema.json` defines the fields and category applicability.
A field that does not apply (for example CIN for a co-operative) is excluded,
not marked missing. Current fields:

- Identity: legal name, established date/year, headquarters, ownership.
- Corporate: parent/sponsor (required for RRBs and foreign banks), state
  co-operative registration number and authority.
- Current office-holder: MD/CEO/India head only.
- Deposit protection: DICGC insured (boolean).
- Optional history: former names.

CIN, GSTIN, listing, websites and contact points stay in their existing stores.
If a research run finds a correction to one of those, route it through the
owning builder rather than copying it here.

## Canonical and derived files

| Path | Role |
|---|---|
| `master/bank-facts-schema.json` | Hand-maintained fields, types, applicability and review TTLs |
| `master/bank-facts/<bank-id>.json` | Canonical accepted facts with evidence and review metadata |
| `master/bank-facts-log.json` | Append-only audit events for accepts, holds, rejects and invalid accepts |
| `cache/fact-bundles/<bank-id>/<bundle>/` | Sealed agent outputs (gitignored), one bundle per research round |
| `cache/bank-facts/sources.json` | Gitignored source-monitor ledger: hash, last check, pending change |
| `cache/bank-facts/snapshots/` | Content snapshots for changed-source triage (gitignored) |
| `data/bank-facts.json` | Derived public data consumed by the SPA and static Kundli |
| `docs/bank-facts-census.md` | Generated coverage census |

## Roles and independence

Charters are in `agents/bank-facts/`; project OpenCode agents are in
`.opencode/agents/fact-*.md`.

1. **Scout** researches the packet and returns sourced claims.
2. **Verifier A** independently fetches sources and returns confirm/reject/abstain
   for every claim.
3. **Verifier B** does the same in a separate session without seeing A.
4. **Reviewer** adjudicates the sealed bundle, can fetch sources, and accepts,
   holds or rejects each claim. It cannot invent values.
5. **Sentry** triages source changes and due reviews for maintenance.
6. **Quality Steward** audits benchmark scores, accepted bundles and maintenance
   health, and can recommend pausing publishing.
7. `scripts/fact_ops.py apply` is the deterministic writer. It is not an LLM.

Agent definitions deny edit/shell and only allow reading and web tools. The
orchestrator saves returned JSON; agents do not write tracked files. `fact_agents.py`
also moves Verifier A's files outside the repository while Verifier B runs so B
cannot read them from the bundle directory. For strict production isolation, run
Verifier A and B in separate workspaces or containers so neither can read the
other's file even if a prompt is ignored.

### Gate rules

- Three researcher passes and the Reviewer must have distinct `run_id`s.
- `independently-confirmed` requires the Scout's sourced claim plus at least one
  verifier's independent confirm, no verifier reject, identity valid, and the
  Reviewer's acceptance.
- `official-source` is the weaker label when a primary source is directly
  checked but no verifier could confirm.
- A verifier reject or `identity_ok: false` makes an accept invalid; the bundle
  is refused rather than outvoted.
- Reviewer value must match the Scout claim. Alternative values go back into the
  queue as new work.
- Values are type-checked (`text`, date/year, enum, boolean, list), sources need
  fetched URLs with a short quote and dates, and private/local URLs are refused.

The exact checks are in `scripts/factlib.py` and covered by
`scripts/test_bank_facts.py`.

## Operating the loop

```bash
# Reproducible census (and regenerate the committed report)
python3 scripts/fact_ops.py census --write docs/bank-facts-census.md

# What needs work? Missing required fields, stale facts, changed sources
python3 scripts/fact_ops.py plan --limit 20
python3 scripts/fact_ops.py plan --json --limit 5

# Task packet for one bank
python3 scripts/fact_ops.py packet --bank hdfc-bank-limited --bundle 2026-12-28-01

# Full sealed agent chain (OpenCode project agents are the default backend)
python3 scripts/fact_agents.py run --bank hdfc-bank-limited --dry-run
python3 scripts/fact_agents.py run --bank hdfc-bank-limited --apply

# Narrow pilot packet (two fields) to smoke-test the chain cheaply
python3 scripts/fact_agents.py run --bank hdfc-bank-limited \
  --bundle 2026-12-28-pilot2 --fields headquarters,dicgc_insured --timeout 420

# Or drive another agent runtime with the same JSON contract
python3 scripts/fact_agents.py run --bank hdfc-bank-limited \
  --agent-cmd 'opencode run --agent {agent} --format default'

# Validate and apply a bundle produced by any runtime
python3 scripts/fact_ops.py validate bundle cache/fact-bundles/hdfc-bank-limited/2026-12-28-01
python3 scripts/fact_ops.py apply cache/fact-bundles/hdfc-bank-limited/2026-12-28-01 --rebuild

# Source monitoring and maintenance
python3 scripts/fact_source_watch.py --limit 25 --verify-limit 2 --commit --push
python3 scripts/fact_ops.py source-check --limit 50
python3 scripts/fact_ops.py resolve-source --url URL --reason "Sentry: cosmetic footer change, fact unchanged"
python3 scripts/build_bank_facts.py
python3 scripts/build_kundli.py
python3 scripts/build_quality.py
```

`fact_agents.py run` prepares the packet, runs Scout → Verifier A and B →
Reviewer in fresh sessions, validates the bundle, and optionally applies and
rebuilds. Use a new `--bundle` for every re-run; `--resume` only fills missing
role files in an unfinished bundle and refuses to mix completed ones.

### Batch backfill (one commit per bank)

`scripts/fact_batch.py` runs the same four-role chain over the `plan` queue and
makes one commit per bank. State, PID, job log and the job lock live under
gitignored `cache/fact-batch/`; sealed bundles and the source ledger stay under
`cache/`.

```bash
mkdir -p cache/fact-batch
nohup python3 scripts/fact_batch.py --commit --push \
  > cache/fact-batch/job.log 2>&1 &
cat cache/fact-batch/job.pid

# Preview selection / check progress / stop cleanly
python3 scripts/fact_batch.py --dry-run --limit 20
python3 scripts/fact_ops.py status
tail -f cache/fact-batch/job.log
kill "$(cat cache/fact-batch/job.pid)"

# Resume where it stopped; retry individual failures or due reviews
python3 scripts/fact_batch.py --commit --push
python3 scripts/fact_batch.py --commit --push --retry-failed
python3 scripts/fact_batch.py --commit --push --retry-due

# One explicit bank, or a narrow pilot field set
python3 scripts/fact_batch.py --bank hdfc-bank-limited --commit
python3 scripts/fact_batch.py --fields headquarters,dicgc_insured --limit 3 --commit
```

The batch processes the documented rollout waves (commercial/urban banks, then
RRBs/SCBs/DCCBs, then scheduled and non-scheduled UCBs); changed-source and
stale facts always sort first. `--bank` overrides that order. To use a different
model/provider without changing the default OpenCode config, pass the template,
for example:

```bash
python3 scripts/fact_batch.py --commit --push \
  --agent-cmd 'opencode run --agent {agent} --format default --model jarvislabs/deepseek-v4.1-flash-1214'
```

The default agent command and the scheduled automation run every role on
JarvisLabs Token Factory DeepSeek (`jarvislabs/deepseek-v4.1-flash-1214`).
`--fallback-cmd` is tried once for a role only if the primary command
fails or returns invalid JSON (`_raw-<role>-fallback.txt` preserves the fallback
output); the scheduled automation keeps `opencode-go/deepseek-v4.1-flash` as
that last-resort fallback. `--agent-cmd-role role=template` (repeatable)
overrides a role for all banks; `--go-scout-categories` / `--go-scout-cmd` are
retained for legacy category-based routing but are no longer used by the
scheduled automation:

```bash
python3 scripts/fact_batch.py --commit --push --limit 12 --workers 4 --sleep 5 --agent-timeout 600 \
  --max-consecutive-failures 10 --max-consecutive-rate-limits 1 --max-rate-limits-per-run 2 \
  --agent-cmd 'opencode run --agent {agent} --format default --model jarvislabs/deepseek-v4.1-flash-1214' \
  --fallback-cmd 'opencode run --agent {agent} --format default --model opencode-go/deepseek-v4.1-flash'
```

Provider rate-limit failures (`Too many requests`, `Account request limit
reached`, `Free usage limit reached`) are detected separately from ordinary
agent failures: the bank is marked `failed` with `failure_kind: "rate-limit"`
and the batch stops after `--max-consecutive-rate-limits` such failures
(default 1; `0` disables the separate cap) or `--max-rate-limits-per-run`
cumulative quota failures (default 2; `0` disables) with exit code 3 so a full
quota does not burn through the queue. `fact_agents.py` retries a primary
rate-limit once with jittered backoff and does **not** invoke `--fallback-cmd`
(Go) on quota errors unless `--fallback-on-rate-limit` is passed — Go stays a
fallback for non-quota failures only. Resume later with `--retry-failed` once
the provider quota window resets.

Each bank run is isolated: an agent error or invalid bundle marks that bank
`failed` in state and the loop moves on (default stop after 5 consecutive
failures); a failure only commits nothing and leaves the sealed outputs for
inspection. The deterministic apply still writes nothing until the bundle
passes the gate. A bank with only holds/rejects logs the audit event; a bank
with accepted facts also rebuilds `data/bank-facts.json`, its own
`bank/<apex>.html` page(s), `docs/bank-facts-census.md`, and runs
`python3 scripts/build_quality.py` (producing `data/quality.json` +
`quality.html`), then runs the catalog check. The commit stages only that bank's
canonical file, `master/bank-facts-log.json`, `data/bank-facts.json`,
`data/quality.json`, `quality.html`, `docs/bank-facts-census.md`, and its own
Kundli page(s);
the runner refuses to commit if the index already has staged changes or any
unexpected path would be included. `--commit` is optional (without it changes
are left uncommitted); `--push` requires `--commit` and retries/rebase-recovers
before pushing `HEAD:main`.

The daily `scripts/refresh.sh` and the batch runner share
`cache/.git-pipeline.lock`: refresh waits only while a bank is being applied,
rebuilt or committed, and the batch waits for refresh to finish before its next
write. The batch never runs `scripts/refresh.sh`, never touches `AGENTS.md`,
`archive/` or unrelated user edits, and is resumable after a stop or crash
(`interrupted` banks are retried once on the next start). Completed banks are
skipped on resume; `--retry-due` re-processes banks whose facts are stale or
whose monitored source changed, and `--reset-state` archives the state file to
start a fresh sweep.

## Maintenance schedule

Facts are re-checked on source change or field TTL (`review_after`), whichever
comes first. Source checks do not call an agent on every run.

- **Daily:** the persistent Zo refresh (`scripts/refresh.sh`) runs a bounded
  `source-check` (25 sources, oldest first). It fetches, hashes and records
  changes in the gitignored ledger. If hashes differ, it queues those fields for
  the Sentry. The ephemeral GitHub Actions run only rebuilds derived data and
  does not run source checks. On a fresh ledger, the first check sets baselines
  rather than flagging changes.
- **Hourly (OpenCode automation):** `scripts/fact_source_watch.py` checks 200
  oldest sources per run (~3 hours to baseline all ~510) and, when a content
  change is flagged, triggers `fact_batch.py --retry-due --limit 6 --workers 6`
  with JarvisLabs-primary / Go-fallback routing (skipped cleanly if the main
  fact batch holds its job lock).
- **Sentry shift (only when changed items exist):** classify a change as
  cosmetic/no-change, research, identity-event or source-replaced. Do not change
  a value from a hash alone.
- **Research shifts:** process `plan` items. A changed source or due field gets
  the same Scout + two Verifier + Reviewer bundle; no special shortcut.
- **Weekly quality shift:** score stored benchmark bundles, sample recent
  accepts and holds, check stale/due backlog and dead sources.
- **On registry changes:** new bank ids enter `plan` automatically. Renames,
  mergers and category changes should also trigger a Sentry identity triage;
  never carry facts across a changed legal entity without review.

Suggested scheduler cadence: daily source check (small limit to stay polite to
bank sites), weekday backfill of 10–20 banks, weekly quality report. Put a cap
on agent spend and do not retry a failed source more than a few times.

A source that is dead or cannot be re-verified leaves the existing value in
place with `review_after` passed, so the Kundli marks it **review due** (stale).
Do not delete sourced facts silently.

## Evaluation

`scripts/eval_bank_facts.py` scores sealed bundles against frozen gold. Gold is
human-adjudicated from official sources and is never edited to make an agent
pass. Metrics: wrong-bank/wrong-value accepts, hallucinated accepts on fields
marked not-found, recall on expected fields, abstention accuracy, citation
completeness, invalid bundles. Start with a stratified 30-bank pilot plus hard
cases (namesakes, shared apex, merged banks, foreign branches, RRBs, co-ops
without CIN, stale leadership), then freeze the larger benchmark.

`eval/bank-facts/` holds the format guide and starter gold template. Run:

```bash
python3 scripts/eval_bank_facts.py \
  --gold eval/bank-facts/gold.json \
  --runs eval/bank-facts/runs/pilot
```

Promotion gate: zero wrong-bank/wrong-value publishes, at least 99% published
precision, at least 98% citation completeness, no unexplained conflicts, and
all accepts backed by sources. Missing coverage is acceptable; guessing is not.
Re-run the benchmark whenever a prompt, model or schema changes.

## Rollout order

1. **Foundation (done):** schema, canonical store, gate, audit log, source
   ledger, agent charters/project agents, runner, derived data, SPA/static
   Kundli rendering, census and tests.
2. **Pilot:** run 30 stratified banks, freeze gold, score topologies and reviewer
   traps; simulate one source edit and one stale MD/CEO.
3. **Wave 1:** RBI-listed commercial banks and highest-traffic profiles.
4. **Later waves:** RRBs/SCBs/DCCBs, then the non-scheduled UCB long tail with
   the same schema (category applicability already handles their differences).
5. **Continuous:** the maintenance schedule above.

The store currently has no accepted facts: nothing is published until real agent
bundles pass the gate. `data/bank-facts.json` is intentionally empty and the
Kundli hides the profile section when a bank has none.
