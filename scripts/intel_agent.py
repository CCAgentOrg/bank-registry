#!/usr/bin/env python3
"""Run the change-intel analyst over one day's change-intel packet.

Reads cache/change-intel/<date>/intel.json (written by scripts/change_intel.py
collect), asks the OpenCode agent `change-intel` to investigate the top
candidates against agents/change-intel.md, validates and normalizes its JSON to
a strict schema, and writes:

    cache/change-intel/<date>/analyzed.json   strict, poster-ready candidates
    cache/change-intel/<date>/notify.md       concise Telegram-ready summary

The default backend is `opencode run --agent change-intel --format default
--model jarvislabs/deepseek-v4.1-flash-1214`; override with --model or
--agent-cmd ({model} and {agent} are substituted). When the agent fails, times
out, or returns unusable JSON, deterministic fallback candidates are derived
from the top input candidates (status unverified-claim, confidence medium).
--no-fallback skips the model call and writes those fallback candidates
directly.

Nothing is published and nothing is written outside cache/.

Usage:
    python3 scripts/intel_agent.py analyze [--date YYYY-MM-DD]
        [--model jarvislabs/deepseek-v4.1-flash-1214] [--timeout 900] [--no-fallback]
"""
from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "cache" / "change-intel"
AGENT = "change-intel"
DEFAULT_MODEL = "jarvislabs/deepseek-v4.1-flash-1214"
DEFAULT_CMD = "opencode run --agent change-intel --format default --model {model}"

ALLOWED_STATUS = ("verified", "corroborated", "unverified-claim")
ALLOWED_CONFIDENCE = ("high", "medium", "low")
STATUS_ALIASES = {
    "verified": "verified",
    "corroborated": "corroborated",
    "unverified-claim": "unverified-claim",
    "unverified": "unverified-claim",
    "claim-unverified": "unverified-claim",
    "under-verification": "unverified-claim",
    "reported": "unverified-claim",
}
SLUG_MAX = 60
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class AgentError(RuntimeError):
    pass


# ----------------------------------------------------------------------- utils

def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_date(value: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise SystemExit(f"invalid --date {value!r}: expected YYYY-MM-DD")


def load_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json_atomic(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def clean(value, limit: int) -> str:
    if value is None or isinstance(value, (dict, list, bool)):
        return ""
    text = re.sub(r"\s+", " ", str(value)).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit + 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return (cut or text[:limit]).rstrip()


def clip(text, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(text if text is not None else "")).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit + 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return cut or text[:limit]


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    return re.sub(r"-+", "-", s)


def canonical_slug(text) -> str:
    """Canonical slug shared with the publisher: lowercase, non-alnum -> hyphen,
    collapsed, trimmed, <= 60 chars, starting alphanumeric. "" when nothing is left."""
    if not isinstance(text, str):
        return ""
    s = slugify(text)[:SLUG_MAX].strip("-")
    return s if SLUG_RE.match(s) else ""


def unique_slug(base: str, used: set) -> str:
    """Return base (or base-2, base-3, ... within 60 chars) not already in used."""
    base = canonical_slug(base) or "item"
    if base not in used:
        return base
    n = 2
    while True:
        suffix = f"-{n}"
        cand = base[: SLUG_MAX - len(suffix)].rstrip("-") + suffix
        if cand not in used and SLUG_RE.match(cand):
            return cand
        n += 1


def valid_url(url: str) -> bool:
    if not isinstance(url, str):
        return False
    url = url.strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        return False
    if any(ch.isspace() for ch in url) or len(url) > 500:
        return False
    try:
        rest = url.split("://", 1)[1]
    except IndexError:
        return False
    host = rest.split("/", 1)[0].split("?", 1)[0]
    return bool(host) and "." in host and not host.startswith(".")


def append_caveat(caveats: str, note: str) -> str:
    caveats = caveats.strip()
    if not caveats:
        return note
    if note.lower() in caveats.lower():
        return caveats
    return clip(caveats + " " + note, 600)


# ------------------------------------------------------------------- normalize

def normalize_sources(raw) -> list:
    out, seen = [], set()
    if not isinstance(raw, list):
        return out
    for item in raw:
        if not isinstance(item, dict):
            continue
        url = clean(item.get("url"), 500)
        if not valid_url(url) or url in seen:
            continue
        seen.add(url)
        title = clean(item.get("title"), 160)
        if not title:
            title = url.split("://", 1)[1].split("/", 1)[0]
        out.append({"title": title, "url": url})
        if len(out) >= 8:
            break
    return out


def normalize_candidate(raw, inputs: dict, run_date: str):
    """Return (candidate, "") or (None, reason)."""
    if not isinstance(raw, dict):
        return None, "not-an-object"
    cid = clean(raw.get("id"), 80)
    if cid not in inputs:
        return None, f"unknown-id:{cid or '?'}"
    src = inputs[cid]

    # --- status / confidence / sources coherence
    status = STATUS_ALIASES.get(clean(raw.get("status"), 40).lower(), "unverified-claim")
    conf = clean(raw.get("confidence"), 20).lower()
    if conf not in ALLOWED_CONFIDENCE:
        conf = "medium"
    caveats = clean(raw.get("caveats"), 420)
    sources = normalize_sources(raw.get("sources"))

    if status == "verified" and len(sources) < 1:
        status = "unverified-claim"
        caveats = append_caveat(caveats, "Downgraded: no fetched source URL supplied for verified.")
    elif status == "corroborated" and len(sources) < 2:
        status = "unverified-claim"
        caveats = append_caveat(caveats, "Downgraded: two independent fetched sources are required for corroborated.")
    if status == "unverified-claim":
        if conf == "high":
            conf = "medium"
        if not caveats:
            caveats = "Registry signal only; not independently verified."

    # --- text fields
    title = clean(raw.get("title"), 180) or clean(src.get("title"), 180)
    headline = clean(raw.get("headline"), 400) or title
    if not title:
        title = headline
    headline = clip(headline, 140)
    title = clip(title, 180)
    if not headline:
        headline = clip(title, 140)
    if not title:
        return None, "no-title"
    dek = clean(raw.get("dek"), 420) or clean(src.get("suggested_angle"), 420)

    # --- bank block
    braw = raw.get("bank") if isinstance(raw.get("bank"), dict) else {}
    bank = {
        "id": clean(braw.get("id"), 120) or clean(braw.get("bank_id"), 120) or clean(src.get("bank_id"), 120),
        "name": clean(braw.get("name"), 160) or clean(braw.get("bank_name"), 160) or clean(src.get("bank_name"), 160),
        "category": clean(braw.get("category"), 80) or clean(braw.get("cat"), 80) or clean(src.get("category"), 80),
        "apex": clean(braw.get("apex"), 160) or clean(braw.get("bank_apex"), 160) or clean(src.get("bank_apex"), 160),
    }

    # --- evidence 1-4
    evidence = []
    if isinstance(raw.get("evidence"), list):
        for item in raw["evidence"]:
            if not isinstance(item, dict):
                continue
            label = clean(item.get("label"), 100) or "Registry evidence"
            text = clean(item.get("text"), 500) or clean(item.get("value"), 500) or clean(item.get("detail"), 500)
            if not text:
                continue
            e = {"label": label, "text": text}
            url = clean(item.get("source_url"), 500)
            if valid_url(url):
                e["source_url"] = url
            evidence.append(e)
    if not evidence:
        # fall back to the collector's evidence refs so the schema stays whole
        for item in (src.get("evidence") or []):
            if not isinstance(item, dict):
                continue
            val = item.get("value", "")
            if isinstance(val, (dict, list)):
                val = json.dumps(val, ensure_ascii=False, separators=(",", ":"))
            text = str(val) + (f" — {item.get('detail')}" if item.get("detail") else "")
            evidence.append({"label": clean(item.get("label"), 100) or "Registry evidence", "text": clean(text, 500)})
    evidence = [e for e in evidence if e.get("text")][:4]
    if not evidence:
        return None, "no-evidence"

    # --- timeline 1-3
    timeline = []
    if isinstance(raw.get("timeline"), list):
        for item in raw["timeline"]:
            if not isinstance(item, dict):
                continue
            label = clean(item.get("label"), 60)
            value = clean(item.get("value"), 100)
            note = clean(item.get("note"), 260)
            if not (label or value or note):
                continue
            timeline.append({"label": label or "Observed", "value": value or "—", "note": note})
    if not timeline:
        timeline = [{"label": "Observed", "value": run_date, "note": "Registry snapshot dated " + run_date}]
    timeline = timeline[:3]

    why = clean(raw.get("why_it_matters"), 440) or dek or clip(title, 140)

    # --- tags <= 4
    tags, seen_keys = [], set()
    if isinstance(raw.get("tags"), list):
        for item in raw["tags"]:
            if not isinstance(item, dict):
                continue
            key = re.sub(r"[^a-z0-9_-]+", "-", clean(item.get("key"), 40).lower()).strip("-")
            value = clean(item.get("value"), 60)
            if not key or not value or key in seen_keys:
                continue
            seen_keys.add(key)
            tags.append({"key": key, "value": value})
    if not tags:
        tags = [{"key": "kind", "value": clean(src.get("kind"), 40) or "change-intel"}]
        if src.get("severity"):
            tags.append({"key": "severity", "value": clean(src.get("severity"), 20)})
    tags = tags[:4]

    # --- ribbon
    rb = raw.get("ribbon") if isinstance(raw.get("ribbon"), dict) else {}
    ribbon = {"label": clean(rb.get("label"), 40) or "Status", "value": clean(rb.get("value"), 80) or status}

    # --- slug / scan_date
    # Agent slugs are canonicalised (not trusted verbatim); fall back to title, then id.
    slug = canonical_slug(raw.get("slug"))
    if not slug:
        slug = canonical_slug(title) or canonical_slug(src.get("title")) or canonical_slug(cid)
    if not slug:
        return None, "no-valid-slug"
    scan_date = clean(raw.get("scan_date"), 20)
    if not DATE_RE.match(scan_date or ""):
        scan_date = run_date

    return {
        "id": cid,
        "slug": slug,
        "status": status,
        "confidence": conf,
        "title": title,
        "headline": headline,
        "dek": dek,
        "bank": bank,
        "evidence": evidence,
        "timeline": timeline,
        "why_it_matters": why,
        "caveats": caveats,
        "tags": tags,
        "ribbon": ribbon,
        "sources": sources,
        "scan_date": scan_date,
    }, ""


def normalize_agent_candidates(raw_list, intel: dict, run_date: str):
    """Return (normalized candidates in input order, rejected list)."""
    inputs = {c["id"]: c for c in (intel.get("candidates") or []) if isinstance(c, dict) and c.get("id")}
    order = {cid: i for i, cid in enumerate(inputs)}
    out, rejected, seen = [], [], set()
    for raw in raw_list:
        cand, err = normalize_candidate(raw, inputs, run_date)
        if err:
            rid = raw.get("id") if isinstance(raw, dict) else "?"
            rejected.append({"id": str(rid or "?"), "reason": err})
            continue
        if cand["id"] in seen:
            rejected.append({"id": cand["id"], "reason": "duplicate"})
            continue
        seen.add(cand["id"])
        out.append(cand)
    out.sort(key=lambda c: order.get(c["id"], 999))
    # Deduplicate slugs within the day in output order: keep first, append -2, -3, ...
    used_slugs: set = set()
    for cand in out:
        cand["slug"] = unique_slug(cand["slug"], used_slugs)
        used_slugs.add(cand["slug"])
    return out, rejected


# --------------------------------------------------------------------- agent

def build_prompt(run_date: str, intel: dict, intel_path: Path) -> str:
    lines = [
        f"You are the change-intel analyst for CashlessConsumer's .bank.in registry, run for {run_date}.",
        "Read agents/change-intel.md and follow it exactly.",
        f"Packet file: {intel_path.relative_to(ROOT)} (the same JSON is included below).",
        "",
        "Task:",
        "- Work ONLY from the packet's candidates. Investigate at most the top 6 candidates you consider strongest.",
        "- Bounded passive read-only research: at most 8 web fetches/searches in total. No logins, accounts, forms, contact",
        "  with banks or reporters, uploads, downloads, or requests against exposed paths (.env, .git, backups, db dumps).",
        "- Never invent registry numbers: every count, host name, date and status from the registry must match the packet.",
        "- Status honesty: verified = primary/authoritative source fetched in this run; corroborated = two independent",
        "  reputable sources fetched in this run; unverified-claim = registry signal only or a claim you could not fetch.",
        "  Never upgrade without a fetched URL in sources; verified/corroborated candidates need their URLs in sources.",
        "- PII-free, no hype, plain language. headline <= 140 characters.",
        "- A candidate you do not investigate can be omitted; do not include ids that are not in the packet.",
        "",
        "Return ONLY one JSON object, no prose and no Markdown fence:",
        '{"date": "' + run_date + '", "candidates": [ {...}, ... ]}',
        "Each candidate MUST use exactly these keys: id, slug (lowercase [a-z0-9-], <=60 chars), status, confidence, title,",
        "headline, dek, bank, evidence,"
        "timeline, why_it_matters, caveats, tags, ribbon, sources, scan_date. Use an id from the packet (unknown ids are",
        "dropped). bank = {id, name, category, apex}. evidence = 1-4 {label, text, source_url?}. timeline = 1-3",
        "{label, value, note}. tags <= 4 {key, value}. ribbon = {label, value}. sources = [{title, url}].",
        "",
        "Packet:",
        json.dumps(intel, ensure_ascii=False, separators=(",", ":")),
    ]
    return "\n".join(lines)


def call_agent(cmd_template: str, model: str, prompt: str, timeout: float) -> str:
    parts = [p.replace("{model}", model).replace("{agent}", AGENT) for p in shlex.split(cmd_template or "")]
    if not parts:
        raise AgentError("empty agent command")
    try:
        proc = subprocess.run(parts + [prompt], cwd=str(ROOT), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise AgentError(f"agent timed out after {timeout:g}s") from exc
    except OSError as exc:
        raise AgentError(f"could not start agent command: {exc}") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip()[-1500:]
        raise AgentError(f"agent exited {proc.returncode}: {tail}")
    if not (proc.stdout or "").strip():
        raise AgentError("agent returned empty output")
    return proc.stdout


def extract_payload(text: str) -> dict:
    """Last JSON object in text that has a top-level 'candidates' array (tolerates reasoning prose)."""
    dec = json.JSONDecoder()
    found = []
    i = 0
    while i < len(text):
        j = text.find("{", i)
        if j == -1:
            break
        try:
            obj, end = dec.raw_decode(text[j:])
        except ValueError:
            i = j + 1
            continue
        if isinstance(obj, dict) and isinstance(obj.get("candidates"), list):
            found.append(obj)
        i = j + max(1, end)
    if not found:
        raise ValueError("no JSON object with a top-level 'candidates' array in agent output")
    return found[-1]


# ------------------------------------------------------------------- fallback

def fallback_candidates(intel: dict, run_date: str, limit: int = 3) -> list:
    out = []
    used_slugs: set = set()
    for cand in (intel.get("candidates") or [])[:limit]:
        if not isinstance(cand, dict) or not cand.get("id"):
            continue
        cid = clean(cand.get("id"), 80)
        kind = clean(cand.get("kind"), 40) or "item"
        severity = clean(cand.get("severity"), 20) or "medium"
        novelty = clean(cand.get("novelty"), 20) or "standing"
        title = clean(cand.get("title"), 180) or cid
        angle = clean(cand.get("suggested_angle"), 440)
        evidence = []
        for item in (cand.get("evidence") or []):
            if not isinstance(item, dict):
                continue
            val = item.get("value", "")
            if isinstance(val, (dict, list)):
                val = json.dumps(val, ensure_ascii=False, separators=(",", ":"))
            text = str(val) + (f" — {item.get('detail')}" if item.get("detail") else "")
            evidence.append({"label": clean(item.get("label"), 100) or "Registry evidence", "text": clean(text, 500)})
        evidence = evidence[:4] or [{"label": "Registry signal", "text": clip(title, 500)}]
        slug = unique_slug(canonical_slug(f"{kind}-{cid}") or canonical_slug(f"{title}-{cid}") or cid, used_slugs)
        used_slugs.add(slug)
        out.append({
            "id": cid,
            "slug": slug,
            "status": "unverified-claim",
            "confidence": "medium",
            "title": title,
            "headline": clip(title, 140),
            "dek": angle or title,
            "bank": {
                "id": clean(cand.get("bank_id"), 120),
                "name": clean(cand.get("bank_name"), 160),
                "category": clean(cand.get("category"), 80),
                "apex": clean(cand.get("bank_apex"), 160),
            },
            "evidence": evidence,
            "timeline": [
                {"label": "Observed", "value": run_date, "note": "Registry files as of " + run_date + " (evidence refs in packet)"},
                {"label": "Severity", "value": severity, "note": f"{kind} · novelty {novelty} (collector judgement)"},
            ],
            "why_it_matters": angle or f"Registry movement ({kind}) recorded in the daily change packet.",
            "caveats": "auto-generated from registry deltas; not independently verified",
            "tags": [
                {"key": "kind", "value": kind},
                {"key": "severity", "value": severity},
                {"key": "novelty", "value": novelty},
            ],
            "ribbon": {"label": "Unverified", "value": "registry signal"},
            "sources": [],
            "scan_date": run_date,
        })
    return out


# ------------------------------------------------------------------- notify

def build_notify(run_date: str, candidates: list, source: str, model: str) -> str:
    rank = {"verified": 0, "corroborated": 1, "unverified-claim": 2}
    conf = {"high": 0, "medium": 1, "low": 2}
    order = sorted(range(len(candidates)),
                   key=lambda i: (rank.get(candidates[i].get("status"), 3),
                                  conf.get(candidates[i].get("confidence"), 3), i))
    picked = [candidates[i] for i in order[:3]]
    lines = [f"## Change intel — {run_date}", ""]
    if not picked:
        lines.append("No candidate findings for this date.")
        lines.append("")
    for c in picked:
        lines.append(f"**{c['id']}** [{c['status']} · {c['confidence']}] {c['headline']}")
        if c.get("dek"):
            lines.append(c["dek"])
        ev_txt = " · ".join(f"{e['label']} — {clip(e['text'], 110)}" for e in (c.get("evidence") or [])[:2])
        lines.append(f"_evidence: {ev_txt or 'none in packet'}_")
        lines.append(f"reply `poster {c['id']}` to preview a poster")
        lines.append("")
    src_txt = f"agent · {model}" if source == "agent" else "deterministic fallback (not independently verified)"
    lines.append(f"_source: {src_txt} · not published_")
    return "\n".join(lines).rstrip() + "\n"


# ------------------------------------------------------------------ command

def cmd_analyze(args) -> int:
    run_date = parse_date(args.date) if args.date else datetime.now(timezone.utc).date().isoformat()
    day_dir = CACHE / run_date
    intel_path = day_dir / "intel.json"
    intel = load_json(intel_path)
    if not isinstance(intel, dict) or not isinstance(intel.get("candidates"), list):
        print(f"error: missing or invalid {intel_path.relative_to(ROOT)}; "
              f"run `python3 scripts/change_intel.py collect --date {run_date}` first", file=sys.stderr)
        return 1

    model = args.model
    source = "fallback"
    failure = ""
    rejected = []
    candidates = []

    if args.no_fallback:
        failure = "model call skipped (--no-fallback)"
        candidates = fallback_candidates(intel, run_date)
    else:
        prompt = build_prompt(run_date, intel, intel_path)
        if not args.no_prompt_dump:
            write_text_atomic(day_dir / "_prompt.txt", prompt)
        try:
            raw_text = call_agent(args.agent_cmd, model, prompt, args.timeout)
            write_text_atomic(day_dir / "_raw-agent.txt", raw_text)
            payload = extract_payload(raw_text)
            raw_candidates = payload.get("candidates") or []
            normalized, rejected = normalize_agent_candidates(raw_candidates, intel, run_date)
            if not normalized:
                reasons = "; ".join(f"{r['id']}: {r['reason']}" for r in rejected[:5]) or "empty candidates array"
                raise AgentError(f"agent output had no valid candidates ({reasons})")
            candidates = normalized
            source = "agent"
        except (AgentError, ValueError) as exc:
            failure = str(exc)
            candidates = fallback_candidates(intel, run_date)
            source = "fallback"

    analyzed = {
        "schema": 1,
        "date": run_date,
        "generated_at": now_utc(),
        "model": model if source == "agent" else "deterministic",
        "source": source,
        "candidates": candidates,
    }
    notify_md = build_notify(run_date, candidates, source, model)
    analyzed_path = day_dir / "analyzed.json"
    notify_path = day_dir / "notify.md"
    write_json_atomic(analyzed_path, analyzed)
    write_text_atomic(notify_path, notify_md)

    print(f"analyze: date={run_date} source={source} model={model if source == 'agent' else 'deterministic'} "
          f"input={len(intel.get('candidates') or [])} valid={len(candidates)}")
    if source == "agent" and rejected:
        print(f"dropped {len(rejected)} invalid candidate(s): "
              + "; ".join(f"{r['id']} ({r['reason']})" for r in rejected[:6]))
    if failure:
        print(f"agent: {failure}", file=sys.stderr)
    print(f"wrote {analyzed_path.relative_to(ROOT)}")
    print(f"wrote {notify_path.relative_to(ROOT)}")
    print("--- notify.md ---")
    sys.stdout.write(notify_md)
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="analyze one day's intel packet and write analyzed.json + notify.md")
    a.add_argument("--date", default="", help="YYYY-MM-DD packet date (default: today UTC)")
    a.add_argument("--model", default=DEFAULT_MODEL, help=f"model for the change-intel agent (default: {DEFAULT_MODEL})")
    a.add_argument("--timeout", type=float, default=900.0, help="agent timeout in seconds (default: 900)")
    a.add_argument("--no-fallback", action="store_true",
                   help="skip the model call and write deterministic fallback candidates directly")
    a.add_argument("--agent-cmd", default=DEFAULT_CMD,
                   help="agent command template; {model} and {agent} are substituted (default: opencode run ...)")
    a.add_argument("--no-prompt-dump", action="store_true", help="do not write _prompt.txt to the day cache directory")
    a.set_defaults(func=cmd_analyze)
    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
