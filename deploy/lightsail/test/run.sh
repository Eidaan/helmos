#!/usr/bin/env bash
# The Lightsail scripts, for real: a server set up from the first release, updated to this version,
# backed up to an S3-compatible bucket, restored, updated by itself, and broken on purpose.
# Made for a throwaway machine such as a CI runner: it takes over Docker, /etc/cron.d/helmos and port 80.
#   sudo bash deploy/lightsail/test/run.sh      from a full clone with this version checked out
set -euo pipefail
[ "$(id -u)" -eq 0 ] && [ -n "${CI:-}" ] || { echo "Only for a throwaway machine: sudo CI=1 bash $0" >&2; exit 1; }

FIRST_RELEASE=360ca8f  # what the first server was set up with
SRC="$(cd "$(dirname "$0")/../../.." && pwd)"
git config --global --add safe.directory '*'
git config --global user.name test; git config --global user.email test@example.invalid
NEW="$(git -C "$SRC" rev-parse HEAD)"
W="$(mktemp -d)"; ORIGIN="$W/helmos.git"; APP="$W/server"; D="$APP/deploy/lightsail"
export HELMOS_GITHUB_REPO=test/helmos HELMOS_GITHUB_API=http://127.0.0.1:8099 HELMOS_MIN_FREE_MB=1000 HELMOS_UPLOAD_PAUSE_S=2
S3=chrislusf/seaweedfs:3.97  # stands in for AWS S3, and checks signatures as it does
STARTED=$SECONDS; NOW=""

part() { NOW="$*"; echo; echo "=== [$((SECONDS - STARTED))s] $*"; }
broken() {
  set +e
  echo "::error title=Hosting test::$NOW: $1"
  docker compose -p helmos ps -a; docker compose -p helmos logs --no-color --tail 40 2>&1 | tail -120
  exit 1
}
trap 'broken "stopped at line $LINENO"' ERR
expect() { [ "$2" = "$3" ] || broken "$1: expected \"$2\", got \"$3\""; }
fails() { if "$@" > "$W/out" 2>&1; then broken "this should have failed: $*"; fi; }
compose() { docker compose -f "$D/compose.yml" --env-file "$D/.env" "$@"; }
q() { compose exec -T db psql -U postgres -d "${DB:-helmos}" -tAc "$1"; }
running() { curl -fsS localhost/api/ready | python3 -c 'import json,sys; print(json.load(sys.stdin)["commit"])'; }
demo_login() { curl -fsS -X POST -H 'X-Helmos-Client: web' localhost/api/auth/demo -o /dev/null; }
# Commit whatever changed in $W/dev and make it the new main.
release() { git -C "$W/dev" add -A; git -C "$W/dev" commit -qm "$1"; git -C "$W/dev" push -q origin HEAD:main; git -C "$W/dev" rev-parse HEAD; }
checks() { echo "$1" > "$W/conclusion"; }

docker pull -q "$S3"
git clone -q --bare "$SRC" "$ORIGIN"
git -C "$ORIGIN" update-ref refs/heads/main "$(git -C "$SRC" rev-parse "$FIRST_RELEASE^{commit}")"
git -C "$ORIGIN" symbolic-ref HEAD refs/heads/main
git clone -q "$ORIGIN" "$APP"
git clone -q "$ORIGIN" "$W/dev"; git -C "$W/dev" fetch -q "$SRC" HEAD; git -C "$W/dev" checkout -q -B work FETCH_HEAD
checks null
cat > "$W/github.py" <<'PY'
# Answers like GitHub does when asked how a commit's checks went.
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        sha = parse_qs(urlsplit(self.path).query)["head_sha"][0]
        c = open(sys.argv[1]).read().strip()
        body = json.dumps({"workflow_runs": [{"head_sha": sha, "conclusion": None if c == "null" else c}]}).encode()
        self.send_response(200); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", 8099), H).serve_forever()
PY
python3 "$W/github.py" "$W/conclusion" & GITHUB_PID=$!
trap 'kill $GITHUB_PID 2>/dev/null || true' EXIT

part "Set up the first release, as the first server was"
# A CI machine now and then still holds one of these ports. Wait for it, and say who has it if it stays.
for _ in $(seq 60); do [ -z "$(ss -Hltn '( sport = :80 or sport = :443 )')" ] && break; sleep 1; done
[ -z "$(ss -Hltn '( sport = :80 or sport = :443 )')" ] || broken "a port is taken: $(ss -Hltnp '( sport = :80 or sport = :443 )')"
bash "$D/setup.sh" > "$W/first.log" 2>&1 || { tail -40 "$W/first.log"; broken "the first release did not start"; }
curl -fsS -X POST localhost/api/auth/demo -o /dev/null
OLD_ROWS="$(q 'SELECT count(*) FROM tenants')"
expect "bank numbers in the first release are plain" 0 "$(q "SELECT count(*) FROM suppliers WHERE bank_account LIKE 'enc:%'")"

part "Update it with the update.sh it has"
git -C "$W/dev" push -q origin work:main
bash "$D/update.sh" > "$W/up.log" 2>&1 || { tail -40 "$W/up.log"; broken "the old update.sh failed"; }
source "$D/lib.sh"; trap 'broken "stopped at line $LINENO"' ERR
wait_ready || broken "not ready after the old update.sh"
expect "still the demo" "$OLD_ROWS" "$(q 'SELECT count(*) FROM tenants')"
demo_login

part "Run setup.sh again, now with automatic updates"
bash "$D/setup.sh" --auto-update
expect "runs this version" "$NEW" "$(running)"
expect "no plain bank numbers are left" 0 "$(q "SELECT count(*) FROM suppliers WHERE bank_account IS NOT NULL AND bank_account NOT LIKE 'enc:%'")"
grep -q 'update.sh --auto' /etc/cron.d/helmos
systemctl stop cron  # this script plays cron from here on
helmos check
fails bash "$D/setup.sh" --company erp.helmos.internal; grep -q "never share a server" "$W/out"
compose ps worker --format '{{.State}}' | grep -q running

part "Send backups to a bucket"
cat > "$W/s3.json" <<'JSON'
{"identities": [{"name": "backup", "credentials": [{"accessKey": "backup-key", "secretKey": "backup-secret-123"}],
  "actions": ["Read:helmos-backups", "Write:helmos-backups", "List:helmos-backups"]}]}
JSON
docker run -d --name bucket --network helmos_default -v "$W/s3.json:/etc/s3.json:ro" "$S3" server -dir=/data -s3 -s3.port=9000 -s3.config=/etc/s3.json >/dev/null
bucket_up() { for _ in $(seq 60); do docker exec bucket wget -q -O- http://localhost:9000/status >/dev/null 2>&1 && return; sleep 1; done; }
bucket_up; sleep 5
docker exec -i bucket weed shell <<< "s3.bucket.create -name helmos-backups"
set_env HELMOS_BACKUP_S3_ENDPOINT http://bucket:9000
fails bash "$D/backup.sh" --connect-s3 <<< $'helmos-backups\n\nbackup-key\nwrong-secret\n'
expect "a wrong key changes nothing" "" "$(get_env HELMOS_BACKUP_S3_BUCKET)"
bash "$D/backup.sh" --connect-s3 <<< $'helmos-backups\n\nbackup-key\nbackup-secret-123\n'
helmos backup list | grep -q manual.hbk
F="$(ls "$BACKUPS"/*manual.hbk | tail -1)"
if grep -qa -e "PGDMP" -e "$(get_env HELMOS_SECRET_KEY)" "$F"; then broken "the backup is not encrypted"; fi

part "A failed backup tells, and leaves no half file"
docker stop bucket >/dev/null
fails bash "$D/backup.sh" daily
expect "told once" 1 "$(q "SELECT count(*) FROM system_events WHERE kind = 'backup' AND level = 'error'")"
expect "no half file" 0 "$(find "$BACKUPS" -name '.part-*' | wc -l)"
docker start bucket >/dev/null; bucket_up; sleep 5

part "Test restores, from here and from the bucket"
bash "$D/restore.sh" --test
FROM_BUCKET=1 bash "$D/restore.sh" --test
expect "the spare database is gone" "" "$(q "SELECT 1 FROM pg_database WHERE datname = 'helmos_restore_test'")"
dd if=/dev/urandom of="$F" bs=1 count=9 seek=5000 conv=notrunc 2>/dev/null
fails bash "$D/restore.sh" --test "$(basename "$F")"
rm -f "$F"

part "Put a backup in place of the live data, and take that back"
bash "$D/backup.sh"
G="$(ls "$BACKUPS"/*manual.hbk | tail -1)"
q "CREATE TABLE made_after_the_backup (x int)" >/dev/null
HELMOS_YES=1 bash "$D/restore.sh" --replace "$(basename "$G")"
expect "as it was backed up" "" "$(q "SELECT to_regclass('made_after_the_backup')")"
demo_login
bash "$D/restore.sh" --undo
expect "undone" made_after_the_backup "$(q "SELECT to_regclass('made_after_the_backup')")"

part "Automatic update: not before the checks pass"
echo "A change." >> "$W/dev/README.md"; V2="$(release "A change")"
bash "$D/update.sh" --auto; expect "checks still running" "$NEW" "$(running)"
checks failure; bash "$D/update.sh" --auto; expect "checks failed" "$NEW" "$(running)"
checks success; bash "$D/update.sh" --auto; expect "checks passed" "$V2" "$(running)"
ls "$BACKUPS" | grep -q update.hbk
expect "the copy is gone" "" "$(q "SELECT 1 FROM pg_database WHERE datname = 'helmos_before_update'")"
expect "nothing new, nothing done" "" "$(bash "$D/update.sh" --auto)"

part "Automatic update: a version that does not build"
cp "$W/dev/backend/Dockerfile" "$W/Dockerfile.good"
echo "RUN false" >> "$W/dev/backend/Dockerfile"; BAD="$(release "Does not build")"
SINCE="$(docker inspect -f '{{.State.StartedAt}}' helmos-api-1)"
fails bash "$D/update.sh" --auto
expect "the old one was never stopped" "$SINCE" "$(docker inspect -f '{{.State.StartedAt}}' helmos-api-1)"
expect "code is back" "$V2" "$(git -C "$APP" rev-parse HEAD)"
expect "not tried again" "" "$(bash "$D/update.sh" --auto)"
expect "remembered" "$BAD" "$(cat "$STATE/failed")"

part "Automatic update: a version that changes the database and then does not start"
cp "$W/Dockerfile.good" "$W/dev/backend/Dockerfile"
HEAD_REV="$(q 'SELECT version_num FROM alembic_version')"
cat > "$W/dev/backend/migrations/versions/9000_bad.py" <<PY
from alembic import op
revision = "9000"
down_revision = "$HEAD_REV"
branch_labels = depends_on = None
def upgrade():
    op.execute("CREATE TABLE left_by_a_bad_version (x int)")
    op.execute("DELETE FROM system_events")
def downgrade():
    pass
PY
sed -i '1i raise RuntimeError("broken on purpose")' "$W/dev/backend/helmos/api/routes.py"
EVENTS="$(q 'SELECT count(*) FROM system_events')"
release "Breaks on start" >/dev/null
HELMOS_READY_S=60 fails bash "$D/update.sh" --auto
expect "the version before runs" "$V2" "$(running)"
expect "its database is as it was" "$HEAD_REV" "$(q 'SELECT version_num FROM alembic_version')"
expect "no trace of the bad version" "" "$(q "SELECT to_regclass('left_by_a_bad_version')")"
[ "$(q 'SELECT count(*) FROM system_events')" -ge "$EVENTS" ] || broken "rows were lost"
demo_login
q "SELECT title FROM system_events WHERE kind = 'update' AND level = 'error'" | grep -q "failed while starting"

part "Automatic update: the server went down half way"
q "SELECT 1" >/dev/null; compose stop api worker >/dev/null 2>&1
echo "$V2 $(git -C "$ORIGIN" rev-parse main)" > "$STATE/updating"
DB=postgres q "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'helmos'" >/dev/null
DB=postgres q "CREATE DATABASE helmos_before_update TEMPLATE helmos OWNER helmos" >/dev/null
q "CREATE TABLE half_way (x int)" >/dev/null
fails bash "$D/update.sh" --auto
expect "up again" "$V2" "$(running)"
expect "with the data from before" "" "$(q "SELECT to_regclass('half_way')")"

part "A good version after bad ones, then back by hand"
git -C "$W/dev" checkout -q "$V2" -- backend; git -C "$W/dev" rm -q --cached backend/migrations/versions/9000_bad.py; rm "$W/dev/backend/migrations/versions/9000_bad.py"
V3="$(release "Fixed")"
bash "$D/update.sh" --auto; expect "updated" "$V3" "$(running)"
bash "$D/update.sh" --rollback; expect "rolled back" "$V2" "$(running)"
expect "and it stays there" "" "$(bash "$D/update.sh" --auto)"
bash "$D/update.sh"; expect "until someone updates" "$V3" "$(running)"

part "The server is lost: a new one from the bucket and the recovery key"
KEY="$(bash "$D/backup.sh" --show-recovery-key | tail -1)"
bash "$D/backup.sh"
WAS="$(helmos backup fingerprint)"; SECRET="$(get_env HELMOS_SECRET_KEY)"
docker network disconnect helmos_default bucket
compose down -v --remove-orphans >/dev/null 2>&1
rm -rf "$D/.env" "$BACKUPS" "$STATE"
fails bash "$D/setup.sh"; grep -q -- "--company" "$W/out"
fails bash "$D/setup.sh" --company
# Caddy signs names under .internal itself, so HTTPS can be tried without a real domain.
bash "$D/setup.sh" --company erp.helmos.internal > "$W/company.log" 2>&1 || { tail -40 "$W/company.log"; broken "a company server did not start"; }
expect "no company, no demo" 0 "$(q 'SELECT count(*) FROM tenants')"
compose exec -T api python - <<'PY'
import urllib.error, urllib.request
r = urllib.request.Request("http://127.0.0.1:8000/api/auth/demo", method="POST", headers={"X-Helmos-Client": "web"})
try:
    urllib.request.urlopen(r)
except urllib.error.HTTPError as e:
    assert e.code in (403, 404), e.code
else:
    raise SystemExit("the demo is open on a company's server")
PY
curl -fsSk --resolve erp.helmos.internal:443:127.0.0.1 -D "$W/headers" -o /dev/null https://erp.helmos.internal/login
grep -qi "strict-transport-security" "$W/headers"
docker network connect helmos_default bucket
for kv in ENDPOINT=http://bucket:9000 BUCKET=helmos-backups KEY_ID=backup-key SECRET=backup-secret-123; do set_env "HELMOS_BACKUP_S3_${kv%%=*}" "${kv#*=}"; done
bash "$D/restore.sh" --key <<< "$KEY"
FROM_BUCKET=1 HELMOS_YES=1 bash "$D/restore.sh" --replace
expect "the same books" "$WAS" "$(helmos backup fingerprint)"
expect "and keys" "$SECRET" "$(get_env HELMOS_SECRET_KEY)"
helmos check

part "Done"
