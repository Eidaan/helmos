# shellcheck shell=bash
# Shared by setup.sh, update.sh, backup.sh and restore.sh. Not run by itself.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
ENV_FILE="$HERE/.env"
BACKUPS="${HELMOS_BACKUP_DIR:-/var/backups/helmos}"
STATE="${HELMOS_STATE_DIR:-/var/lib/helmos}"
BRANCH="${HELMOS_BRANCH:-main}"

need_root() {
  if [ "$(id -u)" -ne 0 ]; then echo "Run it with sudo: sudo bash $0 $*" >&2; exit 1; fi
}
say() { echo "$(date -u +%FT%TZ) $*"; }

# One script at a time: a backup must not meet an update half way. "now" gives up at once.
lock() {
  [ -n "${HELMOS_LOCKED:-}" ] && return 0
  exec 9>/run/helmos.lock
  if [ "${1:-}" = now ]; then flock -n 9 || exit 0
  else flock -w 1800 9 || { echo "Another Helmos script has been running for 30 minutes." >&2; exit 1; }; fi
  export HELMOS_LOCKED=1
}

compose() { docker compose -f "$HERE/compose.yml" --env-file "$ENV_FILE" "$@"; }
# A helmos command in a container of its own, so it also works while the app is stopped.
helmos() { compose run --rm --no-deps -T tools "$@"; }
sql() { compose exec -T db psql -q -v ON_ERROR_STOP=1 -U postgres -d postgres -tAc "$1"; }
has_db() { [ "$(sql "SELECT 1 FROM pg_database WHERE datname = '$1'")" = 1 ]; }
# Rename a database: nobody may be connected to it.
rename_db() {
  sql "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$1'" >/dev/null
  sql "ALTER DATABASE $1 RENAME TO $2"
}

get_env() { sed -n "s/^$1=//p" "$ENV_FILE" | tail -1; }
set_env() {  # through awk's environment, so any character in the value is safe
  local tmp; tmp="$(mktemp "$ENV_FILE.XXXXXX")"
  K="$1" V="$2" awk 'BEGIN{k=ENVIRON["K"];v=ENVIRON["V"]} index($0,k"=")==1{if(!d)print k"="v;d=1;next} {print} END{if(!d)print k"="v}' "$ENV_FILE" > "$tmp"
  chmod 600 "$tmp"; mv "$tmp" "$ENV_FILE"
}

# Tell the app's own log, and the alert address when it is a problem. Never stops the caller.
note() { helmos note "$@" </dev/null >/dev/null 2>&1 || say "could not record: $2"; }

# Start everything from the images that are here. The API first, because it migrates the database.
start_app() {
  compose up -d --no-build db api web caddy
  wait_ready /api/ready "${HELMOS_READY_S:-600}"
  compose up -d --no-build --remove-orphans
}

# Wait until the app itself says it is ready: right version, database reachable, migrations done.
wait_ready() {
  local path="${1:-/api/ready}" until=$((SECONDS + ${2:-300}))
  while [ $SECONDS -lt $until ]; do
    if compose exec -T api python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000$path', timeout=5)" >/dev/null 2>&1 &&
       compose exec -T web node -e "fetch('http://127.0.0.1:3000/login').then(r=>process.exit(r.ok?0:1),()=>process.exit(1))" >/dev/null 2>&1; then
      return 0
    fi
    sleep 3
  done
  return 1
}
