# Render profile validation — 2026-12-03

Environment: Windows, Python 3.14.3, PostgreSQL 17 in an isolated loopback test
cluster, Node.js 24.12.0. No real user credentials or datasets were uploaded.

| Check | Observed result |
| --- | --- |
| Full local regression run | 136 passed; 50 PostgreSQL cases skipped in this run because the integration URL was unset |
| Real PostgreSQL run | 49 passed; one SQLite-only file-backup test intentionally skipped |
| Final Render configuration suite | Seven passed, including an additional compatibility case for Render-generated base64 owner keys |
| Frontend checks | Startup/account regressions passed; unavailable browser loading falls back to Standard and shows the capability notice |
| PostgreSQL browser workflow | Logged into a disposable account, collected three real book products with Automatic HTTP loading, and restored its library and cookie session after reload; no console errors observed |
| Persistence after web process shutdown | The disposable account and all three records remained in PostgreSQL |
| Embedded worker | Real fixture collection completed; worker stopped with the API lifespan and saved rows remained readable |
| Blueprint | YAML parsed: one Free Python web service, external database URL, no paid disk or worker/database provisioned |
| Dependency checks | `pip check` passed; updated 26-package advisory audit reported no known vulnerabilities in `dependency-audit-render.json` |
| Public Render/Neon deployment | Not performed yet: account sign-in and private environment configuration are required |

The Render Free profile intentionally disables browser rendering. Local validation
does not establish public uptime, Render memory/CPU performance, Neon quota
headroom, TLS routing or sleep/wake recovery. Complete the public workflow and
redeploy/sleep checks in `deploy/RENDER.md` before inviting users.
