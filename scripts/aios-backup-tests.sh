#!/usr/bin/env bash
# Negative tests for aios-backup.sh, run on vm-428.
#
# A backup script that reports success on a broken backup is worse than no
# backup, because it stops you looking. Each case below breaks exactly one
# thing and asserts the script FAILS -- and fails for the stated reason, not
# incidentally. The last case is a positive control: without it, every other
# case could be passing because the script fails unconditionally.
#
# Usage: ~/projects/aios/scripts/aios-backup-tests.sh
set -uo pipefail

SCRIPT="$HOME/projects/aios/scripts/aios-backup.sh"
WORK="$(mktemp -d)"
PASS=0
FAIL=0

cleanup() { rm -rf "$WORK"; }
trap cleanup EXIT

[ -x "$SCRIPT" ] || { echo "FAIL  $SCRIPT not executable"; exit 1; }

# run_case <name> <expected substring> <command...>
run_case() {
  local name="$1" expect="$2"; shift 2
  local out rc
  out=$("$@" 2>&1)
  rc=$?

  if [ $rc -eq 0 ]; then
    printf 'FAIL  %s\n      script reported SUCCESS on a broken backup\n' "$name"
    FAIL=$((FAIL + 1)); return
  fi
  if ! grep -qF "$expect" <<<"$out"; then
    printf 'FAIL  %s\n      failed, but not for the stated reason\n' "$name"
    printf '      expected: %s\n      got: %s\n' "$expect" "$(tail -1 <<<"$out")"
    FAIL=$((FAIL + 1)); return
  fi
  printf 'PASS  %s\n' "$name"
  PASS=$((PASS + 1))
}

echo "Negative tests for aios-backup.sh"
echo

# 1. The database container is gone. Without this check the script would run
#    pg_dump against nothing and write a 0-byte "backup".
run_case "missing container is caught" "is not running" \
  env AIOS_PG_CONTAINER=no-such-container AIOS_BACKUP_DIR="$WORK/b1" \
      AIOS_BACKUP_STATUS="$WORK/s1" "$SCRIPT"

# 2. A truncated archive. THE case that matters: the file exists, has content,
#    and is worthless. pg_dump can exit 0 and still leave this behind.
#
#    Note where this is caught. `pg_restore --list` reads only the table of
#    contents, which sits at the HEAD of a custom-format archive -- so it
#    happily lists a file whose data was cut off, and step 3 passes. Only the
#    real restore in step 4 catches it. That is the whole case for restoring on
#    every run instead of merely listing the archive.
newest=$(find "$HOME/backups/aios" -name 'aios-*.dump' | sort | tail -1)
if [ -n "$newest" ]; then
  head -c 100000 "$newest" >"$WORK/truncated.dump"
  run_case "a truncated archive is caught (at restore, not list)" "not restorable" \
    env AIOS_BACKUP_DIR="$WORK/b2" AIOS_BACKUP_STATUS="$WORK/s2" \
        "$SCRIPT" --verify-only "$WORK/truncated.dump"

  # 3. A file that is not an archive at all.
  printf 'this is not a postgres dump\n' >"$WORK/garbage.dump"
  run_case "a non-archive file is caught" "corrupt or truncated" \
    env AIOS_BACKUP_DIR="$WORK/b3" AIOS_BACKUP_STATUS="$WORK/s3" \
        "$SCRIPT" --verify-only "$WORK/garbage.dump"

  # 4. Positive control: the real dump must still verify. If this fails, the
  #    three cases above prove nothing.
  out=$(env AIOS_BACKUP_DIR="$WORK/b4" AIOS_BACKUP_STATUS="$WORK/s4" \
          "$SCRIPT" --verify-only "$newest" 2>&1)
  if [ $? -eq 0 ] && grep -q "still restores" <<<"$out"; then
    printf 'PASS  %s\n' "a real dump still verifies"
    PASS=$((PASS + 1))
  else
    printf 'FAIL  %s\n      rejected a valid dump\n      got: %s\n' \
      "a real dump still verifies" "$(tail -1 <<<"$out")"
    FAIL=$((FAIL + 1))
  fi
else
  printf 'SKIP  no dump in ~/backups/aios to corrupt -- run aios-backup.sh first\n'
fi

# 5. A missing dump path in verify-only mode must not be silently "fine".
run_case "a missing dump file is caught" "no such dump" \
  env AIOS_BACKUP_DIR="$WORK/b5" AIOS_BACKUP_STATUS="$WORK/s5" \
      "$SCRIPT" --verify-only "$WORK/does-not-exist.dump"

echo
printf '%d passed, %d failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
