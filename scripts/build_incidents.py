#!/usr/bin/env python3
"""Build the per-bank cyber-incident ledger and subpages from the curated seed.

Reads  data/incidents-source.json  (hand-curated, PII-free incident records
keyed to master bank ids and .bank.in apexes) and writes:

  data/incidents.json               — derived, compact: incidents by id,
                                      by apex and by bank id (consumed by the
                                      Find-your-bank kundli in assets/app.js)
  bank/incidents/<apex>.html        — standalone "Cyber incidents" subpage per
                                      affected apex, styled like the Bank
                                      Kundli pages (assets/kundli.css)

Run after build_master/build_lookup so bank ids resolve. Refresh order in
refresh.sh / .github/workflows/refresh.yml: before build_kundli.py (which
embeds a short incidents section in every affected kundli page).
"""
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://bankregistry.cashlessconsumer.in"

STATUS_LABEL = {
    "verified": "Verified by our bench",
    "defacement-verified": "Defacement verified",
    "bank-confirmed": "Bank-confirmed",
    "under-verification": "Under verification",
    "claim-unverified": "Claim unverified",
}
STATUS_CLS = {
    "verified": "ok",
    "defacement-verified": "ok",
    "bank-confirmed": "ok",
    "under-verification": "warn",
    "claim-unverified": "bad",
}


def esc(s):
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def load(rel, default):
    p = ROOT / rel
    if not p.exists():
        return default
    return json.loads(p.read_text())


def bank_meta(lookup):
    out = {}
    for b in lookup.get("banks", []):
        out[b.get("id", "")] = {
            "name": b.get("name") or "",
            "apexes": [a.get("d") for a in (b.get("apexes") or []) if a.get("d")],
            "ifsc": b.get("ifsc") or [],
            "cat": b.get("cat") or "",
        }
    return out


def validate(incidents, meta, statuses):
    errs = []
    ids = set()
    for inc in incidents:
        iid = inc.get("id", "")
        if not iid:
            errs.append("incident missing id")
            continue
        if iid in ids:
            errs.append(f"duplicate incident id {iid}")
        ids.add(iid)
        for key in ("date", "actor", "type", "title", "claim", "status", "level", "verdict", "page"):
            if not inc.get(key):
                errs.append(f"{iid}: missing {key}")
        if inc.get("status") not in STATUS_LABEL:
            errs.append(f"{iid}: unknown status {inc.get('status')}")
        banks = inc.get("banks") or []
        if not banks:
            errs.append(f"{iid}: no banks listed")
        for bid in banks:
            if bid not in meta:
                errs.append(f"{iid}: bank id {bid} not in data/lookup.json")
        for apex in inc.get("apexes") or []:
            known = any(apex in m["apexes"] for m in meta.values())
            if not known:
                errs.append(f"{iid}: apex {apex} not linked to any bank in lookup.json")
    return errs


def incident_card(inc, bank_name):
    cls = STATUS_CLS.get(inc["status"], "warn")
    label = STATUS_LABEL.get(inc["status"], inc["status"])
    return f"""  <article class="kcard kincident">
    <div class="kihead">
      <span class="kidate">{esc(inc.get("date_label") or inc["date"])}</span>
      <span class="kp {cls}">{esc(label)} · {esc(inc["level"])}</span>
      <span class="kcat">{esc(inc["type"])}</span>
    </div>
    <h2>{esc(inc["title"])}</h2>
    <p class="kimeta">Actor: {esc(inc["actor"])} · Entity: {esc(bank_name)}</p>
    <p class="kiclaim">{esc(inc["claim"])}</p>
    <p class="knote"><b>Our verdict:</b> {esc(inc["verdict"])} · <a href="{esc(inc["page"])}" rel="noopener">Full verification →</a></p>
  </article>"""


def build_page(apex, bank_id, meta, incidents, snapshot):
    m = meta.get(bank_id, {})
    name = m.get("name") or apex
    incs = incidents.get(bank_id) or []
    n = len(incs)
    cards = "".join(incident_card(i, name) for i in incs)
    updated = max((i.get("updated") or i.get("date") or "") for i in incs) if incs else ""
    other_apexes = [a for a in m.get("apexes", []) if a != apex]
    cross = ""
    if other_apexes:
        links = " · ".join(
            f'<a href="{esc(a)}.html">{esc(a)}</a>' for a in other_apexes
        )
        cross = f'<p class="knote">Incident pages for the other domains of this bank: {links}</p>'
    title = f"{apex} — Cyber incidents ({n})"
    desc = (
        f"Cyber incidents (breach claims, defacements, confirmed disclosures) recorded against "
        f"{name} and its .bank.in domain {apex}, with our verification status. Part of the "
        f"bank.in Birth & Death Registry's Bank Kundli."
    )
    canonical = f"{BASE}/bank/incidents/{apex}.html"
    ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": f"{name} — Cyber incidents",
        "url": canonical,
        "isPartOf": {"@type": "WebSite", "name": "bank.in Birth & Death Registry", "url": BASE + "/"},
        "about": {"@type": "Organization", "name": name},
    }
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{canonical}">
<meta property="og:title" content="{esc(name)} — Cyber incidents">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{canonical}">
<meta property="og:type" content="website">
<meta name="robots" content="index,follow">
<link rel="alternate" type="text/markdown" title="LLM-friendly summary" href="{BASE}/llms.txt">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><rect width='100' height='100' rx='18' fill='%239b2c2c'/><text x='50' y='68' font-size='58' text-anchor='middle' fill='%23fff' font-family='Georgia'>!</text></svg>">
<link rel="stylesheet" href="../../assets/kundli.css">
<script type="application/ld+json">{json.dumps(ld)}</script>
</head>
<body>
<header class="khead">
  <a href="../../">← bank.in Birth &amp; Death Registry</a>
  <span class="snap">Snapshot {esc(snapshot)}</span>
</header>
<main class="kwrap">
  <p class="kicker">Bank Kundli · Cyber incidents</p>
  <h1>{esc(name)}</h1>
  <p class="ksub">{n} recorded incident{n if n == 1 else "s"} · domain <a href="../{esc(apex)}.html">{esc(apex)}</a> (its <a href="../{esc(apex)}.html">Bank Kundli</a>) · last updated {esc(updated)}</p>
{cards}
  <section class="kcard">
    <h2>What this page tracks</h2>
    <p class="kiclaim">Public cyber incidents tied to this bank: breach and extortion claims, defacements, fraud events and incidents the bank itself disclosed. Every row carries a claim-status pill — bank-confirmed, verified by our bench, under verification, or unverified claim — and links to the full verification. Claims are summarised without any personal data; a leak-site listing is never proof of a breach.</p>
    <p class="knote">Routine probe findings (exposed files, missing DNSSEC, weak headers) are not incidents; they live on the <a href="../{esc(apex)}.html">kundli's trust signals</a> and in the <a href="../../?tab=reports">reports</a>. Curated by CashlessConsumer's security desk — <a href="https://cyber.cashlessconsumer.in/pages/incidents.html" rel="noopener">full incident ledger across banks</a>.</p>
  </section>
  {cross}
  <p class="kfoot">Generated from the daily bank.in registry — <a href="../../">census</a> · <a href="../../?tab=bank&amp;apex={esc(apex)}">kundli</a> · <a href="https://cyber.cashlessconsumer.in/pages/incidents.html" rel="noopener">incident ledger</a></p>
  <p class="kfoot">Cookieless analytics: GoatCounter (self-hosted by CashlessConsumer) counts aggregate page visits only — no cookies, IP addresses, user agents or individual pageviews. No advertising or cross-site trackers.</p>
</main>
<script data-goatcounter="https://stats.cashlessconsumer.in/bankregistry/count" async src="https://stats.cashlessconsumer.in/bankregistry/count.js"></script>
</body>
</html>
"""


def main() -> int:
    seed = load("data/incidents-source.json", {})
    lookup = load("data/lookup.json", {})
    stats = load("data/stats.json", {})
    snapshot = (stats or {}).get("snapshot") or str(date.today())
    incidents_in = seed.get("incidents") or []
    meta = bank_meta(lookup)

    errs = validate(incidents_in, meta, seed.get("status_keys") or {})
    if errs:
        for e in errs:
            print(f"build_incidents: {e}", file=sys.stderr)
        return 1

    by_apex, by_bank = {}, {}
    incidents = {}
    for inc in incidents_in:
        iid = inc["id"]
        banks = inc["banks"]
        incidents[iid] = {
            "id": iid,
            "banks": banks,
            "apexes": inc.get("apexes") or [],
            "date": inc["date"],
            "date_label": inc.get("date_label") or inc["date"],
            "actor": inc["actor"],
            "type": inc["type"],
            "title": inc["title"],
            "claim": inc["claim"],
            "status": inc["status"],
            "status_label": STATUS_LABEL.get(inc["status"], inc["status"]),
            "level": inc["level"],
            "verdict": inc["verdict"],
            "page": inc["page"],
            "updated": inc.get("updated") or inc["date"],
        }
        for bid in banks:
            by_bank.setdefault(bid, []).append(iid)
        for apex in inc.get("apexes") or []:
            by_apex.setdefault(apex, []).append(iid)

    for v in by_apex.values():
        v.sort(key=lambda i: incidents[i]["date"], reverse=True)
    for v in by_bank.values():
        v.sort(key=lambda i: incidents[i]["date"], reverse=True)

    out = {
        "schema": 1,
        "updated": seed.get("updated") or str(date.today()),
        "snapshot": snapshot,
        "counts": {"incidents": len(incidents), "banks": len(by_bank), "apexes": len(by_apex)},
        "status_labels": STATUS_LABEL,
        "status_classes": STATUS_CLS,
        "incidents": incidents,
        "by_apex": by_apex,
        "by_bank": by_bank,
    }
    (ROOT / "data" / "incidents.json").write_text(json.dumps(out, indent=1) + "\n")

    outdir = ROOT / "bank" / "incidents"
    outdir.mkdir(parents=True, exist_ok=True)
    written = 0
    # Every apex linked to an incident bank gets the bank's full incident page,
    # so the kundli of any of the bank's domains links to a matching subpage.
    apex_to_bank = {}
    for bid, ids in by_bank.items():
        for a in meta.get(bid, {}).get("apexes", []):
            apex_to_bank[a] = bid
    rec_by_bank = {
        bid: [incidents[i] for i in ids] for bid, ids in by_bank.items()
    }
    for apex, bid in sorted(apex_to_bank.items()):
        (outdir / f"{apex}.html").write_text(build_page(apex, bid, meta, rec_by_bank, snapshot))
        written += 1

    stale = sorted(p.name for p in outdir.glob("*.html") if p.name not in {f"{a}.html" for a in apex_to_bank})
    for name in stale:
        (outdir / name).unlink()

    print(f"build_incidents: {len(incidents)} incidents, {len(by_bank)} banks, wrote {written} pages → bank/incidents/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
