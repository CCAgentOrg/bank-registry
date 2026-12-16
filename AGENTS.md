# bank-registry

Static GitHub Pages site: **https://ccagentorg.github.io/bank-registry/** (repo `CCAgentOrg/bank-registry`, branch `main`, Pages root).

Birth & death census of India's `.bank.in` namespace. Data snapshot 2026-12-15: 18,054 hosts, 1,606 apex banks.

## Layout

- `index.html` — shell with tabs (Census, Timeline, Death registry, Trivia)
- `assets/style.css`, `assets/app.js` — no-dependency frontend; fetches JSON at load
- `data/hosts.json`, `data/banks.json`, `data/stats.json` — built artifacts (committed)
- `data/ifsc_dir.json` — IFSC bank directory (code → name/type/sample/branches), from razorpay/ifsc v2.0.62; `data/ifsc_map.json` — apex → IFSC bank code map (threshold 0.7 on registrant-name match, 1,055/1,606 mapped)
- `scripts/fetch_ifsc.py` — downloads razorpay/ifsc release assets (`cache/`), resolves 1,389 bank names via ifsc.razorpay.com, writes `data/ifsc_dir.json`
- `scripts/map_ifsc.py` — WHOIS registrant → IFSC bank matching → `data/ifsc_map.json`, review list in `cache/ifsc_review.json`
- `data/upstream/` — raw captn3m0/bank.in files (domains.csv, hostnames.txt, hostnames-live.txt, domains.txt)
- `data/ifsc_dir.json` — IFSC bank directory: code → {name, type, sample, branches} (from razorpay/ifsc v2.0.62 + ifsc.razorpay.com name lookup)
- `data/ifsc_map.json` — apex → IFSC identity {code, name, type, branches, sample, score}, 1,055 of 1,606 apexes matched
- `scripts/fetch_ifsc.py` — downloads razorpay/ifsc release, resolves bank names via API → `data/ifsc_dir.json` (cache in `cache/`)
- `scripts/map_ifsc.py` — matches apex registrant names to IFSC bank names (weighted token score, threshold 0.7) → `data/ifsc_map.json`; review list → `cache/ifsc_review.json`
- `scripts/build.py` — builds the three JSON artifacts from the upstream files + bank-in-domains master CSV + cache/
- `cache/` — regenerated intermediates (gitignored): `lifecycle.json` (first-seen per host from bank-in-domains git history), `dead_verify.json` (2026-12-15 recheck of suspect deaths)

## Rebuild

```bash
python3 scripts/fetch_ifsc.py   # optional: refresh IFSC directory (network, ~2 min)
python3 scripts/map_ifsc.py     # re-match apexes → IFSC identity
python3 scripts/build.py        # needs ../bank-in-domains/data/bank_domains_status.csv
```

Then refresh upstream files from captn3m0/bank.in (`data/domains.csv`, `data/hostnames.txt`, `data/hostnames-live.txt`) and rerun. Update `SNAPSHOT` in `scripts/build.py` and the footer date in `index.html`.

## Conventions

- Status codes: `a` alive, `s` silent, `d` dead (see README definitions).
- Host flags bitmask `fl`: 1 our probe DNS, 2 upstream live, 4 our HTTPS, 8 verified dead, 16 in our ledger.
- Frontend keys are abbreviated for size: host `{d,a,s,f,t,c,fl}`, bank `{d,reg,del,sig,created,first,ourfirst,h,a,dl,s,ht,nsc,inz,regr,ic,ifn,ift,ifb,ifs}` (`ic` IFSC bank code, `ifn` IFSC bank name, `ift` type, `ifb` branch count, `ifs` sample IFSC).
- IFSC search: a query matching `^[a-z]{4}0[a-z0-9]{6}$` is reduced to its 4-letter bank prefix and matched against `ic`/`ifn`/domain/registrant/hosts.
- Preview locally: `python3 -m http.server 8127` from project root.
