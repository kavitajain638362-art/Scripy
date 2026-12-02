# Owner access and activity records

## Local use

Run `start_web.bat` or `python tools/dev.py`. On a fresh start the launcher creates `data/admin.key` once; an existing key is preserved. Open `/admin`, keep the service address at the local website origin, and paste the file's contents into Owner key. Workspace keys cannot access admin data. The development loopback exception for ordinary workspaces never applies to admin routes.

The key file is outside `web/`, excluded by the release builder and `.gitignore`. The launcher automatically restricts this file to the owner's Windows account and SYSTEM on Windows, or mode 0600 on POSIX, including when reusing an existing key. Keep the parent directory restricted to the operator. Keep backups, exports and the database private too. A machine administrator or a compromised host is outside the web app's access-control boundary.

The admin page stores its one-hour session only in tab memory. Reloading or closing the tab requires a new sign-in. Sign out on shared computers; sign-out also revokes the server session. There is no public admin signup or password recovery endpoint. Authentication requires possession of the separate owner key.

## Production configuration

Generate a fresh random key with `python -c "import secrets; print(secrets.token_urlsafe(48))"` and place it in `SCRIPY_ADMIN_KEY` through the backend host's secret configuration. Never put it in frontend config, a URL, a repository or a release archive. It must differ from all workspace keys. Blank configuration disables admin APIs with 404 responses; there is no first-visitor claim mechanism. Local key-file fallback is enabled only in explicit development mode.

The admin shell can be served from the API origin at `/admin`, or from the configured static frontend. It uses the public API origin in `web/config.js`, with the same explicit CORS rules as the studio. Use HTTPS when deployed. Owner sign-in is limited to five attempts per connection peer per minute and 30 total attempts per minute; the counters persist across API restarts.

To rotate the owner key, replace `SCRIPY_ADMIN_KEY` with a new random value and restart services. For local use, replace only `data/admin.key` with a new random key and restart. Existing owner sessions then fail validation because sessions are tied to the configured key version. Do not reuse or publish an old key. Sessions expire after one hour regardless of activity; sign-out immediately removes that session's digest from the database.

## Coverage and retention

The service records visits to its page routes, API actions, authorization failures, collection starts/finishes, reports, export starts, cancellations, resumes and deletions. Selected studio actions and visits are reported by the browser, including when the static frontend is hosted separately. Those reports are explicitly labelled; they may be blocked or forged. The server records its own request outcomes independently. Assets, health checks, preflight requests and successful admin polling are excluded to reduce noise. A client disconnect does not prove an export completed; export events mean it started. A row with status zero has not yet been confirmed, for example after a process crash.

No request bodies, authorization headers, keys, passwords, query strings, clipboard contents, keystrokes, filter text or scraped record contents are stored in the audit. Uvicorn's generic access log is disabled by the provided launch commands so it does not create a separate query-string log. Worker job activity remains separate collection data and may include source URLs. Configure any reverse proxy or hosting logs separately if they could record sensitive query strings.

The main studio links to `/privacy`. Inform users of the operator's security logging and retention. `SCRIPY_AUDIT_DAYS` defaults to 30, accepts 1–365, and cleanup runs at worker startup and daily. A hard 100,000-event cap also removes the oldest records as new activity arrives. Log exports contain the matching retained records at the export's starting boundary, independent of the 500-row UI display limit. Deleted collections do not delete their audit records. Logging begins when enabled; earlier visits and actions cannot be reconstructed.

Peer addresses come from the actual ASGI connection. By default, proxy forwarding headers are not trusted. Behind a reverse proxy you may see the proxy address; do not present it as a verified visitor IP. If the chosen host needs end-client IPs, configure Uvicorn's trusted proxy list for that exact controlled proxy, with network rules preventing direct bypass. Never trust arbitrary public `X-Forwarded-For` headers. Workspace labels identify workspace keys, not verified people; user accounts are labelled by their chosen username, which is still not a verified real-world identity.

An audit row is persisted before a monitored request proceeds; if the initial audit write fails, the request returns 503. Responses finalize status, actor, duration and safe application metadata before sending headers. Collection worker starts and finishes write their audit events in the same SQLite transaction as their state changes. The dashboard exposes read and export routes, with no audit-delete API. Host/database administrators can still change SQLite files; these records are not cryptographically immutable. Use protected off-host backups or an external append-only logging service when independent tamper evidence is required.

The logging scope follows the separation of event metadata and excluded sensitive values described in [OWASP's logging guidance](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html). The chosen implementation and its coverage limits above are specific to Scripy.

## Verify before public launch

Run `python tools/check.py --browser`. Confirm an ordinary workspace key receives 401 from `/api/v1/admin/summary`, `/events` and `/export`, and cannot sign in at `/session`. Check expired and signed-out sessions, owner-key rotation, login throttling, failed-request filters, audit exports and retention. Verify a real collection and deletion leave the expected event IDs without secret values. Rehearse database backup/restore with admin tables included. No emails, external alerts or monitoring service have been configured by this feature; the dashboard refreshes every ten seconds.
