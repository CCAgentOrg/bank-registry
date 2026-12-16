#!/usr/bin/env python3
"""Daily change feed for the .bank.in registry.

Diffs today's data/hosts.json (and data/probes/web.json when present) against
the last committed snapshot (git HEAD) and appends one day entry to
data/changes.json (rolling 60 days, idempotent per date).

Counts and lists only — no raw page content.

Usage:
    python3 scripts/changes.py
"""
import json
import subprocess
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CHANGES = DATA / "changes.json"
KEEP_DAYS = 60


def git_show(rel: str):
    try:
        p = subprocess.run(["git", "show", f"HEAD:{rel}"], cwd=ROOT,
                           capture_output=True, text=True, timeout=30)
        if p.returncode != 0 or not p.stdout.strip():
            return None
        return json.loads(p.stdout)
    except Exception:  # noqa: BLE001
        return None


def main() -> int:
    if not (DATA / "hosts.json").exists():
        print("changes: hosts.json missing", file=sys.stderr)
        return 1
    hosts = json.loads((DATA / "hosts.json").read_text())
    cur = {h["d"]: h for h in hosts}
    prev_list = git_show("data/hosts.json")
    prev = {h["d"]: h for h in prev_list} if prev_list else {}

    new_hosts, deaths, revived = [], [], []
    if prev:
        for d, h in cur.items():
            old = prev.get(d)
            if old is None:
                new_hosts.append({"d": d, "a": h.get("a"), "s": h.get("s")})
            elif old.get("s") != "d" and h.get("s") == "d":
                deaths.append({"d": d, "a": h.get("a"), "was": old.get("s")})
            elif old.get("s") == "d" and h.get("s") in ("a", "s"):
                revived.append({"d": d, "a": h.get("a"), "now": h.get("s")})

    prev_apexes = {h.get("a") for h in (prev_list or [])}
    cur_apexes = {h.get("a") for h in hosts if h.get("a")}
    new_banks = sorted(cur_apexes - prev_apexes) if prev_apexes else []
    # apexes that lost every host
    cur_by_apex = defaultdict(int)
    for h in hosts:
        cur_by_apex[h.get("a")] += 1
    cur_alive_by_apex = defaultdict(int)
    for h in hosts:
        if h.get("s") in ("a", "s"):
            cur_alive_by_apex[h.get("a")] += 1

    web = None
    wp = DATA / "probes" / "web.json"
    if wp.exists():
        try:
            web = json.loads(wp.read_text()).get("results")
        except Exception:  # noqa: BLE001
            web = None
    prev_web = git_show("data/probes/web.json")
    prev_web = prev_web.get("results") if isinstance(prev_web, dict) else None

    cert_expiring = []
    grade_drops = []
    if web:
        for host, r in web.items():
            if not r:
                continue
            c = r.get("c")
            if isinstance(c, int) and 0 <= c <= 30:
                cert_expiring.append({"d": host, "days": c})
            if prev_web and host in prev_web:
                old = prev_web[host] or {}
                og, ng = old.get("g"), r.get("g")
                if isinstance(og, int) and isinstance(ng, int) and og - ng >= 10:
                    grade_drops.append({"d": host, "from": og, "to": ng})
        cert_expiring.sort(key=lambda x: x["days"])
        grade_drops.sort(key=lambda x: x["from"] - x["to"], reverse=True)

    today = date.today().isoformat()
    doc = {"schema": 1, "updated": today, "days": []}
    if CHANGES.exists():
        try:
            old = json.loads(CHANGES.read_text())
            doc["days"] = [d for d in old.get("days", []) if d.get("date") != today]
        except Exception:  # noqa: BLE001
            pass

    entry = {
        "date": today,
        "snapshot": (json.loads((DATA / "stats.json").read_text()).get("snapshot")
                     if (DATA / "stats.json").exists() else today),
        "new_hosts": new_hosts[:500],
        "new_hosts_n": len(new_hosts),
        "deaths": deaths[:500],
        "deaths_n": len(deaths),
        "revived": revived[:200],
        "revived_n": len(revived),
        "new_banks": new_banks[:200],
        "new_banks_n": len(new_banks),
        "cert_expiring_30d_n": len(cert_expiring),
        "cert_expiring": cert_expiring[:100],
        "grade_drops_n": len(grade_drops),
        "grade_drops": grade_drops[:100],
    }
    doc["days"].insert(0, entry)
    doc["days"] = doc["days"][:KEEP_DAYS]
    CHANGES.write_text(json.dumps(doc, separators=(",", ":")) + "\n")
    print(f"changes: new {len(new_hosts)} · dead {len(deaths)} · revived {len(revived)} "
          f"· new banks {len(new_banks)} · cert≤30d {len(cert_expiring)} · grade drops {len(grade_drops)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
