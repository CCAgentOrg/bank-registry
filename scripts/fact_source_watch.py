#!/usr/bin/env python3
"""Bounded fact-source freshness check, with optional re-verification of changed facts.

Runs `fact_ops.py source-check` over a small slice of monitored source URLs
(gitignored cache only). If the check finds URLs whose content changed since the
last accepted baseline, triggers a bounded `fact_batch.py --retry-due` run using
the same Go-conserving model routing as the main batch, so only affected banks
are re-researched.

Skips re-verification cleanly when the main fact_batch job lock is held, so this
can be scheduled alongside the hourly batch without contention.

Usage:
    python3 scripts/fact_source_watch.py --limit 25 --verify-limit 2 --commit --push
    python3 scripts/fact_source_watch.py --limit 25 --dry-run
"""
from __future__ import annotations

import argparse
import fcntl
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factlib as F  # noqa: E402

SCRIPTS = Path(__file__).resolve().parent
STATE_DIR = F.CACHE / "fact-batch"
LOG_PATH = STATE_DIR / "source-watch.log"
FREE_CMD = "opencode run --agent {agent} --format default --model console-tokenrouter/deepseek/deepseek-v4.1-flash-1214-free"
GO_SCOUT_CMD = "opencode run --agent {agent} --format default --model opencode-go/deepseek-v4.1-flash"
GO_SCOUT_CATEGORIES = "rrb,scb,dccb,ucb-s"


def log(msg: str) -> None:
    line = f"[{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S+00:00')}] {msg}"
    print(line, flush=True)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def job_busy() -> bool:
    lock = STATE_DIR / "job.lock"
    if not lock.exists():
        return False
    with lock.open("a+") as fh:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=25, help="max monitored URLs to check per run")
    ap.add_argument("--max-age-days", type=int, default=7, help="minimum age between checks of a URL")
    ap.add_argument("--timeout", type=float, default=20.0, help="per-URL fetch timeout")
    ap.add_argument("--verify-limit", type=int, default=2, help="max changed banks to re-verify (0 = check only)")
    ap.add_argument("--commit", action="store_true")
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if args.push and not args.commit:
        print("--push requires --commit", file=sys.stderr)
        return 2
    if args.dry_run:
        ledger = F.load_ledger()
        sources = {u: r for u, r in ledger["sources"].items() if r.get("banks")}
        pending = sum(1 for r in sources.values() if r.get("pending_change"))
        never = sum(1 for r in sources.values() if not r.get("last_checked"))
        print(f"{len(sources)} monitored source(s): {pending} pending change, {never} never checked")
        print(f"next slice: --limit {args.limit}, --max-age-days {args.max_age_days}; "
              f"re-verify up to {args.verify_limit} bank(s)")
        return 0

    cmd = [
        sys.executable, str(SCRIPTS / "fact_ops.py"), "source-check",
        "--limit", str(args.limit), "--max-age-days", str(args.max_age_days),
        "--timeout", str(args.timeout),
    ]
    log(f"source-check start (limit={args.limit}, max_age_days={args.max_age_days})")
    proc = subprocess.run(cmd, cwd=str(F.ROOT), capture_output=True, text=True)
    out = (proc.stdout or "").strip() + (proc.stderr or "").strip()
    if proc.returncode != 0:
        log(f"source-check FAILED (rc={proc.returncode}): {out[-800:]}")
        return proc.returncode
    log(out.splitlines()[-1] if out else "source-check done")

    ledger = F.load_ledger()
    pending = sum(1 for r in ledger["sources"].values() if r.get("pending_change"))
    if not pending:
        log("no pending source changes; skipping re-verification")
        return 0
    if not args.verify_limit:
        log(f"{pending} pending source change(s); re-verification disabled")
        return 0
    if job_busy():
        log(f"{pending} pending source change(s); main fact_batch lock held, skipping re-verification")
        return 0

    verify = [
        sys.executable, str(SCRIPTS / "fact_batch.py"), "--retry-due",
        "--limit", str(args.verify_limit),
        "--agent-cmd", FREE_CMD,
        "--go-scout-categories", GO_SCOUT_CATEGORIES,
        "--go-scout-cmd", GO_SCOUT_CMD,
        "--max-consecutive-failures", "3",
        "--max-consecutive-rate-limits", "1",
    ]
    if args.commit:
        verify.append("--commit")
    if args.push:
        verify.append("--push")
    log(f"re-verifying changed facts (pending={pending}, limit={args.verify_limit})")
    vproc = subprocess.run(verify, cwd=str(F.ROOT))
    log(f"re-verification exit {vproc.returncode}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
