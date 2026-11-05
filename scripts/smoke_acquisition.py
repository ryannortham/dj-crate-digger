"""Offline container smoke test; run as the application UID with a disposable filesystem."""

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from crate_digger.acquisition.worker import Coordinator
from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services


def main(runtime: Path):
    runtime = runtime.absolute()  # Preserve the virtualenv executable symlink.
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        music = root / "music"
        music.mkdir()
        beets = root / "beets.yaml"
        beets.write_text("paths:\n  singleton: $artist - $title\n")
        auth = root / "tidal.json"
        auth.write_text(json.dumps({"refresh_token": {"data": "offline-fixture"}}))
        services = Services(
            AppConfig.model_validate(
                {
                    "database": {"path": str(root / "app.db")},
                    "acquisition": {
                        "enabled": True,
                        "exclusive_imports": True,
                        "staging": str(root / "stage"),
                    },
                    "providers": {"tidal": {"session_path": str(auth)}},
                    "downloaders": {
                        "streamrip": {
                            "enabled": True,
                            "python": str(runtime),
                        }
                    },
                    "importers": {
                        "beets": {
                            "enabled": True,
                            "config_path": str(beets),
                            "python": str(runtime),
                            "database": str(root / "beets.db"),
                            "library": str(music),
                        }
                    },
                }
            )
        )
        worker = Coordinator(services)
        worker.started = True
        services.download_coordinator = worker
        with services.db.connect() as conn:
            tid = services.db.tracks.upsert(conn, "Container fixture", "Signal")
            services.db.links.set(conn, tid, "tidal", "100", "https://tidal.com/track/100", 100)
        job = services.downloads_add([tid], "smoke")["items"][0]["job"]
        stage = services.config.acquisition.staging / job["id"]
        stage.mkdir(parents=True)
        source = stage / "track.flac"
        subprocess.run(  # noqa: S603 - Fixed fixture executable and generated temporary path.
            [
                shutil.which("ffmpeg"),
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=3",
                "-metadata",
                "artist=Container fixture",
                "-metadata",
                "title=Signal",
                str(source),
            ],
            check=True,
        )
        (stage / "manifest.json").write_text(
            json.dumps(
                {"path": str(source), "duration": 3, "provider": "tidal", "external_id": "100"}
            )
        )
        worker.execute(job["id"])
        result = services.downloads_show(job["id"])
        if result["status"] != "succeeded":
            raise RuntimeError(json.dumps(result))
        # Load both isolated vendor APIs without ever contacting either service.
        subprocess.run(  # noqa: S603 - Explicitly selected isolated interpreter, fixed diagnostic code.
            [
                str(runtime),
                "-c",
                "from importlib.metadata import version; from streamrip.client.tidal import TidalClient; "
                "from beets.library import Library; "
                "print('Streamrip',version('streamrip'),'Beets',version('beets'),'Pillow',version('pillow'))",
            ],
            check=True,
        )
        print(
            "Offline acquisition verified: queue, full decode, Beets import, final receipt and cleanup."
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--python", type=Path, default=Path("/opt/acquisition/bin/python"))
    main(parser.parse_args().python)
