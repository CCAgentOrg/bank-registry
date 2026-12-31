#!/usr/bin/env python3
"""Render a 1080x1350 change-intel poster from an analyzed.json candidate.

Preview-only: writes the filled poster HTML, its PNG render and a poster
record. It never touches git, blog/intel files or data/.

Usage:
  python3 scripts/change_poster.py render --id <id> [--date YYYY-MM-DD]
                                          [--analyzed /path/to/analyzed.json]
"""

import argparse
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

REPO_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = REPO_ROOT / "cache" / "change-intel"
POSTERS_DIR = REPO_ROOT / "assets" / "change-posters"
TEMPLATE_PATH = REPO_ROOT / "assets" / "change-poster-template" / "index.html"

WIDTH, HEIGHT = 1080, 1350
RENDER_TIMEOUT = 180
MIN_PNG_BYTES = 10_000

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
# Same canonical slug rule as intel_agent.py / intel_publish.py (lowercase, hyphenated, <= 60).
CANONICAL_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")
PLACEHOLDER_RE = re.compile(r"\{\{([A-Z0-9_]+)\}\}")

# analyzed.json status -> (stamp CSS class, stamp text)
STAMPS = {
    "verified": ("s-verified", "VERIFIED"),
    "corroborated": ("s-corroborated", "CORROBORATED"),
    "unverified-claim": ("s-unverified", "UNVERIFIED"),
}


def die(message):
    print(f"error: {message}", file=sys.stderr)
    sys.exit(1)


# --------------------------------------------------------------------------
# text helpers
# --------------------------------------------------------------------------

def clean(value):
    if value is None:
        return ""
    return " ".join(str(value).split())


def as_text(value):
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return " · ".join(clean(v) for v in value if clean(v))
    if isinstance(value, dict):
        return " · ".join(clean(v) for v in value.values() if clean(v))
    return clean(value)


def clip(value, limit):
    """Collapse whitespace and cut to at most `limit` characters at a word boundary."""
    text = clean(value)
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rstrip()
    space = cut.rfind(" ")
    if space >= int(limit * 0.6):
        cut = cut[:space].rstrip()
    cut = cut.rstrip(" ,;:.!?-/–—")
    if not cut:
        cut = text[: limit - 1].rstrip()
    return cut + "…"


def esc(value):
    return html.escape(str(value), quote=True)


def strip_host(url):
    try:
        host = urlsplit(str(url)).hostname or ""
    except ValueError:
        return ""
    host = host.lower()
    return host[4:] if host.startswith("www.") else host


# --------------------------------------------------------------------------
# input resolution
# --------------------------------------------------------------------------

def resolve_analyzed(date, analyzed):
    if analyzed:
        path = Path(analyzed).expanduser().resolve()
        if not path.is_file():
            die(f"--analyzed file not found: {path}")
        return path

    if date:
        if not DATE_RE.match(date):
            die(f"--date must be YYYY-MM-DD, got {date!r}")
        path = CACHE_DIR / date / "analyzed.json"
        if not path.is_file():
            die(f"no analyzed.json for {date}: {path}")
        return path

    if not CACHE_DIR.is_dir():
        die(f"no change-intel cache directory: {CACHE_DIR}")
    dates = sorted(
        d.name
        for d in CACHE_DIR.iterdir()
        if d.is_dir() and DATE_RE.match(d.name) and (d / "analyzed.json").is_file()
    )
    if not dates:
        hint = "pass --analyzed <path> for a fixture outside cache/change-intel"
        die(f"no cache/change-intel/<YYYY-MM-DD>/analyzed.json found under {CACHE_DIR} ({hint})")
    return CACHE_DIR / dates[-1] / "analyzed.json"


def resolve_date(date_arg, data, analyzed_path):
    if date_arg:
        if not DATE_RE.match(date_arg):
            die(f"--date must be YYYY-MM-DD, got {date_arg!r}")
        return date_arg
    from_json = clean(data.get("date"))
    if DATE_RE.match(from_json):
        return from_json
    parent = analyzed_path.parent.name
    if DATE_RE.match(parent):
        return parent
    die("cannot determine poster date: pass --date YYYY-MM-DD or set 'date' in analyzed.json")


def load_analyzed(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        die(f"cannot read {path}: {exc}")
    except json.JSONDecodeError as exc:
        die(f"{path} is not valid JSON: {exc}")
    if not isinstance(data, dict):
        die(f"{path}: top-level JSON must be an object")
    if data.get("schema") != 1:
        die(f"{path}: unsupported schema {data.get('schema')!r} (expected 1)")
    if not isinstance(data.get("candidates"), list):
        die(f"{path}: missing 'candidates' list")
    return data


def find_candidate(data, candidate_id):
    for candidate in data["candidates"]:
        if isinstance(candidate, dict) and candidate.get("id") == candidate_id:
            return candidate
    known = ", ".join(str(c.get("id")) for c in data["candidates"] if isinstance(c, dict)) or "none"
    die(f"candidate id {candidate_id!r} not found in analyzed.json (available: {known})")


def candidate_digest(candidate):
    """Canonical candidate digest shared with intel_publish.py: sha256 of sorted-key JSON (UTF-8, unescaped)."""
    return hashlib.sha256(
        json.dumps(candidate, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def canonical_slug(candidate, candidate_id):
    """Require the candidate slug to already be canonical (intel_agent.py canonicalises it).

    Never rewrites the slug: the poster record slug must equal the analyzed
    candidate's slug, which the publisher verifies.
    """
    raw = candidate.get("slug")
    if not isinstance(raw, str) or not raw:
        die(
            f"candidate {candidate_id!r} has no slug; re-run analyze so intel_agent.py writes a "
            "canonical slug (^[a-z0-9][a-z0-9-]{0,59}$) into analyzed.json"
        )
    if not CANONICAL_SLUG_RE.match(raw):
        die(
            f"candidate {candidate_id!r} slug {raw!r} is not canonical; it must match "
            "^[a-z0-9][a-z0-9-]{0,59}$ — re-run analyze/canonicalise the slug with intel_agent.py "
            "(change_poster.py does not rewrite candidate slugs)"
        )
    return raw


# --------------------------------------------------------------------------
# template values
# --------------------------------------------------------------------------

def build_evidence_block(candidate):
    evidence = candidate.get("evidence")
    if not isinstance(evidence, list):
        return ""
    rows = []
    for item in evidence:
        if not isinstance(item, dict):
            continue
        label = clip(as_text(item.get("label")), 58)
        text = clip(as_text(item.get("text")), 170)
        if not label and not text:
            continue
        if not label:
            label = "Evidence"
        rows.append(
            '    <div class="row">\n'
            '      <div class="tick"></div>\n'
            '      <div class="ev">\n'
            f'        <div class="ev-label mono" data-layout-allow-overflow>{esc(label)}</div>\n'
            f'        <div class="ev-sub" data-layout-allow-overflow>{esc(text)}</div>\n'
            '      </div>\n'
            '    </div>\n'
        )
        if len(rows) == 4:
            break
    if not rows:
        return ""
    return '    <div class="card">\n' + "".join(rows) + '    </div>\n'


def build_timeline_block(candidate):
    timeline = candidate.get("timeline")
    if not isinstance(timeline, list):
        return ""
    items = []
    for item in timeline:
        if not isinstance(item, dict):
            continue
        if not any(as_text(item.get(k)) for k in ("label", "value", "note")):
            continue
        items.append(item)
        if len(items) == 3:
            break
    if not items:
        return ""

    count = len(items)
    value_limit = {1: 44, 2: 26, 3: 17}.get(count, 17)
    label_limit = {1: 40, 2: 26, 3: 22}.get(count, 22)
    note_limit = {1: 120, 2: 96, 3: 72}.get(count, 72)

    boxes = []
    for item in items:
        k = clip(as_text(item.get("label")), label_limit)
        v = clip(as_text(item.get("value")), value_limit)
        note = clip(as_text(item.get("note")), note_limit)
        inner = []
        if k:
            inner.append(f'        <div class="k" data-layout-allow-overflow>{esc(k)}</div>\n')
        if v:
            inner.append(f'        <div class="v" data-layout-allow-overflow>{esc(v)}</div>\n')
        if note:
            inner.append(f'        <div class="n" data-layout-allow-overflow>{esc(note)}</div>\n')
        boxes.append('      <div class="tlbox">\n' + "".join(inner) + '      </div>\n')
    return '    <div class="tl">\n' + "".join(boxes) + '    </div>\n'


def build_why_block(candidate):
    why = clip(as_text(candidate.get("why_it_matters")), 200)
    if not why:
        return ""
    return f'    <div class="why" data-layout-allow-overflow><span class="why-k">Why it matters</span> {esc(why)}</div>\n'


def build_caveats_block(candidate):
    caveats = clip(as_text(candidate.get("caveats")), 150)
    if not caveats:
        return ""
    return f'    <div class="cav" data-layout-allow-overflow><span class="cav-k">Caveat</span> {esc(caveats)}</div>\n'


def build_tags_block(candidate):
    tags = candidate.get("tags")
    if not isinstance(tags, list):
        return ""
    rows = []
    for tag in tags:
        if not isinstance(tag, dict):
            key = clip(as_text(tag), 16)
            value = ""
        else:
            key = clip(as_text(tag.get("key")), 16)
            value = clip(as_text(tag.get("value")), 74)
        if not key and not value:
            continue
        key_html = f'<span class="tk" data-layout-allow-overflow>{esc(key)}</span>' if key else ""
        rows.append(f'      <div class="trow">{key_html}<span class="tv" data-layout-allow-overflow>{esc(value)}</span></div>\n')
        if len(rows) == 4:
            break
    if not rows:
        return ""
    return (
        '    <div class="tags">\n'
        '      <div class="k">Tagged</div>\n'
        + "".join(rows)
        + '    </div>\n'
    )


def build_ribbon_block(candidate):
    ribbon = candidate.get("ribbon")
    if not isinstance(ribbon, dict):
        return ""
    label = clip(as_text(ribbon.get("label")), 32)
    value = clip(as_text(ribbon.get("value")), 40)
    if not label and not value:
        return ""
    inner = []
    if label:
        inner.append(f'      <div class="rl" data-layout-allow-overflow>{esc(label)}</div>\n')
    if value:
        inner.append(f'      <div class="ru" data-layout-allow-overflow>{esc(value)}</div>\n')
    return '    <div class="ribbon">\n' + "".join(inner) + '    </div>\n'


def build_footer_sources(candidate, date):
    sources = candidate.get("sources")
    sources = sources if isinstance(sources, list) else []
    hosts = []
    count = 0
    for source in sources:
        if isinstance(source, dict):
            if not any(as_text(source.get(k)) for k in ("title", "url")):
                continue
            count += 1
            host = strip_host(source.get("url"))
        elif isinstance(source, str):
            if not clean(source):
                continue
            count += 1
            host = strip_host(source)
        else:
            continue
        if host and host not in hosts:
            hosts.append(host)

    bits = [f"<b>Sources:</b> {count}" if count else "<b>Sources:</b> none listed"]
    if hosts:
        shown = hosts[:2]
        host_text = ", ".join(shown)
        if len(hosts) > 2:
            host_text += f" +{len(hosts) - 2} more"
        bits.append(esc(clip(host_text, 44)))
    scan = clip(as_text(candidate.get("scan_date")) or date, 24)
    if scan:
        bits.append(esc(clip("scan " + scan, 30)))
    return " · ".join(bits)


def build_values(candidate, date):
    status = clean(candidate.get("status"))
    stamp_class, stamp_text = STAMPS.get(
        status, ("s-unverified", clip(status, 24).upper() or "UNVERIFIED")
    )

    headline = clip(as_text(candidate.get("headline")) or as_text(candidate.get("title")), 140)
    if not headline:
        headline = "Untitled intel item"
    h1_class = "long" if len(headline) > 96 else ""

    bank = candidate.get("bank") if isinstance(candidate.get("bank"), dict) else {}
    name = clip(as_text(bank.get("name")), 56)
    apex = clip(as_text(bank.get("apex")), 32)
    category = clip(as_text(bank.get("category")), 34)
    bank_parts = []
    if name:
        bank_parts.append(f"<b>{esc(name)}</b>")
    tail = [esc(part) for part in (apex, category) if part]
    if tail:
        bank_parts.append(" · ".join(tail))
    if bank_parts:
        bank_html = " · ".join(bank_parts)
    elif apex:
        bank_html = f"Unmapped apex · {esc(apex)}"
    else:
        bank_html = esc("Registry-wide · .bank.in estate")

    return {
        "STAMP_CLASS": stamp_class,
        "STAMP_TEXT": esc(stamp_text),
        "H1_CLASS": h1_class,
        "HEADLINE": esc(headline),
        "BANK_HTML": bank_html,
        "EVIDENCE_BLOCK": build_evidence_block(candidate),
        "TIMELINE_BLOCK": build_timeline_block(candidate),
        "WHY_BLOCK": build_why_block(candidate),
        "CAVEATS_BLOCK": build_caveats_block(candidate),
        "TAGS_BLOCK": build_tags_block(candidate),
        "RIBBON_BLOCK": build_ribbon_block(candidate),
        "FOOTER_SOURCES": build_footer_sources(candidate, date),
    }


def fill_template(template, values):
    used = set()

    def replace(match):
        key = match.group(1)
        if key not in values:
            die(f"template placeholder {{{{{key}}}}} has no value in change_poster.py")
        used.add(key)
        return values[key]

    filled = PLACEHOLDER_RE.sub(replace, template)
    unused = sorted(set(values) - used)
    if unused:
        die(f"template is missing placeholder(s): {', '.join(unused)}")
    return filled


# --------------------------------------------------------------------------
# render via hyperframes snapshot
# --------------------------------------------------------------------------

def render_with_snapshot(project_dir, renders_dir, png_path, html_rel):
    cmd = [
        "npx", "--no-install", "hyperframes", "snapshot", str(project_dir),
        "--out", str(renders_dir),
        "--frames", "1",
        "--at", "0",
        "--no-end",
        "--json",
    ]
    env = dict(os.environ)
    env.setdefault("NO_COLOR", "1")
    started = time.monotonic()
    try:
        proc = subprocess.run(
            cmd, cwd=str(REPO_ROOT), env=env,
            capture_output=True, text=True, timeout=RENDER_TIMEOUT,
        )
    except FileNotFoundError:
        die("npx not found on PATH; Node.js 22+ with the hyperframes package cached is needed to render the poster")
    except subprocess.TimeoutExpired:
        die(
            f"hyperframes snapshot timed out after {RENDER_TIMEOUT}s "
            f"(poster HTML is at {html_rel}; command: {' '.join(cmd)})"
        )
    elapsed = time.monotonic() - started
    if proc.returncode != 0:
        tail = "\n".join(((proc.stderr or "") + "\n" + (proc.stdout or "")).strip().splitlines()[-12:])
        die(
            f"hyperframes snapshot failed (exit {proc.returncode}) after {elapsed:.1f}s; "
            f"poster HTML is at {html_rel}\n{tail}"
        )

    frames = sorted(p for p in renders_dir.rglob("*.png") if p.is_file())
    if not frames:
        tail = "\n".join((proc.stdout or proc.stderr or "").strip().splitlines()[-8:])
        die(f"hyperframes snapshot produced no PNG in {renders_dir}\n{tail}")

    preferred = renders_dir / "frame-00-at-0s.png"
    chosen = preferred if preferred.is_file() else frames[0]
    if chosen.resolve() != png_path.resolve():
        os.replace(chosen, png_path)

    # keep only renders/poster.png from this run
    for leftover in list(renders_dir.iterdir()):
        if leftover.is_file() and leftover.name != "poster.png" and leftover.suffix.lower() in (
            ".png", ".jpg", ".jpeg", ".json",
        ):
            try:
                leftover.unlink()
            except OSError:
                pass


def verify_png(png_path):
    if not png_path.is_file():
        die(f"render finished without producing {png_path}")
    blob = png_path.read_bytes()
    if len(blob) < 24 or blob[:8] != b"\x89PNG\r\n\x1a\n":
        die(f"{png_path} is not a PNG file ({len(blob)} bytes)")
    if blob[12:16] != b"IHDR":
        die(f"{png_path} has no PNG IHDR header")
    width = int.from_bytes(blob[16:20], "big")
    height = int.from_bytes(blob[20:24], "big")
    if (width, height) != (WIDTH, HEIGHT):
        die(f"{png_path} is {width}x{height}, expected {WIDTH}x{HEIGHT}")
    if len(blob) < MIN_PNG_BYTES:
        die(f"{png_path} is suspiciously small ({len(blob)} bytes < {MIN_PNG_BYTES})")
    return width, height, len(blob), hashlib.sha256(blob).hexdigest()


def write_record(candidate_id, record):
    record_dir = CACHE_DIR / "posters"
    record_dir.mkdir(parents=True, exist_ok=True)
    target = record_dir / f"{candidate_id}.json"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{candidate_id}.", suffix=".tmp", dir=str(record_dir))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return target


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------

def cmd_render(args):
    if not ID_RE.match(args.id):
        die(f"unsafe candidate id {args.id!r}: use letters, digits, '.', '_' or '-' only")

    analyzed_path = resolve_analyzed(args.date, args.analyzed)
    data = load_analyzed(analyzed_path)
    date = resolve_date(args.date, data, analyzed_path)
    candidate = find_candidate(data, args.id)
    slug = canonical_slug(candidate, args.id)

    if not TEMPLATE_PATH.is_file():
        die(f"poster template missing: {TEMPLATE_PATH}")
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    filled = fill_template(template, build_values(candidate, date))

    out_dir = POSTERS_DIR / f"{date}-{slug}"
    renders_dir = out_dir / "renders"
    if renders_dir.exists():
        shutil.rmtree(renders_dir)
    renders_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / "index.html"
    html_path.write_text(filled, encoding="utf-8")
    html_rel = html_path.relative_to(REPO_ROOT).as_posix()

    png_path = renders_dir / "poster.png"
    render_with_snapshot(out_dir, renders_dir, png_path, html_rel)
    width, height, size_bytes, sha256 = verify_png(png_path)

    rel_html = html_path.relative_to(REPO_ROOT).as_posix()
    rel_png = png_path.relative_to(REPO_ROOT).as_posix()
    record = {
        "schema": 1,
        "id": args.id,
        "date": date,
        "slug": slug,
        "poster_html": rel_html,
        "poster_png": rel_png,
        "poster_sha256": sha256,
        "candidate_sha256": candidate_digest(candidate),
        "rendered_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "width": width,
        "height": height,
    }
    record_path = write_record(args.id, record)

    print(f"poster_html: {rel_html}")
    print(f"poster_png: {rel_png}")
    print(f"poster_record: {record_path.relative_to(REPO_ROOT).as_posix()}")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Render a 1080x1350 change-intel poster (preview only, never publishes or commits)."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    render = sub.add_parser("render", help="render one candidate poster to PNG")
    render.add_argument("--id", required=True, help="candidate id in analyzed.json")
    render.add_argument("--date", help="YYYY-MM-DD cache date (default: latest analyzed.json)")
    render.add_argument("--analyzed", help="override analyzed.json path (fixtures/testing)")
    render.set_defaults(func=cmd_render)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
