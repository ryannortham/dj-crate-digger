"""Pinned Streamrip child entry point: JSON input and progress, no terminal parsing."""

import asyncio
import json
import os
import sys
import time
from contextlib import redirect_stdout
from pathlib import Path


def emit(value):
    print(json.dumps(value), flush=True, file=sys.__stdout__)


async def connected_client(quality, credentials):
    from streamrip.client.tidal import TidalClient  # ty: ignore[unresolved-import] - Isolated runtime.
    from streamrip.config import Config  # ty: ignore[unresolved-import] - Isolated runtime.

    class Client(TidalClient):
        async def _api_request(self, path, *args, **kwargs):
            # Lyrics are optional; never hide errors from metadata/media endpoints.
            if path.endswith("/lyrics"):
                return {}
            return await super()._api_request(path, *args, **kwargs)

    if not credentials.get("access_token") or not credentials.get("user_id"):
        raise ValueError("auth")
    config = Config.defaults()
    config.session.tidal.quality = quality
    client = Client(config)
    client.session = await client.get_session()
    try:
        # Refresh belongs to the existing provider connection, never to Streamrip's OAuth client.
        await client._login_by_access_token(credentials["access_token"], credentials["user_id"])
        client.logged_in = True
    except Exception:
        await client.session.close()
        raise ValueError("auth") from None
    return config, client


async def check(request):
    _, client = await connected_client(request["quality"], request.get("session", {}))
    try:
        emit({"result": {"checked": True}})
    finally:
        await client.session.close()


async def download(request):
    from streamrip.db import Database, Dummy  # ty: ignore[unresolved-import] - Isolated runtime.
    from streamrip.media.track import PendingSingle  # ty: ignore[unresolved-import] - Isolated runtime.
    from streamrip.metadata import tag_file  # ty: ignore[unresolved-import] - Isolated runtime.

    root = Path(request["root"]).resolve()
    config, client = await connected_client(request["quality"], request.get("session", {}))
    try:
        config.session.downloads.folder = str(root)
        config.session.downloads.concurrency = False
        config.session.downloads.max_connections = 1
        config.session.filepaths.add_singles_to_folder = False
        config.session.artwork.save_artwork = False
        config.session.conversion.enabled = False
        config.session.cli.progress_bars = False
        metadata = await client.get_metadata(request["external_id"], "track")
        duration = float(metadata.get("duration") or 0)
        if str(metadata.get("id")) != request["external_id"] or duration <= 0:
            raise ValueError("identity")
        track = await PendingSingle(
            request["external_id"], client, config, Database(Dummy(), Dummy())
        ).resolve()
        if track is None:
            raise ValueError("unavailable")
        await track.preprocess()
        path = Path(track.download_path).resolve()
        if not path.is_relative_to(root):
            raise ValueError("path")
        size = await track.downloadable.size()
        received = 0
        last = 0.0

        def progress(amount):
            nonlocal received, last
            received += amount
            current = time.monotonic()
            if current - last >= 1:
                emit({"progress": {"bytes": received, "total_bytes": size}})
                last = current

        # Bypass Streamrip's Track.download, which can swallow transfer errors.
        await track.downloadable.download(str(path), progress)
        await tag_file(str(path), track.meta, track.cover_path)
        manifest = {
            "path": str(path),
            "duration": duration,
            "provider": "tidal",
            "external_id": request["external_id"],
            "catalogue_quality": track.meta.info.quality,
            "requested_quality": request["quality"],
        }
        temporary = root / "manifest.tmp"
        with temporary.open("w") as out:
            json.dump(manifest, out)
            out.flush()
            os.fsync(out.fileno())
        temporary.replace(root / "manifest.json")
        emit({"result": manifest})
    finally:
        await client.session.close()


if __name__ == "__main__":
    try:
        request = json.load(sys.stdin)
        with redirect_stdout(sys.stderr):
            asyncio.run(check(request) if request.get("mode") == "check" else download(request))
    except Exception as error:
        # Never emit vendor exception messages, which can include signed URLs or tokens.
        emit(
            {
                "error": "Tidal authentication needs attention."
                if str(error) == "auth"
                else "Streamrip could not produce a verified track.",
                "blocked": str(error) == "auth",
            }
        )
        raise SystemExit(1) from None
