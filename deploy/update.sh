#!/bin/sh
# Install a new version on the server. Data (database, saved months, uploads, backups) is kept.
#
#   sudo sh deploy/update.sh            # git pull, backup, build, restart, check
#   sudo sh deploy/update.sh --no-pull  # the new files were copied by hand
#
# Before the update a database backup is made. The previous images stay on the server, so
# deploy/rollback.sh can go back to them in a minute if the new version has a problem.
set -eu
. "$(dirname -- "$0")/lib.sh"

PULL=1
[ "${1:-}" = "--no-pull" ] && PULL=0
[ -f .env ] || die ".env not found: run deploy/install.sh first"
[ -n "$DC" ] || die "Docker compose is not installed"

OLD=$(get_env EKO_IMAGE_TAG); OLD=${OLD:-latest}

if [ "$PULL" -eq 1 ] && [ -d .git ]; then
  say "Getting the new version (git pull)"
  git -c safe.directory="$ROOT" pull --ff-only || die "git pull failed (local changes on the server?). Nothing was changed."
fi
NEW=$(code_tag)
if [ "$NEW" = "$OLD" ] && docker image inspect "eko-recon-api:$NEW" >/dev/null 2>&1; then
  say "Already on $NEW: rebuilding anyway"
fi

if $DC ps -q api 2>/dev/null | grep -q .; then
  say "Database backup before the update"
  $DC exec -T api python backup_database.py create || die "Backup failed: update stopped, nothing was changed."
fi

say "Building $NEW (current: $OLD)"
set_env EKO_IMAGE_TAG "$NEW"
if ! $DC build; then
  set_env EKO_IMAGE_TAG "$OLD"
  die "Build failed: still running $OLD, nothing was changed."
fi
printf '%s\n' "$OLD" > .eko_previous_tag

say "Restarting with $NEW"
$DC up -d
printf 'Waiting for the api to be ready'
if wait_healthy 420 && check_local; then
  echo " ready"
  say "Updated to $NEW. Previous version $OLD kept for: sudo sh deploy/rollback.sh"
  docker image prune -f >/dev/null 2>&1 || true      # only untagged leftovers; tagged versions stay for roll-back
else
  warn "The new version $NEW is not healthy. Go back with:  sudo sh deploy/rollback.sh"
  exit 1
fi
