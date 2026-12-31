#!/usr/bin/env python3
"""Monthly reports for the .bank.in registry.

Writes:
  monthly/index.html       — month index (newest first)
  monthly/<YYYY-MM>.html   — one report per month (births, discoveries, changes)
  monthly/<YYYY-MM>.md     — same report as Markdown (for LLM consumption)

Sources: data/stats.json (births_by_month, discoveries_by_month),
data/changes.json (rolling day feed), data/hosts.json (hostnames per month not stored;
lists are limited to what the change feed holds).
"""
import json
import sys
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import theme  # noqa: E402

DATA = ROOT / "data"
OUT = ROOT / "monthly"
BASE = "https://bankregistry.cashlessconsumer.in"

GOAT = (
    '<script data-goatcounter="https://stats.cashlessconsumer.in/bankregistry/count" '
    'async src="https://stats.cashlessconsumer.in/bankregistry/count.js"></script>'
)
ANALYTICS_NOTE = (
    '<p class="kfoot">Cookieless analytics: GoatCounter (self-hosted by CashlessConsumer) '
    'counts aggregate page visits only — no cookies, IP addresses, user agents or individual '
    'pageviews. No advertising or cross-site trackers.</p>'
)


def render_page(*, title, desc, canonical, md, snapshot, crumbs, body):
    extra_head = (
        f'<link rel="canonical" href="{esc(canonical)}">\n'
        f'<link rel="alternate" type="text/markdown" href="{esc(md)}">'
    )
    page = theme.document(
        title,
        desc,
        prefix="../",
        active="incidents",
        crumbs=crumbs,
        snapshot=snapshot,
        extra_css=("kundli.css",),
        extra_head=extra_head,
        body=body + "\n" + ANALYTICS_NOTE,
        main_class="kwrap",
    )
    return page.replace("</body>", GOAT + "\n</body>")


def load(p, default):
    try:
        return json.loads((DATA / p).read_text())
    except Exception:  # noqa: BLE001
        return default


def fmt(n):
    return f"{n:,}"


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def main() -> int:
    stats = load("stats.json", {})
    changes = load("changes.json", {})
    snap = stats.get("snapshot", "")
    births = {int(m["m"][:4]) * 100 + int(m["m"][5:7]): m["n"] for m in stats.get("births_by_month", []) if m.get("m")}
    disc = {int(m["m"][:4]) * 100 + int(m["m"][5:7]): m["n"] for m in stats.get("discoveries_by_month", []) if m.get("m")}
    days = OrderedDict()
    for d in changes.get("days", []):
        m = (d.get("date") or "")[:7]
        if m:
            days.setdefault(m, []).append(d)

    months = sorted(set(births) | set(disc) | {int(m[:4]) * 100 + int(m[5:7]) for m in days}, reverse=True)
    OUT.mkdir(exist_ok=True)
    links = []
    for mm in months:
        y, mo = divmod(mm, 100)
        key = f"{y:04d}-{mo:02d}"
        b_n = births.get(mm, 0)
        d_n = disc.get(mm, 0)
        md = f"{BASE}/monthly/{key}.md"
        canon = f"{BASE}/monthly/{key}.html"
        dayrows = days.get(key, [])
        new_h = sum(x.get("new_hosts_n", 0) for x in dayrows)
        deaths = sum(x.get("deaths_n", 0) for x in dayrows)
        revived = sum(x.get("revived_n", 0) for x in dayrows)
        new_b = sum(x.get("new_banks_n", 0) for x in dayrows)
        lines_h = [f"<p class=\"kicker\">Monthly report</p><h1>{key}</h1>",
                   f"<p class=\"ksub\">Snapshot {esc(snap)} · source: bank.in registry</p>",
                   "<div class=\"kgrid\">"
                   f"<div class=\"kpi\"><span class=\"n\">{fmt(b_n)}</span><span class=\"l\">registered (WHOIS created)</span></div>"
                   f"<div class=\"kpi\"><span class=\"n\">{fmt(d_n)}</span><span class=\"l\">hosts first seen</span></div>"
                   f"<div class=\"kpi\"><span class=\"n\">{fmt(new_h)}</span><span class=\"l\">new hosts (feed)</span></div>"
                   f"<div class=\"kpi\"><span class=\"n\">{fmt(deaths)}</span><span class=\"l\">deaths (feed)</span></div>"
                   f"<div class=\"kpi\"><span class=\"n\">{fmt(revived)}</span><span class=\"l\">revivals (feed)</span></div>"
                   f"<div class=\"kpi\"><span class=\"n\">{fmt(new_b)}</span><span class=\"l\">new apex banks (feed)</span></div>"
                   "</div>"]
        mdlines = [f"# bank.in monthly report — {key}", "", f"Snapshot {snap}. Source: {canon}", "",
                   f"- Registered (WHOIS created): {fmt(b_n)}",
                   f"- Hosts first seen: {fmt(d_n)}",
                   f"- New hosts (change feed): {fmt(new_h)}",
                   f"- Deaths (change feed): {fmt(deaths)}",
                   f"- Revivals (change feed): {fmt(revived)}",
                   f"- New apex banks (change feed): {fmt(new_b)}", ""]
        if dayrows:
            lines_h.append("<section class=\"kcard\"><h2>Daily feed</h2><table class=\"khosts\"><thead><tr><th>Date</th><th>New hosts</th><th>Deaths</th><th>Revived</th><th>New banks</th><th>Cert soon</th></tr></thead><tbody>")
            for x in dayrows:
                lines_h.append(
                    f"<tr><td><a href=\"../explore.html?tab=changes\">{esc(x.get('date'))}</a></td>"
                    f"<td>{x.get('new_hosts_n', 0)}</td><td>{x.get('deaths_n', 0)}</td>"
                    f"<td>{x.get('revived_n', 0)}</td><td>{x.get('new_banks_n', 0)}</td>"
                    f"<td>{x.get('cert_expiring_30d_n', 0)}</td></tr>")
            lines_h.append("</tbody></table></section>")
            mdlines.append("## Daily feed")
            mdlines.append("")
            mdlines.append("| date | new hosts | deaths | revived | new banks |")
            mdlines.append("|---|---|---|---|---|")
            for x in dayrows:
                mdlines.append(f"| {x.get('date')} | {x.get('new_hosts_n', 0)} | {x.get('deaths_n', 0)} | {x.get('revived_n', 0)} | {x.get('new_banks_n', 0)} |")
            mdlines.append("")
        title = f"bank.in monthly report — {key}"
        desc = f".bank.in namespace in {key}: {fmt(b_n)} registrations, {fmt(d_n)} hosts first seen."
        body = "\n".join(lines_h)
        page = render_page(
            title=title,
            desc=desc,
            canonical=canon,
            md=md,
            snapshot=snap,
            crumbs=[("Bankregistry", ""), ("Monthly reports", "monthly/"), (key, None)],
            body=body,
        )
        (OUT / f"{key}.html").write_text(page)
        (OUT / f"{key}.md").write_text("\n".join(mdlines))
        links.append((key, b_n, d_n, new_h, deaths))

    idx = ["<p class=\"kicker\">Monthly reports</p><h1>Month by month</h1>",
           "<p class=\"ksub\">Births, discoveries and the daily change feed, grouped by month.</p>",
           "<table class=\"khosts\"><thead><tr><th>Month</th><th>Registered</th><th>Hosts first seen</th><th>New hosts (feed)</th><th>Deaths (feed)</th></tr></thead><tbody>"]
    for key, b_n, d_n, nh, dt in links:
        idx.append(f"<tr><td><a href=\"{key}.html\">{key}</a> <a href=\"{key}.md\">md</a></td><td>{fmt(b_n)}</td><td>{fmt(d_n)}</td><td>{fmt(nh)}</td><td>{fmt(dt)}</td></tr>")
    idx.append("</tbody></table>")
    index_page = render_page(
        title="bank.in monthly reports",
        desc="Monthly reports for the .bank.in namespace.",
        canonical=f"{BASE}/monthly/index.html",
        md=f"{BASE}/monthly/index.html",
        snapshot=snap,
        crumbs=[("Bankregistry", ""), ("Monthly reports", None)],
        body="\n".join(idx),
    )
    (OUT / "index.html").write_text(index_page)
    print(f"monthly: {len(months)} reports")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
