#!/usr/bin/env python3
"""bankprobe — probe CLI for the bank.in registry.

Runs read-only DNS/HTTP probes across `.bank.in` apexes (locally or from the
ocitwo Mumbai vantage) and opens pull requests with the resulting data.

Usage:
    bankprobe.py probe KIND [--vantage local|ocitwo] [--out FILE]
                            [--apex-list FILE] [--limit N] [--workers N]
    bankprobe.py pr --branch BR --title TITLE --path PATH [--path PATH ...]
                    [--body TEXT | --body-file FILE] [--draft]
    bankprobe.py catalog [--list]

Probe kinds: dmarc, spf, caa, mx, ns, ipv6, securitytxt
"""
import argparse
import concurrent.futures
import json
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
PROBES_DIR = DATA / "probes"
OCITWO = Path("/home/workspace/Skills/ocitwo-access/scripts/ocitwo.sh")
REPO = "CCAgentOrg/bank-registry"
KINDS = ("dmarc", "spf", "dkim", "mail", "dnssec", "caa", "mx", "ns", "ipv6", "securitytxt", "cname")


# ---------------------------------------------------------------- apex list

def default_apexes() -> list[str]:
    banks = json.loads((DATA / "banks.json").read_text())
    return sorted(b["d"] for b in banks if b.get("reg") is True)


# ---------------------------------------------------------------- DNS helpers

def dig(name: str, qtype: str, timeout: int = 5) -> list[str]:
    """Return the rdata strings for name/qtype (empty on error/timeout)."""
    try:
        p = subprocess.run(
            ["dig", "+time=2", "+tries=1", "+noall", "+answer", name, qtype],
            capture_output=True, text=True, timeout=timeout,
        )
    except Exception:  # noqa: BLE001
        return []
    out = []
    for line in p.stdout.splitlines():
        parts = line.split(None, 4)
        if len(parts) >= 5 and parts[3] == qtype:
            out.append(parts[4].strip())
    return out


def txt_join(rdata: str) -> str:
    chunks = re.findall(r'"((?:[^"\\]|\\.)*)"', rdata)
    return "".join(chunks) if chunks else rdata


# ---------------------------------------------------------------- probes

def probe_dmarc(apex: str) -> dict:
    vals = [txt_join(r) for r in dig(f"_dmarc.{apex}", "TXT")]
    rec = next((v for v in vals if v.lower().startswith("v=dmarc1")), None)
    if not rec:
        return {"record": None, "policy": None}
    tags = {}
    for part in rec.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            tags[k.strip().lower()] = v.strip()
    pct_raw = tags.get("pct", "100")
    out = {
        "record": rec,
        "policy": (tags.get("p", "") or "").lower() or None,
        "sp": (tags.get("sp", "") or "").lower() or None,
        "pct": int(pct_raw) if pct_raw.isdigit() else pct_raw,
        "rua": "rua" in tags,
    }
    for k in ("adkim", "aspf", "fo", "rf"):
        if k in tags:
            out[k] = tags[k]
    return out


def _spf_lookups(rec: str) -> int:
    n = 0
    for tok in rec.split()[1:]:
        t = tok.lstrip("+-~?").lower()
        if t.startswith(("include:", "exists:", "redirect=")):
            n += 1
        elif t == "a" or t.startswith("a:") or t == "mx" or t.startswith("mx:") or t == "ptr" or t.startswith("ptr:"):
            n += 1
    return n


def probe_spf(apex: str) -> dict:
    vals = [txt_join(r) for r in dig(apex, "TXT")]
    rec = next((v for v in vals if v.lower().startswith("v=spf1")), None)
    if not rec:
        return {"record": None, "qualifier": None, "lookups": 0}
    qual = None
    for m in rec.split()[1:]:
        if m.lower().endswith("all") and m[0] in "+-~?":
            qual = m[0]
            break
    return {"record": rec, "qualifier": qual, "lookups": _spf_lookups(rec)}


def probe_caa(apex: str) -> dict:
    recs = dig(apex, "CAA")
    out = []
    for r in recs:
        m = re.match(r'(\d+)\s+(\S+)\s+"?([^"]*)"?\s*$', r)
        if m:
            out.append({"flags": int(m.group(1)), "tag": m.group(2), "value": m.group(3)})
    return {"records": out}


def probe_mx(apex: str) -> dict:
    recs = dig(apex, "MX")
    out = []
    for r in recs:
        parts = r.split(None, 1)
        if len(parts) == 2 and parts[0].isdigit():
            out.append({"priority": int(parts[0]), "host": parts[1].rstrip(".").lower()})
    out.sort(key=lambda x: (x["priority"], x["host"]))
    return {"records": out}


def probe_ns(apex: str) -> dict:
    return {"ns": sorted(r.rstrip(".").lower() for r in dig(apex, "NS"))}


def probe_ipv6(apex: str) -> dict:
    apex6 = sorted(r.strip() for r in dig(apex, "AAAA"))
    www6 = sorted(r.strip() for r in dig(f"www.{apex}", "AAAA"))
    return {"apex": apex6, "www": www6}


def probe_securitytxt(apex: str) -> dict:
    url = f"https://{apex}/.well-known/security.txt"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "bankprobe/1.0 (bank-registry)"})
        with urllib.request.urlopen(req, timeout=12) as r:
            body = r.read(50000).decode("utf-8", "replace")
            status = r.status
    except urllib.error.HTTPError as e:
        return {"status": e.code, "found": False}
    except Exception as e:  # noqa: BLE001
        return {"status": None, "found": False, "error": type(e).__name__}
    fields: dict[str, list[str]] = {}
    for line in body.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        k, v = line.split(":", 1)
        fields.setdefault(k.strip().lower(), []).append(v.strip())
    expires = (fields.get("expires") or [None])[0]
    fresh = None
    if expires:
        try:
            fresh = datetime.fromisoformat(expires.replace("Z", "+00:00")) >= datetime.now(timezone.utc)
        except ValueError:
            fresh = None
    return {
        "status": status,
        "found": bool(fields.get("contact")),
        "contacts": len(fields.get("contact", [])),
        "expires": expires,
        "fresh": fresh,
        "fields": sorted(fields),
    }



# ---------------------------------------------------------------- email / DNS chain probes

DKIM_SELECTORS = ("default", "google", "s1", "s2", "2048", "mail", "dkim", "k1", "selector1", "selector2")
TAKEOVER_CNAME_PATTERNS = (
    ".s3.amazonaws.com", ".s3-website", ".cloudfront.net", ".github.io", ".herokuapp.com",
    ".azurewebsites.net", ".trafficmanager.net", ".wordpress.com", ".netlify.app",
    ".vercel.app", ".herokudns.com", ".ghs.google.com", ".zendesk.com",
)


def probe_dkim(apex: str) -> dict:
    found = {}
    for sel in DKIM_SELECTORS:
        vals = [txt_join(r) for r in dig(f"{sel}._domainkey.{apex}", "TXT")]
        rec = next((v for v in vals if "p=" in v.lower() or "v=dkim1" in v.lower()), None)
        if rec:
            found[sel] = rec
    return {"selectors": sorted(found), "records": found}


def _fetch_text(url: str, timeout: int = 10) -> tuple[int | None, str | None]:
    import ssl  # noqa: PLC0415
    ctx = ssl._create_unverified_context()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "bankprobe/1.0 (bank-registry)"})
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            return r.status, r.read(20000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception:  # noqa: BLE001
        return None, None


def probe_mail(apex: str) -> dict:
    mx = probe_mx(apex)["records"]
    mta_txt = [txt_join(r) for r in dig(f"_mta-sts.{apex}", "TXT")]
    sts_present = any("v=stsv1" in v.lower() for v in mta_txt)
    sts_mode = None
    if sts_present:
        status, body = _fetch_text(f"https://mta-sts.{apex}/.well-known/mta-sts.txt")
        if body:
            for line in body.splitlines():
                if line.lower().startswith("mode:"):
                    sts_mode = line.split(":", 1)[1].strip().lower()
                    break
    tlsrpt = any("v=tlsrptv1" in txt_join(r).lower() for r in dig(f"_smtp._tls.{apex}", "TXT"))
    bimi = bool(dig(f"default._bimi.{apex}", "TXT"))
    dane = False
    if mx:
        for m in mx[:2]:
            if dig(f"_25._tcp.{m['host']}", "TLSA"):
                dane = True
                break
    return {"mx": len(mx), "mta_sts": bool(sts_present), "mta_sts_mode": sts_mode,
            "tls_rpt": tlsrpt, "dane": dane, "bimi": bimi}


def _key_tag(rdata: str) -> int:
    """RFC 4034 Appendix B key tag from a DNSKEY rdata string."""
    import base64  # noqa: PLC0415
    # rdata: flags proto alg base64...
    parts = rdata.split(None, 3)
    if len(parts) < 4:
        return 0
    try:
        flags, proto, alg = int(parts[0]), int(parts[1]), int(parts[2])
        key = base64.b64decode("".join(parts[3].split()))
    except Exception:  # noqa: BLE001
        return 0
    rdata_bytes = flags.to_bytes(2, "big") + proto.to_bytes(1, "big") + alg.to_bytes(1, "big") + key
    ac = 0
    for i, b in enumerate(rdata_bytes):
        if i & 1:
            ac += b
        else:
            ac += b << 8
    ac += (ac >> 16) & 0xFFFF
    return ac & 0xFFFF


def probe_dnssec(apex: str) -> dict:
    ds_raw = dig(apex, "DS")
    ds = []
    for r in ds_raw:
        parts = r.split()
        if len(parts) >= 4 and parts[0].isdigit():
            ds.append({"tag": int(parts[0]), "alg": int(parts[1]) if parts[1].isdigit() else parts[1],
                       "digest_type": int(parts[2]) if parts[2].isdigit() else parts[2]})
    key_raw = dig(apex, "DNSKEY")
    keys = []
    algs = set()
    for r in key_raw:
        parts = r.split()
        if len(parts) >= 4:
            try:
                tag = _key_tag(r)
            except Exception:  # noqa: BLE001
                tag = 0
            try:
                alg = int(parts[2])
            except ValueError:
                alg = parts[2]
            keys.append({"tag": tag, "alg": alg, "flags": parts[0]})
            if isinstance(alg, int):
                algs.add(alg)
    # RRSIG for DNSKEY: re-query with +dnssec to see the signature
    try:
        p = subprocess.run(
            ["dig", "+time=2", "+tries=1", "+dnssec", "+noall", "+answer", apex, "DNSKEY"],
            capture_output=True, text=True, timeout=8,
        )
        has_rrsig = "\tRRSIG\t" in p.stdout or " RRSIG " in p.stdout
    except Exception:  # noqa: BLE001
        has_rrsig = False
    ds_tags = {d["tag"] for d in ds}
    key_tags = {k["tag"] for k in keys}
    if ds and keys and (ds_tags & key_tags):
        state = "signed"
    elif ds and keys:
        state = "ds_key_mismatch"
    elif ds and not keys:
        state = "ds_no_dnskey"
    elif keys and not ds:
        state = "dnskey_no_ds"
    else:
        state = "unsigned"
    return {"ds": ds, "ds_count": len(ds), "keys": len(keys), "algs": sorted(algs),
            "has_rrsig": has_rrsig, "state": state}


def probe_cname(name: str) -> dict:
    targets = []
    for r in dig(name, "CNAME"):
        t = r.split()[-1].rstrip(".").lower()
        if t and t not in targets:
            targets.append(t)
    out = {"cname": targets[0] if targets else None, "target_resolves": None}
    if targets:
        tgt = targets[0]
        a = dig(tgt, "A")
        out["target_resolves"] = bool(a)
        out["takeover_risk"] = (not a) and any(tgt.endswith(pat) or pat in tgt for pat in TAKEOVER_CNAME_PATTERNS)
    return out


PROBES = {
    "dmarc": probe_dmarc,
    "spf": probe_spf,
    "dkim": probe_dkim,
    "mail": probe_mail,
    "dnssec": probe_dnssec,
    "caa": probe_caa,
    "mx": probe_mx,
    "ns": probe_ns,
    "ipv6": probe_ipv6,
    "securitytxt": probe_securitytxt,
    "cname": probe_cname,
}


def summarize(kind: str, results: dict) -> dict:
    if kind == "dmarc":
        s = {"reject": 0, "quarantine": 0, "none": 0, "missing": 0}
        for r in results.values():
            p = r.get("policy")
            s["missing" if p is None else (p if p in s else "none")] += 1
        return s
    if kind == "spf":
        s = {"minus_all": 0, "tilde_all": 0, "plus_all": 0, "other_all": 0, "no_all": 0, "missing": 0, "over10": 0}
        for r in results.values():
            if r.get("record") is None:
                s["missing"] += 1
                continue
            q = r.get("qualifier")
            key = {"-": "minus_all", "~": "tilde_all", "+": "plus_all"}.get(q, "other_all" if q else "no_all")
            s[key] += 1
            if (r.get("lookups") or 0) > 10:
                s["over10"] += 1
        return s
    if kind == "caa":
        present = sum(1 for r in results.values() if r.get("records"))
        return {"present": present, "missing": len(results) - present}
    if kind == "mx":
        has = sum(1 for r in results.values() if r.get("records"))
        return {"has_mx": has, "no_mx": len(results) - has}
    if kind == "ns":
        counts = [len(r.get("ns", [])) for r in results.values()]
        counts.sort()
        med = counts[len(counts) // 2] if counts else 0
        return {"apexes": len(results), "median_ns": med,
                "max_ns": counts[-1] if counts else 0,
                "one_or_zero": sum(1 for c in counts if c <= 1)}
    if kind == "ipv6":
        both = sum(1 for r in results.values() if r.get("apex") and r.get("www"))
        apex_only = sum(1 for r in results.values() if r.get("apex") and not r.get("www"))
        www_only = sum(1 for r in results.values() if r.get("www") and not r.get("apex"))
        none = len(results) - both - apex_only - www_only
        return {"apex_and_www": both, "apex_only": apex_only, "www_only": www_only, "none": none}
    if kind == "securitytxt":
        found = sum(1 for r in results.values() if r.get("found"))
        return {"found": found, "missing_or_unreachable": len(results) - found}
    if kind == "dkim":
        has = sum(1 for r in results.values() if r.get("selectors"))
        by_sel = {}
        for r in results.values():
            for sel in r.get("selectors", []):
                by_sel[sel] = by_sel.get(sel, 0) + 1
        return {"apexes_with_selector": has, "none_found": len(results) - has,
                "by_selector": dict(sorted(by_sel.items()))}
    if kind == "mail":
        s = {"mta_sts": 0, "mta_sts_enforce": 0, "mta_sts_testing": 0, "tls_rpt": 0, "dane": 0, "bimi": 0,
             "with_mx": 0, "no_mx": 0}
        for r in results.values():
            if r.get("mx"):
                s["with_mx"] += 1
            else:
                s["no_mx"] += 1
            if r.get("mta_sts"):
                s["mta_sts"] += 1
            if r.get("mta_sts_mode") == "enforce":
                s["mta_sts_enforce"] += 1
            elif r.get("mta_sts_mode") == "testing":
                s["mta_sts_testing"] += 1
            if r.get("tls_rpt"):
                s["tls_rpt"] += 1
            if r.get("dane"):
                s["dane"] += 1
            if r.get("bimi"):
                s["bimi"] += 1
        return s
    if kind == "dnssec":
        states = {}
        algos = {}
        for r in results.values():
            st = r.get("state", "unknown")
            states[st] = states.get(st, 0) + 1
            for a in r.get("algs", []):
                algos[str(a)] = algos.get(str(a), 0) + 1
        return {"states": dict(sorted(states.items())), "algorithms": dict(sorted(algos.items()))}
    if kind == "cname":
        have = sum(1 for r in results.values() if r.get("cname"))
        dangling = sum(1 for r in results.values() if r.get("cname") and r.get("target_resolves") is False)
        risky = sum(1 for r in results.values() if r.get("takeover_risk"))
        return {"hosts": len(results), "cnames": have, "dangling": dangling, "takeover_risk": risky}
    if kind == "dnssec_state":
        pass
    return {}


# ---------------------------------------------------------------- runners

def run_probe_local(kind: str, apexes: list[str], workers: int) -> dict:
    fn = PROBES[kind]
    results: dict[str, dict] = {}
    total = len(apexes)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fn, a): a for a in apexes}
        for i, fut in enumerate(as_completed(futs), 1):
            a = futs[fut]
            try:
                results[a] = fut.result()
            except Exception as e:  # noqa: BLE001
                results[a] = {"error": type(e).__name__}
            if i % 200 == 0:
                print(f"  {kind}: {i}/{total}", file=sys.stderr, flush=True)
    return dict(sorted(results.items()))


def _sh(cmd: list[str], timeout: int | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, text=True, timeout=timeout)


def run_probe_ocitwo(kind: str, apexes: list[str], workers: int) -> dict:
    """Run the same probe script on ocitwo (Mumbai vantage), pull the JSON back."""
    if not OCITWO.exists():
        raise SystemExit(f"ocitwo helper not found: {OCITWO}")
    tmp = Path(tempfile.mkdtemp(prefix="bankprobe-"))
    ap_file = tmp / "apexes.txt"
    ap_file.write_text("\n".join(apexes) + "\n")
    remote = f"/tmp/bp-{uuid.uuid4().hex[:8]}"
    sh = str(OCITWO)
    print(f"[ocitwo] uploading {len(apexes)} apexes + script to {remote}", file=sys.stderr)
    subprocess.run([sh, "exec", f"mkdir -p {remote}"], check=True)
    subprocess.run([sh, "put", str(ap_file), f"{remote}/apexes.txt"], check=True)
    subprocess.run([sh, "put", str(Path(__file__).resolve()), f"{remote}/bankprobe.py"], check=True)
    out_remote = f"{remote}/out.json"
    cmd = (f"python3 {remote}/bankprobe.py probe {kind} --apex-list {remote}/apexes.txt "
           f"--out {out_remote} --vantage local --workers {workers}")
    print(f"[ocitwo] running probe {kind}", file=sys.stderr)
    r = subprocess.run([sh, "exec", cmd])
    if r.returncode != 0:
        raise SystemExit(f"ocitwo probe failed with exit {r.returncode}")
    local_out = tmp / "out.json"
    subprocess.run([sh, "get", out_remote, str(local_out)], check=True)
    subprocess.run([sh, "exec", f"rm -rf {remote}"], check=False)
    data = json.loads(local_out.read_text())
    data["vantage"] = "ocitwo"
    return data


# ---------------------------------------------------------------- commands

def cmd_probe(args) -> int:
    if args.apex_list:
        apexes = [l.strip() for l in Path(args.apex_list).read_text().splitlines() if l.strip()]
    else:
        apexes = default_apexes()
    if args.limit:
        apexes = apexes[: args.limit]

    if args.vantage == "ocitwo":
        data = run_probe_ocitwo(args.kind, apexes, args.workers)
        # remote output has summary already (computed by the remote run)
    else:
        results = run_probe_local(args.kind, apexes, args.workers)
        data = {
            "probe": args.kind,
            "schema": 1,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "vantage": "local",
            "apex_count": len(results),
            "summary": summarize(args.kind, results),
            "results": results,
        }

    if args.out:
        out = Path(args.out)
    else:
        out = PROBES_DIR / f"{args.kind}.json"
    out.parent.mkdir(parents=True, exist_ok=True)

    changed = True
    if out.exists():
        try:
            old = json.loads(out.read_text())
            if (old.get("results") == data["results"]
                    and old.get("summary") == data["summary"]
                    and old.get("vantage") == data["vantage"]):
                changed = False
        except Exception:  # noqa: BLE001
            changed = True
    if changed:
        out.write_text(json.dumps(data, separators=(",", ":"), sort_keys=True) + "\n")
        print(f"wrote {out} ({data['apex_count']} apexes, vantage {data['vantage']})")
        print("summary:", json.dumps(data["summary"], sort_keys=True))
    else:
        print(f"unchanged: {out}")
    return 0


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)


def cmd_pr(args) -> int:
    if args.branch in ("main", "master"):
        raise SystemExit("refusing to open a PR from main")
    body = args.body
    if args.body_file:
        body = Path(args.body_file).read_text()
    if not body:
        body = args.title

    cur = _git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if cur != "main":
        raise SystemExit(f"working tree is on '{cur}', not main — switch to main first")

    r = _git("switch", "-c", args.branch)
    if r.returncode != 0:
        raise SystemExit(f"git switch -c failed: {r.stderr.strip()}")

    r = _git("add", "--", *args.paths)
    if r.returncode != 0:
        _git("switch", "main")
        raise SystemExit(f"git add failed: {r.stderr.strip()}")
    if _git("diff", "--cached", "--quiet").returncode == 0:
        _git("switch", "main")
        raise SystemExit("nothing staged — no changes to put in a PR")

    r = subprocess.run(
        ["git", "-C", str(ROOT),
         "-c", "user.name=srikanthlogic",
         "-c", "user.email=srikanth@cashlessconsumer.in",
         "commit", "-m", args.title, "-m", body],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        _git("switch", "main")
        raise SystemExit(f"git commit failed: {r.stderr.strip()}")

    r = _git("push", "-u", "origin", args.branch)
    if r.returncode != 0:
        raise SystemExit(f"git push failed: {r.stderr.strip()}")

    cmd = ["gh", "pr", "create", "--repo", REPO, "--base", "main",
           "--head", args.branch, "--title", args.title, "--body", body]
    if args.draft:
        cmd.append("--draft")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"gh pr create failed: {r.stderr.strip() or r.stdout.strip()}")
    print(r.stdout.strip())

    _git("switch", "main")
    return 0


def cmd_catalog(args) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import check_catalog  # noqa: PLC0415
    if args.list:
        print(check_catalog.table())
        return 0
    errors = check_catalog.check()
    if errors:
        for e in errors:
            print("  -", e, file=sys.stderr)
        return 1
    print("catalog OK")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="bankprobe")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("probe", help="run a probe over .bank.in apexes")
    p.add_argument("kind", choices=KINDS)
    p.add_argument("--vantage", choices=("local", "ocitwo"), default="local")
    p.add_argument("--out", help="output JSON (default data/probes/<kind>.json)")
    p.add_argument("--apex-list", help="file with one apex per line (default: registered apexes in data/banks.json)")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--workers", type=int, default=24)
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("pr", help="branch, commit, push and open a PR")
    p.add_argument("--branch", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--body", default="")
    p.add_argument("--body-file", default="")
    p.add_argument("--path", dest="paths", action="append", required=True)
    p.add_argument("--draft", action="store_true")
    p.set_defaults(func=cmd_pr)

    p = sub.add_parser("catalog", help="check or list the data catalog")
    p.add_argument("--list", action="store_true")
    p.set_defaults(func=cmd_catalog)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
