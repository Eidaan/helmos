#!/usr/bin/env bash
# Bring back a Helmos backup, or prove that one can be brought back.
#   sudo bash restore.sh --test [FILE]      restore into a spare database, check the books, throw it away
#   sudo bash restore.sh --replace [FILE]   put it in place of the live data (asks first)
#   sudo bash restore.sh --undo             take the last --replace back
# FILE is a name from "backup.sh --list"; left out, the newest. A file that is only in the bucket is
# fetched. On a new server: run setup.sh, put the recovery key in with --key, then --replace.
#   sudo bash restore.sh --key              ask for the recovery key of another server's backups
set -euo pipefail
source "$(dirname "$0")/lib.sh"
need_root "$@"
KEYS=""; FETCHED=""
trap 'rm -f $KEYS $FETCHED' EXIT

find_file() {
  local want="${1:-}"
  if [ -z "$want" ]; then
    want="$(find "$BACKUPS" -maxdepth 1 -name '*.hbk' -printf '%f\n' 2>/dev/null | sort | tail -1)"
    if [ -n "$(get_env HELMOS_BACKUP_S3_BUCKET)" ] && { [ -z "$want" ] || [ -n "${FROM_BUCKET:-}" ]; }; then
      want="$(helmos backup list | tail -1)"
    fi
  fi
  [ -n "$want" ] || { echo "There is no backup yet." >&2; exit 1; }
  if [ -z "${FROM_BUCKET:-}" ] && [ -f "$want" ]; then FILE="$want"
  elif [ -z "${FROM_BUCKET:-}" ] && [ -f "$BACKUPS/$want" ]; then FILE="$BACKUPS/$want"
  else
    mkdir -p "$BACKUPS"; FETCHED="$(mktemp "$BACKUPS/.part-XXXXXX")"
    helmos backup download "$(basename "$want")" > "$FETCHED"
    FILE="$FETCHED"
  fi
  NAME="$(basename "$want")"
}

# Restore FILE into database $1 and check it with the keys that are inside the backup.
into() {
  local db="$1" info pw
  info="$(helmos backup verify < "$FILE")"  # the whole file is read and checked before anything is written
  KEYS="$(mktemp)"; chmod 600 "$KEYS"; helmos backup keys < "$FILE" > "$KEYS"
  sql "DROP DATABASE IF EXISTS $db WITH (FORCE)"
  sql "CREATE DATABASE $db OWNER helmos"
  helmos backup open < "$FILE" | compose exec -T db pg_restore -U postgres --exit-on-error -d "$db"
  pw="$(get_env HELMOS_DB_PASSWORD)"
  (
    set -a; HELMOS_DATA_KEY=""; source "$KEYS"; HELMOS_DATABASE_URL="postgresql+psycopg://helmos:$pw@db:5432/$db"; set +a
    with=(compose run --rm --no-deps -T -e HELMOS_DATABASE_URL -e HELMOS_SECRET_KEY -e HELMOS_DATA_KEY tools)
    # First as it was backed up, then brought to this version if the backup is older.
    "${with[@]}" check --backup "$info" || { "${with[@]}" migrate && "${with[@]}" check --backup "$info"; }
  )
}

swap() {  # live -> $2, $1 -> live
  compose stop api worker web >/dev/null
  rename_db helmos "$2"
  rename_db "$1" helmos
}

start() {
  start_app || { echo "Helmos does not answer yet. See: sudo docker compose -f $HERE/compose.yml logs --tail 100 api" >&2; exit 1; }
}

case "${1:-}" in
  --test)
    lock; find_file "${2:-}"
    say "Testing $NAME"
    if into helmos_restore_test; then
      sql "DROP DATABASE IF EXISTS helmos_restore_test WITH (FORCE)"
      note restore "A test restore worked" --detail "backup=$NAME"
      say "This backup can be restored: $NAME"
    else
      sql "DROP DATABASE IF EXISTS helmos_restore_test WITH (FORCE)" || true
      note restore "A test restore failed" --level error --detail "backup=$NAME"
      say "This backup could NOT be restored: $NAME"; exit 1
    fi ;;
  --replace)
    lock; find_file "${2:-}"
    if [ "${HELMOS_YES:-}" != 1 ]; then
      echo "This puts $NAME in place of everything Helmos holds now. The present data is kept beside it, for --undo."
      read -rp "Type RESTORE to go on: " answer
      [ "$answer" = RESTORE ] || { echo "Nothing was changed."; exit 1; }
    fi
    into helmos_restored || { echo "This backup did not pass its checks. Nothing was changed." >&2; exit 1; }
    sql "DROP DATABASE IF EXISTS helmos_before_restore WITH (FORCE)"
    swap helmos_restored helmos_before_restore
    cp "$ENV_FILE" "$ENV_FILE.before-restore"
    while IFS='=' read -r k v; do set_env "$k" "$v"; done < "$KEYS"
    start
    note restore "A backup was put in place of the live data" --detail "backup=$NAME"
    say "Helmos now holds $NAME. To go back: sudo bash $HERE/restore.sh --undo" ;;
  --undo)
    lock
    has_db helmos_before_restore || { echo "There is nothing to take back." >&2; exit 1; }
    sql "DROP DATABASE IF EXISTS helmos_undone WITH (FORCE)"
    swap helmos_before_restore helmos_undone
    [ ! -f "$ENV_FILE.before-restore" ] || mv "$ENV_FILE.before-restore" "$ENV_FILE"
    start
    say "Helmos holds the data from before the restore again." ;;
  --key)
    read -rsp "Recovery key (not shown): " key; echo
    set_env HELMOS_BACKUP_KEY "${key// /}"
    find_file; helmos backup verify < "$FILE" ;;
  *) sed -n '2,10p' "$0"; exit 2 ;;
esac
