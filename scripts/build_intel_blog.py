#!/usr/bin/env python3
"""Build the static change-intel blog from published intel posts.

Reads only data/intel/posts/<slug>.json (one record per published post, written
by scripts/intel_publish.py only after a human approves the rendered poster)
and writes:

  data/intel/index.json    — machine index of published posts
  intel/index.html         — blog landing page (includes an empty state)
  intel/<slug>.html        — one page per published post
  intel/feed.xml           — RSS 2.0 feed

Every post record is validated first; a malformed record, a missing poster file
or a poster sha256 mismatch fails the whole build (non-zero exit) before any
file is written. An empty posts directory is valid: the landing page, empty
index and empty feed are still written.

Deterministic: posts sort newest published_at/date first then slug, and no
timestamps other than the post's own published_at/approved_at are emitted.
Use --check to verify the generated files on disk match without writing.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
from datetime import date, datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import urlparse
from xml.sax.saxutils import escape as xml_escape

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
INTEL_DATA = DATA / "intel"
POSTS_DIR = INTEL_DATA / "posts"
OUT = ROOT / "intel"
POSTERS_DIR = OUT / "posters"
BASE = "https://bankregistry.cashlessconsumer.in"
SITE = "bank.in Birth &amp; Death Registry"

STATUS_LABELS = {
    "verified": "Verified",
    "corroborated": "Corroborated",
    "unverified-claim": "Unverified claim",
}
STATUS_CLASSES = {
    "verified": "ok",
    "corroborated": "warn",
    "unverified-claim": "bad",
}

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
APEX_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
XML_BAD_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def esc(s) -> str:
    if s is None:
        return ""
    return html.escape(str(s), quote=True)


def xml_text(s) -> str:
    return xml_escape(XML_BAD_RE.sub("", "" if s is None else str(s)))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- validation

def _require(cond, msg):
    if not cond:
        raise ValueError(msg)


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


def parse_ts(s):
    """Parse an ISO-8601 timestamp (or date) into an aware UTC datetime, or None."""
    if not isinstance(s, str) or not s.strip():
        return None
    t = s.strip()
    try:
        if "T" not in t and len(t) == 10:
            d = date.fromisoformat(t)
            return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
        if t.endswith("Z"):
            t = t[:-1] + "+00:00"
        dt = datetime.fromisoformat(t)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _valid_ts(s) -> bool:
    return parse_ts(s) is not None


def bank_display(bank) -> str:
    """Display name for a post's bank: name, else 'Unmapped apex <apex>', else 'Registry-wide'."""
    if not isinstance(bank, dict):
        return "Registry-wide"
    name = bank.get("name")
    name = name.strip() if isinstance(name, str) else ""
    if name:
        return name
    apex = bank.get("apex")
    apex = apex.strip() if isinstance(apex, str) else ""
    if apex:
        return f"Unmapped apex {apex}"
    return "Registry-wide"


def _valid_url(u) -> bool:
    if not isinstance(u, str) or not u.strip():
        return False
    try:
        p = urlparse(u.strip())
    except ValueError:
        return False
    return p.scheme in ("http", "https") and bool(p.netloc)


def validate_post(post, root: Path = ROOT, check_poster_file: bool = True,
                  expected_slug: str | None = None) -> None:
    """Validate a published post record; raise ValueError on any problem."""
    _require(isinstance(post, dict), "post must be a JSON object")
    _require(post.get("schema") == 1, "schema must be 1")

    slug = post.get("slug")
    _require(isinstance(slug, str) and bool(SLUG_RE.match(slug)),
             "slug must match ^[a-z0-9][a-z0-9-]{0,79}$")
    if expected_slug is not None:
        _require(slug == expected_slug, f"slug {slug!r} does not match {expected_slug!r}")

    pid = post.get("id")
    _require(isinstance(pid, str) and bool(ID_RE.match(pid)),
             "id must match ^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
    _require(_valid_date(post.get("date")), "date must be YYYY-MM-DD")

    for key in ("title", "headline", "dek", "why_it_matters"):
        _require(_nonempty_str(post.get(key)), f"{key} must be a non-empty string")

    status = post.get("status")
    _require(status in STATUS_LABELS, f"status must be one of {sorted(STATUS_LABELS)}")
    _require(post.get("status_label") == STATUS_LABELS[status],
             f"status_label must be {STATUS_LABELS[status]!r} for status {status!r}")

    conf = post.get("confidence")
    _require(not isinstance(conf, bool) and isinstance(conf, (str, int, float)),
             "confidence must be a string or number")
    if isinstance(conf, str):
        _require(conf.strip() != "", "confidence string must not be empty")

    _require(_valid_ts(post.get("published_at")), "published_at must be an ISO-8601 timestamp")

    bank = post.get("bank")
    _require(isinstance(bank, dict), "bank must be an object")
    _require(isinstance(bank.get("id"), str), "bank.id must be a string (may be empty for registry-wide findings)")
    _require(isinstance(bank.get("name"), str), "bank.name must be a string (may be empty for registry-wide findings)")
    cat = bank.get("category")
    _require(cat is None or isinstance(cat, str), "bank.category must be a string")
    apex = bank.get("apex")
    _require(apex is None or apex == "" or (isinstance(apex, str) and bool(APEX_RE.match(apex))),
             "bank.apex must be a lowercase domain or empty")

    evidence = post.get("evidence")
    _require(isinstance(evidence, list), "evidence must be a list")
    for i, ev in enumerate(evidence):
        _require(isinstance(ev, dict), f"evidence[{i}] must be an object")
        _require(_nonempty_str(ev.get("label")), f"evidence[{i}].label must be a non-empty string")
        _require(_nonempty_str(ev.get("text")), f"evidence[{i}].text must be a non-empty string")
        if ev.get("source_url") not in (None, ""):
            _require(_valid_url(ev.get("source_url")),
                     f"evidence[{i}].source_url must be an http(s) URL")

    timeline = post.get("timeline")
    _require(isinstance(timeline, list), "timeline must be a list")
    for i, tl in enumerate(timeline):
        _require(isinstance(tl, dict), f"timeline[{i}] must be an object")
        _require(_nonempty_str(tl.get("label")), f"timeline[{i}].label must be a non-empty string")
        _require(_nonempty_str(tl.get("value")), f"timeline[{i}].value must be a non-empty string")
        if tl.get("note") is not None:
            _require(isinstance(tl.get("note"), str), f"timeline[{i}].note must be a string")

    caveats = post.get("caveats")
    if isinstance(caveats, str):
        _require(caveats.strip() != "", "caveats string must not be empty")
    elif isinstance(caveats, list):
        for i, c in enumerate(caveats):
            _require(_nonempty_str(c), f"caveats[{i}] must be a non-empty string")
    else:
        raise ValueError("caveats must be a string or a list of strings")

    tags = post.get("tags")
    _require(isinstance(tags, list), "tags must be a list")
    for i, t in enumerate(tags):
        _require(isinstance(t, dict), f"tags[{i}] must be an object")
        _require(_nonempty_str(t.get("key")), f"tags[{i}].key must be a non-empty string")
        _require(_nonempty_str(t.get("value")), f"tags[{i}].value must be a non-empty string")

    ribbon = post.get("ribbon")
    _require(isinstance(ribbon, dict), "ribbon must be an object")
    _require(_nonempty_str(ribbon.get("label")), "ribbon.label must be a non-empty string")
    _require(isinstance(ribbon.get("value"), str), "ribbon.value must be a string")

    sources = post.get("sources")
    _require(isinstance(sources, list), "sources must be a list")
    for i, s in enumerate(sources):
        _require(isinstance(s, dict), f"sources[{i}] must be an object")
        _require(_nonempty_str(s.get("title")), f"sources[{i}].title must be a non-empty string")
        _require(_valid_url(s.get("url")), f"sources[{i}].url must be an http(s) URL")

    poster = post.get("poster")
    _require(isinstance(poster, dict), "poster must be an object")
    expected_png = f"intel/posters/{slug}.png"
    _require(poster.get("png") == expected_png, f"poster.png must be {expected_png!r}")
    _require(isinstance(poster.get("sha256"), str) and bool(SHA_RE.match(poster["sha256"])),
             "poster.sha256 must be 64 lowercase hex characters")
    for key in ("width", "height"):
        v = poster.get(key)
        _require(isinstance(v, int) and not isinstance(v, bool) and v > 0,
                 f"poster.{key} must be a positive integer")
    if check_poster_file:
        png_path = root / poster["png"]
        _require(png_path.is_file(), f"poster file missing: {poster['png']}")
        actual = sha256_file(png_path)
        _require(actual == poster["sha256"],
                 f"poster sha256 mismatch for {poster['png']}: file {actual} != record {poster['sha256']}")

    approval = post.get("approval")
    _require(isinstance(approval, dict), "approval must be an object")
    _require(approval.get("poster_approved") is True, "approval.poster_approved must be true")
    _require(approval.get("by") == "human", "approval.by must be 'human'")
    _require(_nonempty_str(approval.get("via")), "approval.via must be a non-empty string")
    _require(_valid_ts(approval.get("approved_at")), "approval.approved_at must be an ISO-8601 timestamp")

    scan = post.get("scan")
    _require(isinstance(scan, dict), "scan must be an object")
    _require(_valid_date(scan.get("date")), "scan.date must be YYYY-MM-DD")
    if scan.get("model") is not None:
        _require(isinstance(scan.get("model"), str), "scan.model must be a string")


# ---------------------------------------------------------------- loading

def load_posts(root: Path = ROOT, check_poster_file: bool = True):
    """Return (posts, errors). Posts sorted newest published_at/date, then slug."""
    posts_dir = root / "data" / "intel" / "posts"
    if not posts_dir.is_dir():
        return [], []
    posts = []
    errors = []
    seen_slugs = set()
    for path in sorted(posts_dir.glob("*.json")):
        rel = path.relative_to(root).as_posix()
        try:
            post = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            errors.append(f"{rel}: invalid JSON: {e}")
            continue
        try:
            validate_post(post, root=root, check_poster_file=check_poster_file)
        except ValueError as e:
            errors.append(f"{rel}: {e}")
            continue
        expected_name = post["slug"] + ".json"
        if path.name != expected_name:
            errors.append(f"{rel}: filename must be {expected_name!r} (slug {post['slug']!r})")
            continue
        if post["slug"] in seen_slugs:
            errors.append(f"{rel}: duplicate slug {post['slug']!r}")
            continue
        seen_slugs.add(post["slug"])
        posts.append(post)
    return sort_posts(posts), errors


def sort_posts(posts):
    """Newest published_at/date first; ties (and same timestamp) sorted by slug asc."""
    by_slug = sorted(posts, key=lambda p: p["slug"])
    return sorted(
        by_slug,
        key=lambda p: (parse_ts(p.get("published_at")) or parse_ts(p.get("date")), p.get("date") or ""),
        reverse=True,
    )


# ---------------------------------------------------------------- index json

def build_index_json(posts) -> str:
    entries = []
    for p in posts:
        bank = p["bank"]
        entries.append({
            "slug": p["slug"],
            "id": p["id"],
            "title": p["title"],
            "headline": p["headline"],
            "status": p["status"],
            "status_label": p["status_label"],
            "confidence": p["confidence"],
            "published_at": p["published_at"],
            "date": p["date"],
            "bank": bank_display(bank),
            "category": bank.get("category") or "",
            "dek": p["dek"],
            "tags": [{"key": t["key"], "value": t["value"]} for t in p["tags"]],
            "poster": p["poster"]["png"],
            "url": f"{BASE}/intel/{p['slug']}.html",
        })
    updated = ""
    if posts:
        latest = max(
            posts,
            key=lambda p: (parse_ts(p["published_at"]) or parse_ts(p["date"]), p["slug"]),
        )
        updated = latest["published_at"]
    index = {"schema": 1, "updated": updated, "count": len(entries), "posts": entries}
    return json.dumps(index, indent=1, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------- html parts

FAVICON = (
    "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"
    "<rect width='100' height='100' rx='18' fill='%231e3a5f'/>"
    "<text x='50' y='68' font-size='58' text-anchor='middle' fill='%23fff' "
    "font-family='Georgia'>B</text></svg>"
)


def head_html(*, title, desc, canonical, og_type="website", og_image=None, ld=None, twitter_card="summary"):
    ld_json = json.dumps(ld, ensure_ascii=False).replace("</", "<\\/") if ld is not None else None
    og_image_line = ""
    if og_image:
        og_image_line = (
            f'<meta property="og:image" content="{esc(og_image)}">\n'
            f'<meta name="twitter:image" content="{esc(og_image)}">'
        )
    ld_line = f'<script type="application/ld+json">{ld_json}</script>' if ld_json else ""
    return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(canonical)}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{esc(canonical)}">
<meta property="og:type" content="{esc(og_type)}">
<meta property="og:site_name" content="{SITE}">
{og_image_line}
<meta name="robots" content="index,follow">
<meta name="twitter:card" content="{esc(twitter_card)}">
<meta name="twitter:title" content="{esc(title)}">
<meta name="twitter:description" content="{esc(desc)}">
<link rel="alternate" type="application/rss+xml" title="Change intel — bank.in Birth &amp; Death Registry" href="{BASE}/intel/feed.xml">
<link rel="alternate" type="text/markdown" title="LLM-friendly summary" href="{BASE}/llms.txt">
<link rel="icon" href="{FAVICON}">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Instrument+Sans:ital,wght@0,400;0,500;0,600;0,700;1,400&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<link rel="stylesheet" href="../assets/kundli.css">
{ld_line}
</head>
<body>'''


def header_html(latest_date: str) -> str:
    snap = f'\n  <span class="snap">Latest finding {esc(latest_date)}</span>' if latest_date else ""
    return f'''<a class="skip-link" href="#main">Skip to main content</a>
<header class="khead">
  <a href="../index.html">← bank.in Birth &amp; Death Registry</a>
  <nav class="knav" aria-label="Site"><a href="../index.html?tab=bank">Find your bank</a><a href="../bank/incidents/timeline.html">Incidents timeline</a><a href="../quality.html">Data quality</a><a href="index.html">Change intel</a></nav>{snap}
</header>'''


def footer_html() -> str:
    return f'''  <p class="kfoot">Generated from published change-intel posts — <a href="../index.html">census</a> · <a href="../quality.html">data quality</a> · <a href="index.html">change intel</a> · <a href="feed.xml">RSS feed</a> · <a href="../about.html">about &amp; credits</a></p>
  <p class="kfoot">Cookieless analytics: GoatCounter (self-hosted by CashlessConsumer) counts aggregate page visits only — no cookies, IP addresses, user agents or individual pageviews. No advertising or cross-site trackers.</p>
</main>
<script data-goatcounter="https://stats.cashlessconsumer.in/bankregistry/count" async src="https://stats.cashlessconsumer.in/bankregistry/count.js"></script>'''


def _poster_img(src: str, width: int, height: int, alt: str, lazy: bool) -> str:
    loading = ' loading="lazy"' if lazy else ""
    return (
        f'<img src="{esc(src)}"{loading} width="{width}" height="{height}" '
        f'alt="{esc(alt)}" style="display:block;max-width:100%;height:auto;'
        f'border:1px solid var(--line);border-radius:8px">'
    )


def _confidence_str(conf) -> str:
    if isinstance(conf, float):
        return f"{conf:g}"
    return str(conf)


# ---------------------------------------------------------------- index page

def render_index_html(posts) -> str:
    canonical = f"{BASE}/intel/"
    title = "Change intel — bank.in Birth & Death Registry"
    desc = (
        "Daily change-intel findings on the .bank.in estate: new hosts and estates, "
        "deaths, revivals, incidents and trust-signal shifts — each published only "
        "after a human approves its rendered poster."
    )
    latest_date = max((p["date"] for p in posts), default="")
    ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "CollectionPage",
                "@id": f"{canonical}#webpage",
                "url": canonical,
                "name": title,
                "description": desc,
                "isPartOf": {"@id": f"{BASE}/#website"},
            },
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "bank.in Birth & Death Registry", "item": f"{BASE}/"},
                    {"@type": "ListItem", "position": 2, "name": "Change intel", "item": canonical},
                ],
            },
        ],
    }
    if posts:
        ld["@graph"].append({
            "@type": "ItemList",
            "@id": f"{canonical}#posts",
            "name": "Published change-intel findings",
            "numberOfItems": len(posts),
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": i,
                    "url": f"{BASE}/intel/{p['slug']}.html",
                    "name": p["headline"],
                }
                for i, p in enumerate(posts, 1)
            ],
        })

    if posts:
        cards = []
        for p in posts:
            bank = p["bank"]
            cls = STATUS_CLASSES[p["status"]]
            meta_bits = [p["date"]]
            if bank.get("name"):
                meta_bits.append(bank["name"])
            elif bank.get("apex"):
                meta_bits.append("Unmapped apex " + bank["apex"])
            else:
                meta_bits.append("Registry-wide")
            if bank.get("category"):
                meta_bits.append(bank["category"])
            ribbon = ""
            if p["ribbon"]["label"] or p["ribbon"]["value"]:
                ribbon = f' <span class="kp">{esc(p["ribbon"]["label"])}: {esc(p["ribbon"]["value"])}</span>'
            cards.append(f'''  <article class="kcard">
    <p class="kicker">{esc(" · ".join(meta_bits))}</p>
    <h2><a href="{esc(p['slug'])}.html">{esc(p["headline"])}</a></h2>
    <p class="kpills"><span class="kp {cls}">{esc(p["status_label"])}</span>{ribbon}</p>
    <p><a href="{esc(p['slug'])}.html">{_poster_img("posters/" + p['slug'] + ".png", p["poster"]["width"], p["poster"]["height"], "Poster: " + p["headline"], True)}</a></p>
    <p>{esc(p["dek"])}</p>
    <p class="knote">Published {esc(p["published_at"])} · confidence {esc(_confidence_str(p["confidence"]))} · <a href="{esc(p['slug'])}.html">Read the finding →</a></p>
  </article>''')
        listing = "\n".join(cards)
    else:
        listing = '''  <section class="kcard" id="empty">
    <h2>No findings published yet</h2>
    <p class="knote">Nothing has passed the human poster-approval gate yet. The daily change-intel scan runs in the background; approved findings will appear here and in <a href="feed.xml">feed.xml</a>.</p>
  </section>'''

    count_line = f" · {len(posts)} published finding{'s' if len(posts) != 1 else ''}" if posts else ""
    body = f'''{header_html(latest_date)}
<main class="kwrap" id="main">
  <p class="kicker">Registry · Change intel</p>
  <h1>Change intel</h1>
  <p class="ksub">Daily change-intel findings on the .bank.in estate — what changed, why it matters and what we could not confirm. Every finding is detected by the daily change-intel scan and published only after a human approves its rendered poster; nothing here is auto-published.</p>
  <p class="knote">Machine-readable index: <a href="../data/intel/index.json"><code>data/intel/index.json</code></a> · RSS: <a href="feed.xml">feed.xml</a>{count_line}</p>
{listing}
{footer_html()}
</body>
</html>
'''
    return head_html(title=title, desc=desc, canonical=canonical, ld=ld) + "\n" + body


# ---------------------------------------------------------------- post page

def render_post_html(p) -> str:
    slug = p["slug"]
    canonical = f"{BASE}/intel/{slug}.html"
    bank = p["bank"]
    cls = STATUS_CLASSES[p["status"]]
    title = f"{p['headline']} — Change intel — bank.in Birth & Death Registry"
    desc = p["dek"]
    og_image = f"{BASE}/{p['poster']['png']}"
    ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "Article",
                "@id": f"{canonical}#article",
                "headline": p["headline"],
                "description": p["dek"],
                "datePublished": p["published_at"],
                "dateModified": p["published_at"],
                "url": canonical,
                "image": [og_image],
                "author": {"@type": "Organization", "name": "CashlessConsumer"},
                "publisher": {"@type": "Organization", "name": "CashlessConsumer"},
                "isPartOf": {"@id": f"{BASE}/#website"},
                "about": {"@type": "Thing", "name": bank_display(bank)},
            },
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "bank.in Birth & Death Registry", "item": f"{BASE}/"},
                    {"@type": "ListItem", "position": 2, "name": "Change intel", "item": f"{BASE}/intel/"},
                    {"@type": "ListItem", "position": 3, "name": p["headline"], "item": canonical},
                ],
            },
        ],
    }

    apex = bank.get("apex") or ""
    display = bank_display(bank)
    if apex:
        named = isinstance(bank.get("name"), str) and bank["name"].strip() != ""
        apex_note = f' (<span class="mono">{esc(apex)}</span>)' if named else ""
        bank_html = (
            f'<a href="../index.html?tab=bank&amp;apex={esc(apex)}">{esc(display)}</a>'
            f'{apex_note} · '
            f'<a href="../bank/{esc(apex)}.html">static kundli</a>'
        )
    else:
        bank_html = esc(display)

    ev_items = []
    for ev in p["evidence"]:
        src = ""
        if ev.get("source_url"):
            src = f' <a href="{esc(ev["source_url"])}" target="_blank" rel="noopener">source ↗</a>'
        ev_items.append(f'      <li><b>{esc(ev["label"])}</b> — {esc(ev["text"])}{src}</li>')
    evidence_html = (
        "    <ul>\n" + "\n".join(ev_items) + "\n    </ul>"
        if ev_items else '    <p class="knote">No evidence items recorded.</p>'
    )

    tl_items = []
    for tl in p["timeline"]:
        note = f' — {esc(tl["note"])}' if tl.get("note") else ""
        tl_items.append(
            f'      <li><span class="tldate">{esc(tl["label"])}</span>'
            f'<span class="tltxt"><b>{esc(tl["value"])}</b>{note}</span></li>'
        )
    timeline_html = (
        '    <ul class="ktimeline">\n' + "\n".join(tl_items) + "\n    </ul>"
        if tl_items else '    <p class="knote">No timeline items recorded.</p>'
    )

    caveats = p["caveats"]
    if isinstance(caveats, list):
        caveats_html = (
            "    <ul>\n" + "\n".join(f"      <li>{esc(c)}</li>" for c in caveats) + "\n    </ul>"
            if caveats else '    <p class="knote">No caveats recorded.</p>'
        )
    else:
        caveats_html = f"    <p>{esc(caveats)}</p>"

    tags_html = " ".join(
        f'<span class="kp">{esc(t["key"])}: {esc(t["value"])}</span>' for t in p["tags"]
    )
    if not tags_html:
        tags_html = '<span class="kp">no tags</span>'

    src_items = "\n".join(
        f'      <li><a href="{esc(s["url"])}" target="_blank" rel="noopener">{esc(s["title"])}</a></li>'
        for s in p["sources"]
    )
    sources_html = (
        "    <ol>\n" + src_items + "\n    </ol>"
        if src_items else '    <p class="knote">No sources listed.</p>'
    )

    ribbon_html = (
        f' <span class="kp">{esc(p["ribbon"]["label"])}: {esc(p["ribbon"]["value"])}</span>'
    )
    scan = p["scan"]
    model_txt = f" (model {esc(scan['model'])})" if scan.get("model") else ""
    poster = p["poster"]
    approval = p["approval"]

    body = f'''{header_html(p["date"])}
<main class="kwrap" id="main">
  <p class="kicker">Change intel · {esc(p["date"])}</p>
  <h1>{esc(p["headline"])}</h1>
  <p class="kpills"><span class="kp {cls}">{esc(p["status_label"])}</span>{ribbon_html}</p>
  <p class="ksub">{esc(p["dek"])}</p>

  <section class="kcard" id="finding">
    <table class="kfacts"><tbody>
      <tr><th>Status</th><td><span class="kp {cls}">{esc(p["status_label"])}</span></td></tr>
      <tr><th>Confidence</th><td>{esc(_confidence_str(p["confidence"]))}</td></tr>
      <tr><th>Bank</th><td>{bank_html}</td></tr>
      <tr><th>Category</th><td>{esc(bank.get("category") or "—")}</td></tr>
      <tr><th>Finding date</th><td>{esc(p["date"])}</td></tr>
      <tr><th>Published</th><td>{esc(p["published_at"])}</td></tr>
    </tbody></table>
  </section>

  <section class="kcard" id="poster">
    <h2>Poster</h2>
    <a href="posters/{esc(slug)}.png">{_poster_img("posters/" + slug + ".png", poster["width"], poster["height"], "Poster for " + p["headline"], False)}</a>
    <p class="knote">Poster approved by a human before publication ({esc(approval["via"])}, {esc(approval["approved_at"])}) · sha256 <span class="mono">{esc(poster["sha256"])}</span></p>
  </section>

  <section class="kcard" id="evidence">
    <h2>Evidence</h2>
{evidence_html}
  </section>

  <section class="kcard" id="timeline">
    <h2>Timeline</h2>
{timeline_html}
  </section>

  <section class="kcard" id="why">
    <h2>Why it matters</h2>
    <p>{esc(p["why_it_matters"])}</p>
  </section>

  <section class="kcard" id="caveats">
    <h2>Caveats</h2>
{caveats_html}
  </section>

  <section class="kcard" id="tags">
    <h2>Tags</h2>
    <p class="kpills">{tags_html}</p>
  </section>

  <section class="kcard" id="sources">
    <h2>Sources</h2>
{sources_html}
  </section>

  <section class="kcard" id="method">
    <h2>Method &amp; approval</h2>
    <p class="kiclaim">Published after human approval of the poster; detected by daily change-intel scan. Scan date {esc(scan["date"])}{model_txt}. This post carries the sha256 of the exact poster a human approved; the publisher refuses to publish without that approval record.</p>
    <p class="knote">Machine-readable post: <a href="../data/intel/posts/{esc(slug)}.json"><code>data/intel/posts/{esc(slug)}.json</code></a> · <a href="../data/intel/index.json"><code>data/intel/index.json</code></a> · <a href="index.html">all change intel</a>.</p>
  </section>

{footer_html()}
</body>
</html>
'''
    return head_html(
        title=title, desc=desc, canonical=canonical, og_type="article",
        og_image=og_image, ld=ld, twitter_card="summary_large_image",
    ) + "\n" + body


# ---------------------------------------------------------------- rss feed

def rss_date(p) -> str:
    dt = parse_ts(p.get("published_at")) or parse_ts(p.get("date"))
    if dt is None:
        dt = datetime(1970, 1, 1, tzinfo=timezone.utc)
    return format_datetime(dt, usegmt=True)


def render_feed_xml(posts) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">',
        "  <channel>",
        f"    <title>{xml_text('Change intel — bank.in Birth & Death Registry')}</title>",
        f"    <link>{BASE}/intel/</link>",
        f'    <atom:link href="{BASE}/intel/feed.xml" rel="self" type="application/rss+xml"/>',
        f"    <description>{xml_text('Daily change-intel findings on the .bank.in estate, published only after a human approves the rendered poster.')}</description>",
        "    <language>en</language>",
    ]
    if posts:
        latest = max(posts, key=lambda p: parse_ts(p.get("published_at")) or parse_ts(p.get("date")))
        lines.append(f"    <lastBuildDate>{xml_text(rss_date(latest))}</lastBuildDate>")
    for p in posts:
        url = f"{BASE}/intel/{p['slug']}.html"
        lines.extend([
            "    <item>",
            f"      <title>{xml_text(p['headline'])}</title>",
            f"      <link>{xml_text(url)}</link>",
            f'      <guid isPermaLink="true">{xml_text(url)}</guid>',
            f"      <description>{xml_text(p['dek'])}</description>",
            f"      <pubDate>{xml_text(rss_date(p))}</pubDate>",
            f"      <category>{xml_text(p['status_label'])}</category>",
            f"      <category>{xml_text(bank_display(p['bank']))}</category>",
            "    </item>",
        ])
    lines.extend(["  </channel>", "</rss>"])
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- build

def render_all(root: Path = ROOT, check_poster_file: bool = True):
    """Return ({path: text}, errors) for every generated file."""
    posts, errors = load_posts(root=root, check_poster_file=check_poster_file)
    if errors:
        return {}, errors
    files = {
        root / "data" / "intel" / "index.json": build_index_json(posts),
        root / "intel" / "index.html": render_index_html(posts),
        root / "intel" / "feed.xml": render_feed_xml(posts),
    }
    for p in posts:
        files[root / "intel" / f"{p['slug']}.html"] = render_post_html(p)
    return files, []


def orphan_posters(root: Path, files):
    """intel/posters/*.png files that do not belong to any published post page."""
    intel_dir = root / "intel"
    posters_dir = root / "intel" / "posters"
    expected = {
        p.stem + ".png"
        for p in files
        if p.parent == intel_dir and p.suffix == ".html" and p.name != "index.html"
    }
    if not posters_dir.is_dir():
        return []
    return [p for p in sorted(posters_dir.glob("*.png")) if p.name not in expected]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build the static change-intel blog from data/intel/posts/*.json.")
    ap.add_argument("--check", action="store_true",
                    help="verify generated files on disk are up to date; write nothing")
    args = ap.parse_args(argv)

    files, errors = render_all()
    if errors:
        for err in errors:
            print(f"build_intel_blog: ERROR: {err}", file=sys.stderr)
        print(f"build_intel_blog: FAILED — {len(errors)} post error(s); nothing written", file=sys.stderr)
        return 1

    root = ROOT
    if args.check:
        stale = []
        for path, content in files.items():
            rel = path.relative_to(root).as_posix()
            if not path.is_file() or path.read_text(encoding="utf-8") != content:
                stale.append(rel)
        orphans = []
        intel_dir = root / "intel"
        if intel_dir.is_dir():
            expected = {p for p in files if p.parent == intel_dir}
            for p in sorted(intel_dir.glob("*.html")):
                if p not in expected:
                    orphans.append(p.relative_to(root).as_posix())
        orphan_pngs = orphan_posters(root, files)
        if stale or orphans or orphan_pngs:
            for rel in stale:
                print(f"build_intel_blog: out of date: {rel}", file=sys.stderr)
            for rel in orphans:
                print(f"build_intel_blog: orphan post page: {rel}", file=sys.stderr)
            for p in orphan_pngs:
                print(f"build_intel_blog: orphan poster: {p.relative_to(root).as_posix()}", file=sys.stderr)
            return 1
        post_count = len([p for p in files if p.parent == root / "intel" and p.suffix == ".html"]) - 1
        print(f"build_intel_blog: up to date — {post_count} posts")
        return 0

    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    # Remove generated post pages whose source post no longer exists.
    intel_dir = root / "intel"
    removed = []
    if intel_dir.is_dir():
        expected = {p for p in files if p.parent == intel_dir}
        for p in sorted(intel_dir.glob("*.html")):
            if p not in expected:
                p.unlink()
                removed.append(p.relative_to(root).as_posix())
    # Remove poster copies whose post is no longer published (only *.png under intel/posters).
    for p in orphan_posters(root, files):
        p.unlink()
        removed.append(p.relative_to(root).as_posix())

    post_count = len([p for p in files if p.parent == intel_dir and p.suffix == ".html"]) - 1
    if post_count:
        print(
            f"build_intel_blog: {post_count} post(s) → data/intel/index.json, "
            f"intel/index.html, intel/feed.xml, {post_count} post page(s)"
        )
    else:
        print(
            "build_intel_blog: 0 posts → empty data/intel/index.json, "
            "intel/index.html (no findings published yet), intel/feed.xml"
        )
    for rel in removed:
        print(f"build_intel_blog: removed orphan page {rel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
