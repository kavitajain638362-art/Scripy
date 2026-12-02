# Release validation — 2026-12-02

Environment: Windows, Python 3.14.3, Node.js 24.12.0, installed Microsoft Edge, dependency versions in `requirements.lock`.

| Check | Result |
| --- | --- |
| Automated extraction, HTTP, API, storage, security and backup suite | 130 tests passed |
| JavaScript delay, virtualized rows and Load more | Three installed-browser integration scenarios passed |
| Production public-destination browser proxy | Five real book products collected through the proxy |
| Browser UI workflow | 40 real products collected across two pages, filtered and exported to CSV |
| Reload and history | The same saved collection reopened with 40 records |
| Glass workspace styling | Frosted panels, sidebar, metrics and controls checked at desktop and phone sizes; no console errors observed |
| Responsive UI | Phone 390×844 and desktop 1440×900 checked; no page overflow after correction |
| Browser console | No errors observed in the checked workflow |
| Frontend startup regressions | Blocked browser storage, unavailable canvas, offline connection controls and direct-file guidance passed |
| User accounts | Registration, private collection ownership, persistence, worker attribution, cookie flags, CSRF checks, expiry/logout, password change, recovery-code replacement, one-time recovery, throttling and owner-authorized legacy import passed |
| Account browser workflow | Disposable account signup, recovery-code display, two-product collection, reload/session restoration, logout and subsequent login restored the private collection library |
| Account UI regressions | Blocked-cookie fallback, mismatched cookie identity and recovery-code preservation after sign-in errors passed |
| Cross-tab logout | Signing out in a second tab cleared the first tab's private workspace and requested login; no console errors observed |
| Owner-only admin | Workspace-key rejection, disabled-admin rejection, one-hour expiry, sign-out revocation, key rotation, persisted throttling, redaction, deletion history, filters and browser-reported visits passed |
| Admin browser UI | Disposable-key sign-in, live activity, filters, JSONL export, sign-out and phone layout verified; no console errors |
| Live owner setup | Private key file created with owner/SYSTEM Windows ACL; local owner login, redaction and sign-out verified without displaying the key; collections preserved |
| Launcher | Cold startup and reuse of the running website verified; startup waits for API and worker readiness |
| JavaScript syntax / Python compilation | Passed |
| Pinned dependency audit | No known vulnerabilities reported; JSON result stored beside this file |
| Installed dependency compatibility | `pip check` passed |
| Deployment configuration | Compose YAML parsed; bindings, shared settings and seccomp reference checked |
| Linux image / container sandbox / live TLS hosting | Not run: Docker is not installed on the development computer; staging is required |

The dependency advisory result is a point-in-time check of the 23 pinned Python packages. It does not audit the OS image, browser binary, application logic or future advisories. See the deployment runbook for staging and operations.
