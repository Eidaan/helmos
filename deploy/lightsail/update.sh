#!/usr/bin/env bash
# Pull the latest Helmos from GitHub and rebuild. Run: sudo bash helmos/deploy/lightsail/update.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
# As the clone's owner, so git does not refuse a repository that belongs to another user.
sudo -u "$(stat -c %U "$REPO")" git -C "$REPO" pull --ff-only
docker compose -f "$HERE/compose.yml" --env-file "$HERE/.env" up -d --build --remove-orphans
docker image prune -f >/dev/null || true
echo "Updated."
