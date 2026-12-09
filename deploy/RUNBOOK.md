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

> **Tested on a real Linux runner, not yet on your server.** Every push runs GitHub Actions (`.github/workflows/ci.yml`) on Ubuntu:
> backend tests, frontend tests and build, `pip-audit`/`npm audit`, both Docker images, and then the server path itself:
> nginx installed on the host, `deploy/install.sh` with a test certificate, first administrator, sign-in over https through the
> host nginx, `deploy/update.sh` to a new version and `deploy/rollback.sh` back. It does not test your real domain, Let's Encrypt,
> Google sign-in or copying backups off the server: run section 7 (checks) after the first start.

## 1. Install (one command)
Needs: Linux server with Docker Engine + compose plugin, nginx, `git`, `openssl`, `curl`; for a free certificate also `certbot`
(`sudo apt install certbot`). The domain must already point to the server and ports 80 and 443 must be open.

```bash
sudo git clone https://github.com/Shivam-1980/Revenue-Reconciliation-.git /srv/eko && cd /srv/eko
sudo sh deploy/install.sh --domain recon.yourcompany.com --admin-email you@yourcompany.com --certbot-email you@yourcompany.com
```
The script:
1. checks Docker, compose, nginx, openssl and curl;
2. creates `.env` (mode 600) with new random secrets, only if there is no `.env` yet. **Save a copy of `EKO_ENCRYPTION_KEY`
   outside the server**: without it the saved months and backups cannot be opened;
3. builds both images (tagged with the git commit, for roll-back) and starts database, api, worker, backup and web
   (web only on `127.0.0.1:8080`; `--port 8090` when 8080 is taken);
4. writes the nginx site `/etc/nginx/conf.d/eko-<domain>.conf` (or `sites-available` + link), gets a Let's Encrypt certificate
   with certbot (running it accepts Let's Encrypt's terms) or uses yours (`--ssl-cert FILE --ssl-key FILE`), tests with
   `nginx -t` and reloads. If nginx rejects it, the previous site file is put back. Other sites on the server are not touched
   (no `default_server`; `deploy/nginx/host-nginx-catch-all.conf` is optional);
5. creates the first administrator (asks for a password, minimum 14 characters; skipped when users exist);
6. checks `https://<domain>/health`, `/ready` and that `/docs` is closed.

Running it again is safe: `.env`, data and users are kept.

**Moving the saved months from the old PC?** Leave out `--admin-email` on the first run, restore the backup (section 5; it brings the
old users with it), and use the key from the old PC as `EKO_ENCRYPTION_KEY` in `.env` before that restore.

By hand instead of the script: `cp .env.production.example .env && chmod 600 .env`, fill every `REPLACE_...`
(`openssl rand -hex 32`), `docker compose up -d --build`, then put `deploy/nginx/host-nginx-site.conf` into nginx with your domain
and port (instructions at the top of that file).

## 2. Update and roll back
```bash
sudo sh deploy/update.sh      # git pull, database backup, build the new version, restart, check
sudo sh deploy/rollback.sh    # back to the version that ran before (images are kept, nothing is rebuilt)
```
Data volumes are never touched. `docker images eko-recon-api` lists the versions on the server; `deploy/rollback.sh <tag>` goes to a
specific one. If a newer version changed saved data in a way the old one cannot read, restore the backup that `update.sh` made
(section 6, "Restore").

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
| Update to a new release | `sudo sh deploy/update.sh` (section 2) |
| Roll back | `sudo sh deploy/rollback.sh` (section 2) |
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
* Docker images are built by CI and on your server, not on the Windows machine used for development.


## 11. Network trust, real client addresses and known TODOs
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

## 12. Shared EKO rack server (eko-deploy platform, no sudo)
The EKO R730 is shared by many teams, so `deploy/install.sh` is **not** used there. The app runs through the server's own
`eko-deploy` platform at `https://indev.eko.in/revenue-recon/` as an ordinary user (project file: `eko-deploy.toml`,
platform images: `deploy/eko-platform/`, backend build target `eko-platform`).

```bash
# once
eko-deploy init revenue-recon --dir ~/apps/revenue-recon
eko-deploy secret set revenue-recon POSTGRES_PASSWORD        # and DATABASE_URL, PLATFORM_SESSION_SECRET,
                                                              #     PLATFORM_TOKEN_SECRET, EKO_ENCRYPTION_KEY
# every new version (copy the code into ~/apps/revenue-recon first)
eko-deploy deploy revenue-recon
eko-deploy status revenue-recon      # logs: eko-deploy logs revenue-recon --service api
eko-deploy rollback revenue-recon
```
* A changed sidecar (api, worker, backup, db) is not replaced automatically: `eko-deploy recreate-service revenue-recon api`
  **removes** it (volumes are kept) and the next `deploy` creates it again, so the API is down for 1-2 minutes in between.
* The platform forbids `EKO_*` names in the project's environment; the app's fixed `EKO_*` settings are in the `eko-platform`
  stage of `backend/Dockerfile`. Memory for all services together is limited to 4096 MB per user.
* First administrator without a shell: set the secrets `INITIAL_ADMIN_EMAIL` and `INITIAL_ADMIN_PASSWORD`, add them to the api
  `secrets` list, deploy; they are used only while no user exists. Remove both after the first sign-in.
* Moving a laptop installation: set the secret `MIGRATION_RESTORE_TOKEN` (64 random hex characters), add it to the api
  `secrets`, deploy, then upload a bundle (`backup.ekobak` + `files/reconciliation_history/...` + `files/audit/run_log.csv`) in
  chunks to `/api/migration/chunk/<n>`, start `/api/migration/restore` and poll `/api/migration/status` (header
  `X-Restore-Token`; see `backend/app/api/migration_restore.py`). Remove the secret afterwards: the routes then answer 404.
* Like `start.bat` on the laptop, every API start clears the current-month workspace and rebuilds the SBI rule master
  (`EKO_RESET_WORKSPACE_ON_START=false` keeps it). Saved months in the database are not touched.
