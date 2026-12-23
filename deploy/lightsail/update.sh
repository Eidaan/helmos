#!/usr/bin/env bash
# Bring this server to the newest Helmos on GitHub, or leave it exactly as it was.
#   sudo bash update.sh             update now
#   sudo bash update.sh --rollback  go back to the version before, keeping today's data
#   sudo bash update.sh --auto      what cron runs every five minutes: does nothing until there is a new
#                                   version on main and its checks on GitHub have passed
# It builds while the old version keeps running, then stops the app for about a minute: backup, a
# copy of the database, migrations, start. If the new version does not come up, the copy and the old
# version go back in place by themselves. This server only ever asks GitHub; GitHub cannot reach it.
set -euo pipefail

main() {
  source "$(dirname "$0")/lib.sh"
  need_root "$@"
  mkdir -p "$STATE"
  case "${1:-}" in
    --auto) AUTO=1; lock now ;;
    --rollback) lock; rollback; return ;;
    --current) CURRENT=1; lock ;;  # setup.sh: start what is checked out here
    "") lock ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  AUTO="${AUTO:-}"; CURRENT="${CURRENT:-}"
  if [ -s "$STATE/updating" ]; then  # the server went down in the middle of an update
    read -r OLD NEW < "$STATE/updating"; PHASE="the server restarted"; STOPPED=1
    give_up
  fi

  OLD="$(git_ rev-parse HEAD)"
  if [ -n "$CURRENT" ]; then
    NEW="$OLD"
    OLD="$(deployed)"
  else
    git_ fetch -q origin "$BRANCH"
    NEW="$(git_ rev-parse FETCH_HEAD)"
    if [ "$NEW" = "$(deployed)" ] && [ "$NEW" = "$OLD" ]; then
      [ -n "$AUTO" ] || echo "Already on the newest version (${NEW:0:7})."
      return 0
    fi
    if [ -n "$AUTO" ]; then
      [ "$NEW" != "$(cat "$STATE/failed" 2>/dev/null || true)" ] || return 0  # tried, didn't start: wait for the next
      checks_passed || return 0
    fi
  fi
  say "Updating from ${OLD:0:7} to ${NEW:0:7}"
  enough_disk

  # From here on, whatever fails ends the script, and give_up puts everything back.
  for i in api web; do
    ! docker image inspect "helmos-$i:latest" >/dev/null 2>&1 || docker tag "helmos-$i:latest" "helmos-$i:previous"
  done
  trap give_up EXIT
  PHASE="getting the code"
  [ -n "$CURRENT" ] || git_ merge -q --ff-only "$NEW"
  PHASE="building"
  export HELMOS_COMMIT="$NEW"
  # One at a time: the server has 4 GB and is still serving people.
  compose build -q api
  compose build -q web

  local first=""
  compose up -d --no-recreate --wait db
  if is_new_database; then
    first=1
  else
    sql "DROP DATABASE IF EXISTS helmos_before_update WITH (FORCE)"
    PHASE="backing up"
    echo "$OLD $NEW" > "$STATE/updating"; STOPPED=1
    compose stop api worker >/dev/null
    compose up -d --wait db  # with this version's settings
    bash "$HERE/backup.sh" update
    PHASE="copying the database"
    sql "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'helmos'" >/dev/null
    sql "CREATE DATABASE helmos_before_update TEMPLATE helmos OWNER helmos"
  fi
  PHASE="starting"
  start_app
  trap - EXIT; rm -f "$STATE/updating"

  echo "$NEW" > "$STATE/deployed"; [ "$OLD" = "$NEW" ] || echo "$OLD" > "$STATE/previous"
  rm -f "$STATE/failed"
  [ -n "$first" ] || sql "DROP DATABASE IF EXISTS helmos_before_update WITH (FORCE)"
  docker image prune -f >/dev/null || true
  note update "Updated to ${NEW:0:7}" --detail "from=${OLD:0:7}"
  say "Helmos now runs ${NEW:0:7}."
}

git_() { sudo -u "$(stat -c %U "$REPO")" git -C "$REPO" "$@"; }  # as the clone's owner, or git refuses

# The commit that is running. Before the first update by this script: where the last pull came from.
deployed() {
  if [ -s "$STATE/deployed" ]; then cat "$STATE/deployed"
  elif git_ merge-base --is-ancestor ORIG_HEAD HEAD 2>/dev/null; then git_ rev-parse ORIG_HEAD
  else git_ rev-parse HEAD; fi
}

is_new_database() {
  [ -z "$(compose exec -T db psql -U postgres -d helmos -tAc "SELECT to_regclass('public.alembic_version')")" ]
}

enough_disk() {
  local free; free="$(df --output=avail -m /var/lib/docker 2>/dev/null | tail -1)"
  [ "${free:-9999}" -ge "${HELMOS_MIN_FREE_MB:-5000}" ] && return 0
  docker builder prune -f --keep-storage 2GB >/dev/null 2>&1 || true
  free="$(df --output=avail -m /var/lib/docker | tail -1)"
  [ "$free" -ge "${HELMOS_MIN_FREE_MB:-5000}" ] && return 0
  note update "There is a new version, but too little disk space to build it" --level error --detail "free_mb=$free"
  echo "Only $free MB of disk is free; an update needs ${HELMOS_MIN_FREE_MB:-5000}." >&2
  exit 1
}

# Did the CI workflow pass for exactly this commit? Asks GitHub's public API, without any key.
checks_passed() {
  local slug answer
  slug="${HELMOS_GITHUB_REPO:-$(git_ remote get-url origin | sed -E 's#^.*[:/]([^/]+/[^/]+)$#\1#; s#\.git$##')}"
  answer="$(curl -fsSL --max-time 20 -H 'Accept: application/vnd.github+json' \
    "${HELMOS_GITHUB_API:-https://api.github.com}/repos/$slug/actions/workflows/ci.yml/runs?head_sha=$NEW&branch=$BRANCH&event=push&per_page=1")" ||
    { say "GitHub did not answer; trying again later."; return 1; }
  answer="$(python3 -c '
import json, sys
runs = [r for r in json.load(sys.stdin).get("workflow_runs", []) if r["head_sha"] == sys.argv[1]]
print((runs[0]["conclusion"] or "running") if runs else "none")' "$NEW" <<< "$answer")" || return 1
  [ "$answer" = success ] && return 0
  if [ "$(cat "$STATE/waiting" 2>/dev/null || true)" != "$NEW $answer" ]; then  # say it once
    say "New version ${NEW:0:7} is on $BRANCH; its checks: $answer. Not updating to it yet."
    echo "$NEW $answer" > "$STATE/waiting"
  fi
  return 1
}

old_images() {
  for i in api web; do docker image inspect "helmos-$i:previous" >/dev/null 2>&1 && docker tag "helmos-$i:previous" "helmos-$i:latest"; done
  return 0
}

# Something failed: back to exactly what ran before.
give_up() {
  trap - EXIT; set +e
  say "The update to ${NEW:0:7} failed while $PHASE. Going back to ${OLD:0:7}."
  [ "$PHASE" != starting ] || compose logs --no-color --tail 60 api 2>&1 | tail -60
  if [ -n "${STOPPED:-}" ]; then
    compose stop api worker >/dev/null 2>&1
    compose up -d --no-recreate --wait db
  fi
  if [ -n "${STOPPED:-}" ] && has_db helmos_before_update; then
    sql "DROP DATABASE IF EXISTS helmos_failed_update WITH (FORCE)"
    rename_db helmos helmos_failed_update && rename_db helmos_before_update helmos
  fi
  old_images
  [ "$OLD" = "$NEW" ] || git_ reset -q --keep "$OLD"
  local up=yes
  if [ -n "${STOPPED:-}" ]; then
    compose up -d --no-build --remove-orphans
    wait_ready /api/health || up=no
  fi
  echo "$NEW" > "$STATE/failed"; rm -f "$STATE/updating"
  if [ "$up" = yes ]; then
    note update "The update to ${NEW:0:7} failed while $PHASE; ${OLD:0:7} is running again" --level error
    say "${OLD:0:7} is running again, with its data as it was."
  else
    note update "The update to ${NEW:0:7} failed, and ${OLD:0:7} did not start again" --level error
    say "${OLD:0:7} did NOT start again. See: sudo docker compose -f $HERE/compose.yml logs --tail 100 api"
  fi
  exit 1
}

rollback() {
  local to now; to="$(cat "$STATE/previous" 2>/dev/null || true)"; now="$(git_ rev-parse HEAD)"
  if [ -z "$to" ] || ! docker image inspect helmos-api:previous >/dev/null 2>&1; then
    echo "The version before is no longer here." >&2; exit 1
  fi
  if ! docker run --rm helmos-api:previous helmos backup --help >/dev/null 2>&1; then
    echo "The version before cannot read today's data. Use restore.sh with the backup from before the update." >&2; exit 1
  fi
  bash "$HERE/backup.sh" update
  old_images
  git_ reset -q --keep "$to"
  start_app || { echo "It does not answer yet. See the logs of the api container." >&2; exit 1; }
  echo "$to" > "$STATE/deployed"; echo "$now" > "$STATE/failed"; rm -f "$STATE/previous"
  note update "Went back to ${to:0:7} by hand" --level warning
  say "Helmos runs ${to:0:7} again, with today's data. ${now:0:7} will not be installed by itself."
}

main "$@"
exit
