#!/usr/bin/env python3
"""Resumable, bounded slice sweeps of the .bank.in host estate probe ledger.

`webprobe.py` and `exposed.py` accept `--limit`, which always takes the first N
hosts of the universe. This wrapper maintains a cursor per probe kind under
gitignored `cache/probe-sweep/state.json`, runs one slice at a time, merges its
results into `data/probes/<kind>.json`, recomputes the probe's own summary, and
optionally commits/pushes that single probe file.

When the cursor reaches the end of the alive-host universe it wraps to zero and
increments the cycle count, so repeated scheduled runs keep the whole estate
fresh instead of only extending partial coverage.

Usage:
    python3 scripts/probe_sweep.py --kind auto --slice-size 400 --workers 48 --commit --push
    python3 scripts/probe_sweep.py --kind web --vantage ocitwo --dry-run
"""
from __future__ import annotations

import argparse
import fcntl
import json
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
DATA = ROOT / "data"
PROBES = DATA / "probes"
STATE_DIR = ROOT / "cache" / "probe-sweep"
STATE_PATH = STATE_DIR / "state.json"
LOCK_PATH = STATE_DIR / "job.lock"
GIT_PIPELINE_LOCK = ROOT / "cache" / ".git-pipeline.lock"
LOG_PATH = STATE_DIR / "sweep.log"
GIT_IDENTITY = ["-c", "user.name=Zo bot", "-c", "user.email=cashlessconsumer@zo.computer"]
KINDS = ("web", "exposed")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def log(msg: str) -> None:
    line = f"[{now_iso()}] {msg}"
    print(line, flush=True)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


@contextmanager
def exclusive_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def git(args: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *GIT_IDENTITY, *args], cwd=str(ROOT),
                          capture_output=True, text=True, check=check)


def sync_origin() -> None:
    git(["fetch", "origin", "main", "--quiet"])
    proc = git(["merge", "--ff-only", "origin/main"], check=False)
    if proc.returncode != 0:
        raise RuntimeError("working tree cannot fast-forward to origin/main: "
                           + (proc.stderr or proc.stdout).strip()[:400])


def alive_hosts() -> list[str]:
    hosts = json.loads((DATA / "hosts.json").read_text())
    return sorted({h["d"] for h in hosts if h.get("s") == "a"})


def load_state() -> dict:
    if STATE_PATH.exists():
        try:
            st = json.loads(STATE_PATH.read_text())
            if st.get("schema") == 1:
                return st
        except (ValueError, OSError):
            pass
    return {"schema": 1, "created_at": now_iso(), "updated_at": "", "probes": {}}


def save_state(st: dict) -> None:
    st["updated_at"] = now_iso()
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(st, indent=1, sort_keys=True) + "\n")


def state_key(kind: str, vantage: str) -> str:
    return kind if vantage == "local" else f"{kind}-{vantage}"


def out_path(kind: str, vantage: str) -> Path:
    name = f"{kind}.json" if vantage == "local" else f"{kind}-{vantage}.json"
    return PROBES / name


def summarize(kind: str, results: dict) -> dict:
    if kind == "web":
        from webprobe import summarize as web_summarize  # noqa: PLC0415
        return web_summarize(results)
    from exposed import summarize as exposed_summarize  # noqa: PLC0415
    return exposed_summarize(results, len(results))


def choose_kind(st: dict, vantage: str, hosts_len: int) -> str:
    """Prefer the probe that is furthest behind in its cycle."""
    def progress(kind: str) -> tuple[int, int]:
        rec = st["probes"].get(state_key(kind, vantage)) or {}
        cursor = int(rec.get("cursor", 0) or 0)
        return (int(rec.get("cycles", 0) or 0), cursor // max(1, hosts_len))

    return min(KINDS, key=progress)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kind", choices=("auto", *KINDS), default="auto")
    ap.add_argument("--slice-size", type=int, default=400)
    ap.add_argument("--workers", type=int, default=48)
    ap.add_argument("--vantage", choices=("local", "ocitwo"), default="local")
    ap.add_argument("--commit", action="store_true")
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--reset-state", action="store_true")
    args = ap.parse_args()
    if args.push and not args.commit:
        print("--push requires --commit", file=sys.stderr)
        return 2
    if args.slice_size < 1 or args.workers < 1:
        print("--slice-size and --workers must be positive", file=sys.stderr)
        return 2

    with exclusive_lock(LOCK_PATH):
        st = load_state()
        if args.reset_state:
            backup = STATE_DIR / f"state.{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
            if STATE_PATH.exists():
                STATE_PATH.replace(backup)
            st = load_state()
            log(f"state archived to {backup.name}")

        hosts = alive_hosts()
        kind = choose_kind(st, args.vantage, len(hosts)) if args.kind == "auto" else args.kind
        key = state_key(kind, args.vantage)
        rec = st["probes"].setdefault(key, {"cursor": 0, "cycles": 0, "slices": 0, "last_run_at": ""})
        cursor = int(rec.get("cursor", 0) or 0) % max(1, len(hosts))
        slice_hosts = hosts[cursor:cursor + args.slice_size]
        target = out_path(kind, args.vantage)

        if args.dry_run:
            print(f"kind={kind} vantage={args.vantage} cursor={cursor}/{len(hosts)} "
                  f"cycle={rec.get('cycles', 0)} slice={len(slice_hosts)} hosts -> {target}")
            print("first hosts:", ", ".join(slice_hosts[:5]))
            return 0

        slice_file = STATE_DIR / f"hosts-{key}.txt"
        slice_out = STATE_DIR / f"slice-{key}.json"
        slice_file.write_text("\n".join(slice_hosts) + "\n")
        probe_script = {"web": "webprobe.py", "exposed": "exposed.py"}[kind]
        cmd = [
            sys.executable, str(SCRIPTS / probe_script),
            "--host-list", str(slice_file), "--out", str(slice_out),
            "--workers", str(args.workers), "--vantage", args.vantage,
        ]
        log(f"{key}: slice start cursor={cursor}/{len(hosts)} hosts={len(slice_hosts)} vantage={args.vantage}")
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
        if proc.returncode != 0:
            log(f"{key}: probe FAILED (rc={proc.returncode}): {(proc.stderr or proc.stdout)[-800:]}")
            return proc.returncode
        try:
            slice_data = json.loads(slice_out.read_text())
            slice_results = slice_data["results"]
        except (ValueError, OSError, KeyError) as exc:
            log(f"{key}: invalid slice output: {exc}")
            return 1

        merged = json.loads(target.read_text()) if target.exists() else {
            "probe": kind, "schema": 1, "vantage": args.vantage,
            "generated_at": "", "host_count": 0, "summary": {}, "results": {},
        }
        results = merged.setdefault("results", {})
        results.update(slice_results)
        merged["probe"] = kind
        merged["schema"] = 1
        merged["vantage"] = args.vantage
        merged["generated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        merged["host_count"] = len(results)
        merged["summary"] = summarize(kind, results)

        with exclusive_lock(GIT_PIPELINE_LOCK):
            if args.commit:
                try:
                    sync_origin()
                except RuntimeError as exc:
                    log(f"{key}: git sync failed: {exc}")
                    return 1
            target.write_text(json.dumps(merged, separators=(",", ":"), sort_keys=True) + "\n")
            cat = subprocess.run([sys.executable, str(SCRIPTS / "check_catalog.py")],
                                 cwd=str(ROOT), capture_output=True, text=True)
            if cat.returncode != 0:
                log(f"{key}: catalog check FAILED: {(cat.stdout or cat.stderr)[-600:]}")
                return 1
            if args.commit:
                git(["add", target.relative_to(ROOT).as_posix()])
                staged = git(["diff", "--cached", "--quiet"], check=False)
                if staged.returncode == 0:
                    log(f"{key}: no probe changes to commit")
                else:
                    nxt = cursor + len(slice_hosts)
                    cycle = int(rec.get("cycles", 0) or 0) + (1 if nxt >= len(hosts) else 0)
                    msg = f"probes: {key} cycle {cycle} slice {cursor}-{nxt} ({len(results)}/{len(hosts)} hosts)"
                    git(["commit", "-m", msg])
                    head = git(["rev-parse", "--short", "HEAD"]).stdout.strip()
                    if args.push:
                        git(["push", "origin", "HEAD:main", "--quiet"])
                        log(f"{key}: committed {head} and pushed ({msg})")
                    else:
                        log(f"{key}: committed {head} ({msg})")

        nxt = cursor + len(slice_hosts)
        rec["slices"] = int(rec.get("slices", 0) or 0) + 1
        rec["last_run_at"] = now_iso()
        if nxt >= len(hosts):
            rec["cursor"] = 0
            rec["cycles"] = int(rec.get("cycles", 0) or 0) + 1
        else:
            rec["cursor"] = nxt
        save_state(st)
        log(f"{key}: merged {len(slice_results)} host(s) -> {len(results)}/{len(hosts)} "
            f"(hits={merged['summary'].get('hits_total', 'n/a')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
