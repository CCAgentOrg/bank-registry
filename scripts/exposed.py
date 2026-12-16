#!/usr/bin/env python3
"""Read-only exposed-files check across the .bank.in web estate.

Folds in the path checks from bankin-scorecard's rubric (git config, env,
phpinfo, cpanel, admin) and adds a few common ones (server-status, DS_Store,
backup/sql, directory listing markers). One HEAD or GET per path; no auth, no
payloads, no downloads beyond the first 20 KB needed for a marker.

Usage:
    exposed.py [--host-list FILE] [--out data/probes/exposed.json]
               [--limit N] [--workers N] [--vantage local|ocitwo]

Output: {probe, schema, generated_at, vantage, host_count, summary, results}
  results: only hosts with at least one positive response, keyed by host:
    {path: {"s": status_code, "m": marker_matched}}
  summary: counts per path (tested / any 2xx-3xx / marker match) + hits
           (host + path + status) — aggregate evidence, no page content.
"""
import argparse
import concurrent.futures
import json
import re
import subprocess
import sys
import tempfile
import uuid
import warnings
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
PROBES_DIR = DATA / "probes"
OCITWO = Path("/home/workspace/Skills/ocitwo-access/scripts/ocitwo.sh")
UA = "bankprobe-exposed/1.0 (bank-registry; read-only)"

warnings.filterwarnings("ignore")

PATHS = (
    ("/.git/config", re.compile(r"\[core\]", re.I)),
    ("/.env", re.compile(r"^\s*[A-Z_][A-Z0-9_]*\s*=", re.M)),
    ("/phpinfo.php", re.compile(r"phpinfo\s*\(", re.I)),
    ("/server-status", re.compile(r"Apache Server Status", re.I)),
    ("/.DS_Store", re.compile(r"Bud1")),
    ("/backup.zip", None),
    ("/db.sql", None),
    ("/cpanel", None),
    ("/admin", None),
)


def default_hosts() -> list[str]:
    hosts = json.loads((DATA / "hosts.json").read_text())
    webp = PROBES_DIR / "web.json"
    if webp.exists():
        try:
            web = json.loads(webp.read_text()).get("results", {})
            hs = sorted(h for h, r in web.items() if r and r.get("s") is not None)
            if hs:
                return hs
        except Exception:  # noqa: BLE001
            pass
    return sorted({h["d"] for h in hosts if h.get("s") == "a"})


def probe_host(host: str) -> dict:
    import requests  # noqa: PLC0415
    out = {}
    for path, marker in PATHS:
        url = f"https://{host}{path}"
        try:
            r = requests.get(url, timeout=(4, 8), verify=False, allow_redirects=False,
                             headers={"User-Agent": UA}, stream=True)
            code = r.status_code
            m = False
            if marker is not None and code == 200:
                body = r.raw.read(20000, decode_content=True).decode("utf-8", "replace")
                m = bool(marker.search(body))
            r.close()
            if code in (200, 301, 302, 403):
                out[path] = {"s": code, "m": m}
        except Exception:  # noqa: BLE001
            pass
    return out


def run_local(hosts: list[str], workers: int) -> dict:
    results = {}
    total = len(hosts)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(probe_host, h): h for h in hosts}
        for i, fut in enumerate(as_completed(futs), 1):
            h = futs[fut]
            try:
                r = fut.result()
            except Exception:  # noqa: BLE001
                r = {}
            if r:
                results[h] = r
            if i % 500 == 0:
                print(f"  exposed: {i}/{total}", file=sys.stderr, flush=True)
    return dict(sorted(results.items()))


def summarize(results: dict, host_count: int) -> dict:
    tested = defaultdict(int)
    hits = []
    per_path_any = Counter()
    per_path_marker = Counter()
    for host, rec in results.items():
        for path, v in rec.items():
            tested[path] += 1
            code = v.get("s")
            if code in (200, 301, 302):
                per_path_any[path] += 1
                if v.get("m"):
                    per_path_marker[path] += 1
            if v.get("m") or (code == 200 and path in ("/backup.zip", "/db.sql", "/.DS_Store")):
                hits.append({"d": host, "p": path, "s": code, "m": bool(v.get("m"))})
    return {
        "hosts_probed": host_count,
        "hosts_with_response": len(results),
        "paths": {p: per_path_any.get(p, 0) for p, _ in PATHS},
        "marker_hits": {p: per_path_marker.get(p, 0) for p, _ in PATHS},
        "hits_total": len(hits),
        "hits": hits[:200],
    }


def run_ocitwo(hosts: list[str], workers: int) -> dict:
    if not OCITWO.exists():
        raise SystemExit(f"ocitwo helper not found: {OCITWO}")
    tmp = Path(tempfile.mkdtemp(prefix="exposed-"))
    hf = tmp / "hosts.txt"
    hf.write_text("\n".join(hosts) + "\n")
    remote = f"/tmp/exp-{uuid.uuid4().hex[:8]}"
    sh = str(OCITWO)
    print(f"[ocitwo] uploading {len(hosts)} hosts + script to {remote}", file=sys.stderr)
    subprocess.run([sh, "exec", f"mkdir -p {remote}"], check=True)
    subprocess.run([sh, "put", str(hf), f"{remote}/hosts.txt"], check=True)
    subprocess.run([sh, "put", str(Path(__file__).resolve()), f"{remote}/exposed.py"], check=True)
    out_remote = f"{remote}/out.json"
    cmd = (f"python3 {remote}/exposed.py --host-list {remote}/hosts.txt "
           f"--out {out_remote} --vantage local --workers {workers}")
    r = subprocess.run([sh, "exec", cmd])
    if r.returncode != 0:
        raise SystemExit(f"ocitwo exposed failed with exit {r.returncode}")
    local_out = tmp / "out.json"
    subprocess.run([sh, "get", out_remote, str(local_out)], check=True)
    subprocess.run([sh, "exec", f"rm -rf {remote}"], check=False)
    data = json.loads(local_out.read_text())
    data["vantage"] = "ocitwo"
    return data


def main() -> int:
    ap = argparse.ArgumentParser(prog="exposed")
    ap.add_argument("--host-list")
    ap.add_argument("--out", default=str(PROBES_DIR / "exposed.json"))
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
            "probe": "exposed", "schema": 1,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "vantage": "local", "host_count": len(hosts),
            "summary": summarize(results, len(hosts)), "results": results,
        }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, separators=(",", ":"), sort_keys=True) + "\n")
    print(f"wrote {out} ({data['host_count']} hosts, hits {data['summary']['hits_total']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
