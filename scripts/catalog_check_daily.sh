#!/bin/bash
# Daily catalog drift check on the Mac mini (#313).
#
# CI cannot read the private MCheli/homelab-k8s repo, so it only runs the URL half of
# `make catalog-check`. This script runs the other half every morning from the
# LaunchAgent com.markcheli.personalwebsite-catalog-check (scripts/launchd/):
#
#   1. git pull --ff-only in ~/repos/homelab-k8s and ~/repos/PersonalWebsite
#   2. scripts/check_catalog.py --require-inventory --no-urls, as it is on origin/main,
#      against the homelab-k8s checkout
#   3. one ntfy push (topic homelab, priority 3) when the check finds drift, or when it
#      cannot run at all (a silent broken check would look like "no drift"); nothing
#      on success
#
# The PersonalWebsite checkout is Mark's working copy and may sit on another branch.
# The script never switches branches: it pulls only when the checkout is on main, and
# always checks the catalog and check_catalog.py exported from origin/main (after a
# fetch), so a stale feature branch can't hide or invent drift.
#
# The ntfy token is read with ~/.local/bin/agent-op only when a push is due and handed
# to /usr/bin/curl through a mode-600 header file (never argv, never logged), the same
# way dotfiles/bin/claude-health does it.
#
# Usage: scripts/catalog_check_daily.sh                         # what the LaunchAgent runs
#        CATALOG_CHECK_NO_PUSH=1 scripts/catalog_check_daily.sh # run and log, never push
set -uo pipefail

export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

SITE_DIR="${SITE_DIR:-$HOME/repos/PersonalWebsite}"
K8S_DIR="${HOMELAB_K8S_DIR:-$HOME/repos/homelab-k8s}"
AGENT_OP="$HOME/.local/bin/agent-op"
NTFY_TOKEN_REF="op://Agents/ntfy alerts publish token/credential"
NTFY_URLS=("http://192.168.1.179:30105/" "https://ntfy.markcheli.com/")
NTFY_TOPIC="homelab"
LOG_HINT="~/Library/Logs/personalwebsite-catalog-check.log"
TMP_DIR="$(mktemp -d -t catalog-check)"
trap 'rm -rf "$TMP_DIR"' EXIT

log() { printf '%s %s\n' "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$*"; }

push() {
  local title="$1" message="$2"
  if [[ -n "${CATALOG_CHECK_NO_PUSH:-}" ]]; then
    log "PUSH skipped (CATALOG_CHECK_NO_PUSH): $title"
    return 0
  fi
  local hdr="$TMP_DIR/hdr" body="$TMP_DIR/body" token url
  (umask 077 && : >"$hdr")
  token="$("$AGENT_OP" read "$NTFY_TOKEN_REF" 2>/dev/null)" || token=""
  if [[ -z "$token" ]]; then
    log "PUSH FAILED: could not read the ntfy token with agent-op"
    return 1
  fi
  printf 'Authorization: Bearer %s\n' "$token" >"$hdr"
  unset token
  /usr/bin/python3 -I -c 'import json, sys
print(json.dumps({"topic": sys.argv[1], "priority": 3, "tags": ["card_index_dividers", "mac-mini"],
                  "title": sys.argv[2], "message": sys.argv[3]}))' \
    "$NTFY_TOPIC" "$title" "$message" >"$body"
  for url in "${NTFY_URLS[@]}"; do
    if /usr/bin/curl -fsS -o /dev/null --max-time 15 -H "@$hdr" -H "Content-Type: application/json" \
      --data-binary "@$body" "$url" 2>>"$TMP_DIR/curl.err"; then
      log "PUSH sent via $url: $title"
      return 0
    fi
  done
  log "PUSH FAILED: $(tail -n 2 "$TMP_DIR/curl.err" | tr '\n' ' ')"
  return 1
}

fail_to_run() {
  log "ERROR: $1"
  push "markcheli.com catalog check could not run" \
    "The daily catalog check on the Mac mini could not run: $1. Log: $LOG_HINT"
  exit 2
}

log "catalog check start"

# 1. homelab-k8s is the inventory: a failed pull would mean checking a stale one.
git -C "$K8S_DIR" pull --ff-only --quiet >"$TMP_DIR/k8s-pull" 2>&1 ||
  fail_to_run "git pull --ff-only in $K8S_DIR failed ($(tail -n 1 "$TMP_DIR/k8s-pull"))"
log "homelab-k8s at $(git -C "$K8S_DIR" rev-parse --short HEAD)"

# 2. PersonalWebsite: pull when on main, never switch branches; check origin/main either way.
branch="$(git -C "$SITE_DIR" symbolic-ref --quiet --short HEAD 2>/dev/null || echo detached)"
if [[ "$branch" == "main" ]]; then
  git -C "$SITE_DIR" pull --ff-only --quiet >"$TMP_DIR/site-pull" 2>&1 ||
    log "WARN: git pull --ff-only in $SITE_DIR failed ($(tail -n 1 "$TMP_DIR/site-pull")); checking origin/main"
else
  log "PersonalWebsite checkout is on '$branch', not main: not pulling it, checking origin/main"
fi
git -C "$SITE_DIR" fetch --quiet origin main >"$TMP_DIR/site-fetch" 2>&1 ||
  fail_to_run "git fetch origin main in $SITE_DIR failed ($(tail -n 1 "$TMP_DIR/site-fetch"))"
mkdir -p "$TMP_DIR/site"
git -C "$SITE_DIR" archive origin/main scripts/check_catalog.py content | tar -x -C "$TMP_DIR/site" ||
  fail_to_run "could not export scripts/check_catalog.py and content/ from origin/main"
log "PersonalWebsite origin/main at $(git -C "$SITE_DIR" rev-parse --short origin/main)"

# 3. The inventory half of `make catalog-check` (CI runs the URL half). PyYAML is its only dependency.
uv run --quiet --no-project --with pyyaml python "$TMP_DIR/site/scripts/check_catalog.py" \
  --require-inventory --no-urls --k8s "$K8S_DIR" >"$TMP_DIR/out" 2>&1
rc=$?
cat "$TMP_DIR/out"
log "check_catalog.py exit $rc"

case "$rc" in
  0) log "no drift" ;;
  1)
    summary="$(grep -v '^ *$' "$TMP_DIR/out" | tail -n 12)"
    push "markcheli.com catalog drift" "content/services.json no longer matches what Argo CD deploys from homelab-k8s:
$summary
Fix: PersonalWebsite docs/CONTRIBUTING-FEATURES.md section 4, \"Sync the homelab catalog\"."
    ;;
  *) fail_to_run "check_catalog.py exited $rc ($(tail -n 1 "$TMP_DIR/out"))" ;;
esac
exit "$rc"
