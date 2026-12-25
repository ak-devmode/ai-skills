#!/usr/bin/env bash
# footprint-follow.sh — make a footprint's production run what Kalpa production now runs, for the
# repos a promotion moved. ship.toml names it as `[after.main] script`, through a wrapper that
# fixes the footprint: ship.py calls `<script> <repo>...` once main is proven.
#
# Approach: turn repo names into footprint service names (wellmed-<x> -> <x>, fe stays fe), drop the
# repos a footprint does not run, dispatch wellmed-infrastructure's footprint-deploy workflow for
# exactly those, find OUR run by a time floor plus the login that dispatched it, and wait for its
# conclusion. The workflow proves the hosts itself, so no AWS login is needed here and nothing
# expires mid-run. Safe to repeat: a part already live on its target is left running.
#
# Usage: footprint-follow.sh --footprint NAME [--infra OWNER/REPO] [--skip REPO,...] [--dry-run] REPO...
# Exit:  0 deployed, or nothing to deploy · 1 failed · 2 usage
set -euo pipefail
FP=""; INFRA=kalpa-health/wellmed-infrastructure; SKIP=""; DRY=false; REPOS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --footprint) FP="${2:?}"; shift 2 ;;
    --infra) INFRA="${2:?}"; shift 2 ;;
    --skip) SKIP="${2:?}"; shift 2 ;;
    --dry-run) DRY=true; shift ;;
    -*) sed -n '12,13p' "$0" >&2; exit 2 ;;
    *) REPOS+=("$1"); shift ;;
  esac
done
[ -n "$FP" ] && [ ${#REPOS[@]} -gt 0 ] || { sed -n '12,13p' "$0" >&2; exit 2; }
export GH_PAGER=cat
services=""
for r in "${REPOS[@]}"; do
  case ",$SKIP," in *",$r,"*) echo "$r: not on $FP, skipped"; continue ;; esac
  services="$services,${r#wellmed-}"
done
services="${services#,}"
[ -n "$services" ] || { echo "nothing for $FP"; exit 0; }
echo "footprint-deploy $FP production services=$services"
if $DRY; then exit 0; fi
since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
me=$(gh api user --jq .login)
gh workflow run footprint-deploy.yml -R "$INFRA" -f footprint="$FP" -f env=production -f services="$services" >&2
id=""
for _ in $(seq 1 "${FOLLOW_TRIES:-30}"); do
  id=$(gh run list -R "$INFRA" --workflow footprint-deploy.yml --event workflow_dispatch --user "$me" \
    --created ">=$since" --limit 1 --json databaseId --jq '.[0].databaseId // empty')
  [ -n "$id" ] && break
  sleep "${FOLLOW_SLEEP:-3}"
done
[ -n "$id" ] || { echo "footprint-deploy was dispatched but its run never appeared" >&2; exit 1; }
gh run watch "$id" -R "$INFRA" --interval 20 >/dev/null 2>&1 || true   # judged by the conclusion below
c=$(gh run view "$id" -R "$INFRA" --json conclusion --jq .conclusion)
[ "$c" = success ] || { echo "footprint-deploy $FP run $id: ${c:-not finished}" >&2; exit 1; }
echo "footprint-deploy $FP run $id: success"
