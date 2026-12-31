#!/usr/bin/env python3
"""Intraday bank downtime / cyber-outage lead scanner + agent runner.

Companion to scripts/incident_watch.py (see docs/outage-watch.md). Every 3 hours
during the day the scheduled outage-watch agent runs:

    python3 scripts/outage_watch.py run --hours 12 --commit --push

which does three things:

  1. collect — fetch Google News RSS outage/cyber queries (English + Hindi),
     match headlines to banks in data/lookup.json, cross-reference the incident
     ledger, and write a compact lead packet under cache/outage-watch/<date>/.
  2. run — if the packet has bank-linked candidates, ask the read-only
     `outage-watch` agent (JarvisLabs DeepSeek via `opencode run --model
     jarvislabs/deepseek-v4.1-flash-1214`; opencode-go fallback on non-quota
     failures) to verify the top candidates and return a candidate batch as
     JSON, wrapped as {"notes", "dropped", "incidents"}.
  3. apply — wrap the agent output in the incident-watch batch schema, gate it
     through scripts/incident_watch.py validate, then apply --commit --push
     only when the plan has adds or updates.

Usage:
    python3 scripts/outage_watch.py collect [--hours 12] [--date YYYY-MM-DD]
    python3 scripts/outage_watch.py run [--hours 12] [--commit --push]
        [--dry-run] [--model M] [--fallback-model M] [--agent-timeout 480]

Stdlib only. Network access is read-only RSS GETs.
"""
from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOOKUP_PATH = ROOT / "data" / "lookup.json"
SEED_PATH = ROOT / "data" / "incidents-source.json"
CACHE_DIR = ROOT / "cache" / "outage-watch"
BATCH_DIR = ROOT / "cache" / "incident-watch"
INCIDENT_WATCH = ROOT / "scripts" / "incident_watch.py"

AGENT = "outage-watch"
DEFAULT_MODEL = "jarvislabs/deepseek-v4.1-flash-1214"
DEFAULT_FALLBACK_MODEL = "opencode-go/deepseek-v4.1-flash"
DEFAULT_AGENT_TIMEOUT = 480
UA = "Mozilla/5.0 (compatible; bank-registry-outage-watch/1.0)"

QUERIES = [
    # (hl, gl, ceid, query)
    ("en-IN", "IN", "IN:en",
     'bank "net banking" OR "internet banking" OR "mobile banking" down OR outage OR "not working" India'),
    ("en-IN", "IN", "IN:en",
     'bank app down OR "services down" OR "server down" OR "temporarily unavailable" India'),
    ("en-IN", "IN", "IN:en",
     'bank "cyber attack" OR "cyber incident" OR "cyber security incident" OR "cyber incident" India'),
    ("en-IN", "IN", "IN:en",
     'bank "data breach" OR ransomware OR defacement OR "leak site" India'),
    ("en-IN", "IN", "IN:en",
     'RBI penalty bank "cyber security" OR "cyber security framework" OR "Cyber Security"'),
    ("en-IN", "IN", "IN:en",
     'UPI down OR outage OR "not working" bank'),
    ("en-IN", "IN", "IN:en",
     'bank "unauthorised transactions" OR "unauthorized transactions" OR "cyber fraud" India'),
    ("hi", "IN", "IN:hi",
     'बैंक नेट बैंकिंग OR मोबाइल बैंकिंग बंद OR ठप OR साइबर हमला'),
]

GENERIC_TOKENS = {
    "bank", "banks", "banking", "india", "indian", "state", "central", "national",
    "union", "city", "capital", "the", "of", "and", "co", "operative",
    "cooperative", "limited", "ltd", "finance", "financial", "services", "service",
    "urban", "rural", "gramin", "district", "apex", "small", "payment", "payments",
}

GENERIC_PHRASES = {
    "bank", "the bank", "central bank", "state bank", "union bank", "city bank",
    "national bank", "capital bank", "apex bank", "rural bank", "gramin bank",
    "the bank of india", "reserve bank",
}

# Apex-label brand tokens that are too ambiguous to use as a standalone match
# ("psb" is widely used for public-sector banks, not only Punjab & Sind Bank).
SKIP_BRAND_TOKENS = {"psb"}

# Common Hindi (Devanagari) names for the large banks whose outages get Hindi
# press coverage; matched like aliases.
HINDI_ALIASES = {
    "icici-bank-limited": ["आईसीआईसीआई"],
    "hdfc-bank-limited": ["एचडीएफसी"],
    "state-bank-of-india": ["एसबीआई", "स्टेट बैंक", "भारतीय स्टेट बैंक"],
    "punjab-national-bank": ["पीएनबी", "पंजाब नेशनल बैंक"],
    "bank-of-baroda": ["बैंक ऑफ बड़ौदा", "बैंक ऑफ बरोडा", "बीओबी"],
    "bank-of-india": ["बैंक ऑफ इंडिया", "बीओआई"],
    "bank-of-maharashtra": ["बैंक ऑफ महाराष्ट्र"],
    "axis-bank-limited": ["एक्सिस बैंक", "एक्सिस"],
    "kotak-mahindra-bank-limited": ["कोटक महिंद्रा", "कोटक"],
    "indian-bank": ["इंडियन बैंक"],
    "canara-bank": ["केनरा बैंक"],
    "union-bank-of-india": ["यूनियन बैंक"],
    "yes-bank-limited": ["यस बैंक"],
    "idbi-bank-limited": ["आईडीबीआई"],
    "indian-overseas-bank": ["इंडियन ओवरसीज बैंक"],
    "central-bank-of-india": ["सेंट्रल बैंक ऑफ इंडिया"],
}


# ------------------------------------------------------------------ helpers

def norm_text(s: str) -> str:
    out = []
    for ch in (s or "").lower():
        out.append(ch if ch.isalnum() else " ")
    return " ".join("".join(out).split())


def slug_tokens(words):
    return [w for w in words if w not in ("limited", "ltd", "ltd.")]


def parse_pubdate(s: str):
    if not s:
        return None
    try:
        dt = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def load_lookup():
    lookup = json.loads(LOOKUP_PATH.read_text(encoding="utf-8"))
    banks = {}
    for b in lookup.get("banks") or []:
        bid = b.get("id")
        if not bid:
            continue
        apexes = [a.get("d") for a in (b.get("apexes") or []) if a.get("d")]
        banks[bid] = {
            "id": bid,
            "name": b.get("name") or bid,
            "aliases": list(b.get("aliases") or []),
            "apexes": apexes,
        }
    return banks


def build_matcher(banks):
    """Return (by_key_token, fallback_phrases). Phrase = (bank_id, norm phrase)."""
    by_token = {}
    fallback = []
    seen = set()

    def add_phrase(bid, raw, min_len=5):
        phrase = norm_text(raw)
        if not phrase or phrase in GENERIC_PHRASES or len(phrase) < min_len:
            return
        if (bid, phrase) in seen:
            return
        seen.add((bid, phrase))
        words = phrase.split()
        keys = [w for w in words if w not in GENERIC_TOKENS and len(w) >= 3]
        if not keys:
            fallback.append((bid, phrase))
            return
        for k in set(keys):
            by_token.setdefault(k, []).append((bid, phrase))

    for bid, meta in banks.items():
        name = meta["name"]
        add_phrase(bid, name)
        for alias in meta["aliases"]:
            add_phrase(bid, alias)
        words = norm_text(name).split()
        if words and words[0] == "the":
            add_phrase(bid, " ".join(words[1:]))
        stripped = " ".join(slug_tokens(words))
        if stripped and stripped != " ".join(words):
            add_phrase(bid, stripped)
        for alias in HINDI_ALIASES.get(bid, ()):
            add_phrase(bid, alias, min_len=3)
        for apex in meta["apexes"]:
            add_phrase(bid, apex)
            label = apex.lower().split(".")[0]
            if (
                len(label) >= 3
                and label not in GENERIC_TOKENS
                and label not in SKIP_BRAND_TOKENS
                and not any(x in label for x in ("uat", "test", "staging", "dev", "mail"))
            ):
                add_phrase(bid, label, min_len=3)
    return by_token, fallback


def match_banks(title, by_token, fallback, banks):
    nt = norm_text(title)
    if not nt:
        return []
    padded = " " + nt + " "
    tokens = set(nt.split())
    hit_banks = {}
    candidates = set()
    for t in tokens:
        for entry in by_token.get(t, ()):
            candidates.add(entry)
    for entry in fallback:
        candidates.add(entry)
    for bid, phrase in candidates:
        if (" " + phrase + " ") in padded and bid not in hit_banks:
            hit_banks[bid] = phrase
    return [
        {"id": bid, "name": banks[bid]["name"], "apexes": banks[bid]["apexes"],
         "matched": phrase}
        for bid, phrase in sorted(hit_banks.items())
    ]


def fetch_rss(hl, gl, ceid, query, timeout=25, retries=2):
    url = (
        "https://news.google.com/rss/search?q=" + urllib.parse.quote_plus(query)
        + f"&hl={hl}&gl={gl}&ceid={ceid}"
    )
    raw = None
    last_exc = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            break
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            code = getattr(exc, "code", None)
            if attempt < retries and code in (429, 500, 502, 503, 504):
                time.sleep(3 * (attempt + 1))
                continue
            raise
    if raw is None:
        raise last_exc
    root = ET.fromstring(raw)
    items = []
    for it in root.findall(".//item"):
        src_el = it.find("source")
        items.append({
            "title": (it.findtext("title") or "").strip(),
            "url": (it.findtext("link") or "").strip(),
            "source": (src_el.text or "").strip() if src_el is not None else "",
            "published": it.findtext("pubDate") or "",
        })
    return items


def dedupe_key(item):
    t = item["title"]
    src = item.get("source") or ""
    if src and t.endswith(" - " + src):
        t = t[: -(len(src) + 3)]
    return norm_text(t)


def load_ledger_index():
    try:
        seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    idx = {}
    for inc in seed.get("incidents") or []:
        for bid in inc.get("banks") or []:
            idx.setdefault(bid, []).append(inc)
    return idx


def existing_recent(banks_matched, item_date, ledger_by_bank, max_days=4):
    out = []
    seen = set()
    for bm in banks_matched:
        for inc in ledger_by_bank.get(bm["id"], ()):
            if inc.get("id") in seen:
                continue
            try:
                d = date.fromisoformat(inc.get("date") or "")
            except ValueError:
                continue
            if item_date and abs((item_date - d).days) <= max_days:
                seen.add(inc.get("id"))
                out.append({
                    "id": inc.get("id"),
                    "date": inc.get("date"),
                    "status": inc.get("status"),
                    "level": inc.get("level"),
                    "title": inc.get("title"),
                })
    out.sort(key=lambda x: x.get("date") or "", reverse=True)
    return out[:6]


# ------------------------------------------------------------------ collect

def collect(hours=12, day=None, quiet=False):
    now = datetime.now(timezone.utc)
    day = day or date.today()
    window_from = now - timedelta(hours=hours)
    banks = load_lookup()
    by_token, fallback = build_matcher(banks)
    ledger_by_bank = load_ledger_index()

    items = {}
    errors = []
    for idx, (hl, gl, ceid, query) in enumerate(QUERIES):
        if idx:
            time.sleep(1.2)  # be polite to the Google News RSS endpoint
        try:
            raw_items = fetch_rss(hl, gl, ceid, query)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"rss fetch failed ({query[:48]}): {exc}")
            continue
        for it in raw_items:
            dt = parse_pubdate(it["published"])
            if dt is None or dt < window_from or dt > now + timedelta(hours=1):
                continue
            key = (dedupe_key(it), it.get("source"))
            if not it["url"] or key in items:
                continue
            it["_dt"] = dt
            items[key] = it

    candidates = []
    for key, it in items.items():
        src = it.get("source") or ""
        headline = it["title"]
        if src and headline.endswith(" - " + src):
            headline = headline[: -(len(src) + 3)]
        matched = match_banks(headline, by_token, fallback, banks)
        cand = {
            "title": it["title"],
            "url": it["url"],
            "source": it.get("source") or "",
            "published": it["_dt"].strftime("%Y-%m-%dT%H:%M:%SZ"),
            "matched_banks": [
                {"id": m["id"], "name": m["name"], "apexes": m["apexes"],
                 "matched": m["matched"]}
                for m in matched
            ],
            "existing_recent": existing_recent(matched, it["_dt"].date(), ledger_by_bank),
        }
        candidates.append(cand)

    candidates.sort(
        key=lambda c: (1 if c["matched_banks"] else 0, c["published"]),
        reverse=True,
    )
    matched_count = sum(1 for c in candidates if c["matched_banks"])
    packet = {
        "schema": 1,
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window": {
            "from": window_from.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "to": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "hours": hours,
        },
        "date": day.isoformat(),
        "queries": [q[3] for q in QUERIES],
        "counts": {
            "items": len(candidates),
            "matched": matched_count,
            "banks": len({m["id"] for c in candidates for m in c["matched_banks"]}),
            "errors": len(errors),
        },
        "errors": errors,
        "candidates": candidates,
    }

    stamp = now.strftime("%H%M")
    out_dir = CACHE_DIR / day.isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{stamp}.json"
    out_path.write_text(json.dumps(packet, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    if not quiet:
        print(f"outage_watch: packet {out_path.relative_to(ROOT)} — "
              f"{len(candidates)} item(s), {matched_count} bank-matched, "
              f"{packet['counts']['banks']} bank(s), {len(errors)} fetch error(s)")
        shown = 0
        for c in candidates:
            if not c["matched_banks"]:
                continue
            names = ", ".join(m["name"] for m in c["matched_banks"][:3])
            extra = ""
            if c["existing_recent"]:
                extra = f"  [ledger: {c['existing_recent'][0]['id']}]"
            print(f"  - {c['published'][:16]} | {names} | {c['title'][:120]}{extra}")
            shown += 1
            if shown >= 12:
                break
        if shown == 0 and candidates:
            print("  (no bank-matched items; review unmatched titles in the packet)")
    return packet, out_path


# ------------------------------------------------------------------ agent

def build_prompt(packet, packet_path, day):
    banks_line = packet["counts"]["banks"]
    body = {
        "notes": "short run note",
        "dropped": [{"title": "candidate title", "reason": "why it did not clear the bar"}],
        "incidents": [
            {
                "op": "add",
                "id": "lowercase-slug-unique-across-ledger",
                "banks": ["canonical-bank-id"],
                "apexes": ["apex.bank.in"],
                "date": "YYYY-MM-DD",
                "date_label": "31 Dec 2026",
                "actor": "Not attributed",
                "type": "outage (security-related)",
                "title": "Short specific headline",
                "claim": "PII-free factual summary with dates and figures; distinguish confirmed facts from claims.",
                "status": "under-verification",
                "level": "L4",
                "verdict": "One-line desk verdict on what the evidence supports.",
                "page": "https://primary-source.example/article",
                "sources": ["https://primary-source.example/article"],
            }
        ],
    }
    lines = [
        "You are the intraday outage-watch agent for one sweep of CashlessConsumer's .bank.in registry.",
        "Read docs/outage-watch.md, docs/incident-watch.md and agents/outage-watch.md first, then carry out this task.",
        f"Lead packet (Google News RSS scan): {packet_path}",
        f"Sweep date: {day.isoformat()} — window {packet['window']['from']} to {packet['window']['to']} "
        f"({packet['counts']['items']} item(s), {packet['counts']['matched']} bank-matched, {banks_line} bank(s)).",
        "Shortlist at most 5 recent, bank-linked candidates (the packet's matched_banks flags the obvious matches; also eyeball the unmatched titles in the packet for a bank the matcher missed, e.g. a new name or regional spelling). For each useful candidate, directly fetch the primary source "
        "(the press article, bank notice/X post, exchange filing, RBI order) to verify it; use web_search to find the "
        "primary article when the Google News link cannot be fetched. Budget: about 8 fetches/searches total.",
        "Binding editorial bar (docs/incident-watch.md + docs/outage-watch.md): CYBER-LINKED OUTAGES ONLY. File an outage "
        "only when a cyber cause is confirmed or credibly suspected/claimed with a cited published source, OR the bank/press "
        "acknowledge a service outage whose cause is undisclosed or ambiguous (status under-verification, L4). A bank-declared "
        "technical glitch, scheduled maintenance or purely mechanical outage with no cyber nexus stays in dropped. "
        "Downdetector/aggregator complaint spikes alone are leads, never evidence. Never upgrade a status without new published "
        "evidence; use op 'update' only for a real new development and add the new source URL to add_sources. Every entry needs "
        "page + non-empty sources[]. PII-free ('Rs', no rupee symbol, no customer/employee names, account numbers or identifying amounts). "
        "Use the canonical bank ids/apexes from the packet's matched_banks (or grep data/lookup.json); never invent ids, apexes or URLs. "
        "Skip anything already covered by the ledger unless there is a genuinely new development.",
        "Return ONLY one JSON object with no prose and no Markdown fence, in this shape:",
        json.dumps(body, indent=1, ensure_ascii=False),
        "If nothing clears the bar, return {\"notes\": \"...\", \"dropped\": [...], \"incidents\": []}.",
        "Write nothing to disk, do not run git and do not apply anything — the orchestrator saves, validates and applies your JSON.",
    ]
    return "\n".join(lines)


def call_agent(model, prompt, timeout):
    cmd = ["opencode", "run", "--agent", AGENT, "--format", "default", "--model", model, prompt]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=timeout)
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def extract_agent_json(text):
    dec = json.JSONDecoder()
    best = None
    i = text.find("{")
    while i != -1:
        try:
            obj, end = dec.raw_decode(text[i:])
            if isinstance(obj, dict) and isinstance(obj.get("incidents"), list):
                best = obj
            i = text.find("{", i + max(1, end))
        except json.JSONDecodeError:
            i = text.find("{", i + 1)
    return best


def looks_quota_limited(text):
    t = (text or "").lower()
    return any(k in t for k in ("429", "rate limit", "rate-limit", "quota", "insufficient balance", "too many requests"))


def run_validate(batch_path):
    proc = subprocess.run(
        [sys.executable, str(INCIDENT_WATCH), "validate", str(batch_path)],
        cwd=str(ROOT), capture_output=True, text=True,
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def parse_plan_counts(output):
    adds = updates = 0
    for line in output.splitlines():
        if line.startswith("plan:"):
            parts = line.replace(",", " ").split()
            try:
                adds = int(parts[1].lstrip("+"))
                updates = int(parts[3].lstrip("~"))
            except (IndexError, ValueError):
                pass
    return adds, updates


def run(args):
    day = args.date_obj if hasattr(args, "date_obj") else date.today()
    packet, packet_path = collect(hours=args.hours, day=day)
    counts = packet["counts"]
    if counts["items"] == 0 or counts["matched"] == 0:
        if counts["errors"] and counts["items"] == 0:
            print(f"OUTAGE_WATCH_ERROR: all RSS queries failed ({counts['errors']} error(s)) — "
                  + "; ".join(packet["errors"][:2]))
            return 1
        print(f"OUTAGE_WATCH_NO_CANDIDATES: {counts['items']} item(s), 0 bank-matched")
        return 0

    out_dir = packet_path.parent
    stamp = packet_path.stem
    raw_path = out_dir / f"agent-{stamp}.txt"
    prompt = build_prompt(packet, str(packet_path), day)

    model_used = args.model
    raw = ""
    err = ""
    ok = False
    for idx, model in enumerate([args.model, args.fallback_model]):
        try:
            rc, out, serr = call_agent(model, prompt, args.agent_timeout)
        except subprocess.TimeoutExpired:
            err = f"agent timed out after {args.agent_timeout}s"
            raw = ""
            rc = -1
        else:
            raw, err = out, serr
            if rc == 0:
                agent_out = extract_agent_json(out)
                if agent_out is not None:
                    model_used = model
                    ok = True
                    raw_path.write_text(out, encoding="utf-8")
                    break
                err = "no JSON object with an 'incidents' list in agent output"
            else:
                err = f"agent exited {rc}: {serr[-800:]}"
        raw_path.write_text(raw + ("\n---STDERR---\n" + err if err else ""), encoding="utf-8")
        if idx == 0:
            if not args.fallback_model or looks_quota_limited(raw + err):
                break
            print(f"outage_watch: primary model failed ({err[:200]}); retrying with fallback {args.fallback_model}")

    if not ok:
        print(f"OUTAGE_WATCH_ERROR: agent failed — {err[:400]}")
        return 1

    agent_out = extract_agent_json(raw)
    dropped = agent_out.get("dropped") if isinstance(agent_out.get("dropped"), list) else []
    dropped = [d for d in dropped if isinstance(d, dict) and str(d.get("reason", "")).strip()]
    incidents = [i for i in agent_out.get("incidents") if isinstance(i, dict)]

    batch = {
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window": {
            "from": packet["window"]["from"][:10],
            "to": packet["window"]["to"][:10],
        },
        "notes": f"Intraday outage watch {stamp} UTC ({model_used}). "
                 + str(agent_out.get("notes") or "").strip(),
        "dropped": dropped,
        "incidents": incidents,
    }
    BATCH_DIR.mkdir(parents=True, exist_ok=True)
    batch_path = BATCH_DIR / f"outage-{day.isoformat()}-{stamp}.json"
    batch_path.write_text(json.dumps(batch, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    vrc, vout = run_validate(batch_path)
    adds, updates = parse_plan_counts(vout)
    print(f"outage_watch: batch {batch_path.relative_to(ROOT)} — "
          f"agent model {model_used}, +{adds} add, ~{updates} update, {len(dropped)} dropped")

    # One bounded repair attempt when the gate rejects the agent's batch.
    repair_tries = 0
    while vrc != 0 and repair_tries < 1:
        repair_tries += 1
        errors_text = "\n".join(l for l in vout.splitlines() if l.strip())[:3500]
        repair_prompt = (
            prompt
            + "\n\nYour previous JSON failed the deterministic gate with these errors:\n"
            + errors_text
            + "\nFix every error and return ONLY the corrected single JSON object "
              "(same shape, no prose, no Markdown fence)."
        )
        try:
            rc, raw, serr = call_agent(model_used, repair_prompt, args.agent_timeout)
        except subprocess.TimeoutExpired:
            print("OUTAGE_WATCH_ERROR: repair attempt timed out")
            return 1
        agent_out = extract_agent_json(raw) if rc == 0 else None
        if agent_out is None:
            print(f"OUTAGE_WATCH_ERROR: repair attempt failed — {(serr or raw)[-300:]}")
            return 1
        raw_path.write_text(raw, encoding="utf-8")
        batch["dropped"] = [d for d in (agent_out.get("dropped") or [])
                            if isinstance(d, dict) and str(d.get("reason", "")).strip()]
        batch["incidents"] = [i for i in (agent_out.get("incidents") or []) if isinstance(i, dict)]
        batch["notes"] = (f"Intraday outage watch {stamp} UTC ({model_used}). "
                          + str(agent_out.get("notes") or "").strip())
        batch_path.write_text(json.dumps(batch, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        vrc, vout = run_validate(batch_path)
        adds, updates = parse_plan_counts(vout)

    if vrc != 0:
        print("OUTAGE_WATCH_ERROR: validation failed after repair attempt:")
        print(vout[-1500:])
        return 1

    print("\n".join(l for l in vout.splitlines() if l.strip())[:2000])

    if adds == 0 and updates == 0:
        print(f"OUTAGE_WATCH_NO_CHANGES: agent batch validated with 0 adds and 0 updates "
              f"({len(dropped)} dropped lead(s))")
        return 0

    if args.dry_run:
        print("OUTAGE_WATCH_DRY_RUN: validated plan not applied (--dry-run)")
        return 0

    apply_cmd = [sys.executable, str(INCIDENT_WATCH), "apply", str(batch_path)]
    if args.commit:
        apply_cmd.append("--commit")
    if args.push:
        apply_cmd.append("--push")
    proc = subprocess.run(apply_cmd, cwd=str(ROOT), capture_output=True, text=True)
    aout = (proc.stdout or "") + (proc.stderr or "")
    print(aout[-3000:])
    if proc.returncode != 0:
        print("OUTAGE_WATCH_ERROR: incident_watch.py apply failed; batch kept in cache/, nothing forced")
        return 1

    add_ids = [l.split()[1] for l in aout.splitlines() if l.startswith("ADD ")]
    upd_ids = [l.split()[1] for l in aout.splitlines() if l.startswith("UPDATE ")]
    sha = ""
    for l in aout.splitlines():
        if l.startswith("git: committed "):
            sha = l.split()[2]
            break
    result = {
        "batch": str(batch_path.relative_to(ROOT)),
        "model": model_used,
        "added": add_ids,
        "updated": upd_ids,
        "dropped": len(dropped),
        "commit": sha,
        "pushed": bool(args.push and "git: pushed" in aout),
        "live_check": "wait ~100s then verify bank/incidents/timeline.html contains the new ids",
    }
    print("OUTAGE_WATCH_RESULT: " + json.dumps(result, ensure_ascii=False))
    return 0


# ------------------------------------------------------------------ cli

def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("collect", help="fetch RSS leads and write the packet")
    c.add_argument("--hours", type=int, default=12)
    c.add_argument("--date", default=None)

    r = sub.add_parser("run", help="collect, verify with the outage-watch agent, validate and apply")
    r.add_argument("--hours", type=int, default=12)
    r.add_argument("--date", default=None)
    r.add_argument("--model", default=DEFAULT_MODEL)
    r.add_argument("--fallback-model", default=DEFAULT_FALLBACK_MODEL)
    r.add_argument("--agent-timeout", type=int, default=DEFAULT_AGENT_TIMEOUT)
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--commit", action="store_true")
    r.add_argument("--push", action="store_true")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    day = None
    if getattr(args, "date", None):
        try:
            day = date.fromisoformat(args.date)
        except ValueError:
            print(f"invalid --date {args.date!r}: use YYYY-MM-DD", file=sys.stderr)
            return 2
    if args.cmd == "collect":
        collect(hours=args.hours, day=day)
        return 0
    args.date_obj = day or date.today()
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
