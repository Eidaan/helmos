#!/usr/bin/env bash
# Set up Helmos on a fresh Ubuntu 24.04 or Amazon Linux 2023 server (for example AWS Lightsail).
#   git clone https://github.com/Eidaan/helmos.git && sudo bash helmos/deploy/lightsail/setup.sh
# (Amazon Linux has no git at first: sudo dnf install -y git)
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
if command -v apt-get >/dev/null 2>&1; then
  # Ubuntu or Debian
  if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
    apt-get update -q
    DEBIAN_FRONTEND=noninteractive apt-get install -y -q docker.io docker-compose-v2 docker-buildx git cron curl openssl
  fi
  systemctl enable --now docker cron >/dev/null
elif command -v dnf >/dev/null 2>&1; then
  # Amazon Linux 2023: Docker is packaged, Compose and Buildx come from Docker's GitHub releases.
  dnf install -y -q docker git cronie openssl tar >/dev/null
  command -v curl >/dev/null 2>&1 || dnf install -y -q curl-minimal >/dev/null
  systemctl enable --now docker crond >/dev/null
  PLUGINS=/usr/local/lib/docker/cli-plugins
  mkdir -p "$PLUGINS"
  ARCH="$(uname -m)"
  case "$ARCH" in x86_64) BX=amd64 ;; aarch64) BX=arm64 ;; *) echo "Unsupported CPU: $ARCH" >&2; exit 1 ;; esac
  if ! docker compose version >/dev/null 2>&1; then
    curl -fsSL -o "$PLUGINS/docker-compose" "https://github.com/docker/compose/releases/latest/download/docker-compose-linux-$ARCH"
    chmod +x "$PLUGINS/docker-compose"
  fi
  # Amazon Linux's docker package may bring an older buildx; Compose needs 0.17 or later.
  BXV="$(docker buildx version 2>/dev/null | grep -oE 'v?[0-9]+\.[0-9]+\.[0-9]+' | head -1 | tr -d v || true)"
  if [ -z "$BXV" ] || [ "$(printf '%s\n' 0.17.0 "$BXV" | sort -V | head -1)" != 0.17.0 ]; then
    # The latest release page redirects to .../releases/tag/vX.Y.Z; fall back to a known version.
    TAG="$(basename "$(curl -fsSL -o /dev/null -w '%{url_effective}' https://github.com/docker/buildx/releases/latest || true)")"
    case "$TAG" in v[0-9]*) ;; *) TAG=v0.19.3 ;; esac
    curl -fsSL -o "$PLUGINS/docker-buildx" "https://github.com/docker/buildx/releases/download/$TAG/buildx-$TAG.linux-$BX"
    chmod +x "$PLUGINS/docker-buildx"
  fi
else
  echo "This script knows Ubuntu (apt) and Amazon Linux 2023 (dnf)." >&2
  exit 1
fi
docker compose version
docker buildx version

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

echo "==> Starting the database"
"${COMPOSE[@]}" up -d --wait db
# Make the app role and its password match .env on every run. The init scripts only run when
# the data volume is new, so this also mends a database whose first start was cut short.
"${COMPOSE[@]}" exec -T db sh -c 'psql -q -v ON_ERROR_STOP=1 -U postgres -d helmos -f /docker-entrypoint-initdb.d/01-helmos.sql && psql -q -v ON_ERROR_STOP=1 -U postgres -d helmos -v pw="$HELMOS_DB_PASSWORD"' <<'SQL'
ALTER ROLE helmos PASSWORD :'pw';
SQL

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
  # Ask the API from inside its container: with a domain, Caddy redirects plain HTTP on the IP.
  if "${COMPOSE[@]}" exec -T api python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" >/dev/null 2>&1; then
    URL="$(grep '^HELMOS_PUBLIC_URL=' "$ENV_FILE" | cut -d= -f2-)"
    echo
    echo "Helmos is running. Its address: $URL"
    if [ -n "$DOMAIN" ]; then
      echo "HTTPS needs a DNS A record for $DOMAIN pointing at this server's IP, set where the domain's DNS is managed."
      echo "Caddy gets the certificate on its own once that record resolves here."
    fi
    echo "Update later with: sudo bash $REPO/deploy/lightsail/update.sh"
    exit 0
  fi
  sleep 5
done
echo "The API did not answer within 7 minutes. See: sudo ${COMPOSE[*]} logs --tail 100 api" >&2
exit 1
