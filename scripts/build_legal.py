#!/usr/bin/env python3
"""Build the per-bank legal & listing record (data/legal.json).

Every active bank gets a standard record with:
  - CIN (Corporate Identity Number): found value + source, or an explicit
    not_applicable / not_found status with the reason.
  - GSTINs on record: all matching GSTINs from the public GSTIN directory,
    normalised by state (or not_found / ambiguous with a note).
  - Listing details for NSE/BSE-listed banks: NSE symbol, BSE scrip code,
    ISIN, listing date and links to the NSE/BSE filings and SEBI pages.

Inputs (committed master sources):
  master/active-banks.json     canonical active-bank register
  master/legal-seed.json       hand-curated, source-cited CIN + listing data
  master/gstin-registry.json   cleaned GSTIN harvest (name/PAN search)

Usage: python3 scripts/build_legal.py
"""
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
MASTER = ROOT / "master"

CIN_RE = re.compile(r"^[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}$")
GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_valid(value: str) -> bool:
    if not GSTIN_RE.match(value or ""):
        return False
    try:
        vals = [GSTIN_CHARS.index(c) for c in value[:14]]
    except ValueError:
        return False
    factor, total = 1, 0
    for v in vals:
        p = v * factor
        total += p // 36 + p % 36
        factor = 3 - factor
    chk = (36 - total % 36) % 36
    return GSTIN_CHARS[chk] == value[14]


def load(rel, default):
    try:
        return json.loads((ROOT / rel).read_text())
    except Exception:  # noqa: BLE001
        return default


def build_listing(bid: str, listed: dict, sources: dict) -> tuple[bool, dict | None]:
    item = listed.get(bid)
    if not item:
        return False, None
    sym = item["nse_symbol"]
    bse = item["bse_code"]
    links = {
        "nse_company": f"https://www.nseindia.com/get-quotes/equity?symbol={sym}",
        "nse_announcements": f"https://www.nseindia.com/companies-listing/corporate-filings-announcements?symbol={sym}",
        "nse_annual_reports": f"https://www.nseindia.com/companies-listing/corporate-filings-annual-reports?symbol={sym}",
        "bse_announcements": f"https://www.bseindia.com/corporates/ann.html?scrip={bse}&dur=A",
        "sebi_filings": sources.get("sebi_filings", "https://www.sebi.gov.in/filings.html"),
        "sebi_corporate_filings": sources.get("sebi_corporate_filings", "https://www.sebi.gov.in/curation/corporate_filings.html"),
        "sebi_scores": sources.get("sebi_scores", "https://scores.sebi.gov.in/"),
    }
    return True, {
        "exchange": "NSE and BSE",
        "nse_symbol": sym,
        "bse_code": bse,
        "isin": item["isin"],
        "listing_date": item.get("listing_date", ""),
        "links": links,
    }


CIN_STATE = {
    "AP": "37", "AR": "12", "AS": "18", "BR": "10", "CG": "22", "CH": "04",
    "DD": "25", "DL": "07", "DN": "26", "GA": "30", "GJ": "24", "HP": "02",
    "HR": "06", "JH": "20", "JK": "01", "KA": "29", "KL": "32", "LA": "31",
    "LD": "38", "MH": "27", "ML": "17", "MN": "14", "MP": "23", "MZ": "15",
    "NL": "13", "OD": "21", "OR": "21", "PB": "03", "PY": "34", "RJ": "08",
    "SK": "11", "TG": "36", "TN": "33", "TR": "16", "UK": "05", "UP": "09",
    "UR": "05", "WB": "19", "AN": "35",
}


def representative(values: list[dict], cin: str = "") -> str:
    if not values:
        return ""
    # Prefer a registration in the state encoded in the CIN (registered office
    # state); otherwise the most common state, tie-broken by lowest code.
    if len(cin) >= 8 and cin[6:8] in CIN_STATE:
        want = CIN_STATE[cin[6:8]]
        for v in values:
            if v.get("state_code") == want:
                return v["value"]
    counts = Counter(v.get("state_code", "") for v in values)
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    state = top[0][0]
    for v in values:
        if v.get("state_code") == state:
            return v["value"]
    return values[0]["value"]


def main() -> int:
    active = load("master/active-banks.json", {})
    seed = load("master/legal-seed.json", {})
    gst_reg = load("master/gstin-registry.json", {})
    banks = active.get("banks", [])
    if not banks:
        raise SystemExit("master/active-banks.json is missing or empty")
    if not seed or not gst_reg:
        raise SystemExit("legal seed or gstin registry missing")

    cin_seed = seed.get("cin", {})
    policy = seed.get("cin_policy", {})
    listed = seed.get("listed", {})
    sources = seed.get("sources", {})
    gst_banks = gst_reg.get("banks", {})
    active_ids = {b["id"] for b in banks}

    # Validate source records up front so a bad seed fails the build loudly.
    for bid in cin_seed:
        if bid not in active_ids:
            raise SystemExit(f"legal-seed CIN references unknown bank id: {bid}")
    for bid, rec in cin_seed.items():
        if not CIN_RE.match(rec.get("value", "")):
            raise SystemExit(f"invalid CIN for {bid}: {rec.get('value')}")
    for bid in listed:
        if bid not in active_ids:
            raise SystemExit(f"legal-seed listing references unknown bank id: {bid}")
    for bid, rec in gst_banks.items():
        if bid not in active_ids:
            raise SystemExit(f"gstin-registry references unknown bank id: {bid}")
        for g in rec.get("gstins", []):
            if not gstin_valid(g.get("value", "")):
                raise SystemExit(f"invalid GSTIN for {bid}: {g.get('value')}")

    coop_cats = set(policy.get("cooperative_categories", []))
    rrb_cats = set(policy.get("rrb_categories", []))
    nationalised = set(policy.get("nationalised_psb_ids", []))
    foreign_subs = set(policy.get("foreign_subsidiary_ids", []))

    out_banks = {}
    counts = Counter()
    cin_status = Counter()
    gst_status = Counter()
    listed_count = 0
    total_gstins = 0

    for b in banks:
        bid = b["id"]
        cat = b.get("category", "")
        name = b.get("name", "")

        # CIN
        if bid in cin_seed:
            cin = dict(cin_seed[bid])
            cin.setdefault("status", "found")
        elif cat in coop_cats:
            cin = {"status": "not_applicable", "value": "", "note": policy.get("cooperative_note", "")}
        elif cat in rrb_cats:
            cin = {"status": "not_applicable", "value": "", "note": policy.get("rrb_note", "")}
        elif bid in nationalised:
            cin = {
                "status": "not_applicable",
                "value": "",
                "source": "Banking Companies (Acquisition and Transfer of Undertakings) Act; annual report BRSR",
                "source_url": policy.get("nationalised_psb_source_url", ""),
                "note": policy.get("nationalised_psb_note", ""),
            }
        elif cat == "foreign" and bid not in foreign_subs:
            cin = {"status": "not_applicable", "value": "", "note": policy.get("foreign_branch_note", "")}
        else:
            cin = {
                "status": "not_found",
                "value": "",
                "note": "CIN could not be verified from an official filing or MCA-derived record.",
            }
        cin_status[cin["status"]] += 1
        if cin["status"] == "found":
            counts["cin_found"] += 1

        # GSTIN
        grec = gst_banks.get(bid) or {"status": "not_found", "gstins": []}
        raw_vals = grec.get("gstins", [])
        vals = []
        seen = set()
        for g in raw_vals:
            v = g.get("value", "")
            if not v or v in seen:
                continue
            seen.add(v)
            vals.append({
                "value": v,
                "state": g.get("state", ""),
                "state_code": g.get("state_code", v[:2]),
                "registered_name": g.get("registered_name", ""),
            })
        vals.sort(key=lambda x: (x["state_code"], x["value"]))
        gst_status_code = grec.get("status", "not_found")
        if vals:
            gst_status_code = "found"
        gst = {
            "status": gst_status_code,
            "count": len(vals),
            "state_count": len({v["state_code"] for v in vals if v.get("state_code")}),
            "representative": representative(vals, cin.get("value", "")),
            "values": vals,
            "source_url": sources.get("knowyourgst", "https://www.knowyourgst.com/gst-number-search/by-name-pan/"),
        }
        if grec.get("note"):
            gst["note"] = grec["note"]
        elif gst["status"] == "not_found":
            gst["note"] = "No matching GSTIN found in the public GSTIN directory search (name/PAN); the bank may be unregistered or registered under a different legal name."
        gst_status[gst["status"]] += 1
        if gst["status"] == "found":
            counts["gstin_found"] += 1
            total_gstins += len(vals)

        # Listing
        is_listed, listing = build_listing(bid, listed, sources)
        if is_listed:
            listed_count += 1
        rec = {
            "id": bid,
            "name": name,
            "category": cat,
            "category_label": b.get("category_label", ""),
            "rbi_listed": bool(b.get("rbi_listed")),
            "cin": cin,
            "gstin": gst,
            "listed": is_listed,
            "listing": listing,
        }
        if not is_listed:
            rec["listing_note"] = "Equity shares not listed on NSE or BSE."
        out_banks[bid] = rec

    for bid in listed:
        if not out_banks[bid]["listed"]:
            raise SystemExit(f"listing record failed to attach for {bid}")

    out = {
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "snapshot": (load("stats.json", {}) or {}).get("snapshot", ""),
        "method": "CIN from official annual reports, bank disclosures and MCA-derived company records; GSTINs from public GSTIN directory name/PAN search filtered to the bank's legal name; equity listings matched to the official NSE equity list and BSE scrip codes. All records carry a status; missing values are not guessed.",
        "sources": sources,
        "summary": {
            "banks": len(out_banks),
            "cin_found": counts["cin_found"],
            "cin_not_applicable": cin_status["not_applicable"],
            "cin_not_found": cin_status["not_found"],
            "gstin_found": counts["gstin_found"],
            "gstin_not_found": gst_status["not_found"],
            "gstin_ambiguous": gst_status["ambiguous"],
            "gstin_total_records": total_gstins,
            "listed_banks": listed_count,
        },
        "banks": out_banks,
    }
    DATA.mkdir(exist_ok=True)
    (DATA / "legal.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    print(f"legal: {len(out_banks)} banks — CIN found {counts['cin_found']}, not applicable {cin_status['not_applicable']}, not found {cin_status['not_found']}; GSTIN found {counts['gstin_found']} ({total_gstins} records), not found {gst_status['not_found']}, ambiguous {gst_status['ambiguous']}; listed {listed_count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
