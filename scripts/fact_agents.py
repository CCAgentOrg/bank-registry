#!/usr/bin/env python3
"""Run the sealed bank-facts agent chain for one bank.

The orchestrator prepares a packet, starts fresh agent sessions in order
(Scout -> Verifier A and B independently -> Reviewer), captures each role's JSON
output under cache/fact-bundles/, validates the sealed bundle, and optionally
applies it. Agents have read/web tools only; this script is the writer.

The default backend is OpenCode using project agents fact-scout, fact-verifier,
fact-reviewer and fact-sentry (see .opencode/agents/). Override with
--agent-cmd; {agent} is replaced by the role agent id. The prompt is appended.

Examples:
    python3 scripts/fact_agents.py run --bank hdfc-bank-limited --dry-run
    python3 scripts/fact_agents.py run --bank hdfc-bank-limited --apply
    python3 scripts/fact_agents.py run --bank hdfc-bank-limited \
        --agent-cmd 'opencode run --agent {agent} --format default --model jarvislabs/deepseek-v4.1-flash-1214'
    python3 scripts/fact_agents.py run --bank hdfc-bank-limited --bundle 2026-12-28-02
"""
from __future__ import annotations

import argparse
import json
import random
import re
import secrets
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factlib as F  # noqa: E402
import fact_ops  # noqa: E402

DEFAULT_CMD = "opencode run --agent {agent} --format default --model jarvislabs/deepseek-v4.1-flash-1214"
RATE_LIMIT_RE = re.compile(
    r"too many requests|account request limit|free usage limit|rate limit",
    re.I,
)
ROLE_FILES = {"scout": "scout.json", "verifier-a": "verifier-a.json", "verifier-b": "verifier-b.json", "review": "review.json"}
ROLE_AGENTS = {"scout": "fact-scout", "verifier-a": "fact-verifier", "verifier-b": "fact-verifier", "review": "fact-reviewer"}
ROLE_JSON_ROLE = {"scout": "scout", "verifier-a": "verifier", "verifier-b": "verifier", "review": "reviewer"}
ROLE_CHARTER = {
    "scout": "agents/bank-facts/scout.md",
    "verifier-a": "agents/bank-facts/verifier.md",
    "verifier-b": "agents/bank-facts/verifier.md",
    "review": "agents/bank-facts/reviewer.md",
}


def extract_role_json(text, role):
    """Return the last JSON object in text whose role field matches."""
    dec = json.JSONDecoder()
    found = []
    i = 0
    while i < len(text):
        j = text.find("{", i)
        if j == -1:
            break
        try:
            obj, end = dec.raw_decode(text[j:])
            if isinstance(obj, dict) and obj.get("role") == role:
                found.append(obj)
            i = j + max(1, end)
        except Exception:  # noqa: BLE001
            i = j + 1
    if not found:
        raise F.FactError(f"no JSON object with role={role!r} in agent output")
    return found[-1]


def prompt_for(role, packet, bundle_dir, run_id):
    rel = F.ROOT
    packet_file = bundle_dir / "packet.json"
    lines = [
        f"You are the bank-facts role `{role}` for one sealed run.",
        f"Read {ROLE_CHARTER[role]} and agents/bank-facts/CONTRACT.md, then carry out this task.",
        f"Packet: {packet_file}",
        f"Required run_id: {run_id}",
        f"Use exactly this run_id in the JSON output.",
        f"Bank id: {packet['bank']['bank_id']}",
        f"Requested fields: {', '.join(f['name'] for f in packet['requested_fields']) or '(none)'}",
    ]
    if role in ("verifier-a", "verifier-b"):
        lines += [
            f"Scout output to verify: {bundle_dir / 'scout.json'}",
            "You must NOT read the other verifier's file. Fetch sources yourself and check identity.",
        ]
    if role == "review":
        lines += [
            f"Scout: {bundle_dir / 'scout.json'}",
            f"Verifier A: {bundle_dir / 'verifier-a.json'}",
            f"Verifier B: {bundle_dir / 'verifier-b.json'}",
            "Adjudicate every Scout claim. Do not research new values.",
        ]
    lines += [
        "Keep tool use bounded: fetch only what is needed, avoid repeated homepage fetches, and stop once the requested fields are resolved.",
        "Return ONLY the single JSON object required by the charter, with no prose or Markdown fence.",
        f"Write nothing to disk; the orchestrator saves your returned JSON. Repository root: {rel}",
    ]
    return "\n".join(lines)


def call_agent(agent_cmd, agent, prompt, timeout):
    parts = shlex.split(agent_cmd.replace("{agent}", agent))
    proc = subprocess.run(parts + [prompt], cwd=str(F.ROOT), capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise F.FactError(f"agent {agent} exited {proc.returncode}: {proc.stderr[-1500:]}")
    return proc.stdout


def cmd_run(args):
    schema = F.load_schema()
    banks = F.load_banks()
    if args.bank not in banks:
        raise SystemExit(f"unknown bank id: {args.bank}")
    bundle_id = args.bundle or f"{F.today_iso()}-01"
    packet = fact_ops.make_packet(args.bank, bundle_id, args.fields)
    if not packet["requested_fields"]:
        print(f"{args.bank}: nothing due or missing; no agent run needed")
        return 0
    bundle_dir = F.ROOT / packet["output_dir"]
    role_cmds = {}
    for spec in getattr(args, "role_cmd", []):
        if "=" not in spec:
            raise SystemExit(f"invalid --role-cmd {spec!r}: expected role=template")
        role, template = spec.split("=", 1)
        if role not in ROLE_FILES or not template.strip():
            raise SystemExit(f"invalid --role-cmd {spec!r}: role must be one of {', '.join(ROLE_FILES)}")
        role_cmds[role] = template
    if args.dry_run:
        print("packet:", json.dumps(packet, indent=1, ensure_ascii=False))
        for role in ROLE_FILES:
            print(f"\n--- {role} ({ROLE_AGENTS[role]}) ---\n")
            print(prompt_for(role, packet, bundle_dir, f"{role.replace('-', '')}-dryrun-001"))
        return 0
    bundle_dir.mkdir(parents=True, exist_ok=True)
    F.write_json(bundle_dir / "packet.json", packet)

    # A bundle must be sealed before review: never mix runs from different bundles.
    existing = [role for role, name in ROLE_FILES.items() if (bundle_dir / name).exists()]
    if existing and not args.resume:
        print(f"bundle already has {', '.join(existing)}; use --resume or a new --bundle", file=sys.stderr)
        return 1

    sealed = []  # (original path, sealed path) moved aside for blind Verifier B

    def restore_sealed():
        for orig, hidden in list(sealed):
            if hidden.exists():
                hidden.replace(orig)
        sealed.clear()
        if seal_dir:
            try:
                seal_dir.rmdir()
            except OSError:
                pass

    seal_dir = None
    try:
        for role, name in ROLE_FILES.items():
            out_path = bundle_dir / name
            if out_path.exists() and args.resume:
                continue
            if role == "verifier-b":
                # Verifier B must not be able to read Verifier A's output, even by
                # exploring the bundle directory. Move A's files outside the repo
                # while B runs; restore them before Reviewer/validation.
                seal_dir = Path(tempfile.mkdtemp(prefix="fact-seal-"))
                for fname in ("verifier-a.json", "_raw-verifier-a.txt", "_raw-verifier-a-fallback.txt"):
                    src = bundle_dir / fname
                    if src.exists():
                        dest = seal_dir / fname
                        src.replace(dest)
                        sealed.append((src, dest))
            run_id = f"{role.replace('-', '')}-{secrets.token_hex(4)}"
            prompt = prompt_for(role, packet, bundle_dir, run_id)
            print(f"{role}: starting {ROLE_AGENTS[role]} (run {run_id})", flush=True)
            def attempt(cmd, suffix):
                text = call_agent(cmd, ROLE_AGENTS[role], prompt, args.timeout)
                (bundle_dir / f"_raw-{role}{suffix}.txt").write_text(text, encoding="utf-8")
                return extract_role_json(text, ROLE_JSON_ROLE[role])

            def try_cmd(cmd, suffix):
                try:
                    return attempt(cmd, suffix), None
                except (F.FactError, subprocess.TimeoutExpired) as exc:
                    return None, exc

            primary = role_cmds.get(role, args.agent_cmd)
            obj, err = try_cmd(primary, "")
            # Transient provider 429s: retry the primary once
            # before spending any fallback allowance.
            if obj is None and err and RATE_LIMIT_RE.search(str(err)):
                backoff = 10 + random.uniform(0, 15)
                print(f"{role}: transient rate limit; retrying primary in {backoff:.0f}s", flush=True)
                time.sleep(backoff)
                obj, err = try_cmd(primary, "")
            if obj is None:
                # Quota exhaustion is a provider-wide condition: falling back to
                # Go would drain Go allowance on every remaining role/bank.
                if err and RATE_LIMIT_RE.search(str(err)) and not getattr(args, "fallback_on_rate_limit", False):
                    print(f"{role} rate limited by primary provider; skipping fallback: {err}", file=sys.stderr)
                    return 1
                fallback = getattr(args, "fallback_cmd", "")
                if not fallback:
                    print(f"{role} failed: {err}", file=sys.stderr)
                    return 1
                print(f"{role}: primary failed ({err}); retrying with fallback", flush=True)
                obj, err = try_cmd(fallback, "-fallback")
                if obj is None:
                    print(f"{role} fallback failed: {err}", file=sys.stderr)
                    return 1
            F.write_json(out_path, obj)
            print(f"{role}: saved {out_path.relative_to(F.ROOT)} (run {obj.get('run_id')})")
            if role == "verifier-b":
                restore_sealed()
    finally:
        restore_sealed()

    try:
        scout, va, vb, review, bank, _ = fact_ops.validate_bundle_dir(bundle_dir, schema, banks)
        accepted, events, errors = F.adjudicate(scout, va, vb, review, bank, schema)
    except F.FactError as exc:
        print(f"bundle invalid: {exc}", file=sys.stderr)
        return 1
    if errors:
        print("bundle did not pass the gate:\n" + "\n".join(" - " + e for e in errors), file=sys.stderr)
        return 1
    print(f"bundle valid: {len(accepted)} accepted, {len(events) - len(accepted)} held/rejected")
    if args.apply:
        rc = fact_ops.cmd_apply(type("A", (), {"bundle": str(bundle_dir), "log_holds": True, "rebuild": True})())
        if rc != 0:
            return rc
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--bank", required=True)
    r.add_argument("--bundle", default="")
    r.add_argument("--fields", help="comma-separated narrow field list for a pilot packet")
    r.add_argument("--agent-cmd", default=DEFAULT_CMD)
    r.add_argument("--fallback-cmd", default="",
                   help="command template tried once if the primary role command fails or returns invalid JSON")
    r.add_argument("--fallback-on-rate-limit", action="store_true",
                   help="allow fallback even when the primary failed due to provider quota/rate limiting (default off)")
    r.add_argument("--role-cmd", action="append", default=[],
                   help="per-role command template override (role=template, repeatable; role in "
                        + ",".join(ROLE_FILES) + ")")
    r.add_argument("--timeout", type=float, default=1800.0)
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--resume", action="store_true")
    r.add_argument("--apply", action="store_true")
    r.set_defaults(func=cmd_run)
    args = p.parse_args()
    try:
        return args.func(args)
    except F.FactError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
