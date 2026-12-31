#!/usr/bin/env bash
# Daily rebuild of the bank.in Birth & Death Registry (data + site push).
# Called at the end of ../bank-in-domains/scripts/zo_refresh.sh, after the
# bank-in-domains probe ledger has been refreshed and pushed.
set -uo pipefail

ROOT="/home/workspace/Projects/bank-registry"
BANKIN="/home/workspace/Projects/bank-in-domains"
LOG="/tmp/bank-registry-refresh.log"

log() { echo "[$(date -u '+%Y-%m-%d %H:%M:%S UTC')] $*"; }

cd "$ROOT" || { echo "cannot cd $ROOT"; exit 1; }

# Serialize git writes with the long-running fact batch job (which holds the
# same lock only during apply/rebuild/commit/push, not during agent runs).
mkdir -p "$ROOT/cache"
exec 9>"$ROOT/cache/.git-pipeline.lock"
flock 9

log "=== bank-registry refresh ==="

if [ -n "${CC_ORG_GH_TOKEN:-}" ]; then
  git remote set-url origin "https://oauth2:${CC_ORG_GH_TOKEN}@github.com/CCAgentOrg/bank-registry.git"
fi
git fetch origin main -q && git reset --hard origin/main -q || log "WARNING: fetch/reset failed"

# 1. upstream WHOIS / live-DNS snapshots (captn3m0/bank.in)
python3 scripts/fetch_upstream.py || log "WARNING: fetch_upstream failed"

# 2. first-seen lifecycle from bank-in-domains git history
python3 scripts/extract_history.py --bankin "$BANKIN" || log "WARNING: extract_history failed"

# 3. re-check suspect deaths (NXDOMAIN → dead)
python3 scripts/recheck_deaths.py || log "WARNING: recheck_deaths failed"

# 3b. active-bank master inputs (RBI List of Banks in India)
python3 scripts/fetch_rbi_banklist.py || log "WARNING: fetch_rbi_banklist failed"

# 4. rebuild datasets + reports
python3 scripts/build.py || { log "FATAL: build failed"; exit 1; }
python3 scripts/reports.py || log "WARNING: reports failed"
python3 scripts/build_master.py || log "WARNING: build_master failed"
if [ -f cache/IFSC.csv ]; then
  python3 scripts/build_ifsc_states.py || log "WARNING: build_ifsc_states failed"
else
  log "ifsc states: cache/IFSC.csv missing — keeping committed data/ifsc_states.json"
fi
python3 scripts/build_exports.py || log "WARNING: build_exports failed"
python3 scripts/changes.py || log "WARNING: changes failed"
python3 scripts/alerts.py || log "WARNING: alerts failed"
python3 scripts/build_incidents.py || log "WARNING: build_incidents failed"
python3 scripts/fact_ops.py source-check --limit 25 --timeout 15 || log "WARNING: fact source-check failed"
python3 scripts/build_bank_facts.py || log "WARNING: build_bank_facts failed"
python3 scripts/build_kundli.py || log "WARNING: build_kundli failed"
python3 scripts/build_lookup.py || log "WARNING: build_lookup failed"
python3 scripts/build_quality.py || log "WARNING: build_quality failed"
python3 scripts/build_intel_blog.py || log "WARNING: build_intel_blog failed"
python3 scripts/build_monthly.py || log "WARNING: build_monthly failed"
python3 scripts/build_hosts.py || log "WARNING: build_hosts failed"
python3 scripts/build_docs.py || log "WARNING: build_docs failed"
python3 scripts/build_home.py || log "WARNING: build_home failed"
python3 scripts/build_llms.py || log "WARNING: build_llms failed"
python3 scripts/check_catalog.py || { log "FATAL: catalog check failed"; exit 1; }

# 5. commit + push if anything changed
TRACKED="data/ master/ bank/ monthly/ intel/ hosts/ docs/ index.html explore.html 404.html llms.txt llms-full.txt sitemap.xml quality.html"
if git diff --quiet -- $TRACKED && [ -z "$(git status --porcelain -- $TRACKED)" ]; then
  log "no data changes"
else
  git add $TRACKED
  git -c user.name="Zo bot" -c user.email="cashlessconsumer@zo.computer" \
      commit -q -m "chore: refresh registry ($(date -u +%F))" || log "WARNING: commit failed"
  git push origin main 2>&1 | tail -1 || log "WARNING: push failed"
  log "pushed"
fi

log "=== done ==="
