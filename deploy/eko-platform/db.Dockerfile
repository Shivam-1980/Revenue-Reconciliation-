# PostgreSQL for the eko-deploy platform. The platform runs every container as a numeric user >= 1000, so the official image is
# given user 10001 and a data directory (/pgdata, a named volume) that this user owns. The password comes from the secret
# POSTGRES_PASSWORD (eko-deploy secret set revenue-recon POSTGRES_PASSWORD).
FROM postgres:16-alpine
RUN adduser -D -H -u 10001 -s /sbin/nologin pg \
 && mkdir -p /pgdata \
 && chown 10001:10001 /pgdata \
 && chmod 700 /pgdata
ENV PGDATA=/pgdata/data \
    POSTGRES_DB=eko_reconciliation \
    POSTGRES_USER=eko
USER 10001
HEALTHCHECK --interval=10s --timeout=5s --retries=10 CMD pg_isready -h 127.0.0.1 -U eko -d eko_reconciliation || exit 1
