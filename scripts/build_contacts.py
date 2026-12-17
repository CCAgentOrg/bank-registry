#!/usr/bin/env python3
"""Build the standard bank-contact directory (data/contacts.json).

One record per active bank in master/active-banks.json, in a fixed schema:

  website   primary public website (official RBI-list website, else .bank.in apex)
  emails    [{value, label, source}]   e.g. Customer care / Grievance / General / Head office
  phones    [{value, label, source}]   e.g. Toll-free / Customer care / Head office / Phone
  websites  all known website URLs
  sources   pages actually read on the bank's own site
  fetched_at, status

Harvest is a read-only crawl of the bank's own public website: home page plus
up to four contact / grievance / reach-us pages (following contact-like links,
or trying common contact paths). Only same-site links are followed. Emails and
phone numbers are lifted from the page text and mailto:/tel: links; no forms
are submitted and nothing is written to the target.

Usage:
  python3 scripts/build_contacts.py                  # harvest missing/stale (>30d) + rebuild
  python3 scripts/build_contacts.py --refresh        # re-harvest every bank
  python3 scripts/build_contacts.py --from-cache     # rebuild data/contacts.json from cache/ only
  python3 scripts/build_contacts.py --limit 50       # quick sample (fills first N missing)
  python3 scripts/build_contacts.py --only ID,ID     # specific banks
  python3 scripts/build_contacts.py --max-age-days 7 --workers 16
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import html as htmlmod
import json
import re
import shlex
import subprocess
import sys
import threading
import time
import urllib.parse
import warnings
from pathlib import Path

import requests

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parents[1]
MASTER = ROOT / "master" / "active-banks.json"
CACHE = ROOT / "cache" / "contacts_harvest.json"
OUT = ROOT / "data" / "contacts.json"
OCITWO = Path("/home/workspace/Skills/ocitwo-access/scripts/ocitwo.sh")
UA = "bank-registry-contacts/1.0 (read-only; +https://bankregistry.cashlessconsumer.in/)"

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
BAD_DOMAINS = (
    "example.com", "sentry.io", "wixpress.com", "domain.com", "email.com",
    "yourdomain.com", "radware.com", "kfintech.com", "3i-infotech.com",
    "irdai.gov.in", "irdai.org.in", "rbi.org.in", "getepay.in",
    "futuretekcommerce", "sharepoint.com", "justdial.com", "google.com",
    "facebook.com", "twitter.com", "linkedin.com", "youtube.com", "w3.org",
    "schema.org", "perfdrive.com", "godaddy.com", "cloudflare.com",
    "payu.in", "billdesk.com", "razorpay.com", "npci.org.in",
    "zohocampaigns.com", "zoho.com", "zohopublic.com", "adfactorspr.com",
    "integratedindia.in", "idbitrustee.co.in", "beacontrustee.co.in",
    "galgal.money", "your.domain", "ourbank.com",
)
BAD_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".js", ".css",
           ".json", ".ico", ".woff", ".woff2", ".pdf", ".txt")
LOCAL_NOISE = re.compile(
    r"(investor|investordesk|^ir$|companysecretary|secretarial|shareholder|"
    r"registrar|^rta|bond|debenture|career|recruit|webmaster|hostmaster|"
    r"postmaster|^abuse|noreply|no-reply|donotreply|unsubscribe|botmanager|"
    r"^u00|\d{12,})", re.I)
CONTACT_PATHS = [
    "contact-us", "contact", "contactus", "contact-us/", "contact/",
    "contact_us.php", "contact.php", "contactus.php", "contacts",
    "reach-us", "contact-us.html", "contact.aspx", "contact-us.aspx",
]
CTX_PHONE = re.compile(
    r"phone|call|customer care|customer service|helpline|support|toll|"
    r"grievance|head office|corporate office|registered office|mobile|"
    r"branch|contact", re.I)
SUSPEND_RE = re.compile(r"cgi-sys/suspendedpage|account suspended|site suspended|bandwidth limit exceeded|this domain is parked", re.I)
CHALLENGE_RE = re.compile(r"validate\.perfdrive\.com|/cdn-cgi/challenge|cf-chl-|captcha-delivery\.com", re.I)

PHONE_PATS = [
    (re.compile(r"(?<!\d)(?:1800|1860|1600)[\s\-–—]?\d{2,4}[\s\-–—]?\d{3,4}(?:[\s\-–—]?\d{1,4})?(?!\d)"), "tf"),
    (re.compile(r"(?<!\d)(?:\+?91[\s\-]?)?0\d{2,4}[\s\-–—]\d{6,8}(?!\d)"), "std"),
    (re.compile(r"(?<!\d)(?:\+91[\s\-]?)?[6-9]\d{4}[\s\-]\d{5}(?!\d)"), "mob"),
    (re.compile(r"(?<!\d)(?:\+91[\s\-]?)?[6-9]\d{9}(?!\d)"), "mob"),
]

EMAIL_PRIO = {"Customer care": 0, "Grievance": 1, "Head office": 2, "General": 3, "Email": 4}
PHONE_PRIO = {"Toll-free": 0, "Customer care": 1, "Head office": 2, "Phone": 3}


def _sld_suffix(host: str) -> str:
    h = (host or "").lower().strip(".")
    parts = h.split(".")
    for suf in ("bank.in", "co.in", "org.in", "net.in", "ac.in", "gov.in", "res.in",
                "com.in", "firm.in", "gen.in", "ind.in"):
        if h.endswith("." + suf) or h == suf:
            return suf
    return parts[-2] + "." + parts[-1] if len(parts) >= 2 else h


def site_key(host: str) -> str:
    h = (host or "").lower().strip(".")
    if h.endswith(".bank.in"):
        parts = h.split(".")
        return ".".join(parts[-3:]) if len(parts) >= 3 else h
    suf = _sld_suffix(h)
    if h == suf:
        return h
    prefix = h[: -(len(suf) + 1)]
    label = prefix.split(".")[-1] if prefix else ""
    return label + "." + suf


def norm_url(u: str) -> str:
    u = (u or "").strip()
    if not u:
        return ""
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    p = urllib.parse.urlparse(u)
    if not p.hostname:
        return ""
    scheme = "https"
    path = p.path or "/"
    if path == "/":
        return f"{scheme}://{p.hostname}"
    return f"{scheme}://{p.hostname}{path.rstrip('/')}"


def clean_phone(raw: str):
    d = re.sub(r"\D", "", raw or "")
    if d.startswith("0091"):
        d = d[4:]
    if d.startswith("91") and len(d) in (12, 13, 14):
        d = d[2:]
    if d.startswith(("1800", "1860", "1600")):
        if len(d) < 9 or len(d) > 11:
            return None
    elif len(d) < 10 or len(d) > 12:
        return None
    if len(set(d)) <= 3:
        return None
    if d in ("1800123456", "18001234567", "180012345678", "1860123456"):
        return None
    if re.search(r"(1234567|0000000)", d):
        return None
    return d


def fmt_phone(d: str) -> str:
    if d.startswith(("1800", "1860", "1600")):
        rest = d[4:]
        if len(rest) == 7:
            return f"{d[:4]}-{rest[:3]}-{rest[3:]}"
        if len(rest) == 6:
            return f"{d[:4]}-{rest[:2]}-{rest[2:]}"
        if len(rest) == 5:
            return f"{d[:4]}-{rest}"
        return f"{d[:4]}-{rest}"
    if d.startswith("0"):
        return d
    if len(d) == 10 and d[0] in "6789":
        return f"+91 {d[:5]} {d[5:]}"
    if len(d) == 12 and d.startswith("91"):
        return f"+91 {d[2:7]} {d[7:]}"
    return d


def clean_email(raw: str) -> str | None:
    e = (raw or "").strip().strip(".,;:()<>\"'").lower()
    if len(e) > 100 or e.count("@") != 1:
        return None
    local, dom = e.split("@")
    if not local or not dom or "." not in dom:
        return None
    if any(dom.endswith(x) for x in BAD_EXT):
        return None
    if not re.search(r"\.[A-Za-z]{2,24}$", dom):
        return None
    if any(dom == b or dom.endswith("." + b) for b in BAD_DOMAINS):
        return None
    if LOCAL_NOISE.search(local):
        return None
    if re.search(r"\.(com|in|org|net)\.(com|in|org|net)$", dom):
        return None
    if any(c in e for c in " \t\n\r\"") or ".." in e:
        return None
    if len(local) > 40:
        return None
    return e


def email_label(e: str, ctx: str) -> str:
    local = e.split("@")[0].lower()
    if re.search(r"grievance|complaint|ombudsman|nodal|^pno$|^grc", local):
        return "Grievance"
    if re.search(r"customer|care|support|help|reach|connect", local):
        return "Customer care"
    if re.search(r"headoffice|^ho$|corporate|ceo|md|admin", local):
        return "Head office"
    if re.search(r"info|enquir|query|contact|general|mail", local):
        return "General"
    return "Email"


def phone_label(d: str, ctx: str) -> str:
    if d.startswith(("1800", "1860", "1600")):
        return "Toll-free"
    c = (ctx or "").lower()
    if re.search(r"customer\s*care|customer service|helpline|support|grievance|complaint|24x7|24\*7", c):
        return "Customer care"
    if re.search(r"head office|corporate office|registered office", c):
        return "Head office"
    return "Phone"


def fetch(url: str, timeout=(3, 6)):
    """Single read-only GET via curl: hard wall-clock cap including DNS/TLS."""
    max_time = int(timeout[0] + timeout[1])
    marker = "\n__BRMETA__ "
    try:
        r = subprocess.run(
            ["curl", "-sL", "-k", "--compressed", "--max-time", str(max_time),
             "--connect-timeout", str(timeout[0]), "--max-filesize", "3000000",
             "-A", UA, "-w", marker + "%{http_code} %{url_effective} %{content_type}", url],
            capture_output=True, timeout=max_time + 3,
        )
        out = r.stdout or b""
        idx = out.rfind(marker.encode())
        if idx < 0:
            return None, url, None, "curl"
        body = out[:idx]
        meta = out[idx + len(marker):].decode("utf-8", "replace").strip().split(" ", 2)
        code = int(meta[0]) if meta and meta[0].isdigit() else None
        final = meta[1] if len(meta) > 1 else url
        ctype = meta[2] if len(meta) > 2 else ""
        if not body or code is None:
            return None, final, code, "empty"
        if ctype and "html" not in ctype.lower() and "text" not in ctype.lower():
            return None, final, code, "non-html"
        return body.decode("utf-8", "replace")[:3200000], final, code, ""
    except Exception as e:  # noqa: BLE001
        return None, url, None, type(e).__name__


def _strip_tags(fragment: str) -> str:
    txt = re.sub(r"(?s)<[^>]+>", " ", fragment or "")
    return " ".join(htmlmod.unescape(txt).split())


def fetch_ocitwo(url: str, timeout=(3, 6)):
    """Read-only GET through the ocitwo Mumbai vantage (for sites that block the sandbox)."""
    if not OCITWO.exists():
        return None, url, None, "no-ocitwo"
    max_time = int(timeout[0] + timeout[1])
    marker = "\n__BRMETA__ "
    fmt = marker + "%{http_code} %{url_effective} %{content_type}"
    inner = (
        f"curl -sL -k --compressed --max-time {max_time} --connect-timeout {timeout[0]} "
        f"--max-filesize 3000000 -A {shlex.quote(UA)} -w {shlex.quote(fmt)} {shlex.quote(url)}"
    )
    try:
        r = subprocess.run([str(OCITWO), "exec", inner], capture_output=True, timeout=max_time + 15)
        out = r.stdout or b""
        idx = out.rfind(marker.encode())
        if idx < 0:
            return None, url, None, "ocitwo"
        body = out[:idx]
        meta = out[idx + len(marker):].decode("utf-8", "replace").strip().split(" ", 2)
        code = int(meta[0]) if meta and meta[0].isdigit() else None
        final = meta[1] if len(meta) > 1 else url
        ctype = meta[2] if len(meta) > 2 else ""
        if not body or code is None:
            return None, final, code, "empty"
        if ctype and "html" not in ctype.lower() and "text" not in ctype.lower():
            return None, final, code, "non-html"
        return body.decode("utf-8", "replace")[:3200000], final, code, ""
    except Exception as e:  # noqa: BLE001
        return None, url, None, type(e).__name__


def extract(html: str, page_url: str):
    raw = (html or "")[:3200000]
    cleaned = re.sub(r"(?is)<(script|style|noscript|template)\b[^>]*>.*?</\1>", " ", raw)
    mailto_hrefs = re.findall(r"(?i)href\s*=\s*[\"']mailto:([^\"']+)[\"']", raw)
    tel_hrefs = re.findall(r"(?i)href\s*=\s*[\"']tel:([^\"']+)[\"']", raw)
    text = _strip_tags(cleaned)[:1200000]
    emails: dict[str, dict] = {}
    phones: dict[str, dict] = {}

    def add_email(raw_e: str, ctx_s: str = ""):
        e = clean_email(raw_e)
        if not e or e in emails:
            return
        emails[e] = {"value": e, "label": email_label(e, ctx_s), "source": page_url}

    for tok in text.split():
        if "@" not in tok or len(tok) > 140:
            continue
        for m in re.finditer(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", tok):
            add_email(m.group(0))
    for h in mailto_hrefs:
        for part in h.split(","):
            add_email(urllib.parse.unquote(part.split("?")[0]))

    def add_phone(raw_p: str, ctx_s: str = "", kind: str | None = None):
        d = clean_phone(raw_p)
        if not d:
            return
        if kind == "tf" and not d.startswith(("1800", "1860", "1600")):
            return
        if kind == "std" and not d.startswith("0"):
            return
        if d in phones:
            return
        phones[d] = {"value": fmt_phone(d), "label": phone_label(d, ctx_s), "source": page_url}

    for pat, kind in PHONE_PATS:
        for m in pat.finditer(text):
            raw_p = m.group(0)
            i = m.start()
            ctx_s = text[max(0, i - 90):i + len(raw_p) + 90]
            if kind in ("mob", "std") and not CTX_PHONE.search(ctx_s) and "+" not in raw_p:
                continue
            before = text[max(0, i - 40):i].lower()
            if "fax" in before and not re.search(r"phone|call|tel", before):
                continue
            add_phone(raw_p, ctx_s, kind)
    for h in tel_hrefs:
        add_phone(urllib.parse.unquote(h), "", "tel")
    return emails, phones, raw


def score_link(txt: str, path: str) -> int:
    s = txt + " " + path
    score = 0
    if re.search(r"contact|sampark|reach", s, re.I):
        score += 10
    if re.search(r"grievance|complaint|ombudsman", s, re.I):
        score += 9
    if re.search(r"customer[\s\-_]?care|customercare|help[\s\-_]?desk|helpline", s, re.I):
        score += 8
    if re.search(r"support", s, re.I):
        score += 5
    if re.search(r"\bhelp\b|\bquery\b", s, re.I):
        score += 4
    if re.search(r"about", s, re.I):
        score += 1
    if re.search(r"career|privacy|terms|blog|news|login|apply|loan|deposit|account|card|insurance|mutual", path + " " + txt, re.I):
        score -= 5
    return score


def pick_links(html_text: str, base: str) -> list[str]:
    key = site_key(urllib.parse.urlparse(base).hostname or "")
    out = []
    for m in re.finditer(r'(?is)<a\b[^>]*?href\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a>', html_text or ""):
        href = htmlmod.unescape(m.group(1)).strip()
        txt = _strip_tags(m.group(2))[:80]
        if not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        full = urllib.parse.urljoin(base, href)
        p = urllib.parse.urlparse(full)
        if p.scheme not in ("http", "https"):
            continue
        if site_key(p.hostname or "") != key:
            continue
        sc = score_link(txt, p.path)
        if sc >= 6:
            out.append((sc, full.split("#")[0]))
    seen = set()
    res = []
    for _, k in sorted(out, key=lambda x: -x[0]):
        if k in seen:
            continue
        seen.add(k)
        res.append(k)
    return res[:4]


def candidate_urls(bank: dict, web_probe: dict) -> list[str]:
    """Official RBI-list website(s) first; if none, .bank.in apexes that answered HTTP."""
    official = []
    for w in bank.get("websites") or []:
        if re.match(r"^https?://", str(w or "").strip(), re.I):
            u = norm_url(w)
            if u and u not in official:
                official.append(u)
    if official:
        # add www/apex/non-www variants of the official host
        hosts = []
        for u in list(official):
            h = urllib.parse.urlparse(u).hostname or ""
            if h:
                for v in (h, h[4:] if h.startswith("www.") else "www." + h):
                    if v and v not in hosts:
                        hosts.append(v)
        urls = list(official)
        for h in hosts:
            u = f"https://{h}"
            if u not in urls:
                urls.append(u)
        return urls

    urls = []
    apexes = [a for a in (bank.get("apexes") or []) if a]
    skip = re.compile(r"(^|\.)(uat|test|uat\d|staging|dev|mail|smtp|api|wap|mobile|netbanking|inet|ebanking|online|secure|portal|cbs|neft|rtgs|ims|atm|vpn|dns|ns\d?)(\.|$)", re.I)

    def apex_key(a):
        w = web_probe.get(a) or web_probe.get("www." + a) or {}
        st = w.get("s")
        good = 0 if st and 200 <= st < 400 else 1 if st is not None else 2
        return (skip.search(a) is not None, good, a)

    ordered = [a for a in sorted(set(apexes), key=apex_key) if not skip.search(a)]
    if ordered:
        for a in ordered[:2]:
            u = f"https://{a}"
            if u not in urls:
                urls.append(u)
    return urls


def harvest_bank(bank: dict, web_probe: dict, ocitwo_fallback: bool = False, ocitwo_only: bool = False) -> dict:
    today = dt.date.today().isoformat()
    cands = candidate_urls(bank, web_probe)
    primary = cands[0] if cands else ""
    emails: dict[str, dict] = {}
    phones: dict[str, dict] = {}
    sources: list[str] = []
    reached = False
    blocked = False
    suspended = False
    tried = []

    for u in ([] if ocitwo_only else cands[:3]):
        if not u or u in tried:
            continue
        tried.append(u)
        html, final, st, err = fetch(u)
        if not html:
            continue
        if st is None or st >= 400:
            if st == 403 or CHALLENGE_RE.search(final or "") or CHALLENGE_RE.search(html[:8000] or ""):
                blocked = True
            continue
        if CHALLENGE_RE.search(final or "") or CHALLENGE_RE.search(html[:8000] or "") or "just a moment" in html[:5000].lower() or "attention required" in html[:5000].lower():
            blocked = True
            continue
        if SUSPEND_RE.search(html[:8000] or ""):
            suspended = True
            continue
        reached = True
        if final not in sources:
            sources.append(final)
        em, ph, soup = extract(html, final)
        for k, v in em.items():
            emails.setdefault(k, v)
        for k, v in ph.items():
            phones.setdefault(k, v)
        links = pick_links(html, final)
        if not links:
            for pth in CONTACT_PATHS:
                cand = urllib.parse.urljoin(final.rstrip("/") + "/", pth)
                if cand not in links:
                    links.append(cand)
                if len(links) >= 2:
                    break
        for l in links[:3]:
            if l in sources:
                continue
            h2, f2, s2, e2 = fetch(l)
            if not h2:
                continue
            if CHALLENGE_RE.search(f2 or ""):
                blocked = True
                continue
            if SUSPEND_RE.search(h2[:8000] or ""):
                continue
            if f2 not in sources:
                sources.append(f2)
            em2, ph2, _ = extract(h2, f2)
            for k, v in em2.items():
                emails.setdefault(k, v)
            for k, v in ph2.items():
                phones.setdefault(k, v)
        if emails and phones:
            break

    if ocitwo_fallback and not reached:
        for u in cands[:2]:
            html, final, st, err = fetch_ocitwo(u)
            if not html or st is None or st >= 400:
                continue
            if CHALLENGE_RE.search(final or "") or CHALLENGE_RE.search(html[:8000] or ""):
                blocked = True
                continue
            if SUSPEND_RE.search(html[:8000] or ""):
                suspended = True
                continue
            reached = True
            if final not in sources:
                sources.append(final)
            em, ph, _ = extract(html, final)
            for k, v in em.items():
                emails.setdefault(k, v)
            for k, v in ph.items():
                phones.setdefault(k, v)
            links = pick_links(html, final)
            for l in links[:2]:
                if l in sources:
                    continue
                h2, f2, s2, e2 = fetch_ocitwo(l)
                if not h2 or s2 is None or s2 >= 400:
                    continue
                if f2 not in sources:
                    sources.append(f2)
                em2, ph2, _ = extract(h2, f2)
                for k, v in em2.items():
                    emails.setdefault(k, v)
                for k, v in ph2.items():
                    phones.setdefault(k, v)
            if emails or phones:
                break

    em_list = sorted(emails.values(), key=lambda x: (EMAIL_PRIO.get(x["label"], 9), len(x["value"])))[:8]
    ph_list = sorted(phones.values(), key=lambda x: (PHONE_PRIO.get(x["label"], 9), len(x["value"])))[:8]

    official = ""
    for w in bank.get("websites") or []:
        if re.match(r"^https?://", str(w or "").strip(), re.I):
            official = norm_url(w)
            break
    first_apex = ""
    for a in bank.get("apexes") or []:
        if a and not re.search(r"(^|\.)(uat|test|staging|dev)(\.|$)", a, re.I):
            first_apex = f"https://{a}"
            break
    website = official or primary or first_apex
    if not official and reached and sources:
        p = urllib.parse.urlparse(sources[0])
        website = f"https://{p.netloc}" if p.scheme in ("http", "https") else website
    if emails and ph_list:
        status = "complete"
    elif emails or ph_list:
        status = "partial"
    elif reached:
        status = "website_only"
    elif cands or first_apex or official:
        status = "unreachable"
    else:
        status = "no_website"
        website = ""

    return {
        "id": bank.get("id", ""),
        "name": bank.get("name", ""),
        "website": website,
        "websites": [w for w in cands][:4],
        "emails": em_list,
        "phones": ph_list,
        "sources": sources[:6],
        "fetched_at": today,
        "status": status,
        "blocked": blocked,
        "suspended": suspended,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="re-harvest every bank")
    ap.add_argument("--from-cache", action="store_true", help="rebuild data/contacts.json from cache only")
    ap.add_argument("--retry-incomplete", action="store_true", help="re-harvest banks cached as website_only/unreachable/no_website")
    ap.add_argument("--max-age-days", type=int, default=30)
    ap.add_argument("--limit", type=int, default=0, help="harvest at most N banks this run")
    ap.add_argument("--only", default="", help="comma-separated bank ids")
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--ocitwo-fallback", action="store_true", help="retry unreachable sites through the ocitwo Mumbai vantage")
    ap.add_argument("--ocitwo-only", action="store_true", help="fetch only through the ocitwo Mumbai vantage (implies --ocitwo-fallback)")
    ap.add_argument("--status", default="", help="comma-separated cached statuses to select (e.g. unreachable,website_only)")
    args = ap.parse_args()

    master = json.loads(MASTER.read_text())
    banks = master.get("banks", [])
    try:
        web_probe = json.loads((ROOT / "data" / "probes" / "web.json").read_text()).get("results", {})
    except Exception:  # noqa: BLE001
        web_probe = {}
    cache = {}
    if CACHE.exists():
        try:
            cache = json.loads(CACHE.read_text()).get("banks", {})
        except Exception:  # noqa: BLE001
            cache = {}

    today = dt.date.today()
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    statuses = {x.strip() for x in args.status.split(",") if x.strip()}
    if args.ocitwo_only:
        args.ocitwo_fallback = True

    to_run = []
    for b in banks:
        bid = b.get("id", "")
        if not bid:
            continue
        if only and bid not in only:
            continue
        rec = cache.get(bid)
        stale = True
        if rec and not args.refresh and not args.from_cache:
            try:
                age = (today - dt.date.fromisoformat(rec.get("fetched_at", ""))).days
                stale = age >= args.max_age_days
            except Exception:  # noqa: BLE001
                stale = True
        if args.from_cache:
            stale = False
        if args.retry_incomplete and rec and rec.get("status") in ("website_only", "unreachable", "no_website"):
            stale = True
        if statuses:
            if rec is None or rec.get("status") not in statuses:
                continue
            if args.refresh or args.ocitwo_only:
                stale = True
        if rec is None or stale:
            to_run.append(b)
    if args.limit:
        to_run = to_run[: args.limit]
    if args.from_cache:
        to_run = []
    print(f"contacts: {len(banks)} active banks, cache {len(cache)}, to harvest {len(to_run)}", file=sys.stderr)

    lock = threading.Lock()
    done = 0
    if to_run:
        CACHE.parent.mkdir(exist_ok=True)

        def run_one(b):
            try:
                return harvest_bank(b, web_probe, ocitwo_fallback=args.ocitwo_fallback, ocitwo_only=args.ocitwo_only)
            except Exception as e:  # noqa: BLE001
                return {
                    "id": b.get("id", ""), "name": b.get("name", ""), "website": "",
                    "websites": [], "emails": [], "phones": [], "sources": [],
                    "fetched_at": today.isoformat(), "status": "unreachable",
                    "error": type(e).__name__,
                }

        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
            futs = [ex.submit(run_one, b) for b in to_run]
            for fut in concurrent.futures.as_completed(futs):
                rec = fut.result()
                with lock:
                    cache[rec["id"]] = rec
                    done += 1
                    if done % 10 == 0:
                        CACHE.write_text(json.dumps({"schema": 1, "updated": today.isoformat(), "banks": cache}, separators=(",", ":")))
                        print(f"  {done}/{len(to_run)}", file=sys.stderr)
        CACHE.write_text(json.dumps({"schema": 1, "updated": today.isoformat(), "banks": cache}, separators=(",", ":")))

    out_banks = {}
    for b in banks:
        bid = b.get("id", "")
        if not bid:
            continue
        rec = cache.get(bid)
        if not rec:
            cands = candidate_urls(b, web_probe)
            rec = {
                "id": bid, "name": b.get("name", ""),
                "website": cands[0] if cands else "",
                "websites": cands[:4], "emails": [], "phones": [], "sources": [],
                "fetched_at": today.isoformat(),
                "status": "unreachable" if cands else "no_website",
            }
        out_banks[bid] = rec

    payload = {
        "schema": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "snapshot": master.get("snapshot", ""),
        "method": ("Read-only crawl of each bank's own public website (home + up to four contact/grievance "
                   "pages; official websites from RBI's List of Banks in India and .bank.in apexes). "
                   "Emails and phone numbers are as published by the bank; labels are inferred from the "
                   "address/context."),
        "banks": out_banks,
    }
    OUT.write_text(json.dumps(payload, separators=(",", ":")))
    from collections import Counter
    st = Counter(r.get("status") for r in out_banks.values())
    print(f"wrote {OUT}: {len(out_banks)} banks, statuses {dict(st)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
