# V62.6.217: production deployment support (Docker + nginx)

Based on V62.6.216. **No calculation, rule or screen logic changed.** The August and September 2026 results are identical
(every summary figure, the agent-wise and type-wise tables and the supplemental controls were compared before and after).

## Added
- `backend/Dockerfile`, `frontend/Dockerfile`, `docker-compose.yml` (db, api, worker, backup, web), `.env.production.example`, `.dockerignore`, `.gitattributes`.
- `deploy/entrypoint.sh` (Docker secrets via `NAME_FILE`, seeding of the data volume, optional `alembic upgrade head`), `deploy/logging.json` + `app/jsonlog.py` (one JSON line per log event), `deploy/backup/backup_loop.sh` (scheduled encrypted backup, optional copy off the server).
- `deploy/nginx/web/*` (container nginx: rate limits, gzip, cache rules, security headers, `/docs` closed, 60 MB uploads, 300 s timeouts) and `deploy/nginx/host-nginx-site.conf` (TLS on the server's own nginx).
- `/ready` probe (database reachable, data folder writable), next to `/health`. Open over plain HTTP so load balancers can use it.
- `EKO_READ_ONLY=true`: every change through the API is refused for all roles (sign-in/out still work); `/api/version` reports it; the dashboard shows a banner and greys out upload/run/restore/delete buttons (`frontend/src/readonly.js`).
- `EKO_SINGLE_ORG=true`: lifts the hosted "shared files" guard for an instance that serves exactly one organisation; start-up refuses if users of several organisations exist.
- `.github/workflows/ci.yml` (tests, frontend build, `pip-audit`/`npm audit`, image build), `tools/loadtest.js` (k6, read-only), `deploy/RUNBOOK.md`.
- `VITE_API_BASE=same-origin` builds the dashboard to call `/api` on its own address (the local default, port 8000, is unchanged).
- Tests: `backend/tests/test_v626217_production.py` (22 tests).

## Changed
- `tools/package_release.py`: a release now ships the clean `upload_metadata.template.json` as `upload_metadata.json`. Before, it shipped the live file, which records the file names, row counts and hashes of this machine's last uploads.
- Two tests no longer depend on the machine they run on (a real `backend/.env` with Google sign-in; the real run history).
- `docs/HOSTING_HTTPS.md`: removed the outdated statement that an e-mailed code is required in hosted mode.

## Not changed / not included
- Organisations are separated by **one stack per organisation** (own database, volume, backups, address), not inside one stack: the database tables and file paths are not organisation-aware yet.
- The calculation of a month still runs inside the API request (one process, on purpose, because the month's working files are shared on disk).
- The Docker images and the compose stack were **not built or started** on the machine where these files were prepared (no Docker there). Run `deploy/RUNBOOK.md` section 7 on a test server first.

## Audit fixes (deployment and dashboard)
- Client address spoofing: host nginx, `nginx.conf.example` and the Caddyfile overwrite `X-Forwarded-For`/`X-Real-IP` with the real peer address. The web container trusts `X-Real-IP` only from the fixed compose subnet `172.31.250.0/24` (`set_real_ip_from`), so rate limits are per visitor; uvicorn trusts forwarded headers only from the web container (`EKO_FORWARDED_ALLOW_IPS`, fixed address `172.31.250.10`) instead of `*`.
- Rate limits: `/api/auth/session` and `/api/auth/oidc/config-status` use the normal API zone, not the strict sign-in zone. Added `client_body_timeout`, `client_header_timeout` and `limit_conn`; removed the duplicate `Cache-Control` on `/assets/`; catch-all default server on the host nginx example.
- CSP: the two inline scripts of `index.html` moved to `public/theme-init.js` and `public/error-fallback.js`, so the `'self'` script policy works without `unsafe-inline`.
- Dashboard no longer clears the current month on every page load (it only reads status). New admin-only "Clear workspace" menu item with a confirm dialog (hidden for other roles, disabled in read-only mode).
- Dashboard: Refresh while viewing a saved month re-reads that month; Rural/DFS/TAB/m-ATM/Loan-Lead controls are retained when no result is cached; condition-audit failures read `condition_fail`; `money()` keeps the minus sign; regex lookbehind removed; build target `es2019`/`safari14`; CSV export quotes every field and neutralises formula cells; the error boundary and API errors no longer show stack traces or hard-coded `127.0.0.1:8000`/`start.bat` for same-origin builds; `localStorage` reads are guarded; the fetch wrapper compares origins and handles `URL`/`Request` inputs.
- Compose/images: `POSTGRES_PASSWORD` and `PUBLIC_URL` required; fixed compose subnet; web container `cap_drop: ALL` + CHOWN/SETUID/SETGID/NET_BIND_SERVICE + no-new-privileges (not run-tested); api image has `rsync` and `openssh-client`; backup loop checks the sync command exists and skips the copy after a failed backup.
- Entrypoint refreshes `transaction_type_mapping_master.csv` and `rural_transaction_type_mapping.csv` on every start, no longer hides copy errors, and fails if `upload_metadata.json` is missing after seeding.
- CI: `permissions: contents: read` and `timeout-minutes` per job. `tools/package_release.py` skips `.env*` (except `*.example`), all of `backend/data`, and symlinks.
- Python 3.12: base image, CI and requirements note moved to 3.12 after the same pinned packages installed cleanly and the backend suite passed on 3.12. Not changed: image digest pinning (TODO). Nothing was built with Docker or started here.

## Repeat rule and variance remarks (December 2026)
- New `backend/app/services/repeat_rule.py`: a **repeat** is a second or later successful transaction of the same customer account, at the same CSP, of the same type, on the same day. The account column per type is `to` for Money Transfer, AEPS ONUS deposit and ATM deposit, and `from` for AEPS ONUS withdrawal/fund transfer and ATM ONUS withdrawal/fundstransfer. Masked or blank accounts never make a repeat.
- The bank pays such a customer-day as **one** transaction on the **combined amount** (checked on August, September and October 2026). The engine now prices the day's first transaction on the day's total, gives repeats an expected commission of 0, and compares the bank count with **payable = successful - repeats**. If the combined amount falls outside every slab, each transaction is priced on its own and the day is not treated as a repeat.
- New result columns `repeat_transactions`, `payable_transactions`, `repeat_expected_commission`; the CM058 AEPS incentive leaves repeats out. `repeat_rule.py` is part of the engine signature, so cached results are recalculated.
- Variance remarks: plain-words reason for every commission difference (repeats left out, bank paid repeats, similar-type shift, unexplained). Months saved before the repeat rule keep the earlier remark logic until they are re-run.
- Dashboard: the Variance Breakdown card was removed; a saved month is no longer opened automatically on start; "probable repeat" is called "repeat" everywhere.
- Saved months: a month is not stored if the workspace changed during the save, if the transaction file is for another month, or if the transaction and BC files come from different uploads.
- Re-run results with the repeat rule: August 2026 99.08 % (gap Rs 33,229), September 2026 98.77 % (Rs 43,532), October 2026 98.50 % (Rs 56,618).
- Daily/Period analysis now applies the same repeat rule (new columns Repeats and Payable). It also attaches the CSP
  Rural/Urban geography and the bank-proven e-KYC account opening like the monthly run; before, it could price only a few
  transactions (Oct 2026: 128 of 317,920). Its month total now equals the monthly reconciliation's expected commission
  (Sep and Oct 2026 exactly; Aug 2026 differs by Rs 1,284 for 95 Customer Enroll for SSS transactions, which the monthly
  run reports in the PMJJBY/PMSBY supplemental control instead).
- Tests: `backend/tests/test_repeat_rule.py`, `backend/tests/test_variance_remarks.py`, saved-month guards in `backend/tests/test_v626211_saved_months.py`.
