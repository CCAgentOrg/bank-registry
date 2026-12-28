# master/ — the active-bank register

One record per active Indian bank, with its complete base data. This is the part of the repo whose sole goal is: **the definitive list of active banks and everything we know about each one.**

## What counts as an active bank

- **RBI-listed banks** (`rbi_listed: true`) — the 157 banks on RBI's [List of Banks in India](https://www.rbi.org.in/commonman/English/Scripts/BanksinIndia.aspx): public sector, private, foreign, small finance, payments, local area, regional rural and state co-operative banks. This list is authoritative; a bank not on it is not marked active from IFSC alone.
- **Co-operative banks from the IFSC directory** (`rbi_listed: false`) — the scheduled/non-scheduled urban co-operative banks and district central co-operative banks in the razorpay/ifsc directory (they are RBI-regulated banks but RBI's summary page does not enumerate them).
- IFSC bank codes that are in the directory but belong to neither (merged banks, closed banks, non-bank institutions such as RBI, NABARD, DICGC, clearing houses, the post office) are listed separately in `legacy.json` so they are **not** counted as active.

## Files

| File | Class | What it is |
|---|---|---|
| `active-banks.json` | derived (daily) | The register. `{schema, snapshot, banks: [...]}` — one record per bank. |
| `active-banks.csv` | derived (daily) | Flat view: id, name, category, rbi_listed, ifsc_codes, ifsc_branches, apexes, websites, hosts, hosts_alive, first_seen. |
| `banks-index.json` | derived (daily) | Compact search index for `review.html`: `{id, name, c, i, r}`. |
| `legacy.json` | derived (daily) | Merged/closed IFSC bank codes and non-bank IFSC entities, excluded from the active register. |
| `review-queue.json` | derived (daily) | Open gaps needing a human/agent decision (apex candidates, unbound RBI banks, IFSC orphans). |
| `summary.json` | derived (daily) | Counts by category, coverage, queue size. |
| `overrides.json` | **static (human/agent)** | Reviewed identity decisions — the only hand-edited mapping/override file. Everything else is rebuilt by `scripts/build_master.py`. |
| `incident-watch.json` | **static (human/agent)** | Open follow-up items and lookback setting for the scheduled cyber-incident watch agent (`scripts/incident_watch.py`). |
| `incident-watch-log.json` | **agent audit log** | Committed record of applied incident-watch runs: added/updated ids, sources added, reason, dropped candidates, batch hash. |
| `bank-facts-schema.json` | **static (curated)** | Reviewed bank-profile fields, types, category applicability and review TTLs (see `docs/bank-facts.md`). |
| `bank-facts/<bank-id>.json` | **agent-reviewed store** | Canonical accepted bank-profile facts with sources, basis, as-of and review dates. Written only by `scripts/fact_ops.py apply` after Scout + two Verifiers + Reviewer. |
| `bank-facts-log.json` | **agent audit log** | Append-only accept/hold/reject/source-clear events from the fact-review gate. |

## Record schema

```json
{
  "id": "hdfc-bank-limited",
  "name": "HDFC Bank Limited",
  "aliases": ["HDFC BANK LIMITED", "HDFC Bank"],
  "category": "private",
  "category_label": "Private Sector Bank",
  "rbi_listed": true,
  "rbi_name": "HDFC Bank Limited",
  "ifsc_codes": ["HDFC"],
  "ifsc_branches": 10738,
  "ifsc_states": {"Maharashtra": 1770, "Uttar Pradesh": 983},
  "apexes": ["hdfc.bank.in", "hdfcbank.bank.in"],
  "websites": ["https://www.hdfcbank.com"],
  "hosts": 123,
  "hosts_alive": 71,
  "first_seen": "2025-07-01",
  "status": "active"
}
```

Categories: `psb`, `private`, `foreign`, `sfb`, `pb`, `rrb`, `lab`, `scb`, `ucb-s`, `ucb-o`, `dccb`.
`ifsc_states` is the branch footprint: IFSC branch records per state for the bank's codes (source: razorpay/ifsc `IFSC.csv`).
`hosts` / `hosts_alive` come from the daily `.bank.in` probe ledger (see repo `README.md`).

## Inputs

- `data/upstream/rbi-banklist.json` — parsed RBI List of Banks in India (refreshed daily by `scripts/fetch_rbi_banklist.py`; includes the address-table LABs and the fifth payments bank).
- `data/ifsc_dir.json` — IFSC bank directory (razorpay/ifsc release v2.0.62; `scripts/fetch_ifsc.py`, monthly).
- `data/ifsc_map.json` — apex → IFSC code map (`scripts/map_ifsc.py`).
- `data/banks.json`, `data/hosts.json` — the `.bank.in` census.
- `master/overrides.json` — reviewed decisions.

## Overrides (`overrides.json`)

Written by the Review → PR page or `scripts/review_submit.py`:

```json
{
  "schema": 1,
  "apex_assignments": {"foo.bank.in": "ABCD"},
  "apex_flags": {"bar.bank.in": "ignored"},
  "bank_ifsc": {"some-rbi-slug": ["ABCD"]},
  "ifsc_merges": {"OLDX": "NEWX"},
  "ifsc_flags": {"ALLY": "legacy"},
  "new_banks": [{"id": "...", "name": "...", "category": "ucb-o", "apexes": ["..."], "ifsc_codes": []}]
}
```

- `apex_assignments` — force an apex onto an IFSC bank code.
- `apex_flags` — ignore an apex (not a bank domain).
- `bank_ifsc` — bind an RBI-listed bank (by its slug) to one or more IFSC codes.
- `ifsc_merges` — move an IFSC code's group to another code's group (renames/merges).
- `ifsc_flags` — `legacy` | `nonbank` | `active` (keep an IFSC-only bank active).
- `new_banks` — bank exists (apex registered) but absent from the IFSC directory; give it a record.

## Reviewing gaps → PR

Open **https://bankregistry.cashlessconsumer.in/review.html** (or `review.html` locally via `python3 -m http.server 8127`).

- Pick a candidate, search the active-bank index (name / code), flag an IFSC orphan as legacy/non-bank/active, or create a new bank from a registrant name.
- Decisions stay in the browser until you either **Raise PR** (paste a fine-grained GitHub token with `contents` + `pull requests` read/write for `CCAgentOrg/bank-registry`; it creates branch `review/<date>-<rand>`, updates `master/overrides.json` and opens the PR — calls go straight to api.github.com, token is not stored unless you tick "remember") or **Download decisions.json**.
- Agentic path, same decision file:

```bash
python3 scripts/review_submit.py decisions.json        # merge → overrides.json + rebuild master/
python3 scripts/review_submit.py decisions.json --pr   # + branch, commit, push, gh pr create
```

The PR only needs a rebuild to take effect — the daily workflow (`.github/workflows/refresh.yml`) and `scripts/refresh.sh` both run `scripts/build_master.py` after `build.py`.

## Rebuild locally

```bash
python3 scripts/fetch_rbi_banklist.py   # one HTTP fetch, ~1 s
python3 scripts/build_master.py         # match RBI ↔ IFSC, attach apexes/hosts/states, write master/
```

`scripts/build_master.py` steps: group IFSC codes by bank name (merging same-name groups) → infer type for blank-type codes → match RBI banks to groups under a same-category constraint (apex signal → name score ≥ 0.7 → override) → add co-op groups and RBI banks without a group → apply `new_banks` → assign apexes (map + overrides) → attach hosts/states/branches → classify unclaimed groups as legacy/non-bank → build the review queue.


## Agentic research of queued apexes

```bash
python3 scripts/research_unmapped.py run --limit 50 --batch-size 10 --concurrency 2   # TokenRouter research agent
python3 scripts/research_unmapped.py apply [--dry-run]                               # validate → overrides → rebuild master
```

Decisions validate against `data/ifsc_dir.json` (no invented IFSC codes); `new_bank`/`map`/`ignore` land in `master/overrides.json` with an audit entry in `master/research-log.json`. Repeated hits are deduped into existing records (`apex_assignments` or name-merge).
