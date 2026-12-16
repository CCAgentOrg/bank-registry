#!/usr/bin/env python3
"""Fetch RBI's List of Banks in India -> data/upstream/rbi-banklist.json.

Source: https://www.rbi.org.in/commonman/English/Scripts/BanksinIndia.aspx
Parses the name+website tables (scheduled commercial banks: SBI & nationalised,
domestic private, small finance, payments, RRB, foreign) and the State
Co-operative Banks list. Falls back through ocitwo (India egress) if the
direct fetch fails.

Output shape:
  {"source", "fetched_at", "categories": {cat: [{"name", "website", "apex"}]},
   "banks": [{"name", "category", "website", "apex"}]}
"""
from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "upstream" / "rbi-banklist.json"
RAW = ROOT / "cache" / "rbi-banklist.html"
URL = "https://www.rbi.org.in/commonman/English/Scripts/BanksinIndia.aspx"
UA = "Mozilla/5.0 (compatible; bank-registry/1.0; +https://ccagentorg.github.io/bank-registry/)"
OCITWO = Path("/home/workspace/Skills/ocitwo-access/scripts/ocitwo.sh")

# table header text -> canonical category
CATS = {
    "sbi & nationalised banks": "psb",
    "domestic private sector banks": "private",
    "small finance banks": "sfb",
    "payments banks": "pb",
    "regional rural banks": "rrb",
    "foreign banks in india": "foreign",
}


def norm_ws(s: str) -> str:
    return " ".join((s or "").split())


def fetch_direct() -> str | None:
    try:
        req = urllib.request.Request(URL, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=45) as r:
            body = r.read().decode("latin-1", errors="replace")
        if "BanksinIndia" in body or "Nationalised Banks" in body:
            return body
    except Exception as e:  # noqa: BLE001
        print(f"direct fetch failed: {e}", file=sys.stderr)
    return None


def fetch_ocitwo() -> str | None:
    if not OCITWO.exists():
        return None
    try:
        cmd = [str(OCITWO), "exec",
               f"curl -sL --max-time 60 -A {json.dumps(UA)} {json.dumps(URL)}"]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if out.returncode == 0 and "Nationalised Banks" in out.stdout:
            return out.stdout
        print(f"ocitwo fetch failed: rc={out.returncode} {out.stderr[:200]}", file=sys.stderr)
    except Exception as e:  # noqa: BLE001
        print(f"ocitwo fetch error: {e}", file=sys.stderr)
    return None


def apex_of(url: str) -> str:
    """Hostname of a business website; registrable apex when it is .bank.in."""
    try:
        host = (urlparse(url).hostname or "").lower().strip(".")
    except Exception:  # noqa: BLE001
        return ""
    if host.endswith(".bank.in"):
        parts = host.split(".")
        return ".".join(parts[-3:]) if len(parts) >= 3 else host
    return host


def parse(html: str) -> dict:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    # only leaf tables: nested layout tables would otherwise re-match the same rows
    tables = [t for t in soup.find_all("table") if not t.find("table")]
    cats: dict[str, list[dict]] = {}
    seen: set[str] = set()

    for t in tables:
        ths = [norm_ws(x.get_text(" ", strip=True)) for x in t.find_all("th")]
        head = next((h for h in ths if h), "")
        cat = CATS.get(head.lower())
        if not cat:
            continue
        # address-only tables repeat a category heading but have no Sr.No column
        if not any(re.match(r"^(sr|sl)\.?\s*no\b", h, re.I) for h in ths):
            continue
        rows = []
        for tr in t.find_all("tr"):
            a = tr.find("a", href=True)
            tds = [norm_ws(td.get_text(" ", strip=True)) for td in tr.find_all("td")]
            if a is not None:
                name = norm_ws(a.get_text(" ", strip=True))
                website = a["href"].strip()
            else:
                rowtxt = norm_ws(tr.get_text(" ", strip=True))
                m = re.match(r"^\d+\.?\s+(.+?)$", rowtxt)
                if not m:
                    continue
                name = m.group(1)
                website = ""
            if not name or re.fullmatch(r"\d+\.?", name) or name.lower() == head.lower():
                continue
            if "wholly owned subsidiary" in name.lower():
                continue
            # strip trailing '.' leftovers
            name = name.strip(" .")
            key = (cat, name.lower())
            if key in seen:
                continue
            seen.add(key)
            rows.append({"name": name, "website": website, "apex": apex_of(website) if website else ""})
        if rows:
            cats.setdefault(cat, []).extend(rows)

    # Address table (private/LAB/SFB/PB combined) carries the freshest names:
    # LABs are absent from the name tables and Jio Payments Bank is missing from
    # the Payments Banks name table. Merge any bank name we do not have yet.
    addr_cats = (
        ("private sector banks", "private"),
        ("local area banks", "lab"),
        ("small finance banks", "sfb"),
        ("payments banks", "pb"),
    )
    name_re = re.compile(r"^(.+?(?:Limited|Ltd\.?))(?=[\s,]|$)")
    for t in tables:
        ths = [norm_ws(x.get_text(" ", strip=True)) for x in t.find_all("th")]
        if not any("Local Area Banks (LABs)" in h for h in ths):
            continue
        cur = None
        for tr in t.find_all("tr"):
            cells = tr.find_all(["td", "th"])
            txt = norm_ws(" ".join(c.get_text(" ", strip=True) for c in cells))
            low = txt.lower()
            if "address" not in low:
                for key, cat in addr_cats:
                    if key in low:
                        cur = cat
                        break
            if not cur:
                continue
            for c in cells:
                v = norm_ws(c.get_text(" ", strip=True))
                m = name_re.match(v)
                if not m:
                    continue
                nm = m.group(1).strip(" ,.;")
                if not nm:
                    continue
                norm = re.sub(r"[^a-z0-9]", "", nm.lower())
                have = {re.sub(r"[^a-z0-9]", "", r["name"].lower()) for r in cats.get(cur, [])}
                if norm in have:
                    continue
                cats.setdefault(cur, []).append({"name": nm, "website": "", "apex": ""})

    # State Co-operative Banks: address cells, no links. Names end at Ltd/Limited/Maryadit.
    scb_rows: list[dict] = []
    for t in tables:
        ths = [norm_ws(x.get_text(" ", strip=True)) for x in t.find_all("th")]
        if not any("State Co-operative Banks" in h for h in ths):
            continue
        for td in t.find_all("td"):
            txt = norm_ws(td.get_text(" ", strip=True))
            if not txt or re.fullmatch(r"\d+\.?", txt):
                continue
            m = re.match(r"^(.+?(?:Ltd\.?|Limited|Maryadit))", txt)
            if not m:
                continue
            name = norm_ws(m.group(1).strip(" ,.;"))
            if len(name) < 10 or len(name) > 120 or name.lower() in ("note",):
                continue
            if any(r["name"] == name for r in scb_rows):
                continue
            scb_rows.append({"name": name, "website": "", "apex": ""})
    if scb_rows:
        cats["scb"] = scb_rows

    # Registered-address tables carry the current list for private/LAB/SFB/PB
    # (the name-only PB table is stale: it omits Jio Payments Bank; LABs have
    # only an address table). Union those rows in, deduped by normalised name.
    ADDR_SECTIONS = [
        ("local area banks", "lab"),
        ("small finance banks", "sfb"),
        ("payments banks", "pb"),
        ("private sector banks", "private"),
    ]
    NAME_RE = re.compile(r"^(.+?(?:Limited|Ltd\.?))(?=\s|$|,)")

    def normkey(n: str) -> str:
        return re.sub(r"[^a-z0-9]", "", n.lower())

    existing = {cat: {normkey(r["name"]) for r in rows} for cat, rows in cats.items()}
    for t in tables:
        ths = [norm_ws(x.get_text(" ", strip=True)).lower() for x in t.find_all("th")]
        if not any("local area banks" in h for h in ths):
            continue
        section = None
        for tr in t.find_all("tr"):
            cells = tr.find_all(["td", "th"])
            ctexts = [norm_ws(c.get_text(" ", strip=True)) for c in cells]
            if len(cells) == 1 and cells[0].name == "td":
                low = ctexts[0].lower()
                found = next((cat for key, cat in ADDR_SECTIONS if key in low), None)
                if found:
                    section = found
                continue
            if not section:
                continue
            for i, c in enumerate(cells):
                if not re.fullmatch(r"\d+\.?", ctexts[i]):
                    continue
                if i + 1 >= len(cells):
                    continue
                m = NAME_RE.match(ctexts[i + 1])
                if not m:
                    continue
                name = norm_ws(m.group(1).strip(" ,.;"))
                if len(name) < 5 or normkey(name) in existing.get(section, set()):
                    continue
                cats.setdefault(section, []).append({"name": name, "website": "", "apex": ""})
                existing.setdefault(section, set()).add(normkey(name))

    banks = []
    for cat, rows in cats.items():
        for r in rows:
            banks.append({"name": r["name"], "category": cat,
                          "website": r["website"], "apex": r["apex"]})
    banks.sort(key=lambda b: b["name"].lower())
    return {
        "source": URL,
        "fetched_at": dt.date.today().isoformat(),
        "categories": cats,
        "banks": banks,
    }


def main() -> int:
    html = fetch_direct() or fetch_ocitwo()
    if not html:
        print("ERROR: could not fetch RBI list", file=sys.stderr)
        return 1
    RAW.parent.mkdir(parents=True, exist_ok=True)
    RAW.write_text(html, encoding="latin-1")
    data = parse(html)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    counts = ", ".join(f"{k} {len(v)}" for k, v in sorted(data["categories"].items()))
    print(f"wrote {OUT.relative_to(ROOT)} ({len(data['banks'])} banks): {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
