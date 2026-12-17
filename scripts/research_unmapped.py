#!/usr/bin/env python3
"""Research unmapped .bank.in apexes with a TokenRouter research agent.

Reads master/review-queue.json items of kind apex_review / apex_unmatched,
spawns child Zo sessions (POST /zo/ask) in batches, validates the returned
mappings against data/ifsc_dir.json, and writes decisions into
master/overrides.json (via the same merge shape used by review_submit.py).

State (gitignored): cache/research_results.json, cache/research_raw/
Audit log (committed): master/research-log.json

Usage:
    python3 scripts/research_unmapped.py run --limit 20 --batch-size 10 --concurrency 2
    python3 scripts/research_unmapped.py run --kind apex_unmatched
    python3 scripts/research_unmapped.py apply [--dry-run] [--no-rebuild]
"""
import argparse
import concurrent.futures
import json
import re
import subprocess
import sys
import threading
import time
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "cache"
MASTER = ROOT / "master"
RAW = CACHE / "research_raw"
RESULTS = CACHE / "research_results.json"
LOG = MASTER / "research-log.json"
OVERRIDES = MASTER / "overrides.json"
QUEUE = MASTER / "review-queue.json"
MODEL = "deepseek/deepseek-v4.1-flash-1017-free"
API = "https://api.tokenrouter.com/v1/chat/completions"
KINDS = ("apex_review", "apex_unmatched")
CATEGORIES = ("psb", "private", "foreign", "sfb", "pb", "rrb", "scb", "dccb", "ucb-s", "ucb-o", "lab", "other")

_lock = threading.Lock()


def load_json(p: Path, default=None):
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


def save_results(res: dict):
    CACHE.mkdir(exist_ok=True)
    RESULTS.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")


def load_results() -> dict:
    return load_json(RESULTS, {}) or {}


def queue_items(kind: str = "", limit: int = 0, offset: int = 0):
    q = load_json(QUEUE, {"items": []})
    items = [x for x in q.get("items", []) if x.get("kind") in KINDS]
    if kind:
        items = [x for x in items if x.get("kind") == kind]
    if offset:
        items = items[offset:]
    if limit:
        items = items[:limit]
    return items


def host_titles() -> dict:
    hosts = load_json(ROOT / "data" / "hosts.json", []) or []
    out = {}
    for h in hosts:
        t = (h.get("t") or "").strip()
        if t and h.get("a"):
            out.setdefault(h["a"], []).append(t)
    return out


def enrich(items, titles):
    rows = []
    for it in items:
        a = it["apex"]
        ts = list(dict.fromkeys(titles.get(a, [])))[:3]
        rows.append({
            "apex": a,
            "kind": it.get("kind"),
            "registrant": it.get("regr", "") or "",
            "host_titles": ts,
            "candidates": [
                {"code": c.get("code"), "name": c.get("name"), "score": c.get("score")}
                for c in (it.get("candidates") or [])[:5]
            ],
        })
    return rows


PROMPT_HEADER = """You are a bank-identity research analyst for CashlessConsumer\'s .bank.in registry.
For each item below, identify the Indian bank that owns the .bank.in domain.

Input fields:
- apex: the .bank.in domain
- registrant: WHOIS registrant / organisation (may be empty or truncated)
- host_titles: page titles observed on the domain\'s hosts (may be empty)
- candidates: fuzzy IFSC-bank-code candidates from the registry matcher (may be wrong or absent)

You have no web access. Decide from the registrant, host titles and candidate bank names.
CRITICAL: never invent an IFSC code. For "map", ifsc_code MUST be one of that item\'s candidate codes
and the candidate\'s bank name must plausibly be the same bank as the registrant/titles.
If no candidate matches, use "new_bank" (only if the registrant clearly names an operating bank)
or "unknown". Never guess.

Return ONE JSON array, no prose, one object per input apex in order:
{"apex": "...", "action": "map|new_bank|ignore|unknown", "ifsc_code": "ABCD (a candidate code) or null",
 "bank_name": "...", "category": "psb|private|foreign|sfb|pb|rrb|scb|dccb|ucb-s|ucb-o|lab|other or null",
 "confidence": "high|medium|low", "evidence_url": "", "evidence": "one short sentence"}

Rules:
- "map": apex belongs to the bank of one of the candidate codes (name match). Set ifsc_code to that candidate code.
- "new_bank": apex clearly belongs to an operating bank absent from the candidates (give official name and category).
- "ignore": not an operating bank (regulator, vendor, defunct, parked, unrelated, personal).
- "unknown": cannot determine confidently.
- confidence "high" only when the registrant/title name matches the candidate bank name directly.

Items:
"""


def call_agent(batch) -> tuple[list, str]:
    import os
    key = os.environ.get("TOKENROUTER_API_KEY", "")
    if not key:
        raise RuntimeError("TOKENROUTER_API_KEY missing")
    prompt = PROMPT_HEADER + json.dumps(batch, ensure_ascii=False, indent=1)
    body = json.dumps({
        "model": "deepseek/deepseek-v4.1-flash-1017-free",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "max_tokens": 8000,
    }).encode()
    req = urllib.request.Request(
        "https://api.tokenrouter.com/v1/chat/completions", data=body,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=600) as r:
        data = json.loads(r.read().decode())
    out = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
    if not isinstance(out, str):
        out = json.dumps(out)
    try:
        return parse_array(out), out
    except Exception:
        # one retry with an explicit nudge
        body2 = json.dumps({
            "model": "deepseek/deepseek-v4.1-flash-1017-free",
            "messages": [
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": out[-2000:]},
                {"role": "user", "content": "Return ONLY the JSON array of objects, one per apex, no prose, no markdown fence."},
            ],
            "temperature": 0,
            "max_tokens": 8000,
        }).encode()
        req2 = urllib.request.Request(
            "https://api.tokenrouter.com/v1/chat/completions", data=body2,
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req2, timeout=600) as r2:
            data2 = json.loads(r2.read().decode())
        out2 = (data2.get("choices") or [{}])[0].get("message", {}).get("content", "")
        return parse_array(out2), out2

def parse_array(text: str):
    text = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1).strip()
    i, j = text.find("["), text.rfind("]")
    if i != -1 and j != -1 and j > i:
        try:
            arr = json.loads(text[i:j + 1])
            if isinstance(arr, list):
                return arr
        except Exception:
            pass
    # fallback: a JSON object, either {"results":[...]} or keyed by apex
    oi, oj = text.find("{"), text.rfind("}")
    if oi != -1 and oj != -1 and oj > oi:
        obj = json.loads(text[oi:oj + 1])
        if isinstance(obj, dict):
            for k in ("results", "items", "banks", "data"):
                if isinstance(obj.get(k), list):
                    return obj[k]
            out = []
            for k, v in obj.items():
                if isinstance(v, dict):
                    v = dict(v)
                    v.setdefault("apex", k)
                    out.append(v)
            if out:
                return out
    raise ValueError("no JSON array in agent output")

def cmd_run(args):
    res = load_results()
    titles = host_titles()
    items = queue_items(args.kind, args.limit, args.offset)
    todo = [x for x in items if args.force or x["apex"] not in res]
    print(f"queue={len(items)} todo={len(todo)} (already researched={len(items) - len(todo)})")
    if not todo:
        return 0
    batches = [todo[i:i + args.batch_size] for i in range(0, len(todo), args.batch_size)]
    RAW.mkdir(parents=True, exist_ok=True)

    def work(batch):
        rows = enrich(batch, titles)
        t0 = time.time()
        try:
            arr, raw = call_agent(rows)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            (RAW / f"batch-{stamp}-{batch[0]['apex']}.txt").write_text(raw, encoding="utf-8")
            by_apex = {}
            for o in arr:
                if isinstance(o, dict) and o.get("apex"):
                    by_apex[o["apex"]] = o
            got = 0
            with _lock:
                for it in batch:
                    a = it["apex"]
                    o = by_apex.get(a)
                    if not o:
                        continue
                    o.setdefault("researched_at", datetime.now(timezone.utc).isoformat())
                    o["kind"] = it.get("kind")
                    o["registrant"] = it.get("regr", "")
                    res[a] = o
                    got += 1
                save_results(res)
            print(f"  batch {batch[0]['apex']} (+{len(batch)}) -> {got} results in {time.time() - t0:.0f}s")
        except Exception as e:
            print(f"  batch {batch[0]['apex']} FAILED: {e}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        futs = [ex.submit(work, b) for b in batches]
        for f in concurrent.futures.as_completed(futs):
            f.result()
    tally = Counter(v.get("action") for v in res.values())
    print("results tally:", dict(tally))
    return 0


def norm_tokens(s):
    return {t for t in re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).split()
            if len(t) >= 3 and t not in {"the", "ltd", "limited", "bank", "co", "op", "cooperative", "cooperative", "urban", "sahakari"}}

def merge_overrides(cur: dict, delta: dict) -> dict:
    cur = cur or {"schema": 1}
    for key in ("apex_assignments", "apex_flags", "ifsc_flags"):
        cur.setdefault(key, {})
        cur[key].update(delta.get(key, {}))
    cur.setdefault("bank_ifsc", {})
    for bank_id, codes in delta.get("bank_ifsc", {}).items():
        old = cur["bank_ifsc"].get(bank_id)
        old = old if isinstance(old, list) else ([old] if old else [])
        cur["bank_ifsc"][bank_id] = list(dict.fromkeys(old + list(codes)))
    cur.setdefault("new_banks", [])
    for nb in delta.get("new_banks", []):
        ex = next((x for x in cur["new_banks"] if x.get("id") == nb.get("id")), None)
        if ex:
            ex["apexes"] = list(dict.fromkeys((ex.get("apexes") or []) + (nb.get("apexes") or [])))
        else:
            cur["new_banks"].append(nb)
    return cur


def slugify(name):
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s or "bank"


STOP_TOKENS = {"the", "ltd", "limited", "mydt", "niyamit"}


def norm_bank_name(name):
    s = (name or "").lower()
    for x in ("co-operative", "co operative", "co-op", "co op"):
        s = s.replace(x, "cooperative")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(sorted(t for t in s.split() if t not in STOP_TOKENS))


def existing_bank_index():
    banks = (load_json(ROOT / "master" / "active-banks.json", {}) or {}).get("banks", [])
    idx = {}
    for b in banks:
        k = norm_bank_name(b.get("name"))
        if not k:
            continue
        idx.setdefault(k, set()).add(b.get("name"))
    return {k: next(iter(v)) for k, v in idx.items() if len(v) == 1}



def cmd_apply(args):
    res = load_results()
    ifsc_dir = load_json(ROOT / "data" / "ifsc_dir.json", {}) or {}
    cur = load_json(OVERRIDES, {"schema": 1})
    log = load_json(LOG, {"schema": 1, "entries": {}}) or {"schema": 1, "entries": {}}
    log.setdefault("entries", {})
    known_banks = existing_bank_index()
    delta = {"apex_assignments": {}, "apex_flags": {}, "new_banks": []}
    warnings = []
    skipped = 0
    for a, o in sorted(res.items()):
        action = (o.get("action") or "").lower()
        conf = (o.get("confidence") or "").lower()
        if action not in ("map", "ignore", "new_bank") or conf == "low":
            skipped += 1
            continue
        if action == "map":
            code = (o.get("ifsc_code") or "").strip().upper()
            if code not in ifsc_dir:
                warnings.append(f"{a}: agent code {code!r} not in ifsc_dir.json — skipped")
                skipped += 1
                continue
            nm = o.get("bank_name") or ""
            code_nm = ifsc_dir[code]["name"]
            if nm and not (norm_tokens(nm) & norm_tokens(code_nm)):
                warnings.append(f"{a}: name mismatch agent={nm!r} dir={code_nm!r} code={code} (applied)")
            delta["apex_assignments"][a] = code
            log["entries"][a] = {
                "action": "map", "ifsc_code": code, "bank_name": o.get("bank_name") or code_nm,
                "confidence": conf, "evidence_url": o.get("evidence_url", ""),
                "evidence": o.get("evidence", ""), "researched_at": o.get("researched_at", ""),
            }
        elif action == "ignore":
            delta["apex_flags"][a] = "ignored"
            log["entries"][a] = {
                "action": "ignore", "bank_name": o.get("bank_name", ""),
                "confidence": conf, "evidence_url": o.get("evidence_url", ""),
                "evidence": o.get("evidence", ""), "researched_at": o.get("researched_at", ""),
            }
        elif action == "new_bank":
            nm = (o.get("bank_name") or "").strip()
            if not nm or conf not in ("high", "medium"):
                warnings.append(f"{a}: new_bank needs a name and high/medium confidence — skipped")
                skipped += 1
                continue
            nm = known_banks.get(norm_bank_name(nm), nm)
            cat = (o.get("category") or "ucb-o").lower()
            if cat not in CATEGORIES:
                cat = "ucb-o"
            delta["new_banks"].append({
                "id": slugify(nm), "name": nm, "category": cat,
                "apexes": [a], "ifsc_codes": o.get("ifsc_codes") or [],
            })
            log["entries"][a] = {
                "action": "new_bank", "bank_name": nm, "category": cat,
                "confidence": conf, "evidence_url": o.get("evidence_url", ""),
                "evidence": o.get("evidence", ""), "researched_at": o.get("researched_at", ""),
            }
    applied = Counter()
    applied["map"] = len(delta["apex_assignments"])
    applied["ignore"] = len(delta["apex_flags"])
    applied["new_bank"] = len(delta["new_banks"])
    for w in warnings[:30]:
        print("WARN:", w)
    if len(warnings) > 30:
        print(f"... {len(warnings) - 30} more warnings")
    print("decisions:", dict(applied), "skipped:", skipped)
    if args.dry_run:
        return 0
    cur = merge_overrides(cur, delta)
    OVERRIDES.write_text(json.dumps(cur, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    log["updated"] = datetime.now(timezone.utc).isoformat()
    LOG.write_text(json.dumps(log, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"applied into {OVERRIDES} + {LOG}")
    if not args.no_rebuild:
        subprocess.run([sys.executable, str(ROOT / "scripts" / "build_master.py")], cwd=ROOT, check=True)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--kind", choices=KINDS, default="")
    r.add_argument("--limit", type=int, default=0)
    r.add_argument("--offset", type=int, default=0)
    r.add_argument("--batch-size", type=int, default=10)
    r.add_argument("--concurrency", type=int, default=2)
    r.add_argument("--force", action="store_true")
    r.set_defaults(func=cmd_run)
    a = sub.add_parser("apply")
    a.add_argument("--dry-run", action="store_true")
    a.add_argument("--no-rebuild", action="store_true")
    a.set_defaults(func=cmd_apply)
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
