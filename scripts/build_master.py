#!/usr/bin/env python3
"""Build the active-bank master register (master/).

Goal: one canonical, reviewable list of every active Indian bank with its
complete base data — identity, category, IFSC codes + branch/state footprint,
.bank.in apexes, websites, host census, and provenance of each field.

Inputs
    data/upstream/rbi-banklist.json   RBI List of Banks in India (fetched)
    data/ifsc_dir.json                razorpay/ifsc bank-code directory
    data/ifsc_map.json                apex -> IFSC bank code (auto-mapped)
    data/banks.json                   apex census (registrant, created, hosts)
    data/hosts.json                   host census (per-host status)
    cache/IFSC.csv                    IFSC codes with STATE (for state footprint)
    cache/sublet.json                 IFSC -> sub-member bank code overrides
    cache/ifsc_review.json            uncertain apex matches (auto-map output)
    master/overrides.json             human/agent review decisions (optional)

Outputs
    master/active-banks.json   canonical active bank records
    master/active-banks.csv    flat view
    master/legacy.json         stale IFSC codes not on the current RBI list
    master/review-queue.json   open items for the Review -> PR page
    master/summary.json        counts + provenance
"""
import csv
import difflib
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CACHE = ROOT / "cache"
MASTER = ROOT / "master"
MASTER.mkdir(exist_ok=True)

CATEGORY_LABEL = {
    "psb": "Public Sector Bank",
    "private": "Private Sector Bank",
    "foreign": "Foreign Bank",
    "sfb": "Small Finance Bank",
    "pb": "Payments Bank",
    "rrb": "Regional Rural Bank",
    "scb": "State Co-operative Bank",
    "dccb": "District Central Co-operative Bank",
    "ucb-s": "Scheduled Urban Co-operative Bank",
    "ucb-o": "Urban Co-operative Bank",
    "lab": "Local Area Bank",
    "other": "Other entity",
}

IFSC_TYPE_MAP = {
    "PSB": "psb", "Private": "private", "Foreign": "foreign", "SFB": "sfb",
    "PB": "pb", "RRB": "rrb", "SCB": "scb", "DCCB": "dccb",
    "S-UCB": "ucb-s", "O-UCB": "ucb-o", "LAB": "lab",
}

RBI_CATEGORY_MAP = {
    "psb": "psb", "private": "private", "foreign": "foreign", "sfb": "sfb",
    "pb": "pb", "rrb": "rrb", "scb": "scb", "lab": "lab",
}

COMMERCIAL = {"psb", "private", "foreign", "sfb", "pb", "rrb", "lab"}
COOP = {"scb", "dccb", "ucb-s", "ucb-o"}

STOP = {"the", "ltd", "limited", "bank", "banks", "co", "op", "cooperative",
        "operatives", "operative", "coop", "and", "of", "plc", "india"}

# Words that describe a legal form rather than a distinguishing token.
FORM_WORDS = {"national", "association", "corporation", "company", "pvt",
              "private", "public", "subsidiary", "division", "branch"}


NAME_ALIASES = {"pondicherry": "puducherry", "j&k": "jammu kashmir", "j k": "jammu kashmir"}


def normtoks(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    for a, b in NAME_ALIASES.items():
        s = s.replace(a, b)
    s = re.sub(r"co[\s\-\.]*operatives?", "coop", s)
    s = re.sub(r"co[\s\-\.]*op(erative)?s?", "coop", s)
    s = re.sub(r"co[\s\-\.]*operative", "coop", s)
    s = re.sub(r"cooperative", "coop", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    out = []
    for t in s.split():
        if not t or t in STOP or len(t) < 2 or t in FORM_WORDS:
            continue
        # citibank -> citi (strip trailing 'bank' for fuzzy matching)
        if t.endswith("bank") and len(t) > 6:
            t = t[:-4]
        out.append(t)
    return out


def slugify(name):
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "bank"


def norm_key(name):
    k = re.sub(r"[^a-z0-9]", "", (name or "").lower())
    return re.sub(r"(limited|ltd)$", "", k)


def ifsc_category(v):
    """Category for an IFSC-directory bank code; blank types are inferred."""
    t = IFSC_TYPE_MAP.get(v.get("type") or "")
    if t:
        return t
    n = (v.get("name") or "").lower()
    if re.search(r"\b(gramin|grameen|gramya)\b", n):
        return "rrb"
    if ("district central" in n or "district co-operative" in n or "district cooperative" in n
            or "district co op" in n or "central co operative" in n or "central co-operative" in n
            or "central cooperative" in n or "central co operative bank" in n):
        return "dccb"
    if ("state co-operative" in n or "state cooperative" in n or "state coop" in n
            or "state co op" in n or "apex bank" in n or "rajya sahakari" in n):
        return "scb"
    if "small finance" in n:
        return "sfb"
    if "payments bank" in n:
        return "pb"
    if "local area bank" in n:
        return "lab"
    if (re.search(r"co[\s\-]*operative|co[\s\-]*op\b|coop|sahakari", n)):
        return "ucb-o"
    return "other"


def load_json(p):
    return json.loads(Path(p).read_text())


def main():
    rbi = load_json(DATA / "upstream" / "rbi-banklist.json")
    ifsc_dir = load_json(DATA / "ifsc_dir.json")
    ifsc_map = load_json(DATA / "ifsc_map.json")
    banks = load_json(DATA / "banks.json")
    hosts = load_json(DATA / "hosts.json")

    overrides = {}
    ov_path = MASTER / "overrides.json"
    if ov_path.exists():
        overrides = load_json(ov_path)
    apex_assign = overrides.get("apex_assignments", {})
    apex_flags = overrides.get("apex_flags", {})
    bank_ifsc = overrides.get("bank_ifsc", {})
    ifsc_merges = overrides.get("ifsc_merges", {})
    ifsc_flags = overrides.get("ifsc_flags", {})

    # ---- state footprint per IFSC code (from IFSC.csv + sublet) ----
    sublet = load_json(CACHE / "sublet.json") if (CACHE / "sublet.json").exists() else {}
    states = defaultdict(Counter)
    csv_path = CACHE / "IFSC.csv"
    if csv_path.exists():
        with csv_path.open(newline="", encoding="utf-8", errors="replace") as f:
            for r in csv.DictReader(f):
                ifsc = (r.get("IFSC") or "").strip().upper()
                if not ifsc:
                    continue
                code = sublet.get(ifsc) or ifsc[:4]
                st = (r.get("STATE") or "").strip().title()
                if st:
                    states[code][st] += 1

    # ---- group IFSC codes that share a bank name (legacy + current codes) ----
    code_cat = {c: ifsc_category(v) for c, v in ifsc_dir.items()}
    groups = {}
    code_to_group = {}
    for code, v in ifsc_dir.items():
        key = norm_key(v["name"])
        g = groups.get(key)
        if g is None:
            g = groups[key] = {"key": key, "names": Counter(), "codes": [], "cats": Counter()}
        g["names"][v["name"]] += 1
        g["codes"].append(code)
        g["cats"][code_cat[code]] += 2 if (v.get("type") or "") else 1
        code_to_group[code] = key

    # apply ifsc_merges override: move a code's membership to another group
    for src, dst in ifsc_merges.items():
        src = src.upper(); dst = dst.upper()
        if src not in ifsc_dir or dst not in ifsc_dir or src == dst:
            continue
        sg = groups.get(code_to_group.get(src))
        dk = code_to_group.get(dst)
        if not sg or not dk or sg["key"] == dk:
            continue
        sg["codes"].remove(src)
        groups[dk]["codes"].append(src)
        groups[dk]["names"][ifsc_dir[src]["name"]] += 1
        groups[dk]["cats"][code_cat[src]] += 1
        code_to_group[src] = dk
    for k in [k for k, g in groups.items() if not g["codes"]]:
        del groups[k]

    def group_cat(g):
        # explicit-type category wins over inferred ones
        cats = [c for c in g["cats"] if c != "other"]
        if cats:
            return Counter({c: g["cats"][c] for c in cats}).most_common(1)[0][0]
        return "other"

    for g in groups.values():
        g["name"] = g["names"].most_common(1)[0][0].strip()
        g["category"] = group_cat(g)
        g["id"] = slugify(g["name"])

    # ---- name matcher ----
    gtoks = {}
    for k, g in groups.items():
        gtoks[k] = set(normtoks(g["name"]))
    df = Counter()
    for ts in gtoks.values():
        for t in ts:
            df[t] += 1

    def w(t):
        return math.log(1 + len(gtoks) / max(1, df.get(t, 0)))

    def sim(t, bset):
        if t in bset:
            return 1.0
        if len(t) >= 4 and any((nt.startswith(t) or t.startswith(nt)) for nt in bset if len(nt) >= 4 and not t.isdigit()):
            return 0.9
        if len(t) >= 5:
            for nt in bset:
                if len(nt) >= 5 and abs(len(t) - len(nt)) <= 2 and difflib.SequenceMatcher(None, t, nt).ratio() >= 0.84:
                    return 0.8
        return 0.0

    def cov(a, bset):
        tot = sum(w(t) for t in a)
        hit = 0.0
        for t in a:
            hit += w(t) * sim(t, bset)
        return hit / tot if tot else 0.0

    def score(name, key):
        a = set(normtoks(name))
        b = gtoks[key]
        if not a or not b:
            return 0.0
        return 0.72 * cov(a, b) + 0.28 * cov(b, a)

    # ---- match RBI-listed banks to IFSC groups ----
    # stage 1: apex signal (RBI-published website apex -> ifsc_map code)
    # stage 2: name score within the same category family
    # stage 3: override (bank_ifsc)
    rbi_banks = rbi["banks"]
    assigned = {}          # group key -> rbi bank index
    rbi_match = {}         # rbi index -> {key, via, score}
    unmatched_rbi = []
    conflicts = []

    # overrides first (highest priority)
    for i, b in enumerate(rbi_banks):
        forced = bank_ifsc.get(slugify(b["name"]))
        if not forced:
            continue
        forced = [forced] if isinstance(forced, str) else list(forced)
        for c in forced:
            c = c.upper()
            k = code_to_group.get(c)
            if k and k in groups:
                rbi_match[i] = {"key": k, "via": "override", "score": 1.0}
                break

    for i, b in enumerate(rbi_banks):
        if i in rbi_match:
            continue
        a = b.get("apex")
        if a and a in ifsc_map and a not in apex_flags:
            hit = ifsc_map[a]
            k = code_to_group.get(hit["code"])
            if k and k in groups and groups[k]["category"] in (RBI_CATEGORY_MAP.get(b["category"]), "other"):
                rbi_match[i] = {"key": k, "via": "apex", "score": round(hit.get("score", 1.0), 2)}
                continue
        # name score within category
        want = RBI_CATEGORY_MAP.get(b["category"], "other")
        cand = []
        for k, g in groups.items():
            gc = g["category"]
            # same-family match, or an untyped IFSC group with an (almost) identical name
            s = score(b["name"], k)
            if gc == want and s > 0:
                cand.append((s, k))
            elif gc == "other" and s >= 0.75:
                cand.append((s * 0.95, k))
            elif want in COOP and gc in COOP and s >= 0.85:
                cand.append((s, k))
        cand.sort(reverse=True)
        if cand and cand[0][0] >= 0.7:
            rbi_match[i] = {"key": cand[0][1], "via": "name", "score": round(cand[0][0], 2)}
        else:
            unmatched_rbi.append(i)

    # conflict resolution: a group claimed by more than one RBI bank
    claims = defaultdict(list)
    for i, mm in rbi_match.items():
        claims[mm["key"]].append(i)
    for k, idxs in claims.items():
        if len(idxs) > 1:
            idxs.sort(key=lambda i: -rbi_match[i]["score"])
            keep = idxs[0]
            for i in idxs[1:]:
                conflicts.append({"key": k, "lost": i, "winner": keep})
                del rbi_match[i]
                unmatched_rbi.append(i)
    claims = defaultdict(list)
    for i, mm in rbi_match.items():
        claims[mm["key"]].append(i)

    # ---- build active bank records ----
    records = {}
    used_ids = set()

    def fresh_id(base):
        rid = base
        n = 2
        while rid in used_ids:
            rid = f"{base}-{n}"
            n += 1
        used_ids.add(rid)
        return rid

    def new_record(name, category, ifsc_codes, rbi_listed, rbi_name=None):
        rid = fresh_id(slugify(name))
        rec = {
            "id": rid,
            "name": name,
            "aliases": [],
            "category": category,
            "category_label": CATEGORY_LABEL.get(category, "Other bank"),
            "rbi_listed": rbi_listed,
            "ifsc_codes": sorted(ifsc_codes),
            "ifsc_branches": 0,
            "ifsc_states": {},
            "apexes": [],
            "websites": [],
            "hosts": 0,
            "hosts_alive": 0,
            "first_seen": "",
            "status": "active",
        }
        if rbi_name:
            rec["rbi_name"] = rbi_name
        records[rid] = rec
        return rec

    for k, g in groups.items():
        if k in claims:  # group bound to an RBI bank
            idx = claims[k][0]
            b = rbi_banks[idx]
            cat = RBI_CATEGORY_MAP.get(b["category"], g["category"])
            rec = new_record(b["name"], cat, g["codes"], True, rbi_name=b["name"])
            rec["aliases"].append(g["name"])
            if g["name"] != b["name"]:
                rec["aliases"].append(g["name"])
            if b.get("website"):
                rec["websites"].append(b["website"])
            if b.get("apex"):
                rec["websites"].append(b["apex"])
            rec["_via"] = rbi_match[idx]["via"]
            rec["_score"] = rbi_match[idx]["score"]
        else:
            # co-op groups are active banks in the IFSC directory;
            # commercial groups not on the RBI list are legacy (see below)
            if g["category"] in COOP:
                rec = new_record(g["name"], g["category"], g["codes"], False)
                rec["_via"] = "ifsc"
                rec["_score"] = None
            else:
                continue

    # RBI banks that matched no group: still active, IFSC pending
    for i in unmatched_rbi:
        b = rbi_banks[i]
        if any(r.get("rbi_name") == b["name"] for r in records.values()):
            continue
        rec = new_record(b["name"], RBI_CATEGORY_MAP.get(b["category"], "other"), [], True, rbi_name=b["name"])
        if b.get("website"):
            rec["websites"].append(b["website"])
        if b.get("apex"):
            rec["websites"].append(b["apex"])
        rec["_via"] = None
        rec["_score"] = None

    # make sure an RBI bank record exists for every RBI bank (dedupe by rbi_name)
    rbi_covered = {r.get("rbi_name") for r in records.values() if r.get("rbi_name")}

    # ---- reviewer-added banks (new_banks override: apex known, bank not in IFSC dir) ----
    apex_new = {}
    by_name = {r["name"].strip().lower(): r for r in records.values()}
    for nb in overrides.get("new_banks", []):
        nm = (nb.get("name") or "").strip()
        if not nm:
            continue
        rec = by_name.get(nm.lower())
        if rec is None:
            rec = new_record(nm, nb.get("category", "ucb-o"), nb.get("ifsc_codes", []), False)
            rec["_via"] = "override"
            rec["_score"] = None
            by_name[nm.lower()] = rec
        for a in nb.get("apexes", []):
            if a not in rec["apexes"]:
                rec["apexes"].append(a)
            apex_new[a] = rec["id"]

    # ---- apex assignment: auto map + overrides ----
    apex_to_code = {a: v["code"] for a, v in ifsc_map.items()}
    for a, code in apex_assign.items():
        apex_to_code[a] = code

    bank_by_apex = {b["d"]: b for b in banks}
    # an apex published by RBI's own bank list belongs to that bank and nobody else
    rec_by_rbi = {r.get("rbi_name"): r for r in records.values() if r.get("rbi_name")}
    rbi_apex_owner = {}
    for b in rbi_banks:
        a = b.get("apex")
        if not a:
            continue
        rbi_apex_owner[a] = b["name"]
        rec = rec_by_rbi.get(b["name"])
        if rec is not None and a not in rec["apexes"]:
            rec["apexes"].append(a)
    # code -> record id (after grouping)
    for a, code in apex_to_code.items():
        if a in apex_flags or a in rbi_apex_owner or a in apex_new:
            continue
        if a not in bank_by_apex:
            continue
        k = code_to_group.get(code)
        if not k:
            continue
        # find record that owns this group's codes
        rec = None
        for r in records.values():
            if code in r["ifsc_codes"]:
                rec = r
                break
        if rec is None:
            continue
        if a not in rec["apexes"]:
            rec["apexes"].append(a)
        regr = bank_by_apex[a].get("regr") or ""
        if regr and regr != rec["name"] and regr not in rec["aliases"]:
            rec["aliases"].append(regr)

    apex_names = set(bank_by_apex)
    for rec in records.values():
        for site in list(rec["websites"]):
            host = re.sub(r"^[a-z]+://", "", site).split("/")[0].lower()
            if host.endswith(".bank.in") and host in apex_names and host not in rec["apexes"]:
                rec["apexes"].append(host)

    # ---- fill IFSC/state/host numbers ----
    apex_hosts = defaultdict(list)
    for h in hosts:
        apex_hosts[h.get("a")].append(h)

    for rec in records.values():
        rec["ifsc_branches"] = sum(ifsc_dir[c]["branches"] for c in rec["ifsc_codes"] if c in ifsc_dir)
        st = {}
        for c in rec["ifsc_codes"]:
            if c in states:
                for k, v in states[c].items():
                    st[k] = st.get(k, 0) + v
        if st:
            rec["ifsc_states"] = dict(sorted(st.items(), key=lambda kv: -kv[1]))
        rec["apexes"] = sorted(set(rec["apexes"]))
        rec["aliases"] = sorted(set(rec["aliases"]))
        hh = [x for a in rec["apexes"] for x in apex_hosts.get(a, [])]
        rec["hosts"] = len(hh)
        rec["hosts_alive"] = sum(1 for x in hh if x.get("s") == "a")
        created = [bank_by_apex[a].get("created") for a in rec["apexes"] if a in bank_by_apex and bank_by_apex[a].get("created")]
        if created:
            rec["first_seen"] = min(created)

    # ---- legacy / non-bank groups ----
    legacy = []
    for k, g in groups.items():
        if k in claims:
            continue
        if any(code in r["ifsc_codes"] for r in records.values() for code in g["codes"]):
            continue
        cats = g["category"]
        flag = ""
        for c in g["codes"]:
            if c in ifsc_flags:
                flag = ifsc_flags[c]
                break
        if flag == "active":
            rec = new_record(g["name"], g["category"] if g["category"] != "other" else "other", g["codes"], False)
            rec["_via"] = "override"
            continue
        if cats in COOP:
            # co-op that somehow wasn't added (shouldn't happen) -> legacy
            pass
        item = {
            "codes": sorted(g["codes"]),
            "name": g["name"],
            "category": cats,
            "kind": flag if flag in ("legacy", "nonbank") else ("nonbank" if cats == "other" else "legacy"),
            "branches": sum(ifsc_dir[c]["branches"] for c in g["codes"]),
            "reason": flag or ("non-bank / unclassified IFSC entity" if cats == "other" else "not on RBI current list (merged/renamed)"),
        }
        legacy.append(item)
    legacy.sort(key=lambda x: (-x["branches"], x["name"].lower()))

    # ---- review queue ----
    queue = []
    new_bank_apexes = {a for nb in overrides.get("new_banks", []) for a in nb.get("apexes", [])}
    rev = load_json(CACHE / "ifsc_review.json") if (CACHE / "ifsc_review.json").exists() else {}
    for item in rev.get("review", []):
        a = item["apex"]
        if a in apex_assign or a in apex_flags or a in new_bank_apexes:
            continue
        queue.append({
            "kind": "apex_review",
            "apex": a,
            "regr": item.get("regr", ""),
            "candidates": item.get("candidates", []),
        })
    for item in rev.get("unmatched", []):
        a = item["apex"]
        if a in apex_assign or a in apex_flags or a in new_bank_apexes:
            continue
        queue.append({
            "kind": "apex_unmatched",
            "apex": a,
            "reason": item.get("reason", ""),
            "candidates": [],
        })

    # rbi bank with no IFSC group — show nearest candidates for the reviewer
    for i in unmatched_rbi:
        b = rbi_banks[i]
        want = RBI_CATEGORY_MAP.get(b["category"], "other")
        cands = sorted(((score(b["name"], k), k) for k, g in groups.items()
                        if g["category"] == want and k not in claims), reverse=True)[:3]
        queue.append({
            "kind": "rbi_bank_unmatched",
            "id": slugify(b["name"]),
            "name": b["name"],
            "category": b["category"],
            "apex": b.get("apex", ""),
            "candidates": [{"code": groups[k]["codes"][0], "codes": sorted(groups[k]["codes"]),
                            "name": groups[k]["name"], "score": round(s, 2)} for s, k in cands if s > 0],
        })

    # legacy commercial groups: reviewer can mark legacy or bind to an RBI bank
    for item in legacy:
        if item["category"] in COMMERCIAL and not any(c in ifsc_flags for c in item["codes"]):
            it = set(normtoks(item["name"]))
            top = []
            for b in rbi_banks:
                if RBI_CATEGORY_MAP.get(b["category"]) != item["category"]:
                    continue
                bt = set(normtoks(b["name"]))
                if not it or not bt:
                    continue
                inter = len(it & bt)
                union = len(it | bt)
                if inter:
                    top.append((inter / union, slugify(b["name"]), b["name"]))
            top.sort(reverse=True)
            queue.append({
                "kind": "ifsc_orphan",
                "name": item["name"],
                "codes": item["codes"],
                "category": item["category"],
                "branches": item["branches"],
                "candidates": [{"id": i, "name": n, "similarity": round(sc, 2)} for sc, i, n in top[:3]],
            })

    counts = Counter(q["kind"] for q in queue)

    snapshot = rbi.get("fetched_at") or ""
    out = sorted(records.values(), key=lambda r: (-r["hosts"], r["name"].lower()))
    # strip internal scoring fields from the public output
    for r in out:
        r.pop("_via", None)
        r.pop("_score", None)

    (MASTER / "active-banks.json").write_text(json.dumps(
        {"schema": 2, "snapshot": snapshot, "banks": out}, indent=0, ensure_ascii=False
    ))

    cols = ["id", "name", "category", "rbi_listed", "ifsc_codes", "ifsc_branches",
            "apexes", "websites", "hosts", "hosts_alive", "first_seen"]
    with (MASTER / "active-banks.csv").open("w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(cols)
        for r in out:
            wr.writerow([
                r["id"], r["name"], r["category"], str(r["rbi_listed"]).lower(),
                "|".join(r["ifsc_codes"]), r["ifsc_branches"], "|".join(r["apexes"]),
                "|".join(r["websites"]), r["hosts"], r["hosts_alive"], r["first_seen"],
            ])

    # compact search index for review.html (id, name, IFSC codes, category, rbi flag)
    index = [
        {
            "id": r["id"], "name": r["name"], "c": r["category"],
            "i": r["ifsc_codes"], "r": 1 if r["rbi_listed"] else 0,
        }
        for r in out
    ]
    (MASTER / "banks-index.json").write_text(json.dumps(index, separators=(",", ":"), ensure_ascii=False))

    (MASTER / "legacy.json").write_text(json.dumps(
        {"schema": 1, "snapshot": snapshot, "items": legacy}, indent=0, ensure_ascii=False
    ))
    (MASTER / "review-queue.json").write_text(json.dumps(
        {"schema": 2, "counts": dict(counts), "items": queue}, indent=0, ensure_ascii=False
    ))

    by_cat = Counter(r["category"] for r in out)
    summary = {
        "schema": 2,
        "generated_by": "scripts/build_master.py",
        "snapshot": snapshot,
        "banks": len(out),
        "rbi_listed": sum(1 for r in out if r["rbi_listed"]),
        "with_ifsc": sum(1 for r in out if r["ifsc_codes"]),
        "with_apex": sum(1 for r in out if r["apexes"]),
        "by_category": dict(by_cat),
        "ifsc_codes": len(ifsc_dir),
        "legacy_codes": sum(len(x["codes"]) for x in legacy),
        "legacy_groups": len(legacy),
        "apexes_assigned": sum(1 for r in out for a in r["apexes"] if a in bank_by_apex),
        "queue": dict(counts),
    }
    (MASTER / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1))
    print(f"wrote {MASTER}/active-banks.json ({len(out)} banks)")


if __name__ == "__main__":
    main()
