"""Bounded authenticated HTTPS. Extraction subprocesses publish complete JSON only."""

import contextlib
import json
import multiprocessing
import os
import ssl
import tempfile
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import ThreadingMixIn
from uuid import uuid4

from collection_host.readers import READERS
from collection_host.resources import constrain_memory, wait_for_capture
from collection_host.wire import Snapshot


def extract(config, limits, host_id, output):
    # Vendor startup warnings can contain local paths. Child output is never a log channel.
    with (
        open(os.devnull, "w") as sink,
        contextlib.redirect_stdout(sink),
        contextlib.redirect_stderr(sink),
    ):
        _extract(config, limits, host_id, output)


def _extract(config, limits, host_id, output):
    try:
        constrain_memory(limits["memory_bytes"])
        tracks, history, source = READERS[config["reader"]].read(config, limits)
        if len(tracks) > limits["tracks"] or len(history or []) > limits["history"]:
            raise ValueError("row limit")
        snapshot = Snapshot(
            schema_version=1,
            host_id=host_id,
            collection_id=config["collection_id"],
            snapshot_id=str(uuid4()),
            captured_at=datetime.now(UTC).isoformat(),
            source=source,
            tracks=tracks,
            history=history,
        )
        # Stream encoding to a private result file, aborting rather than truncating.
        size = 0
        with open(output, "wb") as stream:
            for part in json.JSONEncoder(ensure_ascii=False).iterencode(snapshot.model_dump()):
                block = part.encode()
                size += len(block)
                if size > limits["response_bytes"]:
                    raise ValueError("response limit")
                stream.write(block)
    except Exception:
        Path(output).unlink(missing_ok=True)
        raise SystemExit(1) from None


class Host:
    def __init__(self, state):
        self.state = state
        self.collections = {c["collection_id"]: c for c in state.config["collections"]}
        self.locks = {key: threading.Lock() for key in self.collections}

    def enumerate(self):
        rows = []
        for key, config in self.collections.items():
            reader = READERS.get(config["reader"])
            available = bool(reader and reader.available(config))
            rows.append(
                {
                    "collection_id": key,
                    "label": config["label"],
                    "capabilities": reader.capabilities if reader else [],
                    "available": available,
                    "error": None if available else "Source unavailable; check local configuration",
                }
            )
        return {"schema_version": 1, "host_id": self.state.data["host_id"], "collections": rows}

    def snapshot(self, key):
        if key not in self.collections:
            raise KeyError(key)
        if not self.locks[key].acquire(blocking=False):
            raise RuntimeError("collection capture busy")
        try:
            with tempfile.TemporaryDirectory(prefix="collection-result-") as directory:
                output = str(Path(directory) / "snapshot.json")
                process = multiprocessing.get_context("spawn").Process(
                    target=extract,
                    args=(
                        self.collections[key],
                        self.state.limits,
                        self.state.data["host_id"],
                        output,
                    ),
                )
                process.start()
                try:
                    wait_for_capture(
                        process, self.state.limits["seconds"], self.state.limits["memory_bytes"]
                    )
                    if process.is_alive():
                        raise RuntimeError("capture deadline exceeded")
                    if process.exitcode != 0 or not Path(output).exists():
                        raise RuntimeError("capture failed or resource limit exceeded")
                    return Path(output).read_bytes()
                finally:
                    if process.is_alive():
                        process.terminate()
                        process.join(5)
                        if process.is_alive():
                            process.kill()
                            process.join()
        finally:
            self.locks[key].release()


class Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    request_queue_size = 8

    def __init__(self, address, host):
        self.host = host
        self.slots = threading.BoundedSemaphore(host.state.limits["requests"])
        super().__init__(address, Handler)
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.minimum_version = ssl.TLSVersion.TLSv1_2
        self.tls.load_cert_chain(host.state.cert, host.state.key)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            request.close()
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(10)
            with self.tls.wrap_socket(request, server_side=True) as secure:
                super().process_request_thread(secure, client_address)
        except (OSError, ssl.SSLError):
            request.close()
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        pass  # Do not expose library paths, headers or credentials in tracebacks.


class Handler(BaseHTTPRequestHandler):
    server_version = "CollectionHost/1"
    sys_version = ""

    def log_message(self, *args):
        pass

    def reply(self, status, payload):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def dispatch(self, revoke=False):
        header = self.headers.get("Authorization", "")
        credential = header.removeprefix("Bearer ") if header.startswith("Bearer ") else ""
        if revoke and self.path != "/v1/connections/current":
            return self.reply(404, {"error": "not found"})
        if not self.server.host.state.authorised(credential, revoke=revoke):
            return self.reply(401, {"error": "unauthorised"})
        if revoke:
            return self.reply(200, {"status": "revoked"})
        if self.path == "/v1/collections":
            return self.reply(200, self.server.host.enumerate())
        parts = self.path.split("/")
        if len(parts) != 5 or parts[1:3] != ["v1", "collections"] or parts[4] != "snapshot":
            return self.reply(404, {"error": "not found"})
        try:
            self.reply(200, self.server.host.snapshot(parts[3]))
        except KeyError:
            self.reply(404, {"error": "collection not found"})
        except RuntimeError:
            self.reply(503, {"error": "capture unavailable, busy or resource limit exceeded"})

    def do_GET(self):
        self.dispatch()

    def do_DELETE(self):
        self.dispatch(revoke=True)
