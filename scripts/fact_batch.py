#!/usr/bin/env python3
"""Resumable, per-bank batch runner for reviewed bank-profile facts.

For each bank selected from `scripts/fact_ops.py plan` (or --bank):

  1. runs the sealed four-role agent chain via `fact_agents.py run`
     (Scout -> blind Verifier A/B -> Reviewer);
  2. gates and applies the bundle with `fact_ops.py apply --log-holds --rebuild`;
  3. rebuilds the affected Kundli page(s), census and catalog check;
  4. commits only that bank's fact store, audit log, derived payload, census,
     and its own `bank/<apex>.html` page(s), then optionally pushes to main.

State, lock and logs live under gitignored `cache/fact-batch/`. The job is
resumable: completed banks are skipped, failed banks are logged and skipped
unless --retry-failed, provider rate-limit failures stop the batch separately
so an exhausted quota does not burn through the queue, and a shared lock
serializes git writes with the daily `scripts/refresh.sh` without blocking
agent sessions.

Typical nohup launch:

    mkdir -p cache/fact-batch
    nohup python3 scripts/fact_batch.py --commit --push \\
        > cache/fact-batch/job.log 2>&1 &

The script writes its own PID to cache/fact-batch/job.pid and refuses to start
twice. It never runs scripts/refresh.sh or touches unrelated files (AGENTS.md,
archive/, user edits). It deliberately makes one commit per bank.
"""
from __future__ import annotations

import argparse
import fcntl
import itertools
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factlib as F  # noqa: E402

ROOT = F.ROOT
SCRIPTS = ROOT / "scripts"
STATE_DIR = F.CACHE / "fact-batch"
STATE_PATH = STATE_DIR / "state.json"
LOCK_PATH = STATE_DIR / "job.lock"
PID_PATH = STATE_DIR / "job.pid"
GIT_PIPELINE_LOCK = F.CACHE / ".git-pipeline.lock"
GIT_IDENTITY = [
    "-c", "user.name=Zo bot",
    "-c", "user.email=cashlessconsumer@zo.computer",
]
# Documented rollout waves: commercial/urban banks first, then RRB/SCB/DCCB,
# then scheduled and non-scheduled UCBs. Changed/stale rows still sort first.
WAVE_PRIORITY = {
    "psb": 0, "private": 0, "foreign": 0, "sfb": 0, "pb": 0, "lab": 0,
    "rrb": 1, "scb": 1, "dccb": 1,
    "ucb-s": 2, "ucb-o": 3,
}


RATE_LIMIT_RE = re.compile(
    r"too many requests|account request limit|free usage limit|rate limit",
    re.I,
)


class BatchStop(RuntimeError):
    """A repository/commit integrity failure that must stop the batch."""


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def log(message):
    print(f"[{now_iso()}] {message}", flush=True)


def write_json_atomic(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def run_git(args, check=True):
    proc = subprocess.run(["git"] + args, cwd=ROOT, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise BatchStop(
            f"git {' '.join(args)} failed ({proc.returncode}): "
            f"{(proc.stderr or proc.stdout).strip()[:800]}"
        )
    return proc


def git_stdout(args):
    return run_git(args).stdout.strip()


def staged_paths():
    out = git_stdout(["diff", "--cached", "--name-only"])
    return [line for line in out.splitlines() if line.strip()]


def dirty_paths(paths):
    if not paths:
        return []
    proc = run_git(["status", "--porcelain", "--"] + list(paths))
    return [line for line in proc.stdout.splitlines() if line.strip()]


def changed_paths(paths):
    """Return paths from `paths` that are modified or untracked in git."""
    if not paths:
        return []
    proc = run_git(["status", "--porcelain", "--"] + list(paths))
    out = []
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        rest = line[3:]
        if " -> " in rest:
            rest = rest.split(" -> ", 1)[1]
        out.append(rest.strip('"'))
    return out


@contextmanager
def git_pipeline_lock():
    """Blocking lock shared with scripts/refresh.sh around git write phases."""
    GIT_PIPELINE_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with open(GIT_PIPELINE_LOCK, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


@contextmanager
def job_lock():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fh = open(LOCK_PATH, "a+", encoding="utf-8")
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        pid = ""
        try:
            pid = PID_PATH.read_text(encoding="utf-8").strip()
        except OSError:
            pass
        raise SystemExit(
            "another fact_batch.py is already running"
            + (f" (pid {pid})" if pid else "")
            + f"; lock: {LOCK_PATH}"
        )
    PID_PATH.write_text(str(os.getpid()) + "\n", encoding="utf-8")
    try:
        yield
    finally:
        try:
            if PID_PATH.exists() and PID_PATH.read_text(encoding="utf-8").strip() == str(os.getpid()):
                PID_PATH.unlink()
        except OSError:
            pass
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        fh.close()


def load_state():
    obj = F.load_json(STATE_PATH, None)
    if not obj:
        return {"schema": 1, "created_at": now_iso(), "updated_at": now_iso(), "banks": {}}
    if not isinstance(obj, dict) or obj.get("schema") != 1 or not isinstance(obj.get("banks"), dict):
        raise SystemExit(f"invalid batch state file: {STATE_PATH}")
    # A previous process was interrupted while this bank was in flight.
    for rec in obj["banks"].values():
        if isinstance(rec, dict) and rec.get("status") == "running":
            rec["status"] = "interrupted"
            rec["error"] = rec.get("error") or "previous process ended while bank was running"
            rec["updated_at"] = now_iso()
    return obj


STATE_LOCK = threading.RLock()


def save_state(state):
    with STATE_LOCK:
        state["updated_at"] = now_iso()
        write_json_atomic(STATE_PATH, state)


def load_plan():
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "fact_ops.py"), "plan", "--json"],
        cwd=ROOT, capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise BatchStop(f"fact_ops.py plan failed: {proc.stderr[-800:]}")
    try:
        return json.loads(proc.stdout).get("items", [])
    except Exception as exc:  # noqa: BLE001
        raise BatchStop(f"cannot parse fact plan output: {exc}") from exc


def bank_master():
    banks = F.load_banks()
    return banks


def allowed_paths(bank_id, banks=None):
    banks = banks or bank_master()
    bank = banks.get(bank_id) or {}
    paths = [
        f"master/bank-facts/{bank_id}.json",
        "master/bank-facts-log.json",
        "data/bank-facts.json",
        "data/quality.json",
        "quality.html",
        "docs/bank-facts-census.md",
    ]
    for apex in bank.get("apexes") or []:
        rel = f"bank/{apex}.html"
        if (ROOT / rel).exists():
            paths.append(rel)
    # Preserve order while deduping.
    out = []
    seen = set()
    for p in paths:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def build_candidates(args, state, rows):
    banks = bank_master()
    plan_by_id = {r["bank_id"]: r for r in rows}
    attempted_run = set()
    candidates = []

    def blocked_by_state(bid, row):
        rec = state["banks"].get(bid) or {}
        status = rec.get("status")
        attempts = int(rec.get("attempts", 0) or 0)
        if args.force:
            return False
        if args.max_attempts and attempts >= args.max_attempts:
            return True
        if status == "done":
            if args.retry_due and (row.get("changed_fields") or row.get("stale_fields")):
                return False
            return True
        if status == "failed" and not args.retry_failed:
            return True
        if bid in attempted_run:
            return True
        return False

    if args.bank:
        for bid in args.bank:
            if bid not in banks:
                raise SystemExit(f"unknown bank id: {bid}")
            row = plan_by_id.get(bid) or {
                "bank_id": bid,
                "name": banks[bid].get("name", ""),
                "category": banks[bid].get("category", ""),
                "changed_fields": [],
                "stale_fields": [],
                "missing_required": [],
                "optional_missing": [],
                "requested_fields": [],
                "reasons": ["explicit"],
            }
            if blocked_by_state(bid, row):
                log(f"skip {bid}: state={state['banks'].get(bid, {}).get('status', 'absent')} "
                    f"(use --force or --retry-failed to override)")
                continue
            candidates.append(row)
            attempted_run.add(bid)
            if args.limit and len(candidates) >= args.limit:
                break
        return candidates

    ordered = sorted(
        rows,
        key=lambda r: (
            0 if r.get("changed_fields") else 1,
            0 if r.get("stale_fields") else 1,
            WAVE_PRIORITY.get(r.get("category", ""), 2),
            (r.get("name") or r["bank_id"]).lower(),
            r["bank_id"],
        ),
    )
    for row in ordered:
        bid = row["bank_id"]
        if bid in attempted_run:
            continue
        if blocked_by_state(bid, row):
            continue
        candidates.append(row)
        attempted_run.add(bid)
        if args.limit and len(candidates) >= args.limit:
            break
    return candidates


def unique_bundle_id(bank_id):
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d-%H%M%S")
    base = f"{stamp}-batch"
    cand = base
    n = 2
    while (F.BUNDLE_ROOT / bank_id / cand).exists():
        cand = f"{base}-{n}"
        n += 1
    return cand


def log_captured(prefix, proc):
    for line in (proc.stdout or "").splitlines():
        log(f"{prefix}: {line}")
    for line in (proc.stderr or "").splitlines():
        log(f"{prefix} ERR: {line}")


def run_tool(cmd, label):
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    log_captured(label, proc)
    if proc.returncode != 0:
        raise BatchStop(f"{label} failed with exit code {proc.returncode}")
    return proc


def run_build_quality():
    """Best-effort quality rebuild: a failure must not stop a fact commit."""
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "build_quality.py")],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    log_captured("build_quality", proc)
    if proc.returncode != 0:
        log(f"WARNING: build_quality failed (rc={proc.returncode}); continuing without fresh quality data")
    return proc


def run_streaming(cmd):
    """Run a long agent command, echo output live while capturing it."""
    proc = subprocess.Popen(
        cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1,
    )
    chunks = []
    assert proc.stdout is not None
    for line in proc.stdout:
        chunks.append(line)
        print(line, end="", flush=True)
    rc = proc.wait()
    return rc, "".join(chunks)


def is_ancestor(a, b):
    return run_git(["merge-base", "--is-ancestor", a, b], check=False).returncode == 0


def fetch_origin(args):
    last = ""
    for attempt in range(1, 6):
        proc = run_git(["fetch", "origin", "main", "-q"], check=False)
        if proc.returncode == 0:
            return
        last = (proc.stderr or proc.stdout).strip()[:500]
        log(f"git fetch failed (attempt {attempt}/5): {last}")
        if attempt < 5:
            time.sleep(min(60, 5 * attempt))
    raise BatchStop(f"git fetch origin main failed after retries: {last}")


def rebuild_generated_for_bank(bank_id, accepted):
    """Rebuild derived artifacts after a canonical change (or merge)."""
    if accepted > 0 or accepted is None:
        run_tool([sys.executable, str(SCRIPTS / "build_bank_facts.py")], "build_bank_facts")
        run_tool(
            [sys.executable, str(SCRIPTS / "build_kundli.py"), "--bank-id", bank_id],
            "build_kundli",
        )
        run_tool(
            [sys.executable, str(SCRIPTS / "fact_ops.py"), "census", "--write", "docs/bank-facts-census.md"],
            "census",
        )
        run_build_quality()
        run_tool([sys.executable, str(SCRIPTS / "check_catalog.py")], "check_catalog")


def resolve_rebase_conflicts(bank_id):
    """Resolve generated-file conflicts by keeping upstream then rebuilding.

    Canonical fact files and the audit log are never auto-merged: a conflict
    there means another writer touched the same bank/log and needs a human.
    """
    unmerged = [
        line.strip()
        for line in git_stdout(["diff", "--name-only", "--diff-filter=U"]).splitlines()
        if line.strip()
    ]
    generated_ok = (
        "data/bank-facts.json",
        "docs/bank-facts-census.md",
        "data/quality.json",
        "quality.html",
    )
    canonical = f"master/bank-facts/{bank_id}.json"
    for path in unmerged:
        if path in generated_ok or path.startswith("bank/") and path.endswith(".html"):
            # In a rebase, --ours is the upstream commit we are rebasing onto.
            run_git(["checkout", "--ours", "--", path])
            run_git(["add", "--", path])
        elif path == canonical or path == "master/bank-facts-log.json":
            run_git(["rebase", "--abort"], check=False)
            raise BatchStop(
                f"rebase conflict in canonical/audit path {path}; resolve manually before resume"
            )
        else:
            run_git(["rebase", "--abort"], check=False)
            raise BatchStop(f"unexpected rebase conflict path: {path}")
    env = dict(os.environ, GIT_EDITOR="true")
    proc = subprocess.run(["git", "rebase", "--continue"], cwd=ROOT, env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        log_captured("rebase", proc)
        run_git(["rebase", "--abort"], check=False)
        raise BatchStop("git rebase --continue failed while resolving generated conflicts")


def push_current_head(bank_id, accepted_for_rebuild=None):
    """Push HEAD to origin/main, rebasing once if remote moved. Returns sha."""
    for attempt in range(1, 4):
        proc = run_git(["push", "origin", "HEAD:main"], check=False)
        if proc.returncode == 0:
            return git_stdout(["rev-parse", "--short", "HEAD"])
        err = (proc.stderr or proc.stdout).strip()
        log(f"git push failed (attempt {attempt}/3): {err[:500]}")
        fetch_origin(None)
        head = git_stdout(["rev-parse", "HEAD"])
        up = git_stdout(["rev-parse", "origin/main"])
        if head == up or is_ancestor(head, up):
            # Our commit already landed, or a fast-forward is all that is needed.
            if is_ancestor(up, head):
                continue
            run_git(["merge", "--ff-only", "origin/main"])
            continue
        if is_ancestor(up, head):
            continue
        # Diverged: replay our bank commit on origin/main, rebuilding generated files.
        proc = run_git(["rebase", "origin/main"], check=False)
        had_conflict = proc.returncode != 0
        if had_conflict:
            log_captured("rebase", proc)
            resolve_rebase_conflicts(bank_id)
        if had_conflict:
            # After a conflict resolution the generated files were restored to
            # upstream; rebuild them from the merged canonical store and amend.
            rebuild_generated_for_bank(bank_id, accepted_for_rebuild if accepted_for_rebuild is not None else None)
            paths = [p for p in allowed_paths(bank_id) if changed_paths([p])]
            if paths:
                run_git(["add", "--"] + paths)
                run_git(GIT_IDENTITY + ["commit", "--amend", "--no-edit", "-q"])
        log("git: rebased on origin/main; retrying push")
    raise BatchStop("git push origin HEAD:main failed after 3 attempts")


def sync_with_origin(args):
    """Bring HEAD to origin/main before applying, pushing pending local commits."""
    if staged_paths():
        raise BatchStop(
            "index already has staged changes; refusing to mix them into a fact commit:\n  "
            + "\n  ".join(staged_paths())
        )
    fetch_origin(args)
    head = git_stdout(["rev-parse", "HEAD"])
    up = git_stdout(["rev-parse", "origin/main"])
    if head == up:
        return
    if is_ancestor(head, up):
        proc = run_git(["merge", "--ff-only", "origin/main"], check=False)
        if proc.returncode != 0:
            raise BatchStop(
                "working tree cannot fast-forward to origin/main; commit/discard local changes first: "
                + (proc.stderr or proc.stdout).strip()[:500]
            )
        log(f"git: fast-forwarded to origin/main {up[:8]}")
        return
    if is_ancestor(up, head):
        if args.push:
            log("git: local commit(s) await push; pushing before continuing")
            subject = git_stdout(["log", "-1", "--format=%s"])
            m = re.match(r"^facts:\s+(\S+)\s+", subject)
            pending_bank = m.group(1) if m else ""
            push_current_head(pending_bank, None)
        else:
            log("git: local commit(s) ahead of origin/main (push disabled; continuing)")
        return
    if args.push:
        raise BatchStop(
            "local branch and origin/main diverged; resolve manually (fetch/rebase) before resuming"
        )
    log("git: local branch diverged from origin/main (push disabled; continuing)")


ROLE_FILES = ("scout.json", "verifier-a.json", "verifier-b.json", "review.json")


def reusable_bundle(bank_id, rec):
    """Return the previous bundle id if a failed bank already has a complete valid bundle."""
    if rec.get("status") != "failed":
        return ""
    prev = rec.get("bundle") or ""
    if not prev:
        return ""
    prev_dir = F.BUNDLE_ROOT / bank_id / prev
    if all((prev_dir / name).exists() for name in ROLE_FILES):
        return prev
    return ""


def dirty_incoming_paths(incoming):
    """Return locally dirty paths that also changed between HEAD and origin/main."""
    if not incoming:
        return []
    proc = run_git(["status", "--porcelain"])
    dirty = []
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        rest = line[3:]
        if " -> " in rest:
            rest = rest.split(" -> ", 1)[1]
        path = rest.strip('"')
        if path in incoming:
            dirty.append(path)
    return dirty


def preflight_git_sync(args):
    """Fail before any agent runs if a later fast-forward to origin/main would be blocked."""
    if staged_paths():
        raise BatchStop(
            "index already has staged changes; refusing to start batch:\n  "
            + "\n  ".join(staged_paths())
        )
    fetch_origin(args)
    head = git_stdout(["rev-parse", "HEAD"])
    up = git_stdout(["rev-parse", "origin/main"])
    if head == up or is_ancestor(up, head):
        return
    if not is_ancestor(head, up):
        if args.push:
            raise BatchStop(
                "local branch and origin/main diverged; resolve manually (fetch/rebase) before starting"
            )
        return
    incoming = set(git_stdout(["diff", "--name-only", "HEAD", "origin/main"]).splitlines())
    dirty = dirty_incoming_paths(incoming)
    if dirty:
        raise BatchStop(
            "working tree has uncommitted changes to paths incoming from origin/main; "
            "commit/discard them before starting:\n  "
            + "\n  ".join(dirty[:30])
            + ("\n  ..." if len(dirty) > 30 else "")
        )


def process_bank(row, state, args):
    bank_id = row["bank_id"]
    rec = state["banks"].setdefault(bank_id, {"attempts": 0})
    prev_status = rec.get("status")
    prev_bundle = rec.get("bundle") or ""
    rec.update({
        "status": "running",
        "attempts": int(rec.get("attempts", 0) or 0) + 1,
        "last_started_at": now_iso(),
        "requested_fields": list(row.get("requested_fields") or []),
        "reasons": list(row.get("reasons") or []),
        "error": "",
        "failure_kind": "",
    })
    save_state(state)

    role_files = ROLE_FILES
    reuse_bundle = reusable_bundle(bank_id, {"status": prev_status, "bundle": prev_bundle})

    if reuse_bundle:
        bundle_id = reuse_bundle
        bundle_dir = F.BUNDLE_ROOT / bank_id / bundle_id
        rec["bundle"] = bundle_id
        rec["bundle_ready"] = True
        save_state(state)
        log(f"bank {bank_id}: reusing completed bundle {bundle_id} (skipping agent chain)")
        rc, agent_output = 0, ""
    else:
        bundle_id = unique_bundle_id(bank_id)
        rec["bundle"] = bundle_id
        rec["bundle_ready"] = False
        save_state(state)
        bundle_dir = F.BUNDLE_ROOT / bank_id / bundle_id

        cmd = [
            sys.executable, str(SCRIPTS / "fact_agents.py"), "run",
            "--bank", bank_id, "--bundle", bundle_id,
            "--timeout", str(args.agent_timeout),
        ]
        if args.fields:
            cmd += ["--fields", args.fields]
        if args.agent_cmd:
            cmd += ["--agent-cmd", args.agent_cmd]
        if args.fallback_cmd:
            cmd += ["--fallback-cmd", args.fallback_cmd]
        role_cmds = list(args.agent_cmd_role)
        if args.go_scout_categories and row.get("category") in args.go_scout_categories:
            role_cmds.append(f"scout={args.go_scout_cmd}")
        for spec in role_cmds:
            cmd += ["--role-cmd", spec]
        log(f"bank {bank_id}: agent chain start (bundle {bundle_id}, "
            f"scout={', '.join(s for s in role_cmds if s.startswith('scout=')) or 'default'})")
        try:
            rc, agent_output = run_streaming(cmd)
        except Exception as exc:  # noqa: BLE001
            rec["status"] = "failed"
            rec["error"] = f"agent chain launch error: {exc}"
            rec["finished_at"] = now_iso()
            save_state(state)
            log(f"bank {bank_id}: FAILED — {rec['error']}")
            return "failed"

        if rc != 0:
            rate_limited = bool(RATE_LIMIT_RE.search(agent_output))
            rec["status"] = "failed"
            rec["failure_kind"] = "rate-limit" if rate_limited else "agent-chain"
            rec["error"] = (
                f"rate limited by model provider (rc={rc}); bundle={bundle_id}"
                if rate_limited else
                f"agent chain failed (rc={rc}); bundle={bundle_id}"
            )
            rec["finished_at"] = now_iso()
            save_state(state)
            log(f"bank {bank_id}: FAILED — {rec['error']}")
            return "rate_limited" if rate_limited else "failed"

    if not all((bundle_dir / name).exists() for name in role_files):
        # fact_agents exits 0 without creating a bundle when nothing is due.
        rec["status"] = "done"
        rec["accepted"] = 0
        rec["holds"] = 0
        rec["note"] = "nothing due; agent chain did not run"
        rec["finished_at"] = now_iso()
        save_state(state)
        log(f"bank {bank_id}: done — nothing due")
        return "done"
    rec["bundle_ready"] = True
    save_state(state)

    try:
        with git_pipeline_lock():
            allowed = allowed_paths(bank_id)
            dirty = dirty_paths(allowed)
            if dirty:
                raise BatchStop(
                    "bank fact/generated paths already have uncommitted changes:\n  "
                    + "\n  ".join(dirty)
                    + "\nCommit or discard them before resuming."
                )
            sync_with_origin(args)
            dirty = dirty_paths(allowed)
            if dirty:
                raise BatchStop(
                    "after syncing with origin, bank fact/generated paths have uncommitted changes:\n  "
                    + "\n  ".join(dirty)
                )

            apply_cmd = [
                sys.executable, str(SCRIPTS / "fact_ops.py"), "apply",
                str(bundle_dir), "--log-holds", "--rebuild",
            ]
            apply_proc = subprocess.run(apply_cmd, cwd=ROOT, capture_output=True, text=True)
            log_captured("apply", apply_proc)
            if apply_proc.returncode != 0:
                dirty_after = changed_paths(allowed)
                if dirty_after:
                    raise BatchStop(
                        "fact_ops.py apply refused the bundle but wrote audit changes to: "
                        + ", ".join(dirty_after)
                    )
                rec["status"] = "failed"
                rec["error"] = f"apply refused/failed (rc={apply_proc.returncode}); bundle={bundle_id}"
                rec["finished_at"] = now_iso()
                save_state(state)
                log(f"bank {bank_id}: FAILED — {rec['error']}")
                return "failed"

            m = re.search(r"applied (\d+) accepted fact\(s\) to .*?; (\d+) held/rejected", apply_proc.stdout or "")
            accepted = int(m.group(1)) if m else 0
            holds = int(m.group(2)) if m else 0

            if accepted > 0:
                run_tool(
                    [sys.executable, str(SCRIPTS / "build_kundli.py"), "--bank-id", bank_id],
                    "build_kundli",
                )
                run_tool(
                    [sys.executable, str(SCRIPTS / "fact_ops.py"), "census", "--write", "docs/bank-facts-census.md"],
                    "census",
                )
                run_build_quality()
                run_tool([sys.executable, str(SCRIPTS / "check_catalog.py")], "check_catalog")

            changed = [p for p in allowed if changed_paths([p])]
            rec["accepted"] = accepted
            rec["holds"] = holds
            rec["requested_fields"] = list(row.get("requested_fields") or rec.get("requested_fields") or [])

            if not changed:
                rec["status"] = "done"
                rec["commit"] = ""
                rec["pushed"] = False
                rec["finished_at"] = now_iso()
                rec["note"] = "valid bundle; no accepted facts or audit changes written"
                save_state(state)
                log(f"bank {bank_id}: done — no changes to commit (accepted={accepted}, holds={holds})")
                return "done"

            if staged_paths():
                raise BatchStop(
                    "index became dirty before commit; refusing to mix staged paths:\n  "
                    + "\n  ".join(staged_paths())
                )
            run_git(["add", "--"] + changed)
            staged = staged_paths()
            unexpected = [p for p in staged if p not in allowed]
            if unexpected:
                raise BatchStop(
                    "refusing to commit unexpected paths:\n  " + "\n  ".join(unexpected)
                )
            if not staged:
                raise BatchStop("nothing staged despite changed fact paths")

            subject = f"facts: {bank_id} — {accepted} accepted"
            if holds:
                subject += f", {holds} held"
            name = row.get("name") or bank_id
            body = (
                f"Bank: {name}\n"
                f"Bundle: {bundle_id}\n"
                f"Gate: Scout -> two blind Verifiers -> Reviewer (deterministic apply)"
            )
            if not args.commit:
                rec["status"] = "done"
                rec["commit"] = ""
                rec["pushed"] = False
                rec["finished_at"] = now_iso()
                rec["note"] = "changes left uncommitted (--commit not set)"
                save_state(state)
                log(f"bank {bank_id}: done — changes left uncommitted; staged paths: {len(staged)}")
                return "done"

            run_git(GIT_IDENTITY + ["commit", "-q", "-m", subject, "-m", body])
            sha = git_stdout(["rev-parse", "--short", "HEAD"])
            rec["commit"] = sha
            rec["pushed"] = False
            rec["status"] = "done"
            rec["finished_at"] = now_iso()
            log(f"bank {bank_id}: committed {sha} — {subject}")

            if args.push:
                pushed_sha = push_current_head(bank_id, accepted)
                rec["pushed"] = True
                rec["commit"] = pushed_sha
                save_state(state)
                log(f"bank {bank_id}: pushed {pushed_sha} to origin/main")
            else:
                save_state(state)
            return "done"
    except BatchStop as exc:
        if rec.get("commit"):
            # The commit exists locally; keep the bank marked done so a resume
            # pushes it (sync_with_origin pushes pending local commits) and does
            # not duplicate the work.
            rec["status"] = "done"
            rec["error"] = str(exc)
            rec["pending_push"] = not bool(rec.get("pushed"))
        else:
            rec["status"] = "failed"
            rec["error"] = str(exc)
        rec["finished_at"] = now_iso()
        save_state(state)
        log(f"bank {bank_id}: STOP — {exc}")
        raise


def print_candidates(candidates, args):
    if not candidates:
        print("no candidate banks to process")
        return
    print(f"{len(candidates)} candidate bank(s):")
    for row in candidates:
        bits = []
        if row.get("changed_fields"):
            bits.append("changed=" + ",".join(row["changed_fields"]))
        if row.get("stale_fields"):
            bits.append("stale=" + ",".join(row["stale_fields"]))
        if row.get("missing_required"):
            bits.append("missing=" + ",".join(row["missing_required"]))
        print(f"- {row['bank_id']} [{row.get('category', '')}] {'; '.join(bits)}")
    if args.dry_run:
        print("dry-run: no agents launched, no files written, no commits")
        print("launch: python3 scripts/fact_batch.py --commit --push --limit N")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bank", action="append", default=[], help="process this bank id (repeatable); ignores plan order")
    ap.add_argument("--fields", default="", help="comma-separated narrow field list for pilot packets")
    ap.add_argument("--limit", type=int, default=0, help="max banks to attempt this run (0 = all)")
    ap.add_argument("--workers", type=int, default=1, help="concurrent bank workers (default 1; git writes stay serialized)")
    ap.add_argument("--sleep", type=float, default=15.0, help="seconds to sleep between banks (default 15)")
    ap.add_argument("--agent-cmd", default="", help="override fact_agents.py agent command template")
    ap.add_argument("--fallback-cmd", default="",
                    help="fact_agents.py command template tried once per role if the primary fails")
    ap.add_argument("--agent-cmd-role", action="append", default=[],
                    help="per-role command template override (role=template, repeatable)")
    ap.add_argument("--go-scout-categories", default="",
                    help="comma-separated bank categories whose scout uses --go-scout-cmd (others stay on --agent-cmd)")
    ap.add_argument("--go-scout-cmd",
                    default="opencode run --agent {agent} --format default --model jarvislabs/deepseek-v4.1-flash-1214",
                    help="scout command template for --go-scout-categories")
    ap.add_argument("--agent-timeout", type=float, default=1800.0, help="per-role agent timeout seconds")
    ap.add_argument("--commit", action="store_true", help="commit one bank at a time (only allowed paths)")
    ap.add_argument("--push", action="store_true", help="push each per-bank commit to origin main (requires --commit)")
    ap.add_argument("--dry-run", action="store_true", help="list selected candidates and exit without running agents")
    ap.add_argument("--resume", action="store_true", help="resume from cached state (this is the default)")
    ap.add_argument("--retry-failed", action="store_true", help="retry banks recorded as failed")
    ap.add_argument("--retry-due", action="store_true", help="retry done banks with stale/changed plan fields")
    ap.add_argument("--force", action="store_true", help="ignore state for selected banks")
    ap.add_argument("--max-attempts", type=int, default=0, help="skip banks with >= N recorded attempts (0 = no cap)")
    ap.add_argument("--reset-state", action="store_true", help="archive cache/fact-batch/state.json and start fresh")
    ap.add_argument("--max-consecutive-failures", type=int, default=5, help="stop after N consecutive failed banks (0 = never)")
    ap.add_argument("--max-consecutive-rate-limits", type=int, default=1, help="stop after N consecutive provider rate-limit failures (0 = never)")
    ap.add_argument("--max-rate-limits-per-run", type=int, default=2, help="stop after N cumulative provider rate-limit failures in a run (0 = never)")
    args = ap.parse_args()
    args.go_scout_categories = {c.strip() for c in args.go_scout_categories.split(",") if c.strip()}

    if args.push and not args.commit:
        print("--push requires --commit", file=sys.stderr)
        return 2

    if args.dry_run:
        state = load_state() if STATE_PATH.exists() else {"schema": 1, "banks": {}}
        rows = load_plan()
        candidates = build_candidates(args, state, rows)
        print_candidates(candidates, args)
        return 0

    with job_lock():
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        if args.reset_state and STATE_PATH.exists():
            backup = STATE_DIR / f"state.{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
            STATE_PATH.replace(backup)
            log(f"state: archived previous state to {backup.relative_to(ROOT)}")
        state = load_state()
        save_state(state)
        rows = load_plan()
        candidates = build_candidates(args, state, rows)
        if not candidates:
            log("no candidate banks to process (state may already be complete; use --retry-failed/--retry-due/--force)")
            return 0
        try:
            preflight_git_sync(args)
        except BatchStop as exc:
            log(f"batch STOPPED (preflight): {exc}")
            return 1
        log(f"batch start: {len(candidates)} candidate(s), commit={args.commit}, push={args.push}, "
            f"state={STATE_PATH.relative_to(ROOT)}, pid={os.getpid()}")
        stats = {
            "processed": 0, "failed": 0, "rate_limits": 0, "consecutive_failures": 0,
            "consecutive_rate_limits": 0, "stop": False, "stop_code": 0, "stop_reason": "",
        }
        stats_lock = threading.Lock()

        def record_result(result):
            with stats_lock:
                stats["processed"] += 1
                if result in ("failed", "rate_limited"):
                    stats["failed"] += 1
                    stats["consecutive_failures"] += 1
                    if result == "rate_limited":
                        stats["rate_limits"] += 1
                        stats["consecutive_rate_limits"] += 1
                    else:
                        stats["consecutive_rate_limits"] = 0
                    if (
                        args.max_rate_limits_per_run
                        and stats["rate_limits"] >= args.max_rate_limits_per_run
                    ):
                        stats["stop"] = True
                        stats["stop_code"] = 3
                        stats["stop_reason"] = (
                            f"primary provider quota exhausted ({stats['rate_limits']} rate-limit failures); "
                            "no Go fallback spent — resume when quota resets with --retry-failed"
                        )
                    elif (
                        result == "rate_limited"
                        and args.max_consecutive_rate_limits
                        and stats["consecutive_rate_limits"] >= args.max_consecutive_rate_limits
                    ):
                        stats["stop"] = True
                        stats["stop_code"] = 3
                        stats["stop_reason"] = "model provider rate limit reached; completed banks are saved"
                    elif args.max_consecutive_failures and stats["consecutive_failures"] >= args.max_consecutive_failures:
                        stats["stop"] = True
                        stats["stop_code"] = 1
                        stats["stop_reason"] = f"{stats['consecutive_failures']} consecutive bank failures"
                else:
                    stats["consecutive_failures"] = 0
                    stats["consecutive_rate_limits"] = 0
                return stats["stop"]

        def run_one(idx, row):
            bank_id = row["bank_id"]
            log(f"[{idx}/{len(candidates)}] {bank_id} ({row.get('category', '')})")
            try:
                result = process_bank(row, state, args)
            except BatchStop as exc:
                with stats_lock:
                    stats["stop"] = True
                    stats["stop_code"] = 1
                    stats["stop_reason"] = str(exc)
                log(f"batch STOPPED: {exc}")
                return
            if record_result(result):
                log(f"batch STOPPED: {stats['stop_reason']}. "
                    "Completed banks are saved; retry with --retry-failed or a different model.")

        if args.workers <= 1:
            for idx, row in enumerate(candidates, 1):
                with stats_lock:
                    if stats["stop"]:
                        break
                run_one(idx, row)
                if idx < len(candidates) and not stats["stop"]:
                    time.sleep(max(0.0, args.sleep))
        else:
            next_idx = itertools.count(1)

            def worker():
                while not stats["stop"]:
                    with stats_lock:
                        idx = next(next_idx)
                        if idx > len(candidates):
                            return
                    if args.sleep:
                        time.sleep(max(0.0, min(args.sleep, 10.0)) / args.workers)
                    run_one(idx, candidates[idx - 1])

            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                futures = [pool.submit(worker) for _ in range(args.workers)]
                for fut in futures:
                    fut.result()
        log(f"batch complete: processed={stats['processed']}, failed={stats['failed']}, "
            f"rate_limited={stats['rate_limits']}, state={STATE_PATH.relative_to(ROOT)}")
        return stats["stop_code"]


if __name__ == "__main__":
    raise SystemExit(main())
