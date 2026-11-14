# Native acceptance record — 14 November 2026

This record distinguishes portable implementation checks from native platform certification.
No live DJ library, live service or paid API was accessed.

| Evidence | Result |
| --- | --- |
| Host | Linux 6.12.15-production+truenas x86_64, glibc 2.36 |
| Python | CPython 3.12.16 |
| Reader dependency | pyrekordbox 0.5.0 |
| SQLCipher dependency | sqlcipher3-wheels 0.5.7 |
| TLS/key dependency | cryptography 50.0.2 |
| Bundler | PyInstaller 6.22.3 |
| Independent wheel/sdist | Built successfully |
| Linux bundled runtime | Built; disposable initialisation, pinned-trust HTTPS and spawned fixture capture passed |
| Integrated consumer | Actual native HTTPS service paired, snapshot imported twice and connection revoked using disposable fixture data |
| Standalone tests | 25 passed on merged main, including contracts, transport and transactional Mac lifecycle fixtures |
| macOS shell installers | Bash syntax checked; LaunchAgent execution unavailable |
| Windows scripts / Job Object | Implemented; PowerShell/native execution unavailable |
| Actual rekordbox version/library | Unavailable; no physical unlock or real extraction claimed |
| macOS/Windows signing | Unavailable; no signing/notarisation claimed |
| Container/private-network path | Not exercised on the owner's infrastructure |
| Native install/login/upgrade/uninstall/sleep/wake | Open acceptance on both operating systems |
| Representative large-library benchmark | Open; synthetic 10,001-row rejection is not that evidence |

Release acceptance must record exact OS and rekordbox versions, native architecture, SQLCipher
wheel/runtime availability, key-discovery/unlocking requirements and user-library permissions.
Use authorised disposable source copies; compare complete tracks/history with the existing
reader, verify unchanged source bytes, then exercise installer, startup, relocation with unchanged
collection UUID, restart/upgrade identity continuity, offline/wake errors and uninstall. Verify
wrong certificate denial before bearer transmission from the consumer on each deployed network.
Do not infer platform support from mocks or Linux success.


## macOS delivery implementation — 15 November 2026

Portable fixture evidence adds initial installation, update, rollback, uninstall/reinstall,
unchanged identity/state bytes, invalid dependency/architecture/incomplete-state rejection
before service stop, failed startup restoration, interrupted activation recovery and legacy
runtime directory conversion. Archive tests verify repeatable bytes from identical inputs,
Unix executable modes and framework symlink preservation. The Linux bundled executable also
runs TLS/spawned fixture capture and the full process-supervised install/update/failure recovery/
rollback/uninstall lifecycle using disposable fixture state. None of these checks touches a DJ
source or activates a system LaunchAgent.

Native CI contract: `make -C collection_host release VERSION=<version>` on separate native
macOS arm64 and x86_64 runners. Upload `collection_host/dist/release/*.zip` and `*.zip.sha256`.
The target checks architecture, dependencies, HTTPS/spawned capture and process-supervised
installation; it must fail if any of these checks fail. `make -C collection_host install-smoke`
can repeat the installation fixture against `dist/collection-host` after a bundle build.
The process supervisor substitutes only launchd; it executes the actual bundled binary,
reads the generated plist and verifies fixture snapshots and exact retained state.

**Still pending:** execution of both macOS architecture jobs; downloaded-archive Gatekeeper
experience; LaunchAgent GUI bootstrap/login, logout/login and sleep/wake; initial install and
update on the owner's Mac; physical rekordbox unlocking/extraction and unchanged source bytes;
private-network reachability. The Mac was not connected. No native release archive was built
on Linux, no release was published and no signing/notarisation is claimed. OS/toolchain and
rekordbox versions must be recorded when those checks are performed.
