#!/bin/sh
# Set the app role's password from the environment, so .env controls it.
set -eu
if [ -n "${HELMOS_DB_PASSWORD:-}" ]; then
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
    -v pw="$HELMOS_DB_PASSWORD" -c "ALTER ROLE helmos PASSWORD :'pw';"
fi
