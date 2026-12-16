#!/usr/bin/env python3
"""Apply review decisions (exported from review.html) to master/overrides.json,
rebuild the master, and optionally open a PR.

Decisions JSON is the delta shape produced by the "Download decisions.json"
button in review.html:

    {
      "apex_assignments": {"foo.bank.in": "ABCD"},
      "apex_flags": {"bar.bank.in": "ignored"},
      "bank_ifsc": {"some-rbi-slug": ["ABCD"]},
      "ifsc_flags": {"XYZ": "legacy"},
      "new_banks": [{"id": "...", "name": "...", "category": "ucb-o", "apexes": ["..."], "ifsc_codes": []}]
    }

Usage:
    python3 scripts/review_submit.py decisions.json
    python3 scripts/review_submit.py decisions.json --pr --title "review: ..."
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OVERRIDES = ROOT / "master" / "overrides.json"


def load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def merge_overrides(cur: dict, delta: dict) -> dict:
    cur = cur or {"schema": 1}
    for key in ("apex_assignments", "apex_flags", "ifsc_flags"):
        cur.setdefault(key, {})
        cur[key].update(delta.get(key, {}))
    cur.setdefault("bank_ifsc", {})
    for bank_id, codes in delta.get("bank_ifsc", {}).items():
        old = cur["bank_ifsc"].get(bank_id)
        old = old if isinstance(old, list) else ([old] if old else [])
        merged = list(dict.fromkeys(old + list(codes)))
        cur["bank_ifsc"][bank_id] = merged
    cur.setdefault("new_banks", [])
    for nb in delta.get("new_banks", []):
        ex = next((x for x in cur["new_banks"] if x.get("id") == nb.get("id")), None)
        if ex:
            ex["apexes"] = list(dict.fromkeys((ex.get("apexes") or []) + (nb.get("apexes") or [])))
        else:
            cur["new_banks"].append(nb)
    return cur


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("decisions", type=Path, help="decisions JSON exported from review.html")
    ap.add_argument("--pr", action="store_true", help="create branch, commit, push and open a PR with gh")
    ap.add_argument("--title", default="", help="PR title (default: derived from decision count)")
    ap.add_argument("--no-rebuild", action="store_true", help="skip scripts/build_master.py")
    args = ap.parse_args()

    delta = load(args.decisions)
    cur = load(OVERRIDES) if OVERRIDES.exists() else {"schema": 1}
    cur = merge_overrides(cur, delta)
    OVERRIDES.write_text(json.dumps(cur, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"merged decisions into {OVERRIDES}")

    if not args.no_rebuild:
        subprocess.run([sys.executable, str(ROOT / "scripts" / "build_master.py")], cwd=ROOT, check=True)

    if not args.pr:
        subprocess.run(["git", "status", "--short"], cwd=ROOT)
        return 0

    n = sum(len(v) for k, v in delta.items() if isinstance(v, (list, dict)) and k != "new_banks") + len(delta.get("new_banks", []))
    title = args.title or f"review: {n} decision(s) from review.json"
    body = args.decisions.read_text(encoding="utf-8")
    branch = subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=ROOT, capture_output=True, text=True
    ).stdout.strip()
    if branch in ("main", "master"):
        import datetime
        branch = "review/" + datetime.date.today().isoformat()
        subprocess.run(["git", "checkout", "-b", branch], cwd=ROOT, check=True)
    subprocess.run(["git", "add", "master/"], cwd=ROOT, check=True)
    subprocess.run(
        ["git", "-c", "user.name=Zo bot", "-c", "user.email=cashlessconsumer@zo.computer",
         "commit", "-q", "-m", title],
        cwd=ROOT, check=True,
    )
    subprocess.run(["git", "push", "-u", "origin", branch], cwd=ROOT, check=True)
    body += "\n\nApplied to `master/overrides.json` and rebuilt `master/`."
    subprocess.run(
        ["gh", "pr", "create", "--repo", "CCAgentOrg/bank-registry",
         "--base", "main", "--head", branch, "--title", title, "--body", body],
        cwd=ROOT, check=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
