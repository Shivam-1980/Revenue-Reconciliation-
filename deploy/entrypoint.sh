#!/bin/sh
# Container entrypoint. Usage: entrypoint.sh api | worker | backup | <any command, e.g. python create_platform_admin.py ...>
set -eu

# 1) Docker secrets: FOO_FILE=/run/secrets/foo  ->  FOO=<content of the file> (only when FOO is not already set).
for name in $(env | sed -n 's/^\([A-Za-z0-9_]*\)_FILE=.*/\1/p'); do
  file=$(printenv "${name}_FILE")
  current=$(printenv "$name" || true)
  if [ -z "$current" ] && [ -f "$file" ]; then
    value=$(cat "$file")
    export "$name=$value"
  fi
done

# 2) Seed the data volume. Permanent masters are always refreshed from the image (so an update ships new rules);
#    everything else (uploads, saved results, upload_metadata.json) is only created when missing, never overwritten.
DATA=/app/backend/app/data
FACTORY=/opt/eko-defaults/data
mkdir -p "$DATA"
for d in rate_master expected_commission_rule; do
  if [ -d "$FACTORY/$d" ]; then mkdir -p "$DATA/$d"; cp -a "$FACTORY/$d/." "$DATA/$d/"; fi
done
# Other permanent masters (shipped with the image, same rule as rate_master).
for f in transaction_type_mapping_master.csv rural_csp/rural_transaction_type_mapping.csv; do
  if [ -f "$FACTORY/$f" ]; then mkdir -p "$(dirname "$DATA/$f")"; cp -f "$FACTORY/$f" "$DATA/$f"; fi
done
# Everything else only when missing. Errors are NOT masked: a failed seed must stop the container.
# (coreutils >= 9.2 returns 1 when cp -n skips existing files, so a non-zero status is only logged; the real check is below.)
cp -an "$FACTORY/." "$DATA/" || echo '{"level":"WARNING","message":"cp -n skipped existing files or reported an error while seeding"}' >&2
if [ ! -f "$DATA/upload_metadata.json" ]; then
  echo '{"level":"ERROR","message":"upload_metadata.json missing after seeding the data volume"}' >&2
  exit 1
fi

# 3) Optional schema migration (alembic). The app also creates missing tables itself on start.
if [ "${EKO_RUN_MIGRATIONS:-false}" = "true" ] && [ "${1:-api}" = "api" ]; then
  python -m alembic upgrade head
fi

cmd="${1:-api}"
case "$cmd" in
  api)
    shift || true
    # 4) Same as start.bat on the laptop: every (re)start of the API begins with a clean current-period workspace (fresh uploads are
    #    requested) and rebuilds the normalised SBI rule master from the permanent rule book. Saved months in the database are untouched.
    #    EKO_RESET_WORKSPACE_ON_START=false keeps the workspace across restarts.
    if [ "${EKO_RESET_WORKSPACE_ON_START:-true}" = "true" ]; then
      python /app/backend/reset_initial_data.py
    fi
    exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 \
      --proxy-headers --forwarded-allow-ips "${EKO_FORWARDED_ALLOW_IPS:-172.31.250.10}" \
      --log-config /app/deploy/logging.json "$@"
    ;;
  worker)
    exec python -m app.services.platform_worker
    ;;
  backup)
    exec sh /app/deploy/backup/backup_loop.sh
    ;;
  *)
    exec "$@"
    ;;
esac
