#!/usr/bin/env bash
# Back up Helmos, encrypted, to this server and to an S3 bucket when one is set.
#   sudo bash backup.sh                      make a backup now
#   sudo bash backup.sh --connect-s3         ask for a bucket and its access key, then try it
#   sudo bash backup.sh --show-recovery-key  the key that opens the backups: keep it off this server
#   sudo bash backup.sh --list               what there is
# Cron runs it every night, and update.sh before every update.
set -euo pipefail
source "$(dirname "$0")/lib.sh"
need_root "$@"
KEEP_DAYS="${HELMOS_BACKUP_KEEP_DAYS:-14}"
STEP="starting"; TMP=""

failed() {
  trap - EXIT; set +e
  [ -z "$TMP" ] || rm -f "$TMP"
  say "The backup failed while $STEP."
  note backup "The backup failed while $STEP" --level error --detail "server_log=/var/log/helmos.log"
  exit 1
}

upload() {
  STEP="sending it to the bucket"
  local size sum try
  size="$(stat -c %s "$1")"; sum="$(sha256sum "$1" | cut -d' ' -f1)"
  for try in 1 2 3; do  # a bucket is busy now and then; one bad moment is no reason for an alert
    [ "$try" = 1 ] || sleep "${HELMOS_UPLOAD_PAUSE_S:-30}"
    helmos backup upload "$(basename "$1")" --size "$size" --sha256 "$sum" < "$1" && return 0
  done
  return 1
}

make() {
  local kind="$1" before name
  trap failed EXIT  # whatever goes wrong from here on ends the script, and that is told
  umask 077
  mkdir -p "$BACKUPS"; chmod 700 "$BACKUPS"
  # Left behind by a backup that was cut off, for example by a restart.
  find "$BACKUPS" -maxdepth 1 -name '.part-*' -mmin +120 -delete
  name="$(date -u +%Y%m%dT%H%M%SZ)-$kind.hbk"
  TMP="$BACKUPS/.part-$name"
  before="$(helmos backup fingerprint 2>/dev/null || true)"
  STEP="copying the database"
  compose exec -T db pg_dump -U postgres -d helmos -Fc | helmos backup seal --before "$before" > "$TMP"
  STEP="reading it back"
  helmos backup open < "$TMP" | compose exec -T db pg_restore --list >/dev/null
  mv "$TMP" "$BACKUPS/$name"; TMP=""
  local where="this server only"
  if [ -n "$(get_env HELMOS_BACKUP_S3_BUCKET)" ]; then
    if upload "$BACKUPS/$name"; then
      where="this server and the bucket"
    elif [ "$kind" = update ]; then  # there is a good copy here, so the update may go on
      note backup "The backup before an update did not reach the bucket" --level error
    else
      exit 1  # tells; the copy that is here stays
    fi
  fi
  # Only now that there is a new one may old ones go; the newest three always stay.
  find "$BACKUPS" -maxdepth 1 -name '*.hbk' -mtime "+$KEEP_DAYS" | sort | head -n -3 | xargs -r rm -f
  find "$BACKUPS" -maxdepth 1 -name '*.sql.gz' -mtime +14 -delete  # what setup.sh made before backups were encrypted
  trap - EXIT
  [ "$kind" = update ] || note backup "Backup made" --detail "kept_on=$where"
  say "Backup made: $BACKUPS/$name ($(du -h "$BACKUPS/$name" | cut -f1)), on $where."
}

connect() {
  local bucket region id secret
  read -rp "Bucket name: " bucket
  read -rp "Region [ap-south-1, Mumbai]: " region
  read -rp "Access key ID: " id
  read -rsp "Secret access key (not shown): " secret; echo
  local old; old="$(mktemp)"; cp "$ENV_FILE" "$old"
  set_env HELMOS_BACKUP_S3_BUCKET "${bucket// /}"; set_env HELMOS_BACKUP_S3_REGION "${region:-ap-south-1}"
  set_env HELMOS_BACKUP_S3_KEY_ID "${id// /}"; set_env HELMOS_BACKUP_S3_SECRET "${secret// /}"
  if ! helmos backup list >/dev/null; then
    cat "$old" > "$ENV_FILE"; rm -f "$old"
    echo "That did not work, so nothing was changed. Check the bucket name, the region and the key." >&2
    exit 1
  fi
  rm -f "$old"
  make manual
  helmos backup list | tail -3
}

case "${1:-}" in
  --connect-s3) lock; connect ;;
  --show-recovery-key)
    echo "Keep this in a password manager, not on this server. Without it, no backup can be opened:"
    get_env HELMOS_BACKUP_KEY ;;
  --list)
    ls -lh "$BACKUPS" 2>/dev/null || true
    [ -z "$(get_env HELMOS_BACKUP_S3_BUCKET)" ] || { echo "In the bucket:"; helmos backup list; } ;;
  "" | daily | manual | update | before-restore) lock; make "${1:-manual}" ;;
  *) sed -n '2,8p' "$0"; exit 2 ;;
esac
