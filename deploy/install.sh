#!/bin/sh
# First installation on a Linux server that already has Docker (with compose) and nginx.
#
#   sudo sh deploy/install.sh --domain recon.yourcompany.com --admin-email you@yourcompany.com
#
# What it does (safe to run again; nothing that exists is overwritten except the nginx site of this domain):
#   1. checks Docker, compose, nginx, openssl, curl
#   2. creates .env with new random secrets (only when .env does not exist yet)
#   3. builds the images and starts the stack (database, api, worker, backup, web on 127.0.0.1:WEB_PORT)
#   4. writes the nginx site for the domain, gets a Let's Encrypt certificate (certbot) or uses yours
#   5. creates the first administrator (asks for the password; skipped when users exist)
#   6. checks https://domain/health, /ready and that /docs is closed
#
# Options:
#   --domain NAME          public name, must point to this server (required)
#   --admin-email EMAIL    first administrator (asked for a password)
#   --port N               local port of the web container (default 8080; change when 8080 is taken)
#   --certbot-email EMAIL  e-mail for Let's Encrypt expiry notices (by running certbot you accept Let's Encrypt's terms)
#   --ssl-cert FILE --ssl-key FILE   use your own certificate instead of certbot
#   --skip-nginx           only the Docker part (no nginx, no certificate)
#   --skip-admin           do not create an administrator
set -eu
. "$(dirname -- "$0")/lib.sh"

DOMAIN=""; ADMIN=""; PORT=""; CB_EMAIL=""; CERT=""; KEY=""; SKIP_NGINX=0; SKIP_ADMIN=0
while [ $# -gt 0 ]; do
  case "$1" in
    --domain) DOMAIN=$2; shift 2 ;;
    --admin-email) ADMIN=$2; shift 2 ;;
    --port) PORT=$2; shift 2 ;;
    --certbot-email) CB_EMAIL=$2; shift 2 ;;
    --ssl-cert) CERT=$2; shift 2 ;;
    --ssl-key) KEY=$2; shift 2 ;;
    --skip-nginx) SKIP_NGINX=1; shift ;;
    --skip-admin) SKIP_ADMIN=1; shift ;;
    -h|--help) sed -n '2,26p' "$0"; exit 0 ;;
    *) die "unknown option $1 (see --help)" ;;
  esac
done
[ -n "$DOMAIN" ] || die "--domain is required, e.g. --domain recon.yourcompany.com"
echo "$DOMAIN" | grep -Eq '^[A-Za-z0-9.-]+$' || die "--domain must be a plain host name (no https://, no path)"
[ -n "$CERT" ] && [ -z "$KEY" ] && die "--ssl-cert needs --ssl-key"

# ---------------------------------------------------------------------------------------------------- 1. checks
say "Checking the server"
need docker "Install Docker Engine first."
[ -n "$DC" ] || die "Docker compose is not installed (docker compose plugin)."
need openssl "Install openssl."
need curl "Install curl."
docker info >/dev/null 2>&1 || die "Docker is not running or this user may not use it (run with sudo)."
if [ "$SKIP_NGINX" -eq 0 ]; then
  need nginx "Install nginx, or use --skip-nginx."
  [ "$(id -u)" -eq 0 ] || die "Run with sudo: the nginx site and the certificate need root."
fi
echo "Docker: $(docker --version)"; echo "Compose: $($DC version --short 2>/dev/null || $DC version)"

# ---------------------------------------------------------------------------------------------------- 2. .env
if [ -f .env ]; then
  say ".env exists: keeping its secrets"
  [ -n "$PORT" ] && set_env WEB_PORT "$PORT"
  set_env PUBLIC_URL "https://$DOMAIN"
else
  say "Creating .env with new random secrets"
  umask 077
  cp .env.production.example .env
  chmod 600 .env
  set_env PUBLIC_URL "https://$DOMAIN"
  set_env WEB_PORT "${PORT:-8080}"
  set_env POSTGRES_PASSWORD "$(openssl rand -hex 32)"
  set_env PLATFORM_SESSION_SECRET "$(openssl rand -hex 48)"
  set_env PLATFORM_TOKEN_SECRET "$(openssl rand -hex 48)"
  set_env EKO_ENCRYPTION_KEY "$(openssl rand -hex 48)"
  warn "SAVE A COPY of EKO_ENCRYPTION_KEY from $ROOT/.env somewhere safe (password manager). Without it the saved months and backups cannot be opened."
fi
grep -q '^[A-Z_]*=REPLACE_' .env && die ".env still has REPLACE_ values; fill them in (see .env.production.example)"
PORT=$(get_env WEB_PORT); PORT=${PORT:-8080}

# Port free? (only matters when our own web container is not the one using it)
if ! $DC ps -q web 2>/dev/null | grep -q . && (ss -ltn 2>/dev/null || netstat -ltn 2>/dev/null) | grep -Eq "[:.]$PORT[[:space:]]"; then
  die "Port $PORT is already used on this server. Run again with --port <free port>, e.g. --port 8090"
fi

# ---------------------------------------------------------------------------------------------------- 3. Docker stack
TAG=$(code_tag)
set_env EKO_IMAGE_TAG "$TAG"
say "Building the images (tag $TAG). The first build takes a few minutes."
$DC build
say "Starting the stack"
$DC up -d
printf 'Waiting for the api to be ready'
wait_healthy 420 || die "The api did not become healthy. See the log above and: $DC logs api"
echo " ready"
check_local || die "The web container does not answer on 127.0.0.1:$PORT. See: $DC logs web"
echo "Dashboard and API answer on 127.0.0.1:$PORT"

# ---------------------------------------------------------------------------------------------------- 4. nginx + certificate
if [ "$SKIP_NGINX" -eq 0 ]; then
  say "nginx site for $DOMAIN"
  if grep -Eq 'include[[:space:]]+/etc/nginx/conf\.d/\*\.conf' /etc/nginx/nginx.conf 2>/dev/null || [ ! -d /etc/nginx/sites-enabled ]; then
    SITE=/etc/nginx/conf.d/eko-$DOMAIN.conf; LINK=""
  else
    SITE=/etc/nginx/sites-available/eko-$DOMAIN.conf; LINK=/etc/nginx/sites-enabled/eko-$DOMAIN.conf
  fi
  mkdir -p /var/www/certbot "$(dirname "$SITE")"
  BACKUP=""
  [ -f "$SITE" ] && { BACKUP="$SITE.bak.$(date +%s)"; cp "$SITE" "$BACKUP"; }
  enable() { [ -n "$LINK" ] && ln -sf "$SITE" "$LINK"; return 0; }
  restore_and_die() {
    if [ -n "$BACKUP" ]; then cp "$BACKUP" "$SITE"; else rm -f "$SITE" ${LINK:+"$LINK"}; fi
    nginx -t >/dev/null 2>&1 && (systemctl reload nginx 2>/dev/null || nginx -s reload)
    die "$1"
  }
  reload_nginx() { nginx -t || restore_and_die "nginx rejected the configuration (nothing else was changed)"; systemctl reload nginx 2>/dev/null || nginx -s reload; }

  if [ -n "$CERT" ]; then
    CRT=$CERT; CKEY=$KEY
  else
    CRT=/etc/letsencrypt/live/$DOMAIN/fullchain.pem; CKEY=/etc/letsencrypt/live/$DOMAIN/privkey.pem
  fi
  if [ ! -f "$CRT" ]; then
    command -v certbot >/dev/null 2>&1 || die "No certificate for $DOMAIN and certbot is not installed. Install certbot (apt install certbot) or pass --ssl-cert/--ssl-key."
    say "Getting a certificate from Let's Encrypt ($DOMAIN must already point to this server, port 80 open)"
    cat > "$SITE" <<EOF
# temporary: only answers the Let's Encrypt check (deploy/install.sh)
server {
    listen 80;
    listen [::]:80;
    server_name $DOMAIN;
    location /.well-known/acme-challenge/ { root /var/www/certbot; }
    location / { return 503; }
}
EOF
    enable; reload_nginx
    if [ -n "$CB_EMAIL" ]; then CBMAIL="--email $CB_EMAIL"; else CBMAIL="--register-unsafely-without-email"; fi
    # shellcheck disable=SC2086
    certbot certonly --webroot -w /var/www/certbot -d "$DOMAIN" $CBMAIL --agree-tos --non-interactive \
      || restore_and_die "certbot could not get a certificate. Check that $DOMAIN points to this server and port 80 is reachable."
  fi
  sed -e "s/eko\.example\.com/$DOMAIN/g" -e "s#127\.0\.0\.1:8080#127.0.0.1:$PORT#g" \
      -e "s#/etc/letsencrypt/live/$DOMAIN/fullchain.pem#$CRT#" -e "s#/etc/letsencrypt/live/$DOMAIN/privkey.pem#$CKEY#" \
      deploy/nginx/host-nginx-site.conf > "$SITE"
  enable; reload_nginx
  echo "nginx site: $SITE"
  [ -n "$BACKUP" ] && echo "previous version kept as $BACKUP"
fi

# ---------------------------------------------------------------------------------------------------- 5. first administrator
if [ "$SKIP_ADMIN" -eq 0 ] && [ -n "$ADMIN" ]; then
  say "First administrator $ADMIN (skipped when users already exist). Choose a strong password (at least 14 characters)."
  $DC run --rm api python create_platform_admin.py --if-none --email "$ADMIN" --role super_admin
elif [ "$SKIP_ADMIN" -eq 0 ]; then
  warn "No --admin-email given. Create one later: $DC run --rm api python create_platform_admin.py --email you@company.com --role super_admin"
fi

# ---------------------------------------------------------------------------------------------------- 6. checks
if [ "$SKIP_NGINX" -eq 0 ]; then
  say "Checking https://$DOMAIN"
  R="--resolve $DOMAIN:443:127.0.0.1"
  # shellcheck disable=SC2086
  curl -fsS $R -o /dev/null "https://$DOMAIN/health" && echo "health: OK" || warn "https://$DOMAIN/health did not answer"
  # shellcheck disable=SC2086
  curl -fsS $R -o /dev/null "https://$DOMAIN/ready" && echo "ready: OK" || warn "https://$DOMAIN/ready did not answer"
  # shellcheck disable=SC2086
  code=$(curl -s $R -o /dev/null -w '%{http_code}' "https://$DOMAIN/docs" || true); [ "$code" = 404 ] && echo "API documentation closed: OK" || warn "/docs answered $code (expected 404)"
fi

say "Done. Open https://$DOMAIN and sign in."
cat <<EOF
Next:
  - Keep a copy of EKO_ENCRYPTION_KEY (in $ROOT/.env) outside this server.
  - Copy backups off the server: set BACKUP_SYNC_CMD in .env, then: $DC up -d backup
  - Saved months from the old PC: deploy/RUNBOOK.md section 5 (before creating more users).
  - New version later: sudo sh deploy/update.sh      Problem after an update: sudo sh deploy/rollback.sh
EOF
