#!/bin/sh
# Encrypted database backup on a schedule, run inside the "backup" container.
#   BACKUP_INTERVAL_SECONDS  seconds between backups (default 86400 = daily)
#   BACKUP_SYNC_CMD          optional command that copies /backups OFF this server after each backup, e.g.
#                            rclone sync /backups remote:eko-backups     or     rsync -a /backups/ backup@host:/srv/eko/
#   EKO_BACKUP_KEEP          how many backups the app keeps (default 14)
set -u
cd /app/backend
# Fail loudly at start when the sync command's first word is not installed (image has rsync and ssh; rclone is not included).
if [ -n "${BACKUP_SYNC_CMD:-}" ]; then
  first=$(printf '%s' "$BACKUP_SYNC_CMD" | awk '{print $1}')
  if ! command -v "$first" >/dev/null 2>&1; then
    echo "{\"level\":\"ERROR\",\"message\":\"BACKUP_SYNC_CMD uses '$first' which is not installed in this image\"}" >&2
    exit 1
  fi
fi
INTERVAL="${BACKUP_INTERVAL_SECONDS:-86400}"
while true; do
  ok=0
  if python backup_database.py create; then
    ok=1
    echo "{\"level\":\"INFO\",\"message\":\"backup created\"}"
  else
    echo "{\"level\":\"ERROR\",\"message\":\"backup FAILED (copy off the server skipped)\"}"
  fi
  if [ "$ok" = 1 ] && [ -n "${BACKUP_SYNC_CMD:-}" ]; then
    if sh -c "$BACKUP_SYNC_CMD"; then
      echo "{\"level\":\"INFO\",\"message\":\"backups copied off the server\"}"
    else
      echo "{\"level\":\"ERROR\",\"message\":\"copy of backups off the server FAILED\"}"
    fi
  fi
  sleep "$INTERVAL"
done
