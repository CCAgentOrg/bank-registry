# Change intel — daily change-intel blog with poster/Telegram approval

Status: **ACTIVE** (daily 10:00 IST Zo automation with Telegram delivery). The
generated blog lives at `/intel/`.

## What it is

`/intel/` is a curated blog of explainer posts on what changed in the
`.bank.in` registry — new hosts/estates, deaths, revivals, new incidents,
notable trust-signal shifts. Each day a deterministic collector diffs the
registry, an analyst agent distils and verifies candidate intel, and the user
is notified on Telegram. A poster is rendered on request; the blog post is
published **only after a human approves that poster**.

## Daily flow (10:00 IST, Telegram)

1. **Collect** — `python3 scripts/change_intel.py collect [--date YYYY-MM-DD]`
   (default today UTC) snapshots the committed registry data against
   `cache/change-intel/last.json` and devises ranked candidates. Writes
   `cache/change-intel/<date>/intel.json` and `digest.md`; updates the baseline.
2. **Analyse** — `python3 scripts/intel_agent.py analyze [--date YYYY-MM-DD]`
   sends the bounded packet to `opencode run --agent change-intel` (model
   `jarvislabs/deepseek-v4.1-flash-1214`), normalises the result, and writes
   `cache/change-intel/<date>/analyzed.json` + `notify.md`. On agent failure it
   falls back to deterministic `unverified-claim` candidates.
3. **Notify digest** — the Telegram automation sends the top 1–3 findings with
   ids, status/confidence, one-line evidence and the reply command. Nothing is
   public at this point; candidates live only under gitignored
   `cache/change-intel/`.
4. **Poster preview (first gate)** — when the user replies `poster <id>`, run:
   ```bash
   python3 scripts/change_poster.py render --id <id> [--date YYYY-MM-DD]
   ```
   This fills `assets/change-poster-template/index.html`, renders a 1080×1350
   PNG to `assets/change-posters/<date>-<slug>/renders/poster.png` (gitignored)
   via `npx hyperframes snapshot`, and records
   `cache/change-intel/posters/<id>.json` with the PNG sha256. It never writes
   `data/intel/` or `intel/`, never commits.
5. **Human review** — the user reviews the poster preview (and the analysed
   brief). They reply `publish <id>` to approve the poster, or reject/ask for a
   redo. No repo or site change happens from preview alone.
6. **Publish (second gate, explicit human approval)** — only on the user's
   `publish <id>` reply:
   ```bash
   python3 scripts/intel_publish.py publish --id <id> --approve --push
   ```
   The publisher refuses without `--approve`, without a rendered poster record
   for `<id>`, or if the poster PNG sha256 does not match the record. It writes
   `data/intel/posts/<slug>.json` (with `approval.poster_approved: true`),
   copies the poster to `intel/posters/<slug>.png`, runs
   `build_intel_blog.py`, `build_llms.py`, `check_catalog.py`, and commits/pushes
   only `data/intel/`, `intel/`, `llms.txt`, `llms-full.txt`, `sitemap.xml` and
   `data/catalog.json`.
7. **Live URL** — after the ≈100 s GitHub Pages deploy lag, verify
   `https://bankregistry.cashlessconsumer.in/intel/<slug>.html` returns 200 and
   appears in `/intel/`, `intel/feed.xml`, `llms.txt` and `sitemap.xml`.

## Two-gate rule (binding)

- **Gate 1 — poster preview:** `change_poster.py render --id <id>` may run at
  any time on request; it only produces a local, gitignored preview and a
  cache record.
- **Gate 2 — publish:** blog output (`intel/index.html`, `intel/<slug>.html`,
  `intel/posters/<slug>.png`, `intel/feed.xml`, `data/intel/index.json`) is
  written **only** after a human approves that exact poster. The Telegram flow
  passes `--approve` only when the user replies `publish <id>`; an agent must
  never pass `--approve` on its own initiative.
- No hand-editing of `intel/`, `data/intel/index.json` or `data/intel/posts/`;
  the publisher writes posts, `build_intel_blog.py` regenerates the blog.

## Commands

```bash
python3 scripts/change_intel.py collect [--date YYYY-MM-DD]
python3 scripts/intel_agent.py analyze [--date YYYY-MM-DD]
python3 scripts/change_poster.py render --id <id> [--date YYYY-MM-DD]
python3 scripts/intel_publish.py publish --id <id> --approve --push
python3 scripts/build_intel_blog.py
python3 scripts/check_catalog.py
python3 scripts/build_llms.py
```

## Paths

| Path | Role |
|---|---|
| `scripts/change_intel.py` | deterministic collector → `cache/change-intel/<date>/intel.json` + `digest.md` |
| `scripts/intel_agent.py` + `.opencode/agents/change-intel.md` + `agents/change-intel.md` | analyst agent → `analyzed.json` + `notify.md` |
| `scripts/change_poster.py` + `assets/change-poster-template/index.html` | 1080×1350 HyperFrames poster renderer |
| `scripts/intel_publish.py` | approval-gated publisher + commit/push |
| `scripts/build_intel_blog.py` | blog renderer (index, post pages, feed, machine index) |
| `data/intel/posts/<slug>.json` | published post records (written only by publisher) |
| `data/intel/index.json` | machine-readable post index (generated) |
| `intel/index.html` | blog index (generated) |
| `intel/<slug>.html` | one page per published post (generated) |
| `intel/posters/<slug>.png` | published poster copies (generated) |
| `intel/feed.xml` | RSS feed (generated) |
| `assets/change-posters/` | local preview posters — gitignored, never committed |
| `cache/change-intel/` | baseline, candidates, analyzed records, poster records, decisions (gitignored) |

Daily pipeline wiring: `scripts/build_intel_blog.py` runs in `scripts/refresh.sh`
and `.github/workflows/refresh.yml` after `build_quality.py` and before
`build_llms.py`; `intel/` and `data/intel/` are tracked commit paths and
catalogued in `data/catalog.json`.

## Privacy & editorial rules (binding)

- **Passive only:** public DNS/WHOIS/CT records, already-published registry data
  and single read-only fetches of public sources. No auth bypass, no payloads,
  no scanning or probing of customer systems, no logins or contact.
- **Evidence-backed:** every factual claim links to a cited, directly fetched
  source; registry numbers come from the collector packet, never invented.
- **UNVERIFIED stamp:** claims not confirmed by the bank/regulator or our bench
  carry an explicit **UNVERIFIED** stamp on the post and poster. Leak-site or
  aggregator listings are never presented as proof of breach (same bar as
  `docs/incident-watch.md`).
- **No PII:** no customer/employee names, account numbers, phone numbers,
  emails or identifying amounts; write `Rs` not `₹`; published aggregates only.
  No poster imagery that depicts individuals or replicates leaked data.
- **Editorial review beats automation:** if a finding fails these rules, reject
  it in the Telegram review instead of approving its poster.

## Rollback

- **A bad published post:** revert its commit (`git log --oneline -- intel/`,
  `git revert <sha>`, push to `main`) or delete the post record
  `data/intel/posts/<slug>.json`, run `build_intel_blog.py`, `build_llms.py`,
  `check_catalog.py`, and commit/push only intel paths. Never force-push; never
  run `scripts/refresh.sh` to roll back (it resets to `origin/main`).
- **Wrong poster / unapproved draft:** lives only under gitignored
  `assets/change-posters/` and `cache/change-intel/` — delete the files;
  nothing is live.
- **Broken build after publish:** the publisher stops before commit if the
  blog build or `check_catalog.py` fails; fix the source record or poster and
  rerun `build_intel_blog.py`.

## Failure modes

- **`intel_publish.py` refuses** — missing `--approve`, missing poster record
  (run `change_poster.py render --id <id>` first), or poster sha256 mismatch.
- **`build_intel_blog.py` missing/failing in daily refresh** — the pipeline
  logs `WARNING: build_intel_blog failed` and keeps the previous generated
  `intel/`.
- **`check_catalog.py` fails on `data/intel/*`** — catalog entries missing for
  new data files; fix `data/catalog.json`.
- **Telegram digest delayed or approval missing** — nothing publishes;
  candidates stay in `cache/change-intel/` and expire with the next day's scan.
- **Push/deploy lag** — live check only after ≈100 s; on push failure stop,
  keep `data/intel/posts/<slug>.json` local, do not force-push, report the step.
