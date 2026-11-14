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
| Standalone tests | Contract, source-copy, adaptation, pairing, revocation, resource and renewal tests |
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
