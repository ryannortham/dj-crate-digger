# Owner login and API security

One owner controls this installation. Authentication is always required, including direct backend
requests. The public shell, static assets, health check and authentication bootstrap expose no
library data. An unconfigured installation refuses library access even with its integration key.

## First setup and recovery

Configure `api.public_origin` to the exact HTTPS origin (scheme, hostname and optional port, with
no trailing slash). Terminate TLS at your existing reverse proxy. Set `api.trusted_proxies` to
only its addresses or narrowly scoped networks. Forwarded headers from other addresses are ignored;
origin validation uses the configured origin, never a forwarded Host. Keep the backend port private.
Cookies remain Secure on the proxy's internal HTTP hop. No local-address authentication bypass exists.

Issue a claim code at the container terminal:

```sh
docker compose exec crate-digger crate-digger owner setup-code
```

The random code expires in 15 minutes, works once and is only printed to that terminal. A new code
invalidates the old one. Open the configured origin, enter the code and choose a username and a
password of at least 8 characters. Setup signs you in. No public registration is available once
configured. Paste and password managers are supported. Login and setup use generic credential
errors and temporary five-minute throttles by account and address.

For recovery, prepare a private password file (mode 0600) using your local secret manager, then
redirect it without putting the password in command arguments, shell history or logs:

```sh
docker compose exec -T crate-digger crate-digger owner reset-password < /private/new-password
```

Remove that local file after use. Recovery never disables authentication and revokes every browser
session. Both owner commands support `--json`; only setup-code prints a secret. Commands never prompt.

For explicit loopback development only, set `api.development: true` and
`api.public_origin: http://127.0.0.1:8000`. Vite development uses the same setting with its browser
port (normally 5173); its API proxy remains on port 8000. Production defaults require HTTPS.

## Sessions and sign-in

Unremembered sessions expire after 12 hours and use a browser-session cookie. Remember me sets a
persistent cookie and a fixed 30-day lifetime. Neither lifetime slides. SQLite stores only hashed
opaque verifiers, so unexpired sessions survive container recreation. Passwords use individually
salted Argon2id hashes. Cookie mutations require both an origin match and a CSRF token; login and
setup first obtain a short-lived signed bootstrap CSRF token from `/api/auth/state`.

In **Settings → Account**, choose **Change username**, **Change password** or **Log out**.
Confirm your current password before changing your username or password. The app remembers
that confirmation for up to five minutes in Account. Changing or resetting your password
signs you out of every browser. **Log out this browser** ends only the current session.
**Log out all browsers** asks for confirmation before ending every session. The integration
key cannot perform owner operations, and cookies cannot authenticate MCP.

Session expiry hides the app and returns to login, keeping the intended URL and in-memory settings
drafts. Explicit logout clears drafts and query caches across tabs, and stops playback and reconnects.
The server checks active audio/SSE credentials every ten seconds, including idle responses, and
terminates revoked or expired streams within the required 30-second bound. Audio already delivered
cannot be recalled. Background digging, downloads and collection credentials are independent.

## Instance API key and upgrades

Open **Settings → Connections → MCP** and confirm your current password to reveal or
regenerate the API key. API and MCP clients send `Authorization: Bearer <key>`. The key
grants administrator API access with no client scopes. Regeneration requires confirmation
and invalidates the old key immediately. Replace it in every client.

On first startup, the app imports the resolved legacy `api.token` value once, including
any explicit application-factory override.
Otherwise a random key is generated. The authoritative file is beside the database, named
`<database filename>.api-key`, mode 0600. Keep the database and this file together in private backups.
A SQLite migration marker prevents re-import after rotation; a missing managed file fails startup
instead of silently restoring an old credential. The adjacent lock file serialises file operations
between processes.

Rotation writes a private temporary file, flushes it and atomically replaces the authoritative file.
Failed writes preserve the old active key. Verification reads the managed file, so rotation takes
effect immediately across workers and after restart, without a grace period. Raw keys are never
stored in SQLite or returned by ordinary endpoints. **Connections → MCP** shows when a legacy input is ignored.
Remove `CRATE_DIGGER_TOKEN` or the obsolete token mount after migration. Other integration secrets
retain environment-before-file precedence. Fresh installations generate only the app-managed key; legacy key inputs are never regenerated.

## Integration seams and acceptance handoff

`require_browser_owner(request, recent_password=False)` guards host-management routes. The optional
`create_app(..., enrolment_verifier=...)` callback can authenticate only the exact
`POST /api/collection-hosts/register` route. The default collection-host verifier checks the
short-lived enrolment bearer before parsing registration credentials. Registration supports
idempotent retries of the same attempt. No callback grants access to other paths, methods or
account settings.

Automated tests exercise isolated SQLite setup races, expiry, CSRF/origin rejection, session and key
persistence, rotation failures, production cookie flags on an HTTP hop, idle-stream termination and
Chromium owner flows at desktop/phone widths. Existing library browser fixtures now sign in through
real owner endpoints; fully mocked UI fixtures explicitly model the authenticated state.

Integrated local-main verification on 15 November 2026 built development image
`sha256:1e045ac2ab909befcc3f2f995292b60194361a04c5c6411c1fb953f4f1eff1f5`
and passed `scripts/smoke_container.py` with disposable volumes: non-root browser/audio,
persisted owner session/key/settings, managed secrets and missing-volume protection. The smoke
controller used the Docker host network because this workspace cannot reach the daemon host’s
published loopback ports. A second disposable image added **fixture archives**, then passed the
release smoke gate requiring both owner-only downloads, denial of anonymous/integration-key
access and matching SHA-256 checksums after container replacement. This establishes HTTP delivery,
not native Mac packaging. All smoke containers/volumes and the fixture image were removed.

Full `make verify` passed on 15 November 2026 after correcting the Linux browser test
runtime: **1,338 backend tests, 221 frontend unit tests, all 832 browser cases and 25 host tests**,
plus lockfile, lint/type, dead-code, duplication and dependency-security checks. The prior
filter-motion test race is fixed and passed in this complete run. Earlier Linux host bundle
and disposable container checks remain valid; no application code changed in this follow-up.

The eight earlier Firefox media failures were runner failures, not playback regressions.
A minimal generated-WAV page reproduced the stall independently of the app. Firefox's utility
audio-decoder process crashed with `Sandbox: chroot: EPERM` and
`NS_ERROR_DOM_MEDIA_REMOTE_CRASHED_UTILITY_ERR`; this workspace also had no usable audio output.
The Linux browser fixture now starts an isolated PulseAudio null sink and cleans it up on success
or failure. CI installs PulseAudio. All 57 focused media/fixture checks passed before the complete
verification run, preserving real decoding, seeking, preloading and native ended-event assertions.

This restricted workspace required test-only `MOZ_DISABLE_CONTENT_SANDBOX=1`,
`MOZ_DISABLE_RDD_SANDBOX=1` and `MOZ_DISABLE_UTILITY_SANDBOX=1`. These are explicit command
environment settings, not fixture, CI or deployment defaults. See
[Linux verification setup](verification.md#linux-browser-audio-and-restricted-workspaces).
No media tests are skipped or marked non-blocking. Actual GitHub Actions execution and physical
Mac/Windows acceptance remain unverified; [release operations](releasing.md) owns that handoff.

Before public cut-over, test the actual HTTPS proxy:
review every route, trusted proxy addresses, cookie flags, exposed ports, authenticated audio ranges
and idle/reconnecting SSE. Verify password-manager filling and playback on physical desktop/phone
browsers, container recreation and both remembered lifetimes. Those deployment/hardware checks are
separate from synthetic browser acceptance and require the deployment owner; this change does not
activate ingress or access live library data.
