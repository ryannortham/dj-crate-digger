# Collection Host

Independent headless collection snapshot service. It has its own distribution, lockfile,
Python runtime bundle and tests. It imports no Crate Digger application modules. The HTTP
contract below is the consumer authority; consumers must map JSON to their own models.

## Build and installation

From this directory, `make install`, `make check`, `make wheel` and `make bundle` install,
verify, package and create `dist/collection-host/` with PyInstaller. Build on the target OS;
these are not cross-compilation targets. Windows uses `native/build-windows.ps1`.
The bundled Python, pyrekordbox, SQLCipher, cryptography and transitive dependencies travel
with the executable. A native build must fail if its dependency wheels are unavailable.
Do not substitute an unencrypted SQLite reader or silently omit Windows dependencies.

### macOS release and delivery

On **each native macOS runner** (Apple silicon `arm64`, Intel `x86_64`), with uv and
Xcode command-line tools available, run from the repository root:

```sh
make -C collection_host release VERSION=1.0.0
```

The frozen standalone lockfile and Python 3.12 select the runtime dependencies. The command
rejects other platforms and Rosetta, builds the runtime, checks the Mach-O architecture,
runs disposable HTTPS/spawned-capture and installation lifecycle smoke checks, and produces:

- `collection_host/dist/release/collection-host-macos-arm64.zip` and `.zip.sha256`
- or `collection_host/dist/release/collection-host-macos-x86_64.zip` and `.zip.sha256`

CI must upload both files from each native job unchanged; combine the two architecture pairs
in the delivery job. No signing credentials, app tokens, DJ library or LaunchAgent GUI session
are required for these fixture checks. The archive contains `runtime/collection-host`, bundled
Python/dependencies, `runtime/release.json` (version, architecture, platform, wire version,
unsigned status), `Install.command`, `Rollback.command`, `Uninstall.command` and `README.txt`.
Archive ordering, timestamps and modes are normalised; identical input trees yield identical
archives. Rebuilding native executables on different OS/toolchain versions is not claimed to
be byte-identical. Record runner/toolchain versions alongside release evidence.

On the Mac, download the correct architecture and its checksum, then verify in that directory:

```sh
shasum -a 256 -c collection-host-macos-arm64.zip.sha256
# Intel: substitute x86_64 above.
```

Extract the entire zip using Archive Utility or `ditto -x -k archive.zip destination` (preserve
framework symlinks and executable modes). Open **Install.command** as the logged-in DJ user.
Use the same command for first installation and every update. No Python installation or sudo
is needed. For optional pairing, run `./Install.command --pairing-file /path/to/pairing.json`
in Terminal. Only the filename is passed in arguments; the service consumes the credential file
after durable saving. Pairing runs after installation commits; a failed pairing does not undo
a working runtime. Re-run `pair` with a fresh file if necessary.

These are unsigned personal/homelab builds, not signed/notarised public installers. Gatekeeper
may block downloaded code; follow [Apple's per-app approval guidance](https://support.apple.com/en-us/102445)
only for a build whose origin you trust. The installer does not disable Gatekeeper or remove
quarantine. A checksum detects corruption, not publisher authenticity. PyInstaller's required
[symlink preservation](https://pyinstaller.org/en/latest/common-issues-and-pitfalls.html)
is built into the archive writer.

### macOS update, recovery and removal

Installation is serialised by a per-user file lock. The replacement is copied into a unique
private `releases/` directory; architecture, native dependencies, SQLCipher and TLS key/certificate
loading are validated against a **temporary copy** of existing state before the old service is
stopped. Missing identity files fail closed. Activation atomically switches the `runtime` symlink
and writes the LaunchAgent plist. A bounded, certificate-trusted HTTPS readiness check and
launchd running-state check must succeed. Existing state is never replaced or restored from a
stale snapshot: host/library IDs, verifiers, pending pairing, custom settings and TLS identity
remain in the protected state directory. The loopback default and source-library read-only
behaviour are unchanged. Nothing configures public access, networking or automatic updates.

A startup failure restores the previous runtime and LaunchAgent. An interrupted transaction
keeps a journal; rerunning Install.command first attempts recovery. If recovery cannot restart
the old service, the journal remains for another attempt after fixing the local launchd issue.
Legacy directory installations are retained under `releases/legacy-*` when converted to a
symlink. Existing backups and releases remain on disk until uninstall. Keep a secure state
backup before manually modifying configuration or identities.

Open **Rollback.command** to switch to the preceding runtime, with current state retained.
Rollback validates state compatibility and fails without stopping the active service if it
cannot read that state. Open **Uninstall.command** to stop/remove the per-user LaunchAgent and
installed runtimes; state is retained for reinstall. These commands use the extracted archive's
runtime, so retain the archive for recovery even if an installed runtime becomes damaged.
Terminal equivalents using a healthy installed runtime are:

```sh
"$HOME/Library/Application Support/CollectionHost/runtime/collection-host" macos-rollback
"$HOME/Library/Application Support/CollectionHost/runtime/collection-host" macos-uninstall
```

The compatibility wrapper `bash native/install-macos.sh /path/to/runtime [pairing-file]` uses
the same transaction. A newly built runtime needs `release.json`; prefer the release archive.
Uninstall never deletes DJ source libraries. Explicit deletion of `CollectionHost/state` resets
identities and requires re-pairing and consumer remapping; it is not part of update or uninstall.

Windows remains `native/install-windows.ps1 -Bundle C:\path\to\dist\collection-host` as the
DJ user. Its existing limited Scheduled Task flow and previous-runtime recovery are separate
from the macOS transaction. Signing/notarisation requires a publisher identity and is not
performed by these commands.

State defaults to `~/Library/Application Support/CollectionHost/state` on macOS and
`%LOCALAPPDATA%\CollectionHost\state` on Windows. POSIX directories/files use 0700/0600;
the Windows installer removes inherited ACLs and grants only the DJ user and SYSTEM.
Use the installer before bootstrap on Windows to establish that ACL. These are protected
files, not Keychain/DPAPI storage. Treat state backups as credentials.

`collection-host init` detects existing `master.db` in `~/Library/Pioneer/rekordbox` or
`%APPDATA%\Pioneer\rekordbox`. Protected `config.json` can override paths, labels and limits.
An explicitly configured logical library has a UUID `collection_id`, reader `rekordbox`,
label and database-directory `path`. Keep the UUID when relocating a library. Restart the
listener after configuration changes. Never expose a path-selection HTTP endpoint.

Listener defaults to loopback port 9443. Set `bind` to an appropriate private interface for
remote/container access; the installer does not create firewall rules or provision a network.
The owner must separately choose a container-reachable address in the application. Docker
Desktop host-gateway reachability and remote private-network access need on-site testing.
Do not publish the native listener on the internet.

## Pairing and identity

Run `collection-host pair --pairing-file /path/to/pairing.json` or supply JSON through stdin
with `--pairing-file -`. Secrets never appear in command arguments. The file contains
`schema_version:1`, HTTPS `origin`, `attempt_id`, `token` and UTC `expires_at`. The CLI saves
the request durably and deletes its input file once saved. Registration uses normal HTTPS
CA/hostname validation, rejects redirects, bounds its acknowledgement to 64 KiB and uses a
20-second timeout. It sends the agreed POST `/api/collection-hosts/register` with enrolment
Bearer token and `{attempt_id,host_id,certificate_pem,credential,label}`. No host address is
sent. The acknowledgement is `{attempt_id,connection_id,status:"registered"}`.

The listener retries pending registration with bounded 5–300-second backoff. Lost acknowledgements
reuse exactly the saved payload and credential, including across restart. Another live pending
attempt cannot replace it. Expiry removes pending secret material and requires a new pairing
file. After acknowledgement only a SHA-256 bearer verifier remains. Credentials have 256 bits
of randomness. Local state locking protects CLI/listener concurrency and revocation.

The service generates one RSA-3072 self-signed leaf certificate, persists it and its private
key, and never rotates silently. Lifetime is one year; diagnostics reports remaining days
and a re-pair warning below 30 days. Consumers must pin the exact enrolled leaf and validate
its lifetime **before** sending credentials. Replacing/expiring the certificate requires
explicit re-pairing. Partial key/certificate loss fails closed. `host_id` persists in state.

`DELETE /v1/connections/current` requires that connection's bearer and records a persistent
revoked verifier. Repeated deletion acknowledges it; all subsequent reads reject it. Other
connections remain active. New pairing generates a new credential; it never revives a tombstone.
There is no remote config, discovery, login or administration endpoint.

`collection-host diagnostics` prints only identity, connection/collection counts, pending
pairing status and certificate lifetime. No paths, contents or secrets are logged. Uninstall
scripts stop and remove startup and runtime while retaining state. Explicitly deleting the
state directory resets identity and all credentials, requiring new pairing and explicit
consumer remapping; neither uninstall nor reset touches source libraries.

## Version 1 wire contract

All endpoints require HTTPS and `Authorization: Bearer <connection credential>`. Missing,
wrong and revoked read credentials return 401. Unknown collections/routes return 404; capture
failure, busy libraries and resource limits return 503. No response truncation is successful.

`GET /v1/collections` returns `{schema_version:1,host_id,collections:[{collection_id,label,
capabilities:[string],available:boolean,error:string|null}]}`. Enumeration checks local file
presence/configuration only, never extracts or unlocks a database. Availability is not proof
of unlockability. Missing/unavailable enumeration is never an ownership deletion instruction.

`GET /v1/collections/{id}/snapshot` returns the complete snapshot described in
[JSON Schema](contracts/snapshot-v1.schema.json), [rekordbox fixture](contracts/rekordbox-v1.json)
and [second-app fixture](contracts/second-app-v1.json). `wire.py` additionally validates UUIDs,
UTC offsets, dates, unique IDs and credit/date-precision relationships. Unknown optional fields
are ignored. Unsupported versions, malformed/missing required fields and duplicate track or
history IDs fail the entire response. JSON numbers must be finite; integer fields reject bools.

- `host_id`, `collection_id`, `snapshot_id`: UUID strings. First two persist; snapshot ID is new
  for each complete capture. No third remote library identifier. Consumer assigns its local
  collection-instance ID to tracks and uses collection ID as history namespace.
- `captured_at`: UTC ISO timestamp after fresh extraction. `source.modified_at` is independently
  the database modification timestamp; old modification dates do not mean stale capture.
  `source.description` identifies the source filename, `fallback` explicitly distinguishes a
  backup. Automatic imports must reject fallback. Primary is always attempted first; backup
  reads require local `allow_fallback:true`. Failures never serve a previous success.
- Every track requires nonempty string `source_id`, `artist`, `title`. Title preserves version
  text. Optional fields are null when unknown: location (provenance path, no file transfer),
  genre, BPM (beats/minute, 0–1000), musical key, year (0–9999), date_added (ISO day), lifetime
  play_count (nonnegative integer), rating (0–5 stars). Credits are `[name,role]` pairs; rekordbox
  exposes remixer role `remix`. Missing counts/ratings remain null, never invented zeroes.
- `history:null` means unavailable and preserves prior imported history. `history:[]` is known
  empty. Rows require unique entry_id, session_id, source_track_id and nonnegative position.
  References to absent tracks are permitted. `played_on` is an ISO day only when corroborated
  by a native HISTORY session name, with `date_precision:"session_day"`; otherwise null and
  `"unknown"`, retaining raw_date. Creation/update times are not invented plays.
- A complete empty tracks array is valid. Sampler artists Loopmasters/rekordbox and Loop Samples
  genre are excluded, as in the existing reader. Rows lacking artist/title are not owned tracks.
  Extraction errors fail the complete capture instead of yielding a partial list.

Readers return tracks, optional history and source provenance. The `fixture` reader demonstrates
another app with unavailable history using the same transport; it is local test configuration,
not a Serato implementation. Vendor imports remain inside `integrations/`.

## Capture and resource guarantees

Each library serialises capture and uses unique private staging. Original files are opened only
for reading. Main DB and committed WAL are copied together, with before/after size, mtime and
SHA-256 checks plus copied-byte comparison; moving inputs fail rather than being mixed. The
SQLCipher copy must pass integrity_check before extraction. Tracks/history read that same
isolated copy, with query-only sessions. Source file copying alone is not a consistency claim:
change detection and database integrity checks are both required. An adversarial source that
mutates and restores identical bytes between observations is outside this snapshot model.

Default bounds: four concurrent requests (including TLS handshake), 10-second socket timeout,
120-second extraction deadline, 4 GiB combined database/WAL, 2 GiB child address space/Windows
process memory, 500,000 tracks, 2,000,000 history rows and 256 MiB encoded response. Positive
integer overrides live under `limits` using keys in `state.DEFAULT_LIMITS`. Per-library busy
requests fail immediately; excess global requests close before parsing. Captures run in spawned
processes, killed at deadline. Whole results publish only after successful validation/encoding.
Transient staging/results are private temporary directories removed on normal completion; OS
termination may leave private temporary files for normal OS cleanup. No cached snapshot is used.

## Acceptance evidence and limits

Portable Linux tests cover independent JSON validation, unknown fields, complete empty/unavailable
history, unmatched references, duplicates, missing fields, invalid version, isolated copies/WAL,
moving source rejection, primary/fallback distinction, sampler/credit adaptation, enumeration
without extraction, response/row/deadline failures, HTTPS auth, wrong trust, independent and retryable
revocation, pairing restart/lost acknowledgement and protected persisted identity. A synthetic
10,001-track fixture verifies explicit row-limit failure; it is not a representative real-library
performance benchmark. Wheel and bundled-runtime builds are exercised on Linux.

**Native acceptance remains open:** no macOS/Windows hardware, real rekordbox database, DJ/OS
version, native unlocking/key-discovery evidence, code-signing identity, native installer/login/
sleep-wake/upgrade/uninstall run or real container-to-DJ network was available. Windows Job Object
limits and task startup are implemented but not physically validated. Linux build/test success
must not be presented as macOS/Windows support certification. Before release, run the bundled
binary as an ordinary DJ user against an authorised copied library on each OS, compare complete
track/history counts with the established reader, record versions/path/unlocking constraints,
exercise startup/upgrade/uninstall/restart and network pairing/revocation, and benchmark a large
library within the configured limits. No live library or service was accessed for this work.

For planned certificate replacement or expiry, stop the listener, run the local
`collection-host renew-certificate`, restart it, and issue new pairing files in the app.
This explicit operation preserves host/library IDs, revokes all old connection verifiers,
clears pending enrolment and writes a new key/certificate. It never runs automatically.

On macOS the parent samples the extraction worker’s resident memory every 20 ms
and terminates it above the configured limit; short-lived allocation peaks may
exceed that threshold between samples. Linux uses RLIMIT_AS and Windows uses a
Job Object memory ceiling. All platforms retain the extraction deadline and
row/response limits.
