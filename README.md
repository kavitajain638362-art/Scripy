# Scripy web studio 5.0

A usable browser interface for collecting public web pages and structured sources, with the pink retro landing screen, striped Scripy lettering and supplied spider background. The web release is prepared for later deployment; it has not been published.

## Run locally

Python 3.14 and Node.js are used for release verification. On Windows, Chrome or Edge can supply the browser engine; on Linux install Chromium with Playwright.

```powershell
python -m venv .venv-web
.\.venv-web\Scripts\python.exe -m pip install -r requirements.lock
.\.venv-web\Scripts\python.exe tools/dev.py
```

Open **http://127.0.0.1:8000**. After setup, double-click `start_web.bat` to verify both services and open the browser automatically. Keep its launcher running while using the website; reopening it reuses a healthy running instance. Open the HTTP address rather than opening `web/index.html` directly. If `python` is a Windows Store alias, use the installed Python executable or `py -3.14` for the first command. Local development binds to loopback and blocks private collection targets. Press Ctrl+C to stop both services; saved collections stay in `data/scripy.sqlite3`.

Linux/macOS equivalents:

```sh
python3.14 -m venv .venv-web
.venv-web/bin/python -m pip install -r requirements.lock
.venv-web/bin/python -m playwright install --with-deps chromium
.venv-web/bin/python tools/dev.py
```

## Your account and saved collections

Choose **Create account** on the landing page, choose a username and a unique passphrase of at least 15 characters, then save your recovery code. Collections belong to that account and return whenever you log in. **My account** includes logout and password change; **Forgot password?** uses the saved recovery code. No email setup is needed.

Account collections stay saved until the user deletes them by default, within the configured saved-job and storage limits. Sign-in is required for the studio's private data; normal users cannot access the owner admin dashboard. Same-origin sessions survive reload through a protected cookie. Direct cross-origin or cookie-blocked sessions stay in the current tab; signing in again restores the same saved library.

Earlier local collections are preserved. The owner can import them into their own new account through **My account → Import earlier local collections**, using the separate owner key. They are never handed to the first person who registers. See [account operations](deploy/ACCOUNTS.md) for hosting, recovery, retention and migration details.

## Use it

1. Choose **Start scraping**, then paste a public URL. **Try a demo** selects a real practice bookshop; **Collect data** starts the job.
2. Choose Products, Tables, Links, Images, Text, Structured, Custom, Automatic or All data. JSON, CSV, XML, RSS/Atom and plain-text endpoints are recognized directly.
3. Automatic loading tries browser rendering for a JavaScript page. Explicit Browser rendering captures scroll snapshots and supported Load more controls, retaining items removed by virtualized lists. Explore linked pages follows eligible same-origin links within the selected depth.
4. Review saved records, live activity and limits. Collections remain available when the tab closes. Stop preserves records; Resume replays interrupted work with deduplication. Record details show full values.
5. Filter by text or record type and export matching saved data as CSV or JSON. Exports include matching records beyond the 500-row browser preview. Reports record settings, counts, gaps and limits. The API also supports JSONL.

**Maximum data** selects a broad scope of 25 pages, 10,000 rows and up to 30 scroll steps. It uses robots advisory mode. Turn on **Stop on robots rules** when those rules should stop collection. No setting bypasses server access controls or guarantees complete coverage.

## Custom fields and structured data

In Advanced options, set a repeated-record CSS selector such as `article.product_pod`. For Custom mode, column rules can be:

```json
{
  "Name": {"selector": "h3 a", "attribute": "text", "required": true},
  "Price": {"selector": ".price_color"},
  "URL": {"selector": "h3 a", "attribute": "href"},
  "Tags": {"selector": ".tag", "multiple": true}
}
```

Relative link/image attributes resolve against the source URL. JSON Pointer, such as `/data/items`, selects an array in a JSON response. Common array envelopes and next-page links are recognized. Nested objects become named columns; arrays retain their JSON values. Structured mode on HTML extracts JSON-LD. File attachments, PDFs, office documents and authenticated sessions are outside this release's supported extraction formats.

## Owner-only security center

Open **http://127.0.0.1:8000/admin**. The local launcher creates a random owner key in `data/admin.key`; open that private file and paste its contents into the owner sign-in form. Keep this key separate from workspace keys. The dashboard shows live audit activity, failures, collection outcomes, peer addresses, worker health and JSONL log exports. It uses the same frosted glass design as the studio.

All admin data routes require an expiring owner session, including in local development. Sessions last one hour, stay in tab memory, and are revoked by sign-out. Failed owner sign-ins are throttled. The browser child environment excludes service keys and cloud credentials. The owner key and databases are excluded from release archives.

Logs record activity from the time this feature is enabled. Server requests and browser-reported actions are distinguished; workspace labels identify keys, not verified people. The studio links to a security logging notice. Audit records exclude keys, passwords, request bodies, URL query strings, filter text and scraped record contents. Default retention is 30 days or 100,000 events. See [admin operations](deploy/ADMIN.md) for production configuration, rotation and proxy details.

## Later deployment

For the card-free Render route, use **[deploy/RENDER.md](deploy/RENDER.md)**. One
free Render web service serves the entire website and API, with an embedded HTTP
scraping worker and a separate free PostgreSQL database. Browser rendering is
disabled in that profile; free-service sleep and database quotas apply.

Follow **[deploy/README.md](deploy/README.md)** for the complete setup and staging checks.

- **Vercel frontend:** root directory `web`, Other framework, no build command, output `.`. Set the public HTTPS service origin in `web/config.js` or enter it in Connection settings.
- **Persistent backend:** included Dockerfile/Compose configuration runs FastAPI and a separate browser worker on one Linux host with a durable volume. A TLS reverse proxy fronts the API.
- **Account access:** username/passphrase accounts isolate saved jobs and exports. Protected cookies or tab-only bearer sessions support login, logout and recovery. Operator workspace keys remain available as a separate advanced connection.
- **Reliability:** transactional queue, saved records, resumable checkpoints, fenced worker leases, bounded retries, cancellation, idempotent submissions, quotas, retention and consistent SQLite backups.
- **Network controls:** only public HTTP/HTTPS destinations, pinned validated DNS addresses, redirect checks and a browser proxy for subresources; Chromium runs with its sandbox enabled.

This is an operator-managed release candidate. Docker/Linux sandbox, TLS and staging deployment still need verification on the chosen host. User registration is included; multi-host scaling still requires a different database/queue architecture. No scraper can promise all data from every website: login, CAPTCHA, paywalls, refusals and site-specific layouts can leave gaps. The UI and report show those failures instead of treating metadata as a complete product collection.

## Verification and release

```powershell
.\.venv-web\Scripts\python.exe tools/check.py --browser
.\.venv-web\Scripts\python.exe tools/release.py
```

The checks cover extraction, HTTP behavior, durable jobs, worker recovery, API ownership, validation, quotas, exports, structured formats and private-network protections. Browser integration exercises delayed JavaScript, virtualized lists and Load more. The release builder includes only named application source directories and configuration, with SHA-256 checksums; it excludes local datasets, secrets, databases, environments, build output and executables.

`requirements.lock` pins backend dependencies. Audit them before each release with `pip-audit -r requirements.lock`. For backup/restore and key rotation see the deployment runbook. Dependencies, fonts and supplied artwork are documented in **[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)**.

## Existing desktop application

The earlier Windows desktop binaries and user exports are preserved in the checkout. Desktop details are retained in [deploy/DESKTOP-LEGACY.md](deploy/DESKTOP-LEGACY.md). Those existing binaries do not include the new web service. The web source release archive intentionally excludes desktop binaries; the desktop source is included for reference.
