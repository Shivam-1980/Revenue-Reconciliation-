# Shared helpers for deploy/install.sh, update.sh and rollback.sh (sourced, not run).

say()  { printf '\n==> %s\n' "$*"; }
warn() { printf '\n!!  %s\n' "$*" >&2; }
die()  { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

# Project root = the folder that holds docker-compose.yml.
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT" || die "cannot open $ROOT"
[ -f docker-compose.yml ] || die "docker-compose.yml not found in $ROOT"

# docker compose v2 plugin, or the old docker-compose binary.
if docker compose version >/dev/null 2>&1; then DC="docker compose"
elif command -v docker-compose >/dev/null 2>&1; then DC="docker-compose"
else DC=""; fi

need() { command -v "$1" >/dev/null 2>&1 || die "'$1' is not installed. $2"; }

# Read a value from .env (empty when missing).
get_env() { sed -n "s/^$1=//p" .env 2>/dev/null | tail -n 1; }

# Set KEY=VALUE in .env: replaces an existing or commented-out line, else appends. Keeps the file's permissions.
set_env() {
  _k=$1; _v=$2
  if grep -qE "^#? ?$_k=" .env; then
    awk -v k="$_k" -v v="$_v" '
      !done && ($0 ~ "^" k "=" || $0 ~ "^# ?" k "=") { print k "=" v; done=1; next }
      { print }' .env > .env.tmp.$$ && cat .env.tmp.$$ > .env && rm -f .env.tmp.$$
  else
    printf '%s=%s\n' "$_k" "$_v" >> .env
  fi
}

# Image tag for this code: the git commit, else the date and time.
code_tag() {
  # safe.directory: the script runs with sudo while the folder may belong to another user (git refuses that otherwise).
  if git -c safe.directory="$ROOT" rev-parse --short HEAD >/dev/null 2>&1; then git -c safe.directory="$ROOT" rev-parse --short HEAD
  else date +%Y%m%d%H%M; fi
}

# Wait until the api container reports healthy (database ready, data folder writable). $1 = max seconds.
wait_healthy() {
  _max=${1:-300}; _t=0
  while [ "$_t" -lt "$_max" ]; do
    _id=$($DC ps -q api 2>/dev/null)
    _state=$( [ -n "$_id" ] && docker inspect --format '{{.State.Health.Status}}' "$_id" 2>/dev/null || echo starting)
    [ "$_state" = healthy ] && return 0
    [ "$_state" = unhealthy ] && { $DC logs --tail 40 api >&2; return 1; }
    sleep 5; _t=$((_t + 5)); printf '.'
  done
  echo; $DC logs --tail 40 api >&2
  return 1
}

# The dashboard and the API answer through the web container (hosted mode wants https, as the host nginx sends).
check_local() {
  _port=$(get_env WEB_PORT); _port=${_port:-8080}
  curl -fsS -o /dev/null "http://127.0.0.1:$_port/" || return 1
  curl -fsS -o /dev/null -H "X-Forwarded-Proto: https" "http://127.0.0.1:$_port/api/auth/session" || return 1
}
