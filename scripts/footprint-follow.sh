#!/usr/bin/env bash
# footprint-follow.sh — make a footprint's production run what Kalpa production now runs, for the
# repos a promotion moved. ship.toml names it as `[after.main] script`, through a wrapper that
# fixes the footprint: ship.py calls `<script> <repo>...` once main is proven.
#
# Approach: turn repo names into footprint service names (wellmed-<x> -> <x>, fe stays fe), drop the
# repos a footprint does not run, dispatch wellmed-infrastructure's footprint-deploy workflow for
# exactly those, follow the run whose URL the dispatch returned, and wait for its conclusion. The workflow proves the hosts itself, so no AWS login is needed here and nothing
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
# gh prints the created run's URL: that id is ours. A listing could hand back someone else's run.
url=$(gh workflow run footprint-deploy.yml -R "$INFRA" -f footprint="$FP" -f env=production -f services="$services")
id=$(printf '%s\n' "$url" | sed -nE 's#^https://[^ ]*/actions/runs/([0-9]+)$#\1#p')
[[ "$id" =~ ^[0-9]+$ ]] || { echo "footprint-deploy was dispatched but gh named no single run: ${url:-no output}" >&2; exit 1; }
echo "footprint-deploy $FP run $id"
lost=0   # reads in a row that failed; the caller bounds the whole wait
while :; do
  s=$(gh run view "$id" -R "$INFRA" --json status,conclusion --jq '"\(.status) \(.conclusion)"') || s=""
  case "$s" in
    completed\ *) break ;;
    "") lost=$((lost + 1)); [ "$lost" -lt 20 ] || { echo "footprint-deploy $FP run $id: unreadable, outcome unknown" >&2; exit 1; } ;;
    *) lost=0 ;;
  esac
  sleep "${FOLLOW_SLEEP:-30}"
done
[ "$s" = "completed success" ] || { echo "footprint-deploy $FP run $id: ${s#completed }" >&2; exit 1; }
echo "footprint-deploy $FP run $id: success"
