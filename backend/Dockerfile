# API + worker + backup image. Build from the project root:  docker build -f backend/Dockerfile -t eko-recon-api .
# Python 3.12: requirements.txt installs unchanged on 3.12 and the full backend test suite passes there (see deploy/RUNBOOK.md). TODO: pin by digest after the first build.
FROM python:3.12-slim-bookworm AS app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends curl tini rsync openssh-client \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --system --create-home --uid 10001 eko

WORKDIR /app/backend

# Packages first: this layer is reused until requirements.txt changes.
COPY backend/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

COPY backend/ /app/backend/
# The permanent SBI master workbook lives outside backend/ (rate_master.py reads ../docs/approved_master).
COPY docs/approved_master/ /app/docs/approved_master/
COPY deploy/ /app/deploy/

# Factory copy of the permanent data (rule master etc.). The entrypoint seeds the data volume from it.
RUN mkdir -p /opt/eko-defaults \
 && cp -a /app/backend/app/data /opt/eko-defaults/data \
 && cp /app/backend/app/data/upload_metadata.template.json /opt/eko-defaults/data/upload_metadata.json \
 && mkdir -p /app/backend/data /backups \
 && chown -R eko:eko /app /opt/eko-defaults /backups

USER eko
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8000/ready || exit 1

ENTRYPOINT ["tini", "--", "sh", "/app/deploy/entrypoint.sh"]
CMD ["api"]

# ---- eko-deploy platform (https://indev.eko.in/revenue-recon/, see eko-deploy.toml) -------------------------------------
# The platform forbids EKO_* names in a project's environment (they belong to the platform), so the app's own fixed EKO_*
# settings are baked in here. Secrets still come from "eko-deploy secret set". Build with: --target eko-platform
FROM app AS eko-platform
ENV APP_ENV=hosted \
    EKO_SINGLE_ORG=true \
    EKO_BEHIND_PROXY=true \
    EKO_READ_ONLY=false \
    EKO_BACKUP_DIR=/backups \
    EKO_BACKUP_KEEP=14 \
    EKO_SECRETS_PATH=/app/backend/data/local_secrets.json \
    TENANT_STORAGE_ROOT=/app/backend/data/tenants \
    MAX_UPLOAD_MB=50 \
    EKO_FORWARDED_ALLOW_IPS=*

# Default image (docker-compose.yml): unchanged.
FROM app
