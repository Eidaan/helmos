#!/usr/bin/env bash
# Set up Helmos on a server of its own: Ubuntu 24.04 or Amazon Linux 2023 with 4 GB of memory, for
# example AWS Lightsail. Say what the server is for; there is no default:
#   sudo bash setup.sh --company helmos.example.com   real business data: HTTPS on this domain
#   sudo bash setup.sh --demo [helmos.example.com]    made-up data that is wiped every day; anyone may look
# Run again without either on a server that is set up: it keeps its choice, its data and its keys.
#   --auto-update       bring in every new version from main by itself, once its checks on GitHub pass
#   --no-auto-update    stop that
# It installs Docker, makes the keys on this server (nobody types them), starts Helmos, and adds the
# daily round, nightly encrypted backups and a weekly test restore to cron.
set -euo pipefail
source "$(dirname "$0")/lib.sh"
need_root "$@"

DOMAIN=""; KIND=""; AUTO=""
for a in "$@"; do
  case "$a" in
    --company) KIND=company ;;
    --demo) KIND=demo ;;
    --auto-update) AUTO=on ;;
    --no-auto-update) AUTO=off ;;
    -*) echo "Unknown option: $a" >&2; sed -n '2,12p' "$0"; exit 2 ;;
    *) DOMAIN="$a" ;;
  esac
done
if [ -n "$DOMAIN" ] && ! [[ "$DOMAIN" =~ ^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$ ]]; then
  echo "\"$DOMAIN\" is not a domain name such as helmos.example.com" >&2; exit 2
fi

if [ -f "$ENV_FILE" ]; then
  HAS=company; [ "$(get_env HELMOS_DEMO_MODE)" != true ] || HAS=demo
  if [ -n "$KIND" ] && [ "$KIND" != "$HAS" ]; then
    echo "This server was set up for a $HAS. Practice data and a real company never share a server: use a new one." >&2
    exit 1
  fi
  KIND="$HAS"
elif [ -z "$KIND" ]; then
  echo "Say what this server is for:"
  sed -n '4,5p' "$0" | sed 's/^# *//'
  exit 2
fi >&2
SITE="$DOMAIN"
[ -n "$SITE" ] || { [ ! -f "$ENV_FILE" ] || SITE="$(get_env HELMOS_SITE)"; }
if [ "$KIND" = company ] && { [ -z "$SITE" ] || [ "$SITE" = :80 ]; }; then
  echo "A real company needs HTTPS, so give the domain too: sudo bash $0 --company helmos.example.com" >&2
  exit 2
fi

echo "==> Installing Docker"
if command -v apt-get >/dev/null 2>&1; then
  # Ubuntu or Debian
  if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
    apt-get update -q
    DEBIAN_FRONTEND=noninteractive apt-get install -y -q docker.io docker-compose-v2 docker-buildx git cron curl openssl python3
  fi
  systemctl enable --now docker cron >/dev/null
elif command -v dnf >/dev/null 2>&1; then
  # Amazon Linux 2023: Docker is packaged, Compose and Buildx come from Docker's GitHub releases,
  # in versions fixed here and checked against their published checksums.
  dnf install -y -q docker git cronie openssl tar python3 util-linux >/dev/null
  command -v curl >/dev/null 2>&1 || dnf install -y -q curl-minimal >/dev/null
  systemctl enable --now docker crond >/dev/null
  PLUGINS=/usr/local/lib/docker/cli-plugins
  mkdir -p "$PLUGINS"
  CV=v2.40.3; BV=v0.30.1
  case "$(uname -m)" in
    x86_64)
      CA=x86_64; CS=dba9d98e1ba5bfe11d88c99b9bd32fc4a0624a30fafe68eea34d61a3e42fd372
      BA=amd64; BS=c37114fcd034025ec68e224657c8a5a850df472ded3ddcbca75ad3a7ebb9710d ;;
    aarch64)
      CA=aarch64; CS=d26373b19e89160546d15407516cc59f453030d9bc5b43ba7faf16f7b4980137
      BA=arm64; BS=31d012d52d6df68aef4b55db62330967b562811f0de30cdfaa4505f314797c76 ;;
    *) echo "Unsupported CPU: $(uname -m)" >&2; exit 1 ;;
  esac
  plugin() {  # name, address, checksum
    curl -fsSL -o "$PLUGINS/$1.new" "$2"
    echo "$3  $PLUGINS/$1.new" | sha256sum -c --quiet
    chmod +x "$PLUGINS/$1.new"; mv "$PLUGINS/$1.new" "$PLUGINS/$1"
  }
  docker compose version >/dev/null 2>&1 ||
    plugin docker-compose "https://github.com/docker/compose/releases/download/$CV/docker-compose-linux-$CA" "$CS"
  # Amazon Linux's docker package may bring an older buildx; Compose needs 0.17 or later.
  BXV="$(docker buildx version 2>/dev/null | grep -oE 'v?[0-9]+\.[0-9]+\.[0-9]+' | head -1 | tr -d v || true)"
  if [ -z "$BXV" ] || [ "$(printf '%s\n' 0.17.0 "$BXV" | sort -V | head -1)" != 0.17.0 ]; then
    plugin docker-buildx "https://github.com/docker/buildx/releases/download/$BV/buildx-$BV.linux-$BA" "$BS"
  fi
else
  echo "This script knows Ubuntu (apt) and Amazon Linux 2023 (dnf)." >&2
  exit 1
fi
docker compose version
docker buildx version

if ! swapon --show | grep -q .; then
  echo "==> Adding 2 GB of swap for the web build"
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "==> Writing $ENV_FILE"
umask 077
if [ ! -f "$ENV_FILE" ]; then
  cat > "$ENV_FILE" <<ENV
# Made by setup.sh on $(date -u +%F). Keep this file on the server; it holds the secrets.
POSTGRES_PASSWORD=$(openssl rand -hex 24)
HELMOS_DB_PASSWORD=$(openssl rand -hex 24)
HELMOS_SECRET_KEY=$(openssl rand -hex 32)
HELMOS_DEMO_MODE=$([ "$KIND" = demo ] && echo true || echo false)
HELMOS_ALLOW_SIGNUP=false
HELMOS_SITE=:80
HELMOS_PUBLIC_URL=http://localhost
ENV
fi
# Keys that came later: a server from before gets them now, and what it stored stays readable.
[ -n "$(get_env HELMOS_DATA_KEY)" ] || set_env HELMOS_DATA_KEY "$(openssl rand -hex 32)"
[ -n "$(get_env HELMOS_BACKUP_KEY)" ] || set_env HELMOS_BACKUP_KEY "$(openssl rand -hex 32)"
if [ -n "$DOMAIN" ]; then
  set_env HELMOS_SITE "$DOMAIN"
  set_env HELMOS_PUBLIC_URL "https://$DOMAIN"
elif [ "$(get_env HELMOS_SITE)" = :80 ]; then
  IP="$(curl -fsS --max-time 5 https://checkip.amazonaws.com | tr -d '[:space:]' || true)"
  [ -z "$IP" ] || set_env HELMOS_PUBLIC_URL "http://$IP"
fi
umask 022

lock
echo "==> Starting the database"
compose up -d --no-recreate --wait db
# Make the app role and its password match .env on every run. The init scripts only run when
# the data volume is new, so this also mends a database whose first start was cut short.
compose exec -T db sh -c 'psql -q -v ON_ERROR_STOP=1 -U postgres -d helmos -f /docker-entrypoint-initdb.d/01-helmos.sql && psql -q -v ON_ERROR_STOP=1 -U postgres -d helmos -v pw="$HELMOS_DB_PASSWORD"' <<'SQL'
ALTER ROLE helmos PASSWORD :'pw';
SQL

echo "==> Building and starting Helmos (the first build takes a few minutes)"
bash "$HERE/update.sh" --current

echo "==> Adding the daily round, backups and the weekly test restore"
mkdir -p "$BACKUPS"; chmod 700 "$BACKUPS"
if [ -z "$AUTO" ]; then AUTO=off; ! grep -qs 'update.sh --auto' /etc/cron.d/helmos || AUTO=on; fi
cat > /etc/cron.d/helmos <<CRON
# Helmos. Times are UTC: 02:30 UTC is 08:00 IST. The worker starts the daily round too; whoever
# comes second finds it done.
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
30 2 * * * root docker compose -f $HERE/compose.yml --env-file $ENV_FILE exec -T api helmos daily >> /var/log/helmos.log 2>&1
0 21 * * * root bash $HERE/backup.sh daily >> /var/log/helmos.log 2>&1
30 21 * * 6 root bash $HERE/restore.sh --test >> /var/log/helmos.log 2>&1
CRON
[ "$AUTO" = off ] || echo "*/5 * * * * root bash $HERE/update.sh --auto >> /var/log/helmos.log 2>&1" >> /etc/cron.d/helmos
chmod 644 /etc/cron.d/helmos
cat > /etc/logrotate.d/helmos <<ROTATE
/var/log/helmos*.log {
  weekly
  rotate 8
  compress
  missingok
  notifempty
}
ROTATE

URL="$(get_env HELMOS_PUBLIC_URL)"
echo
echo "Helmos is running. Its address: $URL"
if [ -n "$DOMAIN" ]; then
  echo "HTTPS needs a DNS A record for $DOMAIN pointing at this server's IP, set where the domain's DNS is managed."
  echo "Caddy gets the certificate on its own once that record resolves here."
fi
if [ "$KIND" = company ]; then
  echo "Make the company: sudo docker compose -f $HERE/compose.yml exec api helmos create-company --slug NAME --admin-email YOU --admin-name \"YOUR NAME\" --name \"LEGAL NAME\""
fi
[ "$AUTO" = on ] && echo "New versions on $BRANCH install themselves once their checks pass." ||
  echo "Update with: sudo bash $HERE/update.sh   (or run setup.sh --auto-update once)"
echo "Backups: every night, encrypted, in $BACKUPS. Keep the key that opens them somewhere else: sudo bash $HERE/backup.sh --show-recovery-key"
[ -n "$(get_env HELMOS_BACKUP_S3_BUCKET)" ] || echo "They are on this server only. To also send them to S3: sudo bash $HERE/backup.sh --connect-s3"
