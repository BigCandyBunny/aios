#!/usr/bin/env bash
# Back up the aios Postgres database, then PROVE the backup restores.
#
# Runs on vm-428 (the host of the stack) from cron. Every run:
#   1. dumps globals (roles) and the database in custom format
#   2. verifies the archive is readable, not merely present
#   3. restores it into a scratch database and compares the schema
#   4. drops the scratch database and prunes old dumps
#
# Offsite is deliberately NOT here: vm-428 has no ssh credentials for bb
# (verified 2026-08-10 -- "Permission denied (publickey)"). bb pulls instead,
# via aios-backup-pull.sh, because bb is the host that holds the fleet keys.
#
# The governing principle is the same as the rest of the estate: a failure must
# be loud. A dump file that exists proves nothing -- pg_dump can exit 0 having
# written a truncated archive, and a backup nobody has restored is a hypothesis.
# So the restore runs on EVERY backup, not on a quarterly reminder.
#
# Honest limit, stated rather than implied: the row-count comparison is against
# the LIVE database, which keeps changing while the dump runs. Drift is reported
# for the eye, never failed on. What IS failed on is structural -- a missing
# table, an unreadable archive, an empty restore -- because those are the ways a
# backup is actually worthless.
#
# Author: Leif Naess
set -uo pipefail

# Overridable so the negative tests can point at a container that does not
# exist, and so an old dump can be re-verified against a scratch instance.
CONTAINER="${AIOS_PG_CONTAINER:-aios-postgres}"
DB="aios"
DB_USER="aios"
BACKUP_DIR="${AIOS_BACKUP_DIR:-$HOME/backups/aios}"
KEEP="${AIOS_BACKUP_KEEP:-14}"
STATUS_FILE="${AIOS_BACKUP_STATUS:-$HOME/.aios-backup-status}"

# --verify-only <dump>: run the archive + restore checks against an existing
# dump and exit. Used by the negative tests, and worth having on its own -- it
# answers "is last month's backup still restorable" without taking a new one.
VERIFY_ONLY=""
if [ "${1:-}" = "--verify-only" ]; then
  VERIFY_ONLY="${2:-}"
  [ -n "$VERIFY_ONLY" ] || { echo "usage: $0 --verify-only <dump>" >&2; exit 2; }
fi

STAMP="$(date +%Y-%m-%d_%H%M)"
DUMP="$BACKUP_DIR/aios-$STAMP.dump"
GLOBALS="$BACKUP_DIR/globals-$STAMP.sql"
SCRATCH="aios_restore_test_$(date +%s)"

log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }

finish() {
  local state="$1" detail="$2"
  printf '%s\t%s\t%s\n' "$(date -Iseconds)" "$state" "$detail" >"$STATUS_FILE"
  if [ "$state" = FAILED ]; then
    log "FAILED: $detail"
    exit 1
  fi
  log "OK: $detail"
  exit 0
}

# Always drop the scratch database, including on an interrupted run -- a leaked
# copy of production would quietly eat the disk this backup needs.
cleanup() {
  docker exec "$CONTAINER" psql -U "$DB_USER" -d postgres \
    -c "DROP DATABASE IF EXISTS $SCRATCH" >/dev/null 2>&1
}
trap cleanup EXIT

psql_q() { docker exec "$CONTAINER" psql -U "$DB_USER" -d "$1" -tAc "$2" 2>&1; }

# --- 1. preconditions ------------------------------------------------------

docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null | grep -q true \
  || finish FAILED "container $CONTAINER is not running"

mkdir -p "$BACKUP_DIR" || finish FAILED "cannot create $BACKUP_DIR"

db_bytes=$(psql_q "$DB" "SELECT pg_database_size(current_database())")
[[ "$db_bytes" =~ ^[0-9]+$ ]] || finish FAILED "cannot read database size: $db_bytes"

free_kb=$(df -Pk "$BACKUP_DIR" | awk 'NR==2 {print $4}')
need_kb=$(( db_bytes / 1024 * 3 ))   # dump + scratch restore + headroom
[ "$free_kb" -gt "$need_kb" ] \
  || finish FAILED "only ${free_kb}KB free, need ~${need_kb}KB for dump + restore test"

log "database is $(( db_bytes / 1048576 ))MB, ${free_kb}KB free"

# --- 2. dump ---------------------------------------------------------------

if [ -n "$VERIFY_ONLY" ]; then
  [ -f "$VERIFY_ONLY" ] || finish FAILED "no such dump: $VERIFY_ONLY"
  DUMP="$VERIFY_ONLY"
  log "verify-only: checking $DUMP without taking a new backup"
else

log "dumping globals"
docker exec "$CONTAINER" pg_dumpall -U "$DB_USER" --globals-only >"$GLOBALS" 2>/dev/null \
  || finish FAILED "pg_dumpall --globals-only failed"
grep -q "CREATE ROLE" "$GLOBALS" \
  || finish FAILED "globals dump contains no CREATE ROLE -- roles would be lost"

log "dumping $DB"
docker exec "$CONTAINER" pg_dump -U "$DB_USER" -d "$DB" -Fc >"$DUMP" 2>/dev/null \
  || finish FAILED "pg_dump failed"
[ -s "$DUMP" ] || finish FAILED "pg_dump exited 0 but wrote an empty file"

fi

# --- 3. verify the archive is readable, not merely present -----------------

entries=$(docker exec -i "$CONTAINER" pg_restore --list <"$DUMP" 2>/dev/null | grep -c '^[0-9]')
[ "${entries:-0}" -gt 0 ] \
  || finish FAILED "pg_restore cannot read the archive -- it is corrupt or truncated"
log "archive holds $entries restorable entries, $(du -h "$DUMP" | cut -f1) on disk"

# --- 4. restore it, for real -----------------------------------------------

src_tables=$(psql_q "$DB" \
  "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")

docker exec "$CONTAINER" psql -U "$DB_USER" -d postgres \
  -c "CREATE DATABASE $SCRATCH" >/dev/null 2>&1 \
  || finish FAILED "cannot create scratch database $SCRATCH"

if ! docker exec -i "$CONTAINER" pg_restore -U "$DB_USER" -d "$SCRATCH" --no-owner \
      <"$DUMP" >/dev/null 2>&1; then
  finish FAILED "pg_restore into $SCRATCH failed -- the backup is not restorable"
fi

dst_tables=$(psql_q "$SCRATCH" \
  "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")

[ "$dst_tables" = "$src_tables" ] \
  || finish FAILED "restored $dst_tables tables, source has $src_tables"
[ "${dst_tables:-0}" -gt 0 ] \
  || finish FAILED "restored database has no tables at all"

# Largest table must come back with rows. An empty restore that reports success
# is exactly the failure a file-existence check would wave through.
rows=$(psql_q "$SCRATCH" "SELECT count(*) FROM articles")
[[ "$rows" =~ ^[0-9]+$ ]] && [ "$rows" -gt 0 ] \
  || finish FAILED "articles restored with no rows ($rows)"

src_rows=$(psql_q "$DB" "SELECT count(*) FROM articles")
log "restore verified: $dst_tables tables, articles $rows rows (live source: $src_rows)"

cleanup
trap - EXIT

# --- 5. retention ----------------------------------------------------------

if [ -n "$VERIFY_ONLY" ]; then
  finish OK "$(basename "$DUMP") still restores: $dst_tables tables, articles $rows rows"
fi

pruned=$(find "$BACKUP_DIR" -maxdepth 1 -name 'aios-*.dump' | sort | head -n -"$KEEP" | wc -l | tr -d ' ')
find "$BACKUP_DIR" -maxdepth 1 -name 'aios-*.dump' | sort | head -n -"$KEEP" | xargs -r rm -f
find "$BACKUP_DIR" -maxdepth 1 -name 'globals-*.sql' | sort | head -n -"$KEEP" | xargs -r rm -f
[ "$pruned" -gt 0 ] && log "pruned $pruned dump(s) beyond the $KEEP most recent"

finish OK "$(basename "$DUMP") verified by restore"
