#!/usr/bin/env bash
# Set up Helmos on a fresh Ubuntu 24.04 server (for example AWS Lightsail), or update it.
#   git clone https://github.com/Eidaan/helmos.git && sudo bash helmos/deploy/lightsail/setup.sh
#   sudo bash helmos/deploy/lightsail/setup.sh helmos.example.com   # later, to add HTTPS on a domain
# It installs Docker, makes the secrets on this server (nobody types them), starts the stack,
# and adds two cron jobs: the daily agent run and a nightly database backup.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Run it with sudo: sudo bash $0 $*" >&2
  exit 1
fi

DOMAIN="${1:-}"
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
ENV_FILE="$HERE/.env"
COMPOSE=(docker compose -f "$HERE/compose.yml" --env-file "$ENV_FILE")
BACKUPS=/var/backups/helmos

echo "==> Installing Docker"
if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
  apt-get update -q
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q docker.io docker-compose-v2 git cron curl openssl
fi
systemctl enable --now docker >/dev/null

echo "==> Adding 2 GB of swap for the web build"
if ! swapon --show | grep -q .; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "==> Writing $ENV_FILE"
if [ ! -f "$ENV_FILE" ]; then
  umask 077
  cat > "$ENV_FILE" <<ENV
# Made by setup.sh on $(date -u +%F). Keep this file on the server; it holds the secrets.
POSTGRES_PASSWORD=$(openssl rand -hex 24)
HELMOS_DB_PASSWORD=$(openssl rand -hex 24)
HELMOS_SECRET_KEY=$(openssl rand -hex 32)
HELMOS_DEMO_MODE=true
HELMOS_ALLOW_SIGNUP=false
HELMOS_SITE=:80
HELMOS_PUBLIC_URL=http://localhost
ENV
fi
set_env() {
  if grep -q "^$1=" "$ENV_FILE"; then sed -i "s|^$1=.*|$1=$2|" "$ENV_FILE"; else echo "$1=$2" >> "$ENV_FILE"; fi
}
if [ -n "$DOMAIN" ]; then
  set_env HELMOS_SITE "$DOMAIN"
  set_env HELMOS_PUBLIC_URL "https://$DOMAIN"
elif grep -q '^HELMOS_SITE=:80$' "$ENV_FILE"; then
  IP="$(curl -fsS --max-time 5 https://checkip.amazonaws.com | tr -d '[:space:]' || true)"
  [ -n "$IP" ] && set_env HELMOS_PUBLIC_URL "http://$IP"
fi
chmod 600 "$ENV_FILE"

echo "==> Building and starting Helmos (the first build takes a few minutes)"
"${COMPOSE[@]}" up -d --build --remove-orphans
docker image prune -f >/dev/null || true

echo "==> Adding the daily agent run and the nightly backup"
mkdir -p "$BACKUPS"
cat > /etc/cron.d/helmos <<CRON
# Helmos. Times are UTC: 02:30 UTC is 08:00 IST.
SHELL=/bin/bash
30 2 * * * root ${COMPOSE[*]} exec -T api helmos daily >> /var/log/helmos-daily.log 2>&1
0 21 * * * root ${COMPOSE[*]} exec -T db pg_dump -U postgres -d helmos | gzip > $BACKUPS/helmos-\$(date -u +\%F).sql.gz && find $BACKUPS -name '*.sql.gz' -mtime +14 -delete
CRON
chmod 644 /etc/cron.d/helmos

echo "==> Waiting for the API"
for _ in $(seq 1 90); do
  if curl -fsS --max-time 3 http://127.0.0.1/api/health >/dev/null 2>&1; then
    URL="$(grep '^HELMOS_PUBLIC_URL=' "$ENV_FILE" | cut -d= -f2-)"
    echo
    echo "Helmos is up: $URL"
    echo "Update later with: sudo bash $REPO/deploy/lightsail/update.sh"
    exit 0
  fi
  sleep 5
done
echo "The API did not answer within 7 minutes. See: sudo ${COMPOSE[*]} logs --tail 100 api" >&2
exit 1
