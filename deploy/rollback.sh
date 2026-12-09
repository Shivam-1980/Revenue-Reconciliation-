#!/bin/sh
# Go back to the version that ran before the last deploy/update.sh (or to a given tag). Nothing is rebuilt.
#
#   sudo sh deploy/rollback.sh          # the previous version
#   sudo sh deploy/rollback.sh 3fa3236  # a specific version (see: docker images eko-recon-api)
#
# Data is kept. If the newer version had changed saved data in a way the old one cannot read, restore the backup that
# deploy/update.sh made just before the update (deploy/RUNBOOK.md, "Restore").
set -eu
. "$(dirname -- "$0")/lib.sh"

[ -f .env ] || die ".env not found"
[ -n "$DC" ] || die "Docker compose is not installed"
TAG=${1:-$(cat .eko_previous_tag 2>/dev/null || true)}
[ -n "$TAG" ] || die "No previous version recorded. Give a tag: docker images eko-recon-api"
docker image inspect "eko-recon-api:$TAG" >/dev/null 2>&1 || die "Image eko-recon-api:$TAG is not on this server"
docker image inspect "eko-recon-web:$TAG" >/dev/null 2>&1 || die "Image eko-recon-web:$TAG is not on this server"

CUR=$(get_env EKO_IMAGE_TAG)
say "Going back from $CUR to $TAG"
set_env EKO_IMAGE_TAG "$TAG"
$DC up -d --no-build
printf 'Waiting for the api to be ready'
wait_healthy 420 && check_local || die "Version $TAG is not healthy either. See: $DC logs api"
echo " ready"
printf '%s\n' "$CUR" > .eko_previous_tag
say "Running $TAG. (deploy/rollback.sh again returns to $CUR.) If you used git, the code folder is still on the new version."
