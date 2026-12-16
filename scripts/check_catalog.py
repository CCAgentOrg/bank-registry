#!/usr/bin/env python3
"""Validate that data/catalog.json covers every file under data/.

The catalog separates static reference data from moving (upstream / derived /
probe) data. This checker fails when a data file is missing from the catalog,
when a catalog entry points at a missing file, or when an entry is malformed.

Usage:
    python3 scripts/check_catalog.py          # check (exit 1 on problems)
    python3 scripts/check_catalog.py --list   # print the catalog as a table
"""
import argparse
import fnmatch
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CATALOG = DATA / "catalog.json"
SELF = "catalog.json"
CLASSES = {"static": False, "upstream": True, "derived": True, "probe": True}
REQUIRED = ("path", "class", "moves", "role", "producer", "cadence")


def load() -> dict:
    return json.loads(CATALOG.read_text())


def data_files() -> list[str]:
    files = []
    for p in sorted(DATA.rglob("*")):
        if p.is_file() and p.relative_to(DATA).as_posix() != SELF:
            files.append(p.relative_to(DATA).as_posix())
    return files


def is_pattern(entry: dict) -> bool:
    return any(ch in entry["path"] for ch in "*?[")


def match(entry: dict, files: list[str]) -> list[str]:
    if is_pattern(entry):
        return [f for f in files if fnmatch.fnmatch(f, entry["path"])]
    return [entry["path"]] if entry["path"] in files else []


def check() -> list[str]:
    errors: list[str] = []
    try:
        cat = load()
    except Exception as e:  # noqa: BLE001
        return [f"cannot read {CATALOG}: {e}"]

    files = data_files()
    entries = cat.get("files", [])
    covered: set[str] = set()

    for e in entries:
        for k in REQUIRED:
            if k not in e:
                errors.append(f"entry missing '{k}': {e.get('path', '?')}")
        cls = e.get("class")
        if cls not in CLASSES:
            errors.append(f"unknown class '{cls}': {e.get('path', '?')}")
        elif e.get("moves") is not CLASSES[cls]:
            errors.append(f"moves must be {CLASSES[cls]} for class {cls}: {e.get('path', '?')}")
        hits = match(e, files)
        if not hits:
            if not is_pattern(e):
                errors.append(f"catalog entry missing on disk: {e['path']}")
        covered.update(hits)

    for f in files:
        if f not in covered:
            errors.append(f"uncataloged data file: {f}")

    return errors


def table() -> str:
    cat = load()
    lines = [f"{'class':9} {'moves':5} {'path':26} producer / cadence"]
    for e in cat["files"]:
        lines.append(
            f"{e['class']:9} {str(e['moves']):5} {e['path']:26} {e['producer']} · {e['cadence']}"
        )
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="print the catalog table")
    args = ap.parse_args()
    if args.list:
        print(table())
        return 0
    errors = check()
    if errors:
        print("catalog check FAILED:")
        for err in errors:
            print("  -", err)
        return 1
    cat = load()
    files = data_files()
    by_class: dict[str, int] = {}
    for e in cat["files"]:
        n = len(match(e, files))
        by_class[e["class"]] = by_class.get(e["class"], 0) + n
    print(f"catalog check OK — {len(files)} files: " +
          ", ".join(f"{k} {v}" for k, v in sorted(by_class.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
