# Native collection hosts

Connections → Collection hosts connects the app to a native service over private HTTPS.
The native service owns the version 1 snapshot contract and vendor readers; the app imports
validated snapshots and never opens or modifies the remote library. Remote file paths are
provenance, not container paths. Existing local collection configuration remains supported.

1. Download the native installer for the computer holding the library. Release packaging can
   expose installers with `collection_hosts.installers.macos` and `.windows` file paths in
   infrastructure configuration (for example `/opt/collection-host/installers/host.pkg`). The
   app serves only these configured files to the owner; it does not fetch installer URLs.
2. From the app's public HTTPS origin, choose **Add collection host** and open the downloaded
   pairing file in the native host within 15 minutes. The file is a temporary credential;
   do not paste it into shell arguments, logs or URLs. Registration uses ordinary verified HTTPS.
3. When the host appears, enter its container-reachable HTTPS address and **Test**. Test only
   enumerates libraries. It does not extract a snapshot, import, judge or contact providers.
4. Select libraries and save. If moving an existing local library, rehearse and apply its
   migration instead of adding it as an independent library. The next normal collection sync
   imports every selected instance. Unavailable discovery entries stay selected.

The release container includes separate **Mac (Apple silicon)** and **Mac (Intel)** packages
built from its exact source commit. Connections serves those archives and their checksums only
to the signed-in owner. Download the package matching **About This Mac** (Apple chip or Intel
processor), extract it and run `Install.command` as your normal Mac user. Use the same process
for updates: the installer replaces the runtime while retaining the protected host/library IDs,
certificate, connection credentials and configuration. See [building and releasing](releasing.md)
and the [native service instructions](../collection_host/README.md) for verification, pairing,
rollback and unsigned-build handling. Installing a new version does not import the library.

A development image can omit native packages; the UI then explicitly says they are unavailable.
Existing configuration inherits the packaged paths unless `collection_hosts.installers` is
explicitly overridden. To use separately supplied artifacts, configure exact files:

```yaml
collection_hosts:
  installers:
    macos-arm64: /opt/crate-digger/installers/collection-host-macos-arm64.zip
    macos-x86_64: /opt/crate-digger/installers/collection-host-macos-x86_64.zip
```

Each checksum is the adjacent `<archive>.sha256`. An explicit empty `installers: {}` hides all
downloads. Legacy `macos` and `windows` overrides remain supported for separately supplied
packages; Windows is not advertised without a real supplied installer.

Same-host Docker Desktop normally reaches the host through `host.docker.internal`; a separate
Mac needs a reachable private hostname/IP, service port and firewall allowance. Pairing does not
change the listener's default loopback binding. Configure its protected `config.json` to bind an
appropriate private interface and restart it before testing from the server. Keep that listener
private even when Crate Digger's frontend is exposed through HTTPS.

No library mount is required for a new remote instance. An existing local instance keeps its old
mount until its explicit migration is accepted. NAT,
sleep and routing are not provisioned by pairing. Do not publish the host listener publicly.
There is no blanket host-gateway exception: loopback and link-local destinations (including
metadata), multicast and reserved addresses are rejected even through DNS or IPv4-mapped IPv6.
RFC1918 and ULA destinations are allowed. Use an ordinary Docker host-gateway private address
if the hostname resolves to a prohibited address. No redirects or environment proxies are used.

The app validates each actual resolved address and connects directly to one checked address.
TLS verifies certificate validity and the exact enrolled leaf before sending the connection
credential. A changed or expired certificate requires owner-initiated disconnect and pairing;
Connections warns during the final 30 days. It never silently accepts a replacement.

## Migration and recovery

Select the existing local collection explicitly. **Test**, select one library, then **Rehearse
migration** validates a fresh primary snapshot and runs the complete import/namespace change on
an in-memory copy. **Apply migration** repeats validation, saves a SQLite backup and commits the
import, history namespace and adapter mapping in one transaction. The mapping in
`collection_instances` overrides the old plugin configuration; no split database/YAML commit
can leave both adapters enabled. Its local instance ID stays the old collection name, while
new independent remote instances receive UUIDs. Metadata precedence retains the old position.

The CLI offers `collection-hosts list --json`,
`collection-hosts migrate LOCAL CONNECTION COLLECTION --json` (rehearsal), and the same command
with `--apply`. Test the connection in the owner UI first. Rehearsal itself is read-only against
the application database, but requests a fresh remote snapshot. Migrating an already imported
independent remote instance is refused to avoid merging ambiguous duplicate histories.

**Restore local adapter**, or `collection-hosts rollback INSTANCE`, restores the previous
adapter and history namespace atomically. It retains subsequent track IDs, reviews, acquisition
state and imported copies; the next local sync refreshes those copies. A full before-migration
database backup is also retained, with its path in the result and migration journal, for an
operator-controlled complete recovery. Do not restore that whole database over later activity
unless deliberately rolling that activity back. Preserve old mounts/configuration until the
remote import has been accepted; remove them only as an explicit deployment change.

Imports reject incompatible versions, duplicate IDs, identity mismatches, truncated/oversized
responses, fallback copies, older captures and clocks more than five minutes ahead. The bounded
response limit is 256 MiB, 500,000 tracks and 2,000,000 history rows. Every import requests the
snapshot endpoint again, even if source modification time has not changed. Repeated snapshots
do not duplicate history. Null history preserves previous rows; empty history withdraws them.
Each instance saves transactionally; another instance failing does not discard healthy imports.

Disconnect immediately blocks local reads and retains imported ownership. An independent
maintenance thread retries self-revocation with bounded backoff up to one hour; it never uses
the dig runner. Pending revocation remains visible until acknowledged. The connection secret
lives in a mode-0600 file under a mode-0700 `collection-host-secrets` directory beside the app
database and is erased after acknowledgement. Back up that directory alongside the database.
Library **Disable** is a separate confirmed action that removes its ownership contribution.
Browser logout, password changes and API-key rotation do not touch machine credentials.

## Authentication integration and acceptance

`interfaces/api/collection_hosts.register(app, services, owner_gate=...)` installs the routes.
The default gate delegates to `app.state.owner_session_gate(request)` and fails closed if it is
absent. The main application installs `require_browser_owner`; the authentication middleware
enforces CSRF/origin policy. Instance API keys cannot satisfy the owner gate. Only exact
`POST /api/collection-hosts/register` bypasses normal API auth; that route verifies its own
short-lived enrolment bearer. The main app starts/stops host maintenance in its lifespan.
MCP exposes stored status only; it cannot pair, change destinations or disconnect hosts.

Tests use disposable application databases, generated certificates and a local TLS server.
`tests/test_collection_host_roundtrip.py` also starts the actual standalone native service, pairs
it with the application, imports its fixture-reader snapshot twice and revokes the connection.
The integrated owner-route test covers setup/login, CSRF, API-key denial, exact-route enrolment,
retry, credential-error redaction and logout. Pairing requires the configured public origin. macOS/Windows native installation, Docker Desktop networking and
separate-machine firewall/sleep behaviour require native acceptance by the coordinating task;
none was exercised against a live library or deployed by this app-side implementation.

The integrated verification and its remaining Firefox/runtime limitations are recorded in
[owner login acceptance](owner-login.md#integration-seams-and-acceptance-handoff); native platform
evidence remains in [the service acceptance record](../collection_host/ACCEPTANCE.md).
The three implementation Plans remain active. Their post-implementation Vault body publication
was refused by the guarded helper because the pending revisions overlap the native lifecycle
change to active; the authentication Plan also has an unresolved upstream creation/deletion
classification. Preserve those pending drafts and use the supported reconciliation workflow.
Repository implementation and acceptance records describe the current code while that is resolved.
