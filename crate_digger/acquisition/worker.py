"""One process-owned coordinator with bounded transfer slots and serial imports."""

import fcntl
import json
import logging
import os
import selectors
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from crate_digger.acquisition import audio, service
from crate_digger.db import downloads
from crate_digger.db.identity import TrackIdentity
from crate_digger.providers.provider import DownloadSessionProvider
from crate_digger.text.timeutil import now

STAGES = ("download", "verify_download", "import", "verify_import")

# Never persist arbitrary adapter messages, which may contain credentials or signed URLs.
DOWNLOAD_ERRORS = {
    "identity": "The provider returned a different track or invalid duration. Check the track match.",
    "unavailable": "The provider did not offer this recording. Check its availability and match.",
    "metadata": "The downloader could not read the provider's track metadata. Check the track match.",
    "rate_limit": "The provider is limiting requests. Wait before retrying.",
    "connection": "The provider could not be reached after two attempts. Check connectivity and retry.",
    "provider": "The provider rejected the request. Check the connection and selected quality.",
    "transfer": "The downloader could not prepare or save the audio. Check the track and staging space.",
}


class DownloadFailure(Exception):
    pass


class Interrupted(Exception):
    pass


class Blocked(Exception):
    pass


class Coordinator:
    def __init__(self, services):
        self.services = services
        self.condition = threading.Condition()
        self.generation = 0
        self.stop_event = threading.Event()
        self.import_lock = threading.Lock()
        self.verify_lock = threading.Lock()
        self.started = False
        self.thread = None
        self.guard = None
        self.futures = {}

    def notify(self):
        with self.condition:
            self.generation += 1
            self.condition.notify_all()

    def wait(self, generation, seconds=15):
        with self.condition:
            self.condition.wait_for(
                lambda: self.generation != generation or self.stop_event.is_set(), seconds
            )
            return self.generation

    def start(self):
        if not self.services.config.acquisition.enabled:
            return
        root = self.services.db.path.parent
        self.guard = (root / (self.services.db.path.name + ".downloads.lock")).open("a")
        try:
            fcntl.flock(self.guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.guard.close()
            raise RuntimeError("Another download coordinator owns this database.") from None
        self.started = True
        with self.services.db.connect() as conn:
            for row in conn.execute(
                "SELECT id FROM download_jobs WHERE status='running'"
            ).fetchall():
                downloads.change(conn, row["id"], status="queued", error=None)
        self.thread = threading.Thread(target=self.drain, name="downloads", daemon=True)
        self.thread.start()

    def close(self):
        self.stop_event.set()
        self.notify()
        if self.thread:
            self.thread.join()
        self.started = False
        if self.guard:
            self.guard.close()

    def reap(self):
        for job_id, future in list(self.futures.items()):
            if future.done():
                try:
                    future.result()
                except Exception:
                    # A failed persistence attempt (for example disk-full) must not kill
                    # the coordinator or lose its slot until a terminal record can be saved.
                    try:
                        self.update(
                            job_id,
                            status="failed",
                            error="Progress could not be saved. Check free disk space, then retry.",
                        )
                    except Exception:
                        logging.getLogger(__name__).warning(
                            "Download progress cannot be saved; retaining unfinished job state."
                        )
                        continue
                del self.futures[job_id]

    def drain(self):
        slots = self.services.config.acquisition.slots
        with ThreadPoolExecutor(max_workers=slots, thread_name_prefix="download") as pool:
            while not self.stop_event.is_set():
                generation = self.generation
                self.reap()
                with self.services.db.read() as conn:
                    pending = [
                        r[0]
                        for r in conn.execute(
                            "SELECT id FROM download_jobs WHERE status='queued' ORDER BY created_at,rowid LIMIT ?",
                            (slots,),
                        )
                    ]
                for job_id in pending:
                    if len(self.futures) >= slots:
                        break
                    if job_id not in self.futures:
                        self.futures[job_id] = pool.submit(self.execute, job_id)
                self.wait(generation, 1)

    def get(self, job_id):
        with self.services.db.read() as conn:
            return downloads.get(conn, job_id)

    def update(self, job_id, **kwargs):
        kwargs = self.services.db.runs.redactor.clean(kwargs)
        with self.services.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            result = downloads.change(conn, job_id, **kwargs)
        self.notify()
        return result

    def checkpoint(self, job_id):
        if self.stop_event.is_set() or self.get(job_id)["cancel_requested"]:
            raise Interrupted()

    def child(self, job_id, command, request=None):
        self.checkpoint(job_id)
        process = subprocess.Popen(  # noqa: S603 - Fixed executables and structured, private stdin.
            [
                sys.executable,
                str(Path(__file__).with_name("supervise.py")),
                *[str(x) for x in command],
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            env={
                **{
                    key: value
                    for key, value in os.environ.items()
                    if key
                    in ("PATH", "HOME", "LANG", "SSL_CERT_FILE", "SSL_CERT_DIR", "XDG_CONFIG_HOME")
                },
                "CRATE_DIGGER_PARENT_PID": str(os.getpid()),
            },
        )
        if process.stdin is None or process.stdout is None:
            raise RuntimeError("Child pipes unavailable")
        if request is not None:
            process.stdin.write(json.dumps(request).encode())
        process.stdin.close()
        selector = selectors.DefaultSelector()
        selector.register(process.stdout, selectors.EVENT_READ)
        started = time.monotonic()
        buffer = b""
        output = bytearray()
        try:
            while selector.get_map():
                self.checkpoint(job_id)
                if time.monotonic() - started > self.services.config.acquisition.timeout_seconds:
                    raise ValueError("Download stage timed out; retry is available.")
                for key, _ in selector.select(0.2):
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    if request is None:
                        output.extend(chunk)
                        if len(output) > 1024 * 1024:
                            raise ValueError("Verification output exceeded its limit.")
                    else:
                        buffer, output = self.structured_output(job_id, buffer + chunk, output)
            code = process.wait(timeout=5)
            if code:
                raise ValueError(
                    "The acquisition stage failed; verified checkpoints were retained."
                )
            if request is not None:
                if not output:
                    raise ValueError("The adapter did not return a completion receipt.")
                return json.loads(output)
            return bytes(output)
        finally:
            selector.close()
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
            process.stdout.close()

    def structured_output(self, job_id, buffer, output):
        if len(buffer) > 1024 * 1024:
            raise ValueError("Downloader output exceeded its limit.")
        while b"\n" in buffer:
            line, buffer = buffer.split(b"\n", 1)
            try:
                message = json.loads(line)
            except (ValueError, UnicodeDecodeError):
                continue
            if progress := message.get("progress"):
                self.update(job_id, detail={"transfer": progress})
            if message.get("blocked"):
                raise Blocked("Download account needs attention.")
            if message.get("failure") in DOWNLOAD_ERRORS:
                raise DownloadFailure(DOWNLOAD_ERRORS[message["failure"]])
            if result := message.get("result"):
                output = bytearray(json.dumps(result).encode())
        return buffer, output

    def stage(self, job_id, stage):
        job = self.get(job_id)
        stages = job["detail"].get("stages", {})
        stages[stage] = {"status": "running", "started_at": now()}
        self.update(job_id, status="running", stage=stage, detail={"stages": stages})

    def finished(self, job_id, stage, receipt):
        job = self.get(job_id)
        stages = job["detail"].get("stages", {})
        stages[stage] = stages[stage] | {"status": "done", "finished_at": now()}
        self.update(job_id, detail={stage: receipt, "stages": stages})

    def verify(self, job_id, manifest, root):
        with self.verify_lock:
            self.checkpoint(job_id)
            return audio.verify(
                Path(manifest["path"]),
                manifest["duration"],
                root,
                lambda args: self.child(job_id, args),
            )

    def execute(self, job_id):
        try:
            self.pipeline(job_id)
        except Interrupted:
            if self.reconcile_cancelled_import(job_id):
                return
            # Imports can commit before cancellation is observed. Retain checkpoints and force
            # reconciliation on Retry; never claim a clean cancellation of an uncertain import.
            job = self.get(job_id)
            status = "queued" if self.stop_event.is_set() else "cancelled"
            if job["stage"] in ("import", "verify_import") and not self.stop_event.is_set():
                status = "failed"
            self.update(
                job_id,
                status=status,
                error="Import interrupted; retry to reconcile its retained receipt."
                if status == "failed"
                else None,
            )
        except Blocked:
            self.update(
                job_id,
                status="blocked",
                error="Download account needs attention. Reconnect the provider in Connections and retry.",
            )
            with self.services.db.connect() as conn:
                provider = downloads.get(conn, job_id)["provider"]
                for row in conn.execute(
                    "SELECT id FROM download_jobs WHERE provider=? AND status='queued'", (provider,)
                ).fetchall():
                    downloads.change(
                        conn,
                        row["id"],
                        status="blocked",
                        error="Download account needs attention. Reconnect the provider in Connections and retry.",
                    )
            self.notify()
        except Exception as error:
            job = self.get(job_id)
            stages = job["detail"].get("stages", {})
            stages[job["stage"]] = stages.get(job["stage"], {}) | {
                "status": "failed",
                "finished_at": now(),
            }
            self.update(
                job_id,
                status="failed",
                detail={"stages": stages},
                error=str(error)
                if isinstance(error, DownloadFailure)
                else "Acquisition could not finish this stage. Check connection settings, disk space and permissions, then retry.",
            )

    def cleanup_source(self, job_id):
        root = self.services.config.acquisition.staging.resolve() / job_id
        try:
            manifest = json.loads((root / "manifest.json").read_text())
            source = Path(manifest["path"]).resolve()
            if source.is_relative_to(root):
                source.unlink(missing_ok=True)
        except (OSError, ValueError, KeyError):
            pass  # Completed acquisitions never repeat because staging cleanup failed.

    def reconcile_cancelled_import(self, job_id):
        job = self.get(job_id)
        if job["stage"] not in ("import", "verify_import"):
            return False
        root = self.services.config.acquisition.staging.resolve() / job_id
        try:
            receipt = json.loads((root / "import.json").read_text())
            manifest = json.loads((root / "manifest.json").read_text())
            if receipt.get("job_id") != job_id or not receipt.get("committed"):
                return False
            importer = next(
                self.services._plugin("importer", n)
                for n, c in self.services.config.importers.items()
                if c.enabled
            )
            # The import child has been terminated/reaped before this read-only reconciliation.
            final = audio.verify(
                Path(receipt["path"]), manifest["duration"], importer.config.library
            )
            self.finished(job_id, "import", receipt)
            self.stage(job_id, "verify_import")
            self.finished(job_id, "verify_import", final)
            self.update(job_id, status="succeeded")
            self.cleanup_source(job_id)
            return True
        except (OSError, ValueError, KeyError, subprocess.SubprocessError, StopIteration):
            return False

    def pipeline(self, job_id):
        if reason := service.ready(self.services):
            self.update(job_id, status="blocked", error=reason)
            return
        cfg = self.services.config
        downloader = next(
            self.services._plugin("downloader", n) for n, c in cfg.downloaders.items() if c.enabled
        )
        importer = next(
            self.services._plugin("importer", n) for n, c in cfg.importers.items() if c.enabled
        )
        with self.services.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            job = downloads.get(conn, job_id)
            if job["status"] != "queued":
                return
            identity = TrackIdentity.load(conn)
            members = identity.members(job["track_id"])
            # Derived identity may have changed since submission. Never start overlapping work.
            other = service.related(
                conn, list(members), (job["provider"], job["external_id"]), ("running",)
            )
            if other and other["id"] != job_id:
                downloads.change(
                    conn,
                    job_id,
                    status="blocked",
                    error="An equivalent recording is already downloading.",
                )
                return
            conn.execute("UPDATE download_jobs SET attempts=attempts+1 WHERE id=?", (job_id,))
            downloads.change(conn, job_id, status="running")
        self.notify()
        root = cfg.acquisition.staging.resolve() / job_id
        root.mkdir(parents=True, exist_ok=True)
        manifest_path = root / "manifest.json"
        self.stage(job_id, "download")
        if manifest_path.is_file():
            manifest = json.loads(manifest_path.read_text())
        else:
            request = downloader.request(job, root, cfg.acquisition.staging.resolve())
            if downloader.uses_provider_session:
                provider = self.services._plugin("provider", job["provider"])
                if not isinstance(provider, DownloadSessionProvider):
                    raise Blocked()
                try:
                    request["session"] = provider.download_session()
                except Exception:
                    raise Blocked() from None
            manifest = self.child(
                job_id,
                downloader.command(),
                request,
            )
        if (
            manifest.get("external_id") != job["external_id"]
            or manifest.get("provider") != job["provider"]
        ):
            raise ValueError("Artifact identity mismatch")
        self.finished(job_id, "download", manifest)
        self.stage(job_id, "verify_download")
        try:
            receipt = self.verify(job_id, manifest, root)
        except ValueError:
            manifest_path.unlink(missing_ok=True)
            raise
        self.finished(job_id, "verify_download", receipt)
        with self.import_lock:
            self.checkpoint(job_id)
            # Cross-process maintenance must use this same file lock.
            lock_path = importer.config.database.with_suffix(".imports.lock")
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            with lock_path.open("a") as guard:
                while True:
                    self.checkpoint(job_id)
                    try:
                        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        self.stop_event.wait(0.2)
                self.stage(job_id, "import")
                with self.services.db.read() as conn:
                    identity = TrackIdentity.load(conn)
                    genre = self.services.db.genres.assignment(
                        conn, identity.members(job["track_id"])
                    )
                imported = self.child(
                    job_id,
                    importer.command(),
                    importer.request(job, receipt["path"], root / "import.json", genre),
                )
                if imported.get("job_id") != job_id or not imported.get("committed"):
                    raise ValueError("Import receipt is uncommitted")
                self.finished(job_id, "import", imported)
                self.stage(job_id, "verify_import")
                final = self.verify(
                    job_id, manifest | {"path": imported["path"]}, importer.config.library
                )
                self.finished(job_id, "verify_import", final)
                self.update(job_id, status="succeeded")
                self.cleanup_source(job_id)
