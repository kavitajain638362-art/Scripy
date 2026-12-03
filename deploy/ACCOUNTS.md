# User accounts and private saved collections

## Use the website

Choose **Create account**, enter a username and a unique passphrase of at least 15 characters, and save the recovery code shown once. Registration signs the user in. Their collections are attached to that account and appear in **Collections** on subsequent logins. Usernames contain 3–32 letters, numbers, underscores or hyphens and are case-insensitive. The application does not collect or verify email addresses.

**My account** provides logout and password change. Password changes require the current password, revoke every old session and issue a fresh current session. **Replace a lost recovery code** uses the current password to issue a new code and invalidate the previous one. **Forgot password?** accepts the saved recovery code and a new password. Successful recovery revokes old sessions and rotates the recovery code; save the new code. Recovery codes cannot be shown again, and email reset links are not configured. Losing both the passphrase and recovery code cannot be resolved through the public website.

The owner admin page remains separate. Signing up never grants owner access. Existing operator workspace keys still work as an advanced connection option and cannot name account workspaces, whose identifiers use a separate namespace.

## Existing local collections

Data collected before accounts is preserved under its original local workspace; it is never assigned to the first signup. The site owner can create their own normal user account, open **My account → Import earlier local collections**, and enter the separate owner key from `data/admin.key`. That explicitly moves the earlier local collections into that account without copying or deleting their records. Saved-job and active-job quotas still apply. An ordinary account or a workspace key cannot perform the import without that owner proof.

The anonymous local workspace is disabled by default, including in the local launcher. `SCRIPY_LOCAL_GUEST=1` is an explicit development-only compatibility option for old integrations. It is rejected in production. Avoid it on shared computers; it exposes only the legacy local workspace, never account-owned data.

## Hosting and sessions

User accounts are enabled by default. Set `SCRIPY_REGISTRATION_OPEN=0` to close new signups while allowing existing users to log in. `SCRIPY_MAX_USERS` defaults to 1,000. `SCRIPY_ACCOUNTS_ENABLED=0` disables account routes; an operator using that configuration needs a different configured access method, such as workspace keys, in production.

Same-origin browser logins use a host-only, HttpOnly, SameSite=Lax cookie scoped to `/api/v1`; production adds Secure. A normal session expires after 24 hours and does not set a persistent cookie age. **Stay signed in for 7 days** explicitly requests a seven-day cookie and server session. At most ten active sessions are retained per account. Logout revokes the current session and clears its cookie. Cookies, passwords and account tokens are not copied into localStorage or sessionStorage.

For persistent sign-in with a separately hosted frontend, expose the frontend and API through the same origin using a host reverse proxy or a hosting rewrite. Configure HTTPS and the exact trusted frontend origins. When the frontend directly calls a different origin, or a browser blocks sign-in cookies, Scripy uses a revocable bearer session held only in that tab's memory. Collections still persist on the server, but the user must sign in again after reloading or closing that tab. No reliance on third-party-cookie availability is required to use the library.

Cookie-authenticated mutations validate the request origin against the service and explicitly configured frontend origins. Cross-site requests with an untrusted Origin are rejected. Bearer API clients do not rely on ambient cookie authentication. HTTPS is required for deployed password use; keep local development bound to loopback. Do not deploy with development mode or expose a development service to public clients.

## Passwords, recovery and limits

Passwords are stored as individually salted scrypt hashes with N=131072, r=8, p=1 and 32-byte outputs. Hash work is limited to one operation at a time per API process to bound memory on small instances. This uses the scrypt configuration described in [OWASP's password-storage guidance](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html). Plaintext passwords and recovery codes are never stored in the database. Recovery codes and session tokens are random 256-bit values, stored only as SHA-256 digests. Credential comparisons use constant-time comparison where appropriate.

Persistent throttles apply to account actions: five attempts per subject per minute, fifteen per peer per minute and sixty total per minute for a given login/recovery/change action. Registration has separate hourly limits of five attempts per username, ten per peer and one hundred total. Wrong-password and unknown-user logins return the same message and perform password-hash work. The existing workspace job, row, page and submission limits continue to apply independently per account. Configure ingress rate limits and disk quotas for public use.

Account collections are retained until the user deletes them by default. Set `SCRIPY_ACCOUNT_RETENTION_DAYS` to a positive day count only if the operator wants automatic expiry; the account panel displays that policy. Legacy operator/local workspaces keep the existing `SCRIPY_RETENTION_DAYS` policy. Accounts, hashes, sessions, collections and audit data share the persistent database and must be included in protected backup/restore operations. Password hashes are not a substitute for restricting database and backup access.

Registration, sign-in, sign-out, password change, recovery and owner-authorized imports create security audit records. The admin dashboard maps account labels to usernames. Authentication bodies, raw passwords, recovery codes, tokens and cookie values stay out of the audit. Usernames are chosen aliases, not verified real-world identities. The site links to its updated security and account privacy notice.

## Verify before launch

Run `python tools/check.py`. The account suite checks two-user isolation for lists, records, exports, reports, cancellation, resume and delete; persistence across API recreation; real worker collection; cookie restoration and CSRF rejection; production cookie flags; logout/expiry; password change; one-time recovery; persisted throttling; registration limits; admin separation; secret-free auditing; account retention; and owner-only import of earlier data. Docker, TLS, reverse-proxy configuration and the chosen hosting environment still need their documented staging checks.
