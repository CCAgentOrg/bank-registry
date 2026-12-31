#!/usr/bin/env python3
"""Publish one change-intel finding after a human approves its rendered poster.

Usage:
    python3 scripts/intel_publish.py publish --id <id> [--date YYYY-MM-DD]
        [--approve] [--push] [--dry-run] [--force]

Human approval gate (binding): `--approve` is required. A finding is published
only after a human has seen the rendered poster and approved it; the daily
Telegram flow passes `--approve` only after the user replies `publish <id>`.
The approval binds the exact poster AND the exact candidate text: the poster
record's `candidate_sha256` must equal sha256(canonical JSON of the analyzed
candidate) or the publisher refuses "analyzed candidate changed since the
poster was rendered; re-render and re-approve".

The publisher refuses (non-zero exit) when:

  * `--approve` is missing,
  * cache/change-intel/posters/<id>.json (the rendered poster record) is missing
    or malformed,
  * poster_png is not a repo-relative path under assets/change-posters/,
  * the poster PNG is missing, is not a valid PNG, its IHDR dimensions do not
    match the record width/height, or its sha256 does not match the recorded
    poster_sha256 (approval is for that exact poster),
  * the analyzed candidate for that id/date is missing, malformed, its slug
    disagrees with the poster record, or its canonical sha256 differs from the
    poster record's candidate_sha256,
  * the post slug is already published (unless `--force`),
  * any allow-listed intel output path (or the data/intel, intel trees) is
    already dirty/untracked before writing (before the write phase; dry-run
    only reports this),
  * another pipeline holds cache/.git-pipeline.lock (refresh.sh, fact_batch.py,
    probe_sweep.py), or
  * with `--push`, the git index already has staged changes.

Writes (unless --dry-run):
    intel/posters/<slug>.png                      copy of the approved poster
    data/intel/posts/<slug>.json                  published post record
Then runs scripts/build_intel_blog.py, scripts/build_llms.py (if present) and
scripts/check_catalog.py. Only after all three pass is the published event
appended to cache/change-intel/decisions.json, and only then (with --push) are
the exact allow-listed files staged (changed ones only), verified as a subset
of the expected list, committed and pushed (HEAD:main, never forced).
If a build/check fails, the new post JSON and poster copy are removed (or any
--force-replaced originals restored), build_intel_blog.py and build_llms.py are
rerun best-effort to revert generated files, no decision is appended, and the
command exits non-zero — so a later refresh auto-commit can never pick up a
half-published record. The whole write/build/commit/push phase holds
cache/.git-pipeline.lock exclusively (non-blocking refusal if busy).
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import shutil
import struct
import subprocess
import sys
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_intel_blog as B  # noqa: E402

CACHE = ROOT / "cache" / "change-intel"
POSTER_RECORDS = CACHE / "posters"
DECISIONS = CACHE / "decisions.json"
POSTS_DIR = ROOT / "data" / "intel" / "posts"
INTEL_POSTERS = ROOT / "intel" / "posters"
GIT_PIPELINE_LOCK = ROOT / "cache" / ".git-pipeline.lock"
POSTER_BASE = ROOT / "assets" / "change-posters"

ID_RE = B.ID_RE
SLUG_RE = B.SLUG_RE
DATE_RE = B.DATE_RE
SHA_RE = B.SHA_RE


class Refuse(Exception):
    """A publish-gate refusal: print the message and exit non-zero."""


def _require(cond, msg):
    if not cond:
        raise Refuse(msg)


def _nonempty_str(v) -> bool:
    return isinstance(v, str) and v.strip() != ""


def _valid_date(s) -> bool:
    if not isinstance(s, str) or not DATE_RE.match(s):
        return False
    try:
        date.fromisoformat(s)
    except ValueError:
        return False
    return True


def _valid_ts(s) -> bool:
    return B.parse_ts(s) is not None


def load_json(path: Path, what: str):
    _require(path.is_file(), f"{what} missing: {path.relative_to(ROOT)}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        raise Refuse(f"{what} is not valid JSON ({path.relative_to(ROOT)}): {e}")


def expected_paths(slug: str) -> list[str]:
    """Exact files a publish may write/stage, in site-relative form."""
    return [
        "data/intel/index.json",
        f"data/intel/posts/{slug}.json",
        "intel/index.html",
        f"intel/{slug}.html",
        "intel/feed.xml",
        f"intel/posters/{slug}.png",
        "llms.txt",
        "llms-full.txt",
        "sitemap.xml",
        "data/catalog.json",
    ]


def guard_paths(slug: str) -> list[str]:
    paths = expected_paths(slug) + ["data/intel", "intel"]
    seen = []
    for p in paths:
        if p not in seen:
            seen.append(p)
    return seen


def candidate_digest(cand) -> str:
    """Canonical candidate digest: sha256 of sorted-key JSON (UTF-8, unescaped)."""
    return hashlib.sha256(
        json.dumps(cand, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def png_dimensions(path: Path):
    """Read PNG IHDR width/height (stdlib only); Refuse on a non-PNG or truncated header."""
    try:
        with path.open("rb") as fh:
            head = fh.read(24)
    except OSError as e:
        raise Refuse(f"cannot read poster PNG {path}: {e}")
    _require(len(head) >= 24 and head[:8] == b"\x89PNG\r\n\x1a\n",
             f"poster PNG is not a valid PNG: {path.name}")
    length = struct.unpack(">I", head[8:12])[0]
    _require(length == 13 and head[12:16] == b"IHDR",
             f"poster PNG missing IHDR header: {path.name}")
    width, height = struct.unpack(">II", head[16:24])
    _require(width > 0 and height > 0,
             f"poster PNG has invalid dimensions {width}x{height}: {path.name}")
    return width, height


def resolve_poster_png(raw) -> Path:
    """Restrict poster_png to a repo-relative path strictly under assets/change-posters/."""
    _require(_nonempty_str(raw), "poster record poster_png must be a non-empty string")
    _require(raw == raw.strip() and "\\" not in raw,
             "poster_png must be a clean repo-relative path under assets/change-posters/")
    rel = Path(raw)
    _require(not rel.is_absolute(),
             f"poster_png must be repo-relative under assets/change-posters/ (got absolute {raw!r})")
    _require(".." not in rel.parts,
             f"poster_png must not contain '..' (got {raw!r})")
    base = POSTER_BASE.resolve()
    full = (ROOT / rel).resolve()
    _require(base in full.parents,
             f"poster_png must be under assets/change-posters/ (got {raw!r})")
    _require(full.is_file(), f"poster PNG missing for record: {raw}")
    return full


def validate_poster_record(record, rec_path: Path, pid: str):
    _require(isinstance(record, dict), "poster record must be a JSON object")
    _require(record.get("schema") == 1, "poster record schema must be 1")
    _require(record.get("id") == pid, f"poster record id {record.get('id')!r} does not match --id {pid!r}")
    _require(_valid_date(record.get("date")), "poster record date must be YYYY-MM-DD")
    slug = record.get("slug")
    _require(isinstance(slug, str) and bool(SLUG_RE.match(slug)),
             "poster record slug must match ^[a-z0-9][a-z0-9-]{0,79}$")
    _require(_nonempty_str(record.get("poster_html")), "poster record poster_html must be a non-empty string")
    _require(_nonempty_str(record.get("poster_png")), "poster record poster_png must be a non-empty string")
    sha = record.get("poster_sha256")
    _require(isinstance(sha, str) and bool(SHA_RE.match(sha)),
             "poster record poster_sha256 must be 64 lowercase hex characters")
    _require(_nonempty_str(record.get("rendered_at")), "poster record rendered_at must be a non-empty string")
    for key in ("width", "height"):
        v = record.get(key)
        _require(isinstance(v, int) and not isinstance(v, bool) and v > 0,
                 f"poster record {key} must be a positive integer")
    png_path = resolve_poster_png(record["poster_png"])
    actual = B.sha256_file(png_path)
    _require(actual == sha,
             f"poster sha256 mismatch: file {actual} != recorded poster_sha256 {sha} "
             "(human approval is for the exact rendered poster)")
    width, height = png_dimensions(png_path)
    _require((width, height) == (record["width"], record["height"]),
             f"poster PNG IHDR dimensions {width}x{height} do not match poster record "
             f"{record['width']}x{record['height']} (human approval is for the exact rendered poster)")
    return png_path, sha


def validate_candidate(cand, slug: str, record):
    _require(isinstance(cand, dict), "analyzed candidate must be an object")
    rec_csha = record.get("candidate_sha256")
    actual_csha = candidate_digest(cand)
    if not (isinstance(rec_csha, str) and SHA_RE.match(rec_csha) and rec_csha == actual_csha):
        detail = ("missing from poster record" if not rec_csha
                  else "poster record candidate_sha256 does not match the analyzed candidate")
        raise Refuse(
            "analyzed candidate changed since the poster was rendered; re-render and re-approve "
            f"({detail}; candidate sha256 {actual_csha})"
        )
    _require(cand.get("slug") == slug,
             f"analyzed candidate slug {cand.get('slug')!r} does not match poster record slug {slug!r}")
    status = cand.get("status")
    _require(status in B.STATUS_LABELS, f"candidate status must be one of {sorted(B.STATUS_LABELS)}")
    _require(_valid_date(cand.get("scan_date")), "candidate scan_date must be YYYY-MM-DD")
    for key in ("title", "headline", "dek"):
        _require(_nonempty_str(cand.get(key)), f"candidate {key} must be a non-empty string")
    return actual_csha


def _norm_bank(bank):
    if not isinstance(bank, dict):
        return bank
    return {
        "id": bank.get("id"),
        "name": bank.get("name"),
        "category": bank.get("category"),
        "apex": bank.get("apex"),
    }


def _norm_evidence(items):
    if not isinstance(items, list):
        return items
    out = []
    for it in items:
        if not isinstance(it, dict):
            out.append(it)
            continue
        ev = {"label": it.get("label"), "text": it.get("text")}
        if it.get("source_url") not in (None, ""):
            ev["source_url"] = it["source_url"]
        out.append(ev)
    return out


def _norm_timeline(items):
    if not isinstance(items, list):
        return items
    out = []
    for it in items:
        if not isinstance(it, dict):
            out.append(it)
            continue
        tl = {"label": it.get("label"), "value": it.get("value")}
        if it.get("note") not in (None, ""):
            tl["note"] = it["note"]
        out.append(tl)
    return out


def _norm_pairs(items, key_name, value_name):
    if not isinstance(items, list):
        return items
    out = []
    for it in items:
        if not isinstance(it, dict):
            out.append(it)
            continue
        out.append({key_name: it.get(key_name), value_name: it.get(value_name)})
    return out


def _norm_sources(items):
    if not isinstance(items, list):
        return items
    out = []
    for it in items:
        if not isinstance(it, dict):
            out.append(it)
            continue
        out.append({"title": it.get("title"), "url": it.get("url")})
    return out


def build_post(record, cand, analyzed, sha: str, now: str):
    slug = record["slug"]
    bank = _norm_bank(cand.get("bank"))
    scan = {"date": cand.get("scan_date")}
    model = analyzed.get("model") if isinstance(analyzed, dict) else None
    if isinstance(model, str) and model.strip():
        scan["model"] = model
    rib = cand.get("ribbon")
    ribbon = {"label": rib.get("label"), "value": rib.get("value")} if isinstance(rib, dict) else rib
    post = {
        "schema": 1,
        "slug": slug,
        "id": record["id"],
        "date": record["date"],
        "title": cand.get("title"),
        "headline": cand.get("headline"),
        "dek": cand.get("dek"),
        "status": cand.get("status"),
        "status_label": B.STATUS_LABELS[cand["status"]],
        "confidence": cand.get("confidence"),
        "published_at": now,
        "bank": bank,
        "evidence": _norm_evidence(cand.get("evidence")),
        "timeline": _norm_timeline(cand.get("timeline")),
        "why_it_matters": cand.get("why_it_matters"),
        "caveats": cand.get("caveats"),
        "tags": _norm_pairs(cand.get("tags"), "key", "value"),
        "ribbon": ribbon,
        "sources": _norm_sources(cand.get("sources")),
        "poster": {
            "png": f"intel/posters/{slug}.png",
            "sha256": sha,
            "width": record["width"],
            "height": record["height"],
        },
        "approval": {
            "poster_approved": True,
            "by": "human",
            "via": "telegram",
            "approved_at": now,
        },
        "scan": scan,
    }
    # Validate everything except the poster file (it is copied only after validation).
    try:
        B.validate_post(post, root=ROOT, check_poster_file=False, expected_slug=slug)
    except ValueError as e:
        raise Refuse(f"built post failed validation: {e}")
    _require(isinstance(post["bank"], dict) and isinstance(post["bank"].get("id"), str)
             and isinstance(post["bank"].get("name"), str),
             "candidate bank.id/name must be strings (may be empty for registry-wide findings)")
    return post


def load_decisions():
    """Load cache/change-intel/decisions.json for append; refuse on a foreign shape."""
    if not DECISIONS.exists():
        return {"schema": 1, "events": []}, False
    try:
        data = json.loads(DECISIONS.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        raise Refuse(f"decisions log is not valid JSON ({DECISIONS.relative_to(ROOT)}): {e}")
    if isinstance(data, list):
        return data, True
    _require(isinstance(data, dict) and isinstance(data.get("events"), list),
             "decisions log must be an object with an events list")
    _require(data.get("schema") in (None, 1), "decisions log schema must be 1")
    return data, False


def write_decisions(data, was_list: bool, event):
    if was_list:
        out = list(data) + [event]
    else:
        out = {"schema": 1, "events": list(data["events"]) + [event]}
    DECISIONS.parent.mkdir(parents=True, exist_ok=True)
    tmp = DECISIONS.with_name(DECISIONS.name + ".tmp")
    tmp.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(DECISIONS)


def run_script(name: str) -> int:
    script = ROOT / "scripts" / name
    if not script.is_file():
        return 0
    print(f"→ python3 scripts/{name}")
    proc = subprocess.run([sys.executable, str(script)], cwd=ROOT)
    return proc.returncode


# ---------------------------------------------------------------- lock

@contextmanager
def git_pipeline_lock():
    """Exclusive, non-blocking lock shared with refresh.sh / fact_batch.py / probe_sweep.py."""
    GIT_PIPELINE_LOCK.parent.mkdir(parents=True, exist_ok=True)
    fh = open(GIT_PIPELINE_LOCK, "a+", encoding="utf-8")
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        raise Refuse(
            "another git-writing pipeline holds cache/.git-pipeline.lock "
            "(refresh.sh / fact_batch.py / probe_sweep.py); retry once it finishes"
        )
    try:
        yield
    finally:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        finally:
            fh.close()


# ---------------------------------------------------------------- git

def git(args):
    return subprocess.run(["git"] + args, cwd=ROOT, capture_output=True, text=True)


def staged_names():
    proc = git(["diff", "--cached", "--name-only"])
    _require(proc.returncode == 0, f"git diff --cached failed: {proc.stderr.strip()}")
    return [line for line in proc.stdout.splitlines() if line.strip()]


def check_git_preconditions():
    proc = git(["rev-parse", "--is-inside-work-tree"])
    _require(proc.returncode == 0 and proc.stdout.strip() == "true",
             "not inside a git work tree; cannot --push")
    before = staged_names()
    _require(not before,
             "index already has staged changes; refusing to mix them into the intel commit:\n  "
             + "\n  ".join(before))


def dirty_lines(paths):
    """`git status --porcelain` lines for the given paths, or None when git is unavailable."""
    proc = git(["rev-parse", "--is-inside-work-tree"])
    if proc.returncode != 0 or proc.stdout.strip() != "true":
        return None
    proc = git(["status", "--porcelain", "--"] + paths)
    if proc.returncode != 0:
        return None
    return [line for line in proc.stdout.splitlines() if line.strip()]


def dirty_guard(paths):
    """Refuse before writing anything if allow-listed paths are already dirty/untracked."""
    proc = git(["rev-parse", "--is-inside-work-tree"])
    _require(proc.returncode == 0 and proc.stdout.strip() == "true",
             "not inside a git work tree; cannot verify the allow-listed paths are clean")
    proc = git(["status", "--porcelain", "--"] + paths)
    _require(proc.returncode == 0, f"git status failed: {proc.stderr.strip()}")
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    _require(not lines,
             "allow-listed paths are already dirty/untracked; commit or stash them before "
             "publishing:\n  " + "\n  ".join(lines))


def stage_and_commit(message: str, push: bool, slug: str):
    expected = expected_paths(slug)
    allowed = set(expected)
    changed = []
    for rel in expected:
        if not (ROOT / rel).exists():
            continue
        proc = git(["status", "--porcelain", "--", rel])
        if proc.returncode != 0:
            print(f"intel_publish: ERROR: git status failed for {rel}: {proc.stderr.strip()}", file=sys.stderr)
            return 1
        if proc.stdout.strip():
            changed.append(rel)
    if not changed:
        print("intel_publish: ERROR: nothing staged to commit (no allow-listed file changed)", file=sys.stderr)
        return 1
    proc = git(["add", "--"] + changed)
    if proc.returncode != 0:
        print(f"intel_publish: ERROR: git add failed: {proc.stderr.strip()}", file=sys.stderr)
        return 1
    staged = staged_names()
    if not staged:
        print("intel_publish: ERROR: nothing staged to commit", file=sys.stderr)
        return 1
    unexpected = [p for p in staged if p not in allowed]
    if unexpected:
        print(
            "intel_publish: REFUSED: staged paths outside the exact intel allow-list:\n  "
            + "\n  ".join(unexpected),
            file=sys.stderr,
        )
        return 1
    required = [
        f"data/intel/posts/{slug}.json",
        f"intel/{slug}.html",
        f"intel/posters/{slug}.png",
    ]
    missing = [p for p in required if p not in staged]
    if missing:
        print(
            "intel_publish: REFUSED: expected publish outputs were not staged:\n  "
            + "\n  ".join(missing),
            file=sys.stderr,
        )
        return 1
    proc = git([
        "-c", "user.name=Zo bot", "-c", "user.email=cashlessconsumer@zo.computer",
        "commit", "-q", "-m", message,
    ])
    if proc.returncode != 0:
        print(f"intel_publish: ERROR: git commit failed: {proc.stderr.strip()}", file=sys.stderr)
        return 1
    sha = git(["rev-parse", "--short", "HEAD"])
    short = sha.stdout.strip() if sha.returncode == 0 else "?"
    print(f"git: committed {short} — {message} (staged: {', '.join(staged)})")
    if push:
        proc = git(["push", "origin", "HEAD:main"])
        if proc.returncode != 0:
            print(
                "intel_publish: ERROR: git push origin HEAD:main failed (no force used; commit is local):\n  "
                + (proc.stderr.strip() or proc.stdout.strip())
                + "\n  hint: git fetch origin main && git rebase origin/main, then git push origin HEAD:main "
                  "(never force-push).",
                file=sys.stderr,
            )
            return 1
        print(f"git: pushed {short} to origin/main")
    return 0


# ---------------------------------------------------------------- rollback

def _rollback_files(post_path: Path, png_dest: Path, backups: dict):
    problems = []
    for path in (post_path, png_dest):
        prev = backups.get(path)
        try:
            if prev is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(prev)
            elif path.exists():
                path.unlink()
        except OSError as e:  # noqa: PERF203
            problems.append(f"{path.relative_to(ROOT)}: {e}")
    return problems


def _rebuild_after_rollback():
    results = []
    for name in ("build_intel_blog.py", "build_llms.py"):
        script = ROOT / "scripts" / name
        if not script.is_file():
            continue
        print(f"→ rollback rebuild: python3 scripts/{name}")
        proc = subprocess.run([sys.executable, str(script)], cwd=ROOT)
        results.append(f"{name}: {'ok' if proc.returncode == 0 else f'failed ({proc.returncode})'}")
    return results


# ---------------------------------------------------------------- publish

def cmd_publish(args) -> int:
    pid = args.id
    _require(isinstance(pid, str) and bool(ID_RE.match(pid)),
             f"--id must match ^[A-Za-z0-9][A-Za-z0-9._-]{{0,79}}$ (got {pid!r})")
    _require(args.approve,
             "human poster approval is required: pass --approve only after a human approved the "
             "rendered poster (the daily Telegram flow passes it after the user replies `publish <id>`)")

    rec_path = POSTER_RECORDS / f"{pid}.json"
    record = load_json(rec_path, "rendered poster record")
    png_path, sha = validate_poster_record(record, rec_path, pid)
    slug = record["slug"]

    rec_date = record["date"]
    if args.date is not None:
        _require(_valid_date(args.date), "--date must be YYYY-MM-DD")
        _require(args.date == rec_date,
                 f"--date {args.date} does not match poster record date {rec_date}")
    run_date = rec_date

    analyzed_path = CACHE / run_date / "analyzed.json"
    analyzed = load_json(analyzed_path, "analyzed candidates file")
    _require(isinstance(analyzed, dict), "analyzed.json must be a JSON object")
    _require(analyzed.get("date") == run_date,
             f"analyzed.json date {analyzed.get('date')!r} does not match {run_date!r}")
    cands = analyzed.get("candidates")
    _require(isinstance(cands, list), "analyzed.json candidates must be a list")
    matches = [c for c in cands if isinstance(c, dict) and c.get("id") == pid]
    _require(len(matches) == 1,
             f"expected exactly one analyzed candidate with id {pid!r} in "
             f"{analyzed_path.relative_to(ROOT)}, found {len(matches)}")
    cand = matches[0]
    cand_sha = validate_candidate(cand, slug, record)

    post_path = POSTS_DIR / f"{slug}.json"
    png_dest = INTEL_POSTERS / f"{slug}.png"
    if post_path.exists() and not args.force:
        raise Refuse(f"post already exists: {post_path.relative_to(ROOT)} (pass --force to replace)")
    if png_dest.exists() and not post_path.exists() and not args.force:
        existing = B.sha256_file(png_dest)
        if existing != sha:
            raise Refuse(
                f"poster copy already exists with different bytes: {png_dest.relative_to(ROOT)} "
                "(pass --force to replace)"
            )

    decisions_data, decisions_is_list = load_decisions()

    expected = expected_paths(slug)
    guards = guard_paths(slug)

    if args.dry_run:
        now_preview = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        post = build_post(record, cand, analyzed, sha, now_preview)
        message_preview = f"intel: {slug} — {post['headline']}"
        print("intel_publish: dry-run — approval gate passed (--approve), poster record + sha256 + PNG dimensions + candidate_sha256 verified")
        print(f"  id:               {pid}")
        print(f"  slug:             {slug}")
        print(f"  date:             {run_date}")
        print(f"  poster:           {record['poster_png']} (sha256 {sha}, {record['width']}x{record['height']} ok)")
        print(f"  candidate_sha256: {cand_sha}")
        print(f"  would copy → {png_dest.relative_to(ROOT)}")
        print(f"  would write → {post_path.relative_to(ROOT)}")
        print(f"  would append decision to {DECISIONS.relative_to(ROOT)} after builds/checks: "
              f'{{"at":"{now_preview}","id":"{pid}","slug":"{slug}","action":"published",'
              f'"poster_sha256":"{sha}","candidate_sha256":"{cand_sha}"}}')
        print("  would run → scripts/build_intel_blog.py, scripts/build_llms.py, scripts/check_catalog.py")
        dirty = dirty_lines(guards)
        if dirty:
            print("  note: allow-listed paths are currently dirty/untracked (a real publish would refuse):")
            for line in dirty:
                print(f"    {line}")
        if args.push:
            print(f"  would stage changed files among {', '.join(expected)}; commit \"{message_preview}\"; push origin HEAD:main")
        else:
            print("  would leave changes uncommitted (no --push)")
        print("intel_publish: dry-run — no files written, no build run, no git actions")
        return 0

    with git_pipeline_lock():
        if args.push:
            check_git_preconditions()
        dirty_guard(guards)

        now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        post = build_post(record, cand, analyzed, sha, now)
        post_text = json.dumps(post, indent=1, ensure_ascii=False) + "\n"
        event = {
            "at": now,
            "id": pid,
            "slug": slug,
            "action": "published",
            "poster_sha256": sha,
            "candidate_sha256": cand_sha,
        }
        message = f"intel: {slug} — {post['headline']}"

        backups = {p: (p.read_bytes() if p.exists() else None) for p in (post_path, png_dest)}
        stage_error = None
        try:
            png_dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(png_path, png_dest)
            if B.sha256_file(png_dest) != sha:
                raise Refuse(f"poster copy sha256 mismatch after copy: {png_dest.relative_to(ROOT)}")
            POSTS_DIR.mkdir(parents=True, exist_ok=True)
            post_path.write_text(post_text, encoding="utf-8")
            for script in ("build_intel_blog.py", "build_llms.py", "check_catalog.py"):
                rc = run_script(script)
                if rc != 0:
                    raise RuntimeError(f"scripts/{script} failed (exit {rc})")
            write_decisions(decisions_data, decisions_is_list, event)
        except BaseException as exc:  # noqa: BLE001
            problems = _rollback_files(post_path, png_dest, backups)
            rebuild = _rebuild_after_rollback()
            what = str(exc) if not isinstance(exc, KeyError) else f"missing field {exc}"
            print(
                f"intel_publish: ERROR: publish failed: {what}",
                file=sys.stderr,
            )
            print(
                "intel_publish: rolled back post JSON + poster copy "
                + ("(restored previous --force copies)" if any(v is not None for v in backups.values()) else "(removed newly written files)")
                + (f"; rollback warnings: {'; '.join(problems)}" if problems else "")
                + f"; rebuild: {', '.join(rebuild) if rebuild else 'none'}",
                file=sys.stderr,
            )
            print(
                "intel_publish: decision NOT appended; nothing committed. "
                "The refresh auto-commit cannot pick up a half-record.",
                file=sys.stderr,
            )
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            return 1

        print(f"intel_publish: wrote {png_dest.relative_to(ROOT)}, {post_path.relative_to(ROOT)}; "
              f"builds + catalog check passed; decision appended to {DECISIONS.relative_to(ROOT)}")

        if not args.push:
            print(
                "intel_publish: changes left uncommitted (no --push). Next: review `git status`, then\n"
                f'  git add {" ".join(p for p in expected if (ROOT / p).exists())} && '
                f'git -c user.name="Zo bot" -c user.email="cashlessconsumer@zo.computer" '
                f'commit -m "{message}" && git push origin HEAD:main'
            )
            return 0

        return stage_and_commit(message, push=True, slug=slug)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="intel_publish.py",
        description="Publish one change-intel finding only after a human approves its rendered poster.",
    )
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("publish", help="publish an approved intel finding")
    p.add_argument("--id", required=True, help="poster record id (cache/change-intel/posters/<id>.json)")
    p.add_argument("--date", help="YYYY-MM-DD of the analyzed candidates (must match the poster record date)")
    p.add_argument("--approve", action="store_true",
                   help="explicit human approval of the rendered poster (required; only after the user replies `publish <id>`)")
    p.add_argument("--push", action="store_true",
                   help="commit only the exact allow-listed files and push origin HEAD:main (never forced)")
    p.add_argument("--dry-run", action="store_true",
                   help="validate the approval gate and print planned changes; writes nothing, runs no git actions")
    p.add_argument("--force", action="store_true",
                   help="replace an already published post for this slug")
    p.set_defaults(func=cmd_publish)
    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except Refuse as e:
        print(f"intel_publish: REFUSED: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001
        print(f"intel_publish: ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
