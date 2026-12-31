#!/usr/bin/env python3
"""Consumer-protection alerts derived from the daily change feed and probes.

Reads data/changes.json (latest day), data/probes/{exposed,web}.json and
data/hosts.json; writes data/alerts.json:

    {schema, generated, items: [{d, a, kind, detail, date, severity}]}

Alert kinds:
  exposed_path    an admin/dump path responded (exposed probe marker m=true)
  admin_hostname  new host whose label looks like an admin/panel/backup surface
  cert_expiring   host certificate expires within 7 days (or expired)
  grade_drop      web-header grade fell since the previous snapshot
  new_bank        a new apex bank appeared in the corpus
  new_host        new hostname seen today (info)
Alerts are counts + hostnames only — no page bodies, no personal data.
"""
import argparse
import json
import os
import re
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
ADMIN_RE = re.compile(r"(^|\.)(admin|administrator|cpanel|webmail|phpmyadmin|backup|db|test|uat|staging|dev|sandbox|jenkins|grafana|kibana)(\.|$)", re.I)


def load(p, default=None):
    try:
        return json.loads((DATA / p).read_text())
    except Exception:  # noqa: BLE001
        return default


def notify(items) -> None:
    """Post a one-message summary to Discord, when DISCORD_ALERTS_WEBHOOK is set."""
    import os
    import urllib.request
    url = os.environ.get("DISCORD_ALERTS_WEBHOOK")
    if not url or not items:
        return
    lines = [f"**bank.in alerts — {date.today().isoformat()} — {len(items)} items**"]
    for it in items[:15]:
        lines.append(f"- [{it['severity']}] {it['kind']}: `{it['d']}` — {it['detail']}")
    if len(items) > 15:
        lines.append(f"… and {len(items) - 15} more — https://bankregistry.cashlessconsumer.in/explore.html?tab=changes")
    body = json.dumps({"content": "\n".join(lines)[:1900]}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=20)
        print("alerts: notified Discord")
    except Exception as e:  # noqa: BLE001
        print(f"alerts: notify failed: {e}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Derive consumer-protection alerts from the registry")
    ap.add_argument("--notify", action="store_true", help="POST the alert summary to DISCORD_ALERTS_WEBHOOK (or ALERTS_WEBHOOK)")
    args = ap.parse_args()
    changes = load("changes.json", {}) or {}
    days = changes.get("days") or []
    today = days[0] if days else {}
    exposed = load("probes/exposed.json", {}) or {}
    exposed = exposed.get("results", {}) if isinstance(exposed, dict) else {}
    web = (load("probes/web.json", {}) or {}).get("results", {}) or {}
    hosts = {h["d"]: h for h in (load("hosts.json", []) or [])}
    items = []

    for d, paths in exposed.items():
        if not isinstance(paths, dict):
            continue
        hits = [p for p, v in paths.items() if isinstance(v, dict) and v.get("m")]
        if hits:
            items.append({
                "d": d, "a": (hosts.get(d) or {}).get("a", ""),
                "kind": "exposed_path", "severity": "high",
                "detail": "responded: " + ", ".join(sorted(hits)[:6]),
                "date": today.get("date", date.today().isoformat()),
            })

    seen_admin = set()
    for h in today.get("new_hosts", []):
        d = h.get("d", "")
        if ADMIN_RE.search(d) and d not in seen_admin:
            seen_admin.add(d)
            items.append({"d": d, "a": h.get("a", ""), "kind": "admin_hostname", "severity": "medium",
                          "detail": "new host with an admin/backup-like label", "date": today.get("date", "")})

    for row in today.get("cert_expiring", [])[:200]:
        d = row.get("d", "")
        days_left = row.get("days")
        if isinstance(days_left, int) and days_left <= 7:
            items.append({"d": d, "a": (hosts.get(d) or {}).get("a", ""), "kind": "cert_expiring",
                          "severity": "medium" if days_left >= 0 else "high",
                          "detail": f"certificate expires in {days_left} days" if days_left >= 0 else f"certificate expired {-days_left} days ago",
                          "date": today.get("date", "")})

    for row in today.get("grade_drops", [])[:200]:
        items.append({"d": row.get("d", ""), "a": row.get("a", ""), "kind": "grade_drop", "severity": "low",
                      "detail": f"grade {row.get('was', '?')} → {row.get('now', '?')}", "date": today.get("date", "")})

    for b in today.get("new_banks", [])[:200]:
        items.append({"d": b if isinstance(b, str) else (b.get("d") or ""), "a": b if isinstance(b, str) else b.get("d", ""),
                      "kind": "new_bank", "severity": "info", "detail": "new apex bank in corpus", "date": today.get("date", "")})

    for h in today.get("new_hosts", [])[:500]:
        d = h.get("d", "")
        if d in seen_admin:
            continue
        items.append({"d": d, "a": h.get("a", ""), "kind": "new_host", "severity": "info",
                      "detail": f"new host ({h.get('s', '?')})", "date": today.get("date", "")})

    items.sort(key=lambda x: ({"high": 0, "medium": 1, "low": 2, "info": 3}.get(x["severity"], 4), x["kind"], x["d"]))
    out = {"schema": 1, "generated": date.today().isoformat(), "items": items}
    (DATA / "alerts.json").write_text(json.dumps(out))
    print(f"alerts: {len(items)} items")
    if args.notify:
        notify(items)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
