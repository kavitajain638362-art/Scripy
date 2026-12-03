# Free Render deployment with persistent accounts

This profile serves the landing page, workspace, admin page, API and one worker
from a single Render URL. No Vercel deployment or frontend API configuration is
needed. Use it for a small public demo, subject to both providers' free limits.

## What the free profile supports

- Registration, login, recovery codes, private saved collections and owner audit.
- Public HTML pages, products, links, tables, text, images, JSON, CSV, XML and feeds.
- PostgreSQL stores accounts, sessions, jobs, checkpoints, records and audit data
  outside Render's ephemeral filesystem. Local data is never uploaded automatically.
- One worker runs alongside the API and shuts down cooperatively. Interrupted jobs
  retain records/checkpoints and recover through the existing lease mechanism.
- Browser rendering is disabled. Sites requiring JavaScript execution, login,
  CAPTCHA or a site-specific extractor may not yield useful content.

Render Free sleeps after 15 minutes without inbound traffic and can restart at
any time. Cold starts can take about a minute. Queued work continues after the
service wakes; this is not an always-on worker or a production uptime promise.
Do not add artificial traffic to defeat sleeping. Render may suspend unusually
high service-initiated public network traffic, which also limits scraping volume.
See [Render Free](https://render.com/docs/free).

## 1. Create a free database

Create a free [Neon](https://console.neon.tech/) account/project, choosing a region
near the Render service. In **Connect**, select a PostgreSQL connection string
for the project and enable pooling if offered. Keep `sslmode=require` or stronger.
The database URL contains a password: enter it only in Render's private environment
settings, never GitHub, `web/config.js`, screenshots, or chat.

Use Neon's **Free** plan. Its compute, storage and transfer quotas can suspend
database access when exhausted; check the current [Neon plan limits](https://neon.com/docs/introduction/plans).
The worker checks for work every ten seconds while Render is awake, so its database
does not stay idle during those periods. Both free quotas matter. Export important
collections and keep separate database backups.

Do not use Render Free Postgres for durable user accounts: it expires after
30 days. Do not attach a paid disk or provision a paid worker to follow this guide.

## 2. Create one Render web service

Sign in to [Render](https://dashboard.render.com/) and choose **New → Web Service**.
Connect the existing `kavitajain638362-art/Scripy` GitHub repo and branch `main`.
Use manual service creation if a Blueprint flow requests a payment method.

| Setting | Value |
| --- | --- |
| Runtime / Language | Python 3 |
| Root Directory | Leave empty (repository root) |
| Build Command | `pip install -r requirements.lock` |
| Start Command | `python -m scripy_server.render` |
| Instance Type | Free |
| Health Check Path | `/api/v1/health` |

Add private environment variables before the first deploy:

| Variable | Value |
| --- | --- |
| `PYTHON_VERSION` | `3.14.3` |
| `DATABASE_URL` | Private Neon PostgreSQL URL, including TLS option |
| `SCRIPY_ADMIN_KEY` | Generate a random secret in Render; do not reuse a user password |
| `SCRIPY_ENV` | `production` |
| `SCRIPY_EMBEDDED_WORKER` | `1` |
| `SCRIPY_BROWSER_ENABLED` | `0` |
| `SCRIPY_MAX_USERS` | `100` |
| `SCRIPY_MAX_ACTIVE_JOBS` | `2` |
| `SCRIPY_MAX_SAVED_JOBS` | `20` |
| `SCRIPY_AUDIT_DAYS` | `7` |

`render.yaml` contains the equivalent free-service settings. It does not create a
database, paid disk or paid worker. The launcher refuses missing PostgreSQL storage
and browser-enabled Free configuration. Render's supplied external URL configures
the exact allowed host and origin; HTTPS account cookies stay on the same origin.
Use one API process. Leave development mode and anonymous local access disabled.
If a custom domain is added later, add it to `SCRIPY_ALLOWED_HOSTS` and its exact
HTTPS origin to `SCRIPY_CORS_ORIGINS`, then redeploy.

## 3. Verify the public deployment

Open the generated `https://...onrender.com` URL. Create a normal account yourself
and save its recovery code, then run the practice bookshop. Reload and log back in
to confirm the saved collection returns. Check `/admin` using the separate owner
key from Render's environment. Test that a second user cannot open the first
user's job, records, exports or admin data. Verify saved data remains after a
manual redeploy and sleep/wake. Stop inviting users if those checks fail.

The private local database and owner key remain on your computer. Migrating them
requires a separate explicit database migration; the local import button does not
transfer records between different database servers.

## Testing and upgrades

Run `python tools/check.py` for SQLite/local regressions. To exercise the same
account, admin, API and queue behavior on PostgreSQL, set
`SCRIPY_TEST_POSTGRES_URL` to a disposable test cluster with CREATE DATABASE rights
and run `python -m unittest discover -s tests -p test_postgres.py`. Each test creates
and removes only its own randomly named `scripy_test_...` database. Never point
this at a live user's database. PostgreSQL backups use the provider's backup
facilities or `pg_dump`; `tools/backup.py` is for SQLite only.

Larger paid hosting can use the existing Docker API/worker profile and browser
rendering after its sandbox and resource checks pass. PostgreSQL support alone
does not remove the app's quota, network or single-writer throughput limits.
