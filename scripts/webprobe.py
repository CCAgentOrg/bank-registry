#!/usr/bin/env python3
"""HTTP/TLS estate probe for .bank.in hosts (milestone 2/3 hygiene data).

Read-only: one HTTPS GET /, one HTTP GET / (redirect check) and TLS handshakes
per host. No authentication, no writes, no payloads.

Usage:
    webprobe.py [--host-list FILE] [--out data/probes/web.json]
                [--limit N] [--workers N] [--vantage local|ocitwo]

Output JSON: {probe, schema, generated_at, vantage, host_count, summary, results}
results keyed by hostname:
  s  final HTTPS status (null on failure)   e  short error type
  g  header grade 0-100                     mb missing header keys
  h  {m: HSTS max-age, s: includeSubDomains, p: preload}
  r  HTTP→HTTPS redirect: ok | none | http | err
  c  cert days to expiry (int; <0 expired)  ci issuer organisation
  cs SAN mismatch (bool)                    cv chain valid (bool)
  v  lowest TLS version supported           w weak TLS (1.0/1.1) (bool)
  k  cookies set                            kb cookies missing Secure/HttpOnly/SameSite
  t  third-party script/iframe hosts         td top tracker hosts (<=3)
  sv Server header                          cd CDN/WAF fingerprint
"""
import argparse
import concurrent.futures
import json
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import uuid
import warnings
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
PROBES_DIR = DATA / "probes"
OCITWO = Path("/home/workspace/Skills/ocitwo-access/scripts/ocitwo.sh")
UA = "bankprobe-web/1.0 (bank-registry; read-only)"

warnings.filterwarnings("ignore")

SEC_HEADERS = {
    "hsts": "strict-transport-security",
    "csp": "content-security-policy",
    "xfo": "x-frame-options",
    "xcto": "x-content-type-options",
    "rp": "referrer-policy",
    "pp": "permissions-policy",
}

TRACKER_HOSTS = (
    "google-analytics.com", "googletagmanager.com", "doubleclick.net", "facebook.net",
    "facebook.com", "hotjar.com", "clarity.ms", "ads.linkedin.com", "linkedin.com",
    "twitter.com", "platform.twitter.com", "youtube.com", "googlesyndication.com",
    "adservice.google.com", "cdn.mxpnl.com", "segment.io", "segment.com",
)


def default_hosts() -> list[str]:
    hosts = json.loads((DATA / "hosts.json").read_text())
    return sorted({h["d"] for h in hosts if h.get("s") == "a"})


def _host_match(pattern: str, host: str) -> bool:
    p = pattern.strip().lower()
    if p == "*":
        return True
    if p.startswith("*."):
        return host == p[2:] or host.endswith(p[1:])
    return host == p


def _cert_info(host: str, der: bytes) -> dict:
    from cryptography import x509  # noqa: PLC0415
    now = datetime.now(timezone.utc)
    cert = x509.load_der_x509_certificate(der)
    days = int((cert.not_valid_after_utc - now).total_seconds() // 86400)
    try:
        org = cert.issuer.get_attributes_for_oid(x509.NameOID.ORGANIZATION_NAME)[0].value
    except Exception:  # noqa: BLE001
        org = cert.issuer.rfc4514_string().split("CN=")[-1][:40]
    san_ok = None
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        names = san.get_values_for_type(x509.DNSName)
        san_ok = any(_host_match(n, host) for n in names)
    except Exception:  # noqa: BLE001
        san_ok = None
    return {"c": days, "ci": str(org)[:40], "cs": not (san_ok is True), "_san_ok": san_ok}


def _handshake(host: str, version=None, verify=False, timeout: int = 6) -> dict:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if verify:
        ctx.load_default_certs()
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
    else:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    if version is not None:
        ctx.minimum_version = version
        ctx.maximum_version = version
        if version <= ssl.TLSVersion.TLSv1_1:
            try:
                ctx.set_ciphers("DEFAULT@SECLEVEL=0")
            except Exception:  # noqa: BLE001
                pass
    with socket.create_connection((host, 443), timeout=timeout) as s:
        with ctx.wrap_socket(s, server_hostname=host) as ss:
            return {"der": ss.getpeercert(binary_form=True), "ver": ss.version()}


def _tls(host: str) -> dict:
    out = {"c": None, "ci": "", "cs": True, "cv": False, "v": None, "w": False}
    try:
        hs = _handshake(host)
    except Exception:  # noqa: BLE001
        return out
    if hs.get("der"):
        try:
            out.update(_cert_info(host, hs["der"]))
        except Exception:  # noqa: BLE001
            pass
    try:
        _handshake(host, verify=True)
        out["cv"] = True
    except Exception:  # noqa: BLE001
        out["cv"] = False
    versions = []
    for v, label in ((ssl.TLSVersion.TLSv1_3, "13"), (ssl.TLSVersion.TLSv1_2, "12"),
                     (ssl.TLSVersion.TLSv1_1, "11"), (ssl.TLSVersion.TLSv1, "10")):
        try:
            _handshake(host, version=v)
            versions.append(label)
        except Exception:  # noqa: BLE001
            pass
    out["v"] = versions[-1] if versions else None
    out["w"] = any(v in versions for v in ("10", "11"))
    out.pop("_san_ok", None)
    return out


def _grade(headers: dict, hsts_max: int) -> tuple[int, list[str]]:
    missing = []
    score = 0
    if hsts_max >= 15552000:
        score += 30
    elif hsts_max > 0:
        score += 15
    else:
        missing.append("hsts")
    if headers.get("content-security-policy"):
        score += 25
    else:
        missing.append("csp")
    xfo = headers.get("x-frame-options", "") or "frame-ancestors" in (headers.get("content-security-policy") or "").lower()
    if xfo:
        score += 15
    else:
        missing.append("xfo")
    if (headers.get("x-content-type-options", "").lower() == "nosniff"):
        score += 10
    else:
        missing.append("xcto")
    if headers.get("referrer-policy"):
        score += 10
    else:
        missing.append("rp")
    if headers.get("permissions-policy"):
        score += 10
    else:
        missing.append("pp")
    return score, missing


def _cdn(headers: dict, server: str) -> str:
    h = {k.lower(): v.lower() for k, v in headers.items()}
    if "cf-ray" in h:
        return "Cloudflare"
    if "x-amz-cf-id" in h or "x-amz-request-id" in h or server == "amazons3":
        return "AWS"
    if "x-akamai-transformed" in h or "akamai" in server or "akamaighost" in server:
        return "Akamai"
    if "x-azure-ref" in h or "x-msedge-ref" in h or "azure" in h.get("server", ""):
        return "Azure"
    if "x-iinfo" in h or "incapsula" in server:
        return "Imperva"
    if "x-sucuri-id" in h:
        return "Sucuri"
    if "x-cache" in h and "cloudfront" in h.get("x-cache", ""):
        return "AWS"
    if "fastly" in h.get("x-served-by", "") or "fastly" in server:
        return "Fastly"
    if "server-timing" in h and "cloudflare" in h.get("server-timing", ""):
        return "Cloudflare"
    if h.get("x-powered-by", "") == "ASP.NET":
        return "IIS/ASP.NET"
    return ""


class NoRedirect:
    pass


def probe_host(host: str) -> dict:
    import requests  # noqa: PLC0415
    rec = {"s": None, "e": None, "g": 0, "mb": [], "h": {"m": 0, "s": False, "p": False},
           "r": "err", "c": None, "ci": "", "cs": True, "cv": False, "v": None, "w": False,
           "k": 0, "kb": 0, "t": 0, "td": [], "sv": "", "cd": ""}
    try:
        r = requests.get(f"https://{host}/", timeout=(4, 10), verify=False, allow_redirects=True,
                         headers={"User-Agent": UA}, stream=True)
        rec["s"] = r.status_code
        hdrs = {k.lower(): v for k, v in r.headers.items()}
        hsts = hdrs.get("strict-transport-security", "")
        m = re.search(r"max-age\s*=\s*(\d+)", hsts)
        rec["h"] = {"m": int(m.group(1)) if m else 0,
                    "s": "includesubdomains" in hsts.lower(),
                    "p": "preload" in hsts.lower()}
        rec["g"], rec["mb"] = _grade(hdrs, rec["h"]["m"])
        rec["sv"] = (hdrs.get("server") or "")[:40]
        rec["cd"] = _cdn(hdrs, rec["sv"].lower())
        cookies = r.raw.headers.getlist("Set-Cookie") if hasattr(r.raw, "headers") else []
        rec["k"] = len(cookies)
        bad = 0
        for c in cookies:
            lo = c.lower()
            if not ("secure" in lo and "httponly" in lo and "samesite" in lo):
                bad += 1
        rec["kb"] = bad
        body = r.text[:400000] if "text" in (r.headers.get("content-type", "") or "") else ""
        try:
            r.close()
        except Exception:  # noqa: BLE001
            pass
        # third-party scripts / iframes
        apex2 = ".".join(host.split(".")[-3:]) if host.endswith(".bank.in") else host
        hosts3 = set()
        for u in re.findall(r"<(?:script|iframe)[^>]+src=[\"'](https?://[^\"']+)", body, re.I):
            m2 = re.match(r"https?://([^/\"']+)", u)
            if m2:
                h2 = m2.group(1).lower().split(":")[0]
                if not (h2 == host or h2.endswith("." + apex2) or apex2.endswith(h2)):
                    hosts3.add(h2)
        rec["t"] = len(hosts3)
        tr = [h for h in hosts3 if any(h == t or h.endswith("." + t) for t in TRACKER_HOSTS)]
        rec["td"] = sorted(tr)[:3]
    except Exception as e:  # noqa: BLE001
        rec["e"] = type(e).__name__
        try:
            r.close()
        except Exception:  # noqa: BLE001
            pass
        if rec["s"] is None:
            # HTTPS failed — still try TLS/cert
            rec.update(_tls(host))
            return rec
    # HTTP redirect check
    try:
        r2 = requests.get(f"http://{host}/", timeout=(3, 5), verify=False, allow_redirects=False,
                          headers={"User-Agent": UA})
        loc = r2.headers.get("location", "")
        if r2.status_code in (301, 302, 307, 308) and loc.lower().startswith("https://"):
            rec["r"] = "ok"
        elif loc.lower().startswith("https://"):
            rec["r"] = "ok"
        elif r2.status_code >= 400:
            rec["r"] = "none"
        else:
            rec["r"] = "http"
    except Exception:  # noqa: BLE001
        rec["r"] = "err"
    # TLS details (separate connection)
    rec.update(_tls(host))
    return rec


def summarize(results: dict) -> dict:
    from collections import Counter  # noqa: PLC0415
    graded = [r for r in results.values() if r.get("s") is not None]
    n = len(results)
    gh = Counter()
    for r in graded:
        g = r.get("g", 0)
        gh["A" if g >= 80 else "B" if g >= 60 else "C" if g >= 40 else "D" if g >= 20 else "F"] += 1
    hsts = sum(1 for r in results.values() if (r.get("h") or {}).get("m"))
    hpre = sum(1 for r in results.values() if (r.get("h") or {}).get("p"))
    red = Counter(r.get("r") for r in results.values())
    cert_none = sum(1 for r in results.values() if r.get("c") is None)
    expired = sum(1 for r in results.values() if isinstance(r.get("c"), int) and r["c"] < 0)
    soon30 = sum(1 for r in results.values() if isinstance(r.get("c"), int) and 0 <= r["c"] < 30)
    soon14 = sum(1 for r in results.values() if isinstance(r.get("c"), int) and 0 <= r["c"] < 14)
    chain_bad = sum(1 for r in results.values() if r.get("cv") is False and r.get("s") is not None)
    san_bad = sum(1 for r in results.values() if r.get("cs") is True and r.get("c") is not None)
    weak = sum(1 for r in results.values() if r.get("w"))
    cookies_total = sum(r.get("k", 0) for r in results.values())
    cookies_bad = sum(r.get("kb", 0) for r in results.values())
    cdn = Counter(r.get("cd", "") for r in results.values() if r.get("cd"))
    srv = Counter(r.get("sv", "") for r in results.values() if r.get("sv"))
    trackers = Counter()
    for r in results.values():
        for t in (r.get("td") or []):
            trackers[t] += 1
    return {
        "hosts": n, "responded": len(graded), "grades": dict(gh),
        "hsts": hsts, "hsts_preload": hpre, "redirect": dict(red),
        "cert_none": cert_none, "cert_expired": expired, "cert_within_30d": soon30,
        "cert_within_14d": soon14, "chain_invalid": chain_bad, "san_mismatch": san_bad,
        "weak_tls": weak, "cookies": cookies_total, "cookies_unflagged": cookies_bad,
        "cdn": dict(cdn.most_common(20)), "servers": dict(srv.most_common(15)),
        "trackers": dict(trackers.most_common(20)),
    }


def run_local(hosts: list[str], workers: int) -> dict:
    results = {}
    total = len(hosts)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(probe_host, h): h for h in hosts}
        for i, fut in enumerate(as_completed(futs), 1):
            h = futs[fut]
            try:
                results[h] = fut.result()
            except Exception as e:  # noqa: BLE001
                results[h] = {"e": type(e).__name__}
            if i % 500 == 0:
                print(f"  web: {i}/{total}", file=sys.stderr, flush=True)
    return dict(sorted(results.items()))


def run_ocitwo(hosts: list[str], workers: int) -> dict:
    if not OCITWO.exists():
        raise SystemExit(f"ocitwo helper not found: {OCITWO}")
    tmp = Path(tempfile.mkdtemp(prefix="webprobe-"))
    hf = tmp / "hosts.txt"
    hf.write_text("\n".join(hosts) + "\n")
    remote = f"/tmp/wp-{uuid.uuid4().hex[:8]}"
    sh = str(OCITWO)
    print(f"[ocitwo] uploading {len(hosts)} hosts + script to {remote}", file=sys.stderr)
    subprocess.run([sh, "exec", f"mkdir -p {remote}"], check=True)
    subprocess.run([sh, "put", str(hf), f"{remote}/hosts.txt"], check=True)
    subprocess.run([sh, "put", str(Path(__file__).resolve()), f"{remote}/webprobe.py"], check=True)
    out_remote = f"{remote}/out.json"
    cmd = (f"python3 {remote}/webprobe.py --host-list {remote}/hosts.txt "
           f"--out {out_remote} --vantage local --workers {workers}")
    print("[ocitwo] running web probe", file=sys.stderr)
    r = subprocess.run([sh, "exec", cmd])
    if r.returncode != 0:
        raise SystemExit(f"ocitwo webprobe failed with exit {r.returncode}")
    local_out = tmp / "out.json"
    subprocess.run([sh, "get", out_remote, str(local_out)], check=True)
    subprocess.run([sh, "exec", f"rm -rf {remote}"], check=False)
    data = json.loads(local_out.read_text())
    data["vantage"] = "ocitwo"
    return data


def main() -> int:
    ap = argparse.ArgumentParser(prog="webprobe")
    ap.add_argument("--host-list")
    ap.add_argument("--out", default=str(PROBES_DIR / "web.json"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=96)
    ap.add_argument("--vantage", choices=("local", "ocitwo"), default="local")
    args = ap.parse_args()
    if args.host_list:
        hosts = [l.strip() for l in Path(args.host_list).read_text().splitlines() if l.strip()]
    else:
        hosts = default_hosts()
    if args.limit:
        hosts = hosts[: args.limit]

    if args.vantage == "ocitwo":
        data = run_ocitwo(hosts, args.workers)
    else:
        results = run_local(hosts, args.workers)
        data = {
            "probe": "web", "schema": 1,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "vantage": "local", "host_count": len(results),
            "summary": summarize(results), "results": results,
        }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    changed = True
    if out.exists():
        try:
            old = json.loads(out.read_text())
            if old.get("results") == data["results"] and old.get("summary") == data["summary"]:
                changed = False
        except Exception:  # noqa: BLE001
            changed = True
    if changed:
        out.write_text(json.dumps(data, separators=(",", ":"), sort_keys=True) + "\n")
        print(f"wrote {out} ({data['host_count']} hosts, vantage {data['vantage']})")
        print("summary:", json.dumps(data["summary"], sort_keys=True)[:1200])
    else:
        print(f"unchanged: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
