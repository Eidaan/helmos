#!/bin/sh
# Set the app role's password from the environment, so .env controls it.
# The statement goes in on stdin: psql only fills in :'pw' there, not in a -c command.
set -eu
if [ -n "${HELMOS_DB_PASSWORD:-}" ]; then
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v pw="$HELMOS_DB_PASSWORD" <<'SQL'
ALTER ROLE helmos PASSWORD :'pw';
SQL
fi
