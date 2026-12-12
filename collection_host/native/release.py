"""Native-only builder with stable archive ordering, timestamps and permissions."""

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path

README = """Collection Host {version} — macOS {architecture} (unsigned personal build)

Verify the adjacent .zip.sha256 with: shasum -a 256 -c <archive>.sha256
Extract the entire zip; keep the runtime folder beside the .command files.
Open Install.command as your ordinary logged-in DJ user. Use the same command
for updates. No Python installation, sudo or source-library writes are required.
An existing host's state, configuration, library IDs and TLS keys are retained.

Optional pairing: ./Install.command --pairing-file /path/to/pairing.json
Only the filename is an argument. The service removes the file once durably saved.
Pairing happens after installation; a pairing failure leaves the service running.
Rollback.command restores the previous runtime. Uninstall.command removes startup
and installed runtimes, retaining protected state for reinstall. There is no updater.

State: ~/Library/Application Support/CollectionHost/state
Startup: ~/Library/LaunchAgents/com.collection-host.agent.plist
Default listener: HTTPS loopback port 9443. No public listener or firewall changes.
Back up state securely: it contains credentials. Deleting state resets identities.

This build is unsigned and not notarised. macOS may block downloaded executables.
Use Apple's documented Privacy & Security / Open Anyway procedure only after
verifying the build's origin and checksum; do not disable Gatekeeper globally.
Checksums detect corruption, not publisher authenticity. Physical rekordbox,
login/sleep/wake and your private-network configuration require on-site acceptance.
If installation is interrupted, rerun Install.command to recover its transaction.
"""


def archive_tree(source, archive):
    """Preserve PyInstaller framework symlinks and executable bits."""
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as out:
        for path in sorted(source.rglob("*")):
            if path.is_dir() and not path.is_symlink():
                continue
            info = zipfile.ZipInfo(path.relative_to(source).as_posix(), (2020, 1, 1, 0, 0, 0))
            info.create_system = 3
            if path.is_symlink():
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
                data = os.readlink(path).encode()
            else:
                mode = 0o755 if path.stat().st_mode & 0o111 else 0o644
                info.external_attr = (stat.S_IFREG | mode) << 16
                data = path.read_bytes()
            info.compress_type = zipfile.ZIP_DEFLATED
            out.writestr(info, data)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(archive.suffix + ".sha256").write_text(f"{digest}  {archive.name}\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True)
    parser.add_argument(
        "--prebuilt", action="store_true", help="Test and package an existing native bundle"
    )
    args = parser.parse_args()
    architecture = platform.machine()
    if platform.system() != "Darwin" or architecture not in ("arm64", "x86_64"):
        raise SystemExit("Build on a native macOS arm64 or x86_64 runner")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.+_-]{0,79}", args.version):
        raise SystemExit("Supply a nonempty release version")
    translated = subprocess.run(
        ["sysctl", "-in", "sysctl.proc_translated"], capture_output=True, text=True
    )
    if translated.stdout.strip() == "1":
        raise SystemExit("Rosetta builds are unsupported; use a native runner")
    if not args.prebuilt:
        subprocess.run(["uv", "sync", "--frozen", "--python", "3.12"], check=True)
        subprocess.run(["make", "bundle"], check=True)
    subprocess.run(
        [
            "uv",
            "run",
            "--frozen",
            "python",
            "native/smoke.py",
            "dist/collection-host/collection-host",
        ],
        check=True,
    )
    binary_arch = subprocess.check_output(
        ["lipo", "-archs", "dist/collection-host/collection-host"], text=True
    ).strip()
    if binary_arch != architecture:
        raise SystemExit("Bundled executable architecture does not match native runner")
    destination = Path("dist/release")
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir="dist") as directory:
        root = Path(directory) / "payload"
        root.mkdir()
        shutil.copytree("dist/collection-host", root / "runtime", symlinks=True)
        metadata = {
            "version": args.version,
            "architecture": architecture,
            "platform": "macos",
            "wire_version": 1,
            "signed": False,
        }
        (root / "runtime/release.json").write_text(json.dumps(metadata, sort_keys=True) + "\n")
        for name in ("Install.command", "Rollback.command", "Uninstall.command"):
            shutil.copyfile(Path("native") / name, root / name)
            (root / name).chmod(0o755)
        (root / "README.txt").write_text(README.format(**metadata))
        archive = Path(directory) / f"collection-host-macos-{architecture}.zip"
        archive_tree(root, archive)
        # Exercise the distributed archive after native extraction, including framework links.
        extracted = Path(directory) / "extracted"
        subprocess.run(["/usr/bin/ditto", "-x", "-k", str(archive), str(extracted)], check=True)
        subprocess.run(
            [
                "uv",
                "run",
                "--frozen",
                "python",
                "native/install_smoke.py",
                str(extracted / "runtime"),
            ],
            check=True,
        )
        final = destination / archive.name
        os.replace(archive, final)
        os.replace(archive.with_suffix(".zip.sha256"), final.with_suffix(".zip.sha256"))
        print(final)


if __name__ == "__main__":
    main()
