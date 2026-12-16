#!/usr/bin/env python3
"""Build the bank.in Birth & Death Registry dataset for the static site.

Inputs (relative to project root):
    ../bank-in-domains/data/bank_domains_status.csv   our master probe ledger
    cache/lifecycle.json                               first-seen dates from our git history
    cache/dead_verify.json                             re-check of suspect deaths (2026-12-15)
    data/upstream/domains.csv                          captn3m0/bank.in WHOIS/delegation registry
    data/upstream/hostnames.txt                        captn3m0/bank.in ever-seen hostnames
    data/upstream/hostnames-live.txt                   captn3m0/bank.in currently-resolving hosts

Outputs:
    data/hosts.json   one record per host in the union universe
    data/banks.json   one record per apex bank (X.bank.in)
    data/stats.json   census totals, histograms and trivia
"""
import csv
import json
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = "2026-12-15"

FLAG_OUR_DNS = 1
FLAG_UP_LIVE = 2
FLAG_OUR_HTTPS = 4
FLAG_VERIFIED_DEAD = 8
FLAG_IN_OURS = 16

STATUS_ALIVE, STATUS_DEAD, STATUS_SILENT = "a", "d", "s"


def apex(domain: str) -> str:
    parts = domain.split(".")
    if len(parts) >= 3 and parts[-2:] == ["bank", "in"]:
        return ".".join(parts[-3:])
    return domain


def truthy(v: str) -> bool:
    return (v or "").strip().lower() in ("true", "yes", "1")


def yn(v: str):
    v = (v or "").strip().lower()
    if v == "yes":
        return True
    if v == "no":
        return False
    return None


def main() -> int:
    master_path = ROOT.parent / "bank-in-domains" / "data" / "bank_domains_status.csv"
    ours = {}
    with open(master_path, newline="") as f:
        for r in csv.DictReader(f):
            d = r["domain"].strip().lower()
            if d:
                ours[d] = r

    lifecycle = json.loads((ROOT / "cache" / "lifecycle.json").read_text())
    dead_verify = json.loads((ROOT / "cache" / "dead_verify.json").read_text())
    ifsc_map = json.loads((ROOT / "data" / "ifsc_map.json").read_text()) if (ROOT / "data" / "ifsc_map.json").exists() else {}

    up_domains = {}
    with open(ROOT / "data" / "upstream" / "domains.csv", newline="") as f:
        for r in csv.DictReader(f):
            d = r["domain"].strip().lower()
            if d:
                up_domains[d] = r

    up_hosts = {l.strip().lower() for l in (ROOT / "data" / "upstream" / "hostnames.txt").read_text().splitlines() if l.strip()}
    up_live = {l.strip().lower() for l in (ROOT / "data" / "upstream" / "hostnames-live.txt").read_text().splitlines() if l.strip()}

    universe = sorted(set(ours) | up_hosts)
    print(f"universe {len(universe)} = ours {len(ours)} + upstream {len(up_hosts)}")

    hosts = []
    vdead = {h for h, ip in dead_verify.items() if ip is None}
    for d in universe:
        row = ours.get(d)
        flags = 0
        our_dns = bool(row and truthy(row.get("dns_resolves", "")))
        our_https = bool(row and truthy(row.get("https_works", "")))
        up_live_flag = d in up_live
        if row:
            flags |= FLAG_IN_OURS
        if our_dns:
            flags |= FLAG_OUR_DNS
        if up_live_flag:
            flags |= FLAG_UP_LIVE
        if our_https:
            flags |= FLAG_OUR_HTTPS
        if d in vdead:
            flags |= FLAG_VERIFIED_DEAD

        if d in vdead:
            status = STATUS_DEAD
        elif up_live_flag or our_dns:
            status = STATUS_ALIVE
        else:
            status = STATUS_SILENT

        life = lifecycle.get(d, {})
        title = ((row or {}).get("title") or "").strip()
        code = ((row or {}).get("status_code") or "").strip()
        hosts.append({
            "d": d,
            "a": apex(d),
            "s": status,
            "f": life.get("first", ""),
            "t": title[:100],
            "c": code,
            "fl": flags,
        })

    print("statuses:", Counter(h["s"] for h in hosts))

    # ---- bank-level aggregates -------------------------------------------------
    by_apex = defaultdict(list)
    for h in hosts:
        by_apex[h["a"]].append(h)

    all_apexes = set(by_apex) | set(up_domains)
    banks = []
    for a in sorted(all_apexes):
        u = up_domains.get(a)
        hs = by_apex.get(a, [])
        live_dates = [h["f"] for h in hs if h["f"]]
        nsfull = ((u or {}).get("nameservers") or "").split()
        created = ((u or {}).get("created") or "").strip()
        banks.append({
            "d": a,
            "reg": yn(u.get("registered")) if u else None,
            "del": yn(u.get("delegated")) if u else None,
            "sig": yn(u.get("signed")) if u else None,
            "created": created,
            "first": ((u or {}).get("first_seen") or "").strip(),
            "ourfirst": min(live_dates) if live_dates else "",
            "h": len(hs),
            "a": sum(1 for h in hs if h["s"] == STATUS_ALIVE),
            "dl": sum(1 for h in hs if h["s"] == STATUS_DEAD),
            "s": sum(1 for h in hs if h["s"] == STATUS_SILENT),
            "ht": sum(1 for h in hs if h["fl"] & FLAG_OUR_HTTPS),
            "nsc": len(nsfull),
            "inz": bool(nsfull) and all(ns.endswith("." + a) for ns in nsfull),
            "regr": ((u or {}).get("registrant") or "").strip()[:60],
            "ic": (ifsc_map.get(a) or {}).get("code", ""),
            "ifn": (ifsc_map.get(a) or {}).get("name", ""),
            "ift": (ifsc_map.get(a) or {}).get("type", ""),
            "ifb": (ifsc_map.get(a) or {}).get("branches", 0),
            "ifs": (ifsc_map.get(a) or {}).get("sample", ""),
        })
    print(f"banks {len(banks)}")

    # ---- stats / trivia --------------------------------------------------------
    status_counter = Counter(h["s"] for h in hosts)
    created_bank = [b for b in banks if b["created"]]
    births_by_month = Counter(b["created"][:7] for b in created_bank)

    ours_first_by_month = Counter(h["f"][:7] for h in hosts if h["f"])

    prefix_counter = Counter()
    for h in hosts:
        parts = h["d"].split(".")
        if len(parts) >= 4:
            prefix_counter[parts[0]] += 1
        else:
            prefix_counter["(apex)"] += 1
    # careful: "(apex)" is not a real prefix; exclude it from top prefixes
    top_prefixes = [(k, n) for k, n in prefix_counter.most_common(25) if k != "(apex)"]

    registrant_counter = Counter(b["regr"] for b in banks if b["regr"])
    reg_sample = [{"name": k, "n": n} for k, n in registrant_counter.most_common(20)]

    hosts_per_bank = [b["h"] for b in banks if b["h"] > 0]
    median_hosts = statistics.median(hosts_per_bank) if hosts_per_bank else 0

    longest = max(hosts, key=lambda h: (len(h["d"]), h["d"]))
    biggest = max(banks, key=lambda b: (b["h"], b["d"]))
    oldest = min(created_bank, key=lambda b: b["created"]) if created_bank else None
    newest = max(created_bank, key=lambda b: b["created"]) if created_bank else None

    silent_banks = sorted((b for b in banks if b["h"] > 0 and b["a"] == 0 and b["dl"] == 0),
                          key=lambda b: (-b["h"], b["d"]))
    ghost = [b["d"] for b in banks if b["reg"] is False]
    ours_only_apexes = sorted(a for a in all_apexes if a not in up_domains)
    up_only_apexes = sorted(a for a in up_domains if a not in by_apex)

    flags_count = Counter()
    for h in hosts:
        if h["fl"] & FLAG_OUR_DNS:
            flags_count["our_dns"] += 1
        if h["fl"] & FLAG_UP_LIVE:
            flags_count["up_live"] += 1
        if h["fl"] & FLAG_OUR_HTTPS:
            flags_count["our_https"] += 1

    ours_dns_not_up = sum(1 for h in hosts if (h["fl"] & FLAG_OUR_DNS) and not (h["fl"] & FLAG_UP_LIVE))
    up_live_not_ours = sum(1 for h in hosts if (h["fl"] & FLAG_UP_LIVE) and not (h["fl"] & FLAG_OUR_DNS))

    status_code_counter = Counter(h["c"] for h in hosts if h["c"])

    ifsc_codes = {}
    for b in banks:
        if b["ic"]:
            ifsc_codes[b["ic"]] = b["ifb"]
    ifsc_stats = {
        "mapped_banks": sum(1 for b in banks if b["ic"]),
        "distinct_codes": len(ifsc_codes),
        "branches": sum(ifsc_codes.values()),
    }

    stats = {
        "snapshot": SNAPSHOT,
        "sources": [
            "bank-in-domains master probe ledger (CCAgentOrg/bank-in-domains)",
            "captn3m0/bank.in hostnames.txt + hostnames-live.txt + domains.csv",
        ],
        "totals": {
            "banks": len(banks),
            "banks_registered": sum(1 for b in banks if b["reg"] is True),
            "banks_delegated": sum(1 for b in banks if b["del"] is True),
            "banks_signed": sum(1 for b in banks if b["sig"] is True),
            "banks_with_hosts": len(hosts_per_bank),
            "hosts": len(hosts),
            "alive": status_counter.get(STATUS_ALIVE, 0),
            "dead": status_counter.get(STATUS_DEAD, 0),
            "silent": status_counter.get(STATUS_SILENT, 0),
            "https": flags_count.get("our_https", 0),
            "our_dns": flags_count.get("our_dns", 0),
            "up_live": flags_count.get("up_live", 0),
            "ours_dns_not_up": ours_dns_not_up,
            "up_live_not_ours": up_live_not_ours,
            "titles": sum(1 for h in hosts if h["t"]),
        },
        "births_by_month": [{"m": m, "n": n} for m, n in sorted(births_by_month.items())],
        "discoveries_by_month": [{"m": m, "n": n} for m, n in sorted(ours_first_by_month.items())],
        "top_prefixes": top_prefixes,
        "top_registrants": reg_sample,
        "status_codes": [[c, n] for c, n in status_code_counter.most_common(10)],
        "ifsc": ifsc_stats,
        "trivia": {
            "oldest": {"d": oldest["d"], "c": oldest["created"]} if oldest else None,
            "newest": {"d": newest["d"], "c": newest["created"]} if newest else None,
            "biggest_estate": {"d": biggest["d"], "n": biggest["h"]},
            "longest_hostname": {"d": longest["d"], "n": len(longest["d"])},
            "median_hosts_per_bank": median_hosts,
            "single_host_banks": sum(1 for x in hosts_per_bank if x == 1),
            "silent_banks": len(silent_banks),
            "silent_banks_top": [{"d": b["d"], "n": b["h"]} for b in silent_banks[:12]],
            "ghost_apexes": ghost,
            "ours_only_apexes": ours_only_apexes,
            "up_only_apexes": up_only_apexes,
            "in_zone_ns": sum(1 for b in banks if b["inz"]),
            "known_created": len(created_bank),
            "known_created_missing": sum(1 for b in banks if b["reg"] is True and not b["created"]),
        },
    }

    out = ROOT / "data"
    (out / "hosts.json").write_text(json.dumps(hosts, separators=(",", ":")))
    (out / "banks.json").write_text(json.dumps(banks, separators=(",", ":")))
    (out / "stats.json").write_text(json.dumps(stats, indent=1))

    print("wrote hosts/banks/stats:", *(f"{(out / f).stat().st_size // 1024}KB" for f in ("hosts.json", "banks.json", "stats.json")))
    t = stats["totals"]
    print(f"alive {t['alive']} dead {t['dead']} silent {t['silent']} (total {t['hosts']})")
    print(f"banks {t['banks']} registered {t['banks_registered']} signed {t['banks_signed']}")
    print(f"oldest {stats['trivia']['oldest']} newest {stats['trivia']['newest']}")
    print(f"biggest {stats['trivia']['biggest_estate']} longest {stats['trivia']['longest_hostname']}")
    print(f"ours_only_apexes {len(ours_only_apexes)} up_only_apexes {len(up_only_apexes)} ghost {len(ghost)}")
    print(f"ifsc {ifsc_stats}")
    print("top_prefixes", top_prefixes[:10])
    print("births tail", stats["births_by_month"][:3], "...", stats["births_by_month"][-3:])
    return 0


if __name__ == "__main__":
    sys.exit(main())
