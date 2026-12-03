# Deploy when the hosting accounts are ready

This is a release candidate for a small, operator-managed service. No live deployment has been made. Docker is not installed on the development computer, so the Linux image and sandbox must pass staging checks before public launch.

For the alternative free Render + Neon profile, see [RENDER.md](RENDER.md).
That profile serves the whole app from one origin and supports persistent PostgreSQL
accounts and standard HTTP collection; browser rendering is disabled.

## Architecture

Vercel serves `web/` as static files. The FastAPI service and a separate Playwright worker run on one Linux host with a persistent Docker volume. Collection never runs inside a frontend request. Jobs, records, events, checkpoints and leases survive API/worker restarts in SQLite WAL. Browser collection uses a non-root process, Chromium sandbox and a destination-validating proxy.

This arrangement is chosen for persistent local storage and portable worker processes. It does not require any claim that every Vercel compute product has the same capabilities. See [Vercel build configuration](https://vercel.com/docs/builds/configure-a-build) and [Playwright Docker guidance](https://playwright.dev/python/docs/docker).

## Backend

Use a Linux x86-64 host with Docker Engine, Compose v2, at least 2 CPU cores, 4 GB RAM and a persistent disk. Allow HTTPS inbound through a reverse proxy; the compose API port binds to loopback. Keep the Docker socket, host credentials and private mounts out of worker containers.

1. Copy the release source directory to the host. Copy `.env.example` to `.env` and replace every placeholder. Set exact frontend origins and backend hosts. Generate a random key per workspace with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Keys grant access to all records in their mapped workspace; deliver them privately. Restrict `.env` permissions to the operator.
2. Run `docker compose config --quiet`, then `docker compose build --pull`, then `docker compose up -d`. Do not enable development mode on a public service.
3. Configure DNS and a TLS reverse proxy. `deploy/Caddyfile` is a host-side example; set `SCRIPY_DOMAIN` and follow Caddy's installation/service instructions. The service supports a normal HTTPS reverse proxy without trusting client-supplied forwarding headers.
4. Check `GET /api/v1/health`, then authenticated `GET /api/v1/ready` using `Authorization: Bearer <key>`. Readiness must return 200 with `worker_ready: true`.

The seccomp profile is the official Playwright profile, checked into the release. Chromium's sandbox is enabled; do not solve a failed launch by adding `--no-sandbox`, privileged mode or host networking. Some hosts disable unprivileged user namespaces; choose/configure a compatible host or disable browser loading explicitly until it is fixed.

## Frontend on Vercel

1. Import the repository with **Root Directory `web`**, Framework Preset **Other**, no build command, and Output Directory **`.`**. No npm packages are needed. The included `web/vercel.json` supplies security headers.
2. Set `apiBase` in `web/config.js` to the backend's **public HTTPS origin** (for example `https://api.example.com`). This is public configuration. Never put a workspace key in it. Users can also enter the service origin through Connection settings.
3. Add the final Vercel production/custom origin to `SCRIPY_CORS_ORIGINS` and recreate backend containers. Preview origins need explicit entries; broad wildcard CORS is rejected.
4. Open the frontend, create a user account, save its recovery code, and run the practice bookshop. Operator workspace keys remain available as an advanced option. Refresh the page, reopen Collections, filter a record and download CSV/JSON. Verify an unrelated workspace key cannot access the job.

## Required staging checks

Run `python -m unittest discover -s tests -p "test_*.py"` and `python tests/check_browser.py` from an environment installed with `requirements.lock`. In Linux containers install Chromium first using `python -m playwright install --with-deps chromium`.

Run a real browser job using the production proxy, then stop/restart the worker during another job. Confirm saved rows remain and the expired lease is recovered after 30 seconds, without duplicate records. Three consecutive expired leases stop automatic retries and report a worker failure; manual Resume resets that recovery counter. Verify private URLs (`127.0.0.1`, `169.254.169.254`, RFC1918 and IPv6 loopback), redirects and subresources cannot reach host services. Verify missing keys return 401 and cross-workspace job routes return 404. Test TLS, CORS, backups and the host's sandbox before inviting users.

## Operations

- One worker processes one job at a time. Defaults: five active jobs and 100 saved jobs per workspace; ten submissions/minute; 600 authenticated requests/minute per API process. Collection limits: 100 pages, 10,000 rows, 15 minutes, 100 MB of network traffic, 2,000 destination connections, 10 MB per response and 256 KB per record and 32 MB saved data per job. Limits are intentional and reported. Browser TLS bytes include overhead; HTTP/2 requests can share a connection.
- Cancellation is cooperative. An in-flight request, browser navigation or DNS lookup may need to time out. Lease fencing prevents a stale worker from writing after another worker claims the job. A resumed source may be fetched again; already saved records are deduplicated. Partial jobs with no remaining frontier restart from their source within the same original budgets.
- Finished legacy workspace jobs older than `SCRIPY_RETENTION_DAYS` are removed at worker startup and daily. Account-owned jobs remain until deleted unless `SCRIPY_ACCOUNT_RETENTION_DAYS` is set to a positive value. Export before retention expires. Monitor disk usage and provision disk quotas at the host level; job/row quotas do not constitute a global storage quota.
- Back up with `python tools/backup.py data/scripy.sqlite3 /secure/path/scripy-YYYY-MM-DD.sqlite3`. Inside Docker use `docker compose exec api python tools/backup.py /app/data/scripy.sqlite3 /app/data/backup.sqlite3`, then copy that file off the volume and remove only that backup file after verifying the off-host copy. Use a unique backup name for every run. The script uses SQLite's backup API and checks integrity; do not copy a live `.sqlite3` file alone.
- To restore: stop both services, preserve the existing database and its WAL/SHM files together, place a verified backup at the configured database path with UID/GID 10001 ownership, and restart. Test this on staging first. Never run two independent database copies as one service.
- Rotate keys by temporarily mapping old/new keys to the same workspace, restart API and worker, distribute the new key, then remove the old key and restart again. Keys stay in tab memory; Disconnect clears the browser's displayed records and key. The service origin alone is remembered locally.
- Logs contain job IDs and operational errors. Job activity and reports can include source URLs. Restrict logs, backups and the data volume as user data. Use platform monitoring for container restarts, worker readiness, error rate and disk space. Health checks report state; Docker restart policy alone does not restart an unhealthy but running container.
- Dependency versions are pinned in `requirements.lock`; rebuild with browser installation after upgrades so browser/package versions match. Audit with `pip-audit -r requirements.lock` during each release. Python base-image/OS/browser security updates also require rebuilding and staging verification.

## Scope before a large public launch

This release includes username/passphrase registration, protected account sessions and recovery codes; operator-issued workspace keys remain available. Email verification, emailed recovery, billing and federated login are not configured. See `ACCOUNTS.md` for the account deployment requirements. It supports one host and one shared SQLite volume; use a managed transactional database and queue before distributing services across hosts. API throttling is in-process; enforce a global ingress rate limit/WAF at the reverse proxy for internet-scale use. User-supplied sites execute in sandboxed browser contexts on the worker host; stronger per-job VM isolation and network firewall policies are appropriate for an unrestricted public service.

No collector can promise all data from all sites. Public pages, JavaScript rendering, pagination, feeds and structured endpoints are supported. Authentication, CAPTCHA, paywalls, server refusals, browser incompatibilities and content that needs a site-specific adapter can prevent collection. The report makes gaps and budgets visible. File attachments, PDFs, office files, login sessions and private APIs are outside this release's extraction support.
