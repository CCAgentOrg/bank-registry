# Bank-facts evaluation set

This directory holds the **frozen gold set** and stored agent bundles used to
score the bank-facts researcher/verifier/reviewer chain offline. It must never be
edited to make an agent pass.

## Gold format

```json
{
  "schema": 1,
  "as_of": "2026-12-28",
  "cases": [
    {
      "bank_id": "hdfc-bank-limited",
      "expected": {
        "headquarters": ["Mumbai, Maharashtra"],
        "established": ["1994", "1994-08-30"]
      },
      "not_found": ["former_names"],
      "notes": "Accepted variants and source pages recorded in the evaluation note."
    }
  ]
}
```

- `expected` maps a field to every acceptable normalized value. Values are
  compared case-insensitively with whitespace collapsed.
- `not_found` lists fields where the correct outcome is abstention. Accepting a
  value for one counts as a hallucinated accept.
- Fields in neither are ignored for that case. Do not add expected labels for
  fields that are not applicable.

## Frozen run layout

Stored bundles are complete sealed outputs; a directory anywhere under the runs
root is scored if it contains `scout.json`, `verifier-a.json`,
`verifier-b.json` and `review.json`:

```
eval/bank-facts/runs/pilot/<bank-id>/<bundle-id>/
  scout.json
  verifier-a.json
  verifier-b.json
  review.json
```

Copy completed bundles from `cache/fact-bundles/` and keep their raw role output
if needed. Do not put live credentials or unredacted page HTML here.

## Scoring

```bash
python3 scripts/eval_bank_facts.py \
  --gold eval/bank-facts/gold.json \
  --runs eval/bank-facts/runs/pilot --json
```

The scorer runs the same adjudication gate in memory. It reports wrong-value
and hallucinated accepts, missed expected fields, abstention accuracy, citation
completeness and invalid bundles. Citation completeness is only a structural and
quote-overlap check; human sampling is still required for source support and
wrong-entity errors.

## Building the benchmark

`gold.json` starts empty because labels must come from a human-adjudicated
official-source pass, not from these agents. Target a stratified 30-bank pilot,
then extend to at least 60 with:

- namesakes and near-identical co-operative names;
- shared apex / shared CBS portal;
- renamed or amalgamated banks;
- foreign bank India branches and RRB sponsor cases;
- co-operatives without a CIN;
- a stale MD/CEO source.

After each model or prompt change, re-score the stored benchmark and add a small
seeded-error suite for the Reviewer (wrong namesake, right value/wrong bank,
dead source, quote not on page, format-valid fake identifier). Keep old bundles
and record the agent/model version with each run.
