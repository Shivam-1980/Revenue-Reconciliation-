# Production runbook (Docker + nginx)

This stack runs **one organisation per stack**: its own PostgreSQL, data volume, backups and web address.
The application's rule "legacy business pages are blocked in hosted mode" exists to stop two organisations sharing files.
With `EKO_SINGLE_ORG=true` (set in `docker-compose.yml`) that guard is lifted, and the app **refuses to start** if the
user table holds users of more than one organisation.

```
Browser --https--> host nginx (TLS) --> web container (nginx: dashboard + /api proxy, rate limits)
                                            |--> api container (FastAPI, 1 process)  --> db (PostgreSQL 16)
                                            |--> worker (background jobs)             --> same db / volumes
                                            '--> backup (daily encrypted backup, optional copy off the server)
```

> **Tested on a real Linux runner, not yet on your server.** The machine used to prepare these files has neither Docker nor Linux, but
> every push runs GitHub Actions (`.github/workflows/ci.yml`) on Ubuntu: the backend tests on Python 3.12, the frontend tests and build,
> `pip-audit` and `npm audit`, a build of both Docker images, and a start of the whole compose stack (database, api, worker, backup,
> web) with a request through nginx. That proves the images build and the stack starts. It does not test your domain, TLS,
> Google sign-in, real data volume or backups off the server: do the first deployment on a test server and run section 7 (checks)
> before using it for real.

## 1. One-time server preparation
1. Docker Engine + the compose plugin, and nginx, are installed (you have these).
2. Copy the project folder to the server, for example `/srv/eko/`.
3. `cp .env.production.example .env && chmod 600 .env`, then fill in every `REPLACE_...` value
   (`openssl rand -base64 48` makes a good secret; for `POSTGRES_PASSWORD` use `openssl rand -hex 32`). `POSTGRES_PASSWORD` and `PUBLIC_URL` are mandatory: compose refuses to start without them. **Save a copy of `EKO_ENCRYPTION_KEY` somewhere else.**
4. nginx on the server: copy `deploy/nginx/host-nginx-site.conf`, replace the domain, get a certificate
   (`certbot --nginx -d your.domain`), then `nginx -t && systemctl reload nginx`.

## 2. Start
```bash
docker compose up -d --build
docker compose ps                      # api should become "healthy" after about a minute
curl -fsS http://127.0.0.1:8080/ready  # {"status":"ready",...}
```

## 3. First administrator and users
```bash
docker compose run --rm api python create_platform_admin.py --email you@company.com --role super_admin
docker compose run --rm api python create_platform_admin.py --email viewer@company.com --role viewer
```
Roles: `viewer` (read only), `operator`, `org_admin`, `super_admin`.

## 4. Read-only mode
Set `EKO_READ_ONLY=true` in `.env`, then `docker compose up -d api worker`.
Nothing can be uploaded, run, restored or deleted by anybody; sign-in stays possible. The dashboard shows a yellow banner and greys out those buttons.
Set it back to `false` to work again. Use it for a server that only shows finished months.

## 5. Bring August / September onto the server
On the old PC: `python backup_database.py create` (in `backend`), copy the `.ekobak` file **and** the key
(`python backup_database.py export-key --out key.txt`). On the server put the same key in `EKO_ENCRYPTION_KEY`, copy the
file into the backup volume, then do this **before** creating users on the server (the restore brings the old users with it):
```bash
docker compose cp eko_backup_XXXX.ekobak api:/backups/
docker compose run --rm api python backup_database.py restore /backups/eko_backup_XXXX.ekobak --force
```
(`--force` is needed because the app already created its empty tables on the first start.) The saved months come back inside the database; the current-month working files are not part of the backup.

## 6. Day to day
| Task | Command |
|---|---|
| Logs (one JSON line per event) | `docker compose logs -f api` |
| Update to a new release | copy the new files, `docker compose up -d --build` (data volumes are kept) |
| Roll back | set `EKO_IMAGE_TAG` to the old tag (build with a tag first), `docker compose up -d` |
| Backup now | `docker compose run --rm api python backup_database.py create` |
| Restore | `docker compose run --rm api python backup_database.py restore <file> [--force]` |
| Stop everything | `docker compose down` (add `-v` ONLY to delete all data) |

**Backups:** the backup container makes one encrypted backup a day into the `eko_backups` volume, which is on the *same server*.
Set `BACKUP_SYNC_CMD` (rsync / rclone) so a copy also leaves the server, and test a restore once.

## 7. Checks after the first start
1. `curl -fsS https://your.domain/health` and `/ready` work.
2. `https://your.domain/docs` gives 404 (documentation is closed in production).
3. Sign-in works; after 5 wrong passwords the account is locked.
4. Upload one month, run the reconciliation, check the totals against your Excel.
5. With `EKO_READ_ONLY=true`, an upload gives "read-only mode" and a viewer sees the banner.
6. `docker compose restart api` and confirm the saved months are still there.
7. Optional load test: `k6 run -e BASE=https://your.domain -e EMAIL=viewer@company.com -e PASSWORD=... tools/loadtest.js`

## 8. More than one organisation
Each organisation gets its **own stack**: copy the project folder (or only `.env` + `docker-compose.yml`), set a different
`COMPOSE_PROJECT_NAME`, `WEB_PORT`, `PUBLIC_URL`, passwords and `EKO_ENCRYPTION_KEY`, and add one `server { }` block to the host
nginx for its domain. Nothing is shared between stacks. A single stack with several organisations inside is **not** supported yet:
it needs the database tables and file paths to be organisation-aware (see "What is not included").

## 9. Sizing
One reconciliation of about 300,000 transactions takes about 40 seconds and 1-2 GB of memory. The api runs **one process on
purpose**: the monthly working files are shared on disk, and two simultaneous runs of the same month would overwrite each other.
Several people can read results at the same time while a run is going. Give the server at least 4 GB RAM and 2 CPUs per stack.
To handle more organisations or more users, add stacks (section 8) rather than api copies.

## 10. What is not included (be aware)
* **No automatic fail-over / multi-server cluster.** One stack runs on one server; PostgreSQL is a single container.
* **No organisation separation inside one stack** (see section 8). The hosted multi-organisation workflow still accepts normalized CSV only.
* The in-memory rate limiter is per process (fine with one api process).
* The calculation of a month still runs inside the api request (not through the job queue); nginx allows 300 seconds for it.
* Docker images were not built on the preparation machine (see the note at the top).


## 8. Network trust, real client addresses and known TODOs
- **Client address chain.** Host nginx sets `X-Real-IP` and `X-Forwarded-For` to `$remote_addr` (overwrite, never append). The web
  container trusts `X-Real-IP` only from the fixed compose subnet `172.31.250.0/24` (`set_real_ip_from` in `deploy/nginx/web/default.conf`),
  so rate limits are per visitor. uvicorn trusts `X-Forwarded-*` only from the web container (`EKO_FORWARDED_ALLOW_IPS`, default
  `172.31.250.10`, fixed in `docker-compose.yml`). If the subnet clashes with your network, change it in compose, `default.conf` and `EKO_WEB_IP`.
- **Web container capabilities.** `cap_drop: ALL` plus CHOWN, SETUID, SETGID, NET_BIND_SERVICE and no-new-privileges. Not run-tested here:
  if nginx fails to start, add `DAC_OVERRIDE` and report it.
- **Backups off the server.** The api image contains `rsync` and `ssh`; `rclone` is not included, and the backup container exits at start when the
  first word of `BACKUP_SYNC_CMD` is missing. Nothing is copied after a failed backup.
- **Python 3.12 (done on Windows, image not built).** The images now use `python:3.12-slim-bookworm`. `requirements.txt` installs unchanged on 3.12, the
  full backend suite passes on 3.12 (589 passed, 8 skipped) and a real September run gives the same output as on 3.10. The Docker image itself has not
  been built on this Windows machine, but the CI job builds them on Linux; all pinned wheels, including `pgserver`, have manylinux builds.
- **TODO image digests.** Base images are pinned by minor tag (`python:3.12`, `node:22`, `nginx:1.27`, `postgres:16`), not by digest. Pin
  `@sha256:...` digests after the first successful build on your server.
