"""Local bootstrap, pairing and redacted diagnostics; no remote administration."""

import argparse
import json
import multiprocessing
import os
import subprocess
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path

from cryptography import x509

from collection_host.pairing import prepare, register
from collection_host.service import Host, Server
from collection_host.state import State


def default_directory():
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / "CollectionHost/state"
    return Path.home() / "Library/Application Support/CollectionHost/state"


def retry(state, stop):
    delay = 5
    while not stop.is_set():
        try:
            register(state)
            delay = 5
        except Exception:
            delay = min(delay * 2, 300)
        stop.wait(delay)


def main():
    multiprocessing.freeze_support()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=default_directory())
    parser.add_argument(
        "action",
        choices=[
            "init",
            "serve",
            "pair",
            "diagnostics",
            "renew-certificate",
            "validate-runtime",
            "macos-install",
            "macos-rollback",
            "macos-uninstall",
        ],
    )
    parser.add_argument("--pairing-file", type=Path, help="Temporary pairing JSON; '-' reads stdin")
    parser.add_argument("--bundle", type=Path, help="Unpacked native runtime")
    args = parser.parse_args()
    try:
        if args.action.startswith("macos-"):
            from collection_host.macos import main as macos_main

            macos_main(args.action, args.bundle, args.pairing_file)
            return 0
        state = State(args.state)
        if args.action == "validate-runtime":
            import ssl

            from collection_host.integrations.rekordbox import validate_dependencies

            validate_dependencies()
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(state.cert, state.key)
            print("Runtime and isolated state validated")
        elif args.action == "pair":
            if args.pairing_file is None:
                parser.error("pair requires --pairing-file (or '-' for stdin)")
            raw = (
                sys.stdin.buffer.read(65537)
                if str(args.pairing_file) == "-"
                else args.pairing_file.read_bytes()
            )
            if len(raw) > 65536:
                raise ValueError("pairing file too large")
            prepare(state, json.loads(raw))
            # Once durably copied, remove the temporary credential-bearing input.
            if str(args.pairing_file) != "-":
                args.pairing_file.unlink()
            try:
                register(state)
                print("Pairing registered. Confirm the reachable host address in the app.")
            except Exception:
                print("Pairing saved; service will retry until expiry.")
        elif args.action == "renew-certificate":
            state.renew_certificate()
            print("Certificate renewed; restart the listener and pair each connection again.")
        elif args.action == "diagnostics":
            certificate = x509.load_pem_x509_certificate(state.cert.read_bytes())
            remaining = (certificate.not_valid_after_utc - datetime.now(UTC)).days
            print(
                json.dumps(
                    {
                        "schema_version": 1,
                        "host_id": state.data["host_id"],
                        "configured_collections": len(state.config["collections"]),
                        "active_connections": sum(
                            not c["revoked"] for c in state.data["connections"].values()
                        ),
                        "pairing_pending": state.data["pending"] is not None,
                        "certificate_days_remaining": remaining,
                        "re_pair_required": remaining < 30,
                    }
                )
            )
        elif args.action == "serve":
            stop = threading.Event()
            worker = threading.Thread(target=retry, args=(state, stop), daemon=True)
            worker.start()
            try:
                with Server((state.config["bind"], state.config["port"]), Host(state)) as server:
                    server.serve_forever()
            finally:
                stop.set()
        else:
            print("Initialised. Set the private listening address in config.json before pairing.")
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError):
        print(
            "Collection host operation failed. Check protected configuration and pairing expiry.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
