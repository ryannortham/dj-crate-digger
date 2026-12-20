"""Pinned Streamrip child entry point: JSON input and progress, no terminal parsing."""

import asyncio
import json
import math
import os
import sys
import time
from contextlib import redirect_stdout
from pathlib import Path


class DownloadFailure(ValueError):
    """Only fixed codes cross the child boundary, never provider exception text."""


def emit(value):
    print(json.dumps(value), flush=True, file=sys.__stdout__)


async def provider_read(fetch, *args, **kwargs):
    """Retry a transient API read once, before any media is written."""
    from aiohttp import ClientConnectionError, ClientResponseError  # ty: ignore[unresolved-import]
    from streamrip.exceptions import NonStreamableError  # ty: ignore[unresolved-import]

    for attempt in range(2):
        try:
            return await fetch(*args, **kwargs)
        except NonStreamableError:
            raise DownloadFailure("unavailable") from None
        except ClientResponseError as error:
            if error.status == 401:
                raise DownloadFailure("auth") from None
            if error.status == 429:
                raise DownloadFailure("rate_limit") from None
            if error.status in (403, 404):
                raise DownloadFailure("unavailable") from None
            if error.status not in (500, 502, 503, 504):
                raise DownloadFailure("provider") from None
        except (ClientConnectionError, TimeoutError):
            pass
        if not attempt:
            await asyncio.sleep(1)
    raise DownloadFailure("connection")


def prepare_metadata(item, item_id):
    """Check recording identity and adapt a catalogue response for the pinned parsers."""
    item = dict(item)
    try:
        duration = float(item.get("duration") or 0)
    except (ValueError, TypeError, OverflowError):
        raise DownloadFailure("identity") from None
    if str(item.get("id")) != item_id or not math.isfinite(duration) or duration <= 0:
        raise DownloadFailure("identity")
    if item.get("allowStreaming") is False:
        raise DownloadFailure("unavailable")
    # Both pinned metadata parsers use the old catalogue spelling.
    # This leaves the actual quality requested from the provider alone.
    if item.get("audioQuality") == "HI_RES_LOSSLESS":
        item["audioQuality"] = "HI_RES"
    # Optional tags must not prevent an otherwise valid stream.
    for field in ("isrc", "copyright"):
        if item.get(field) is None:
            item[field] = ""
    if isinstance(item.get("album"), dict):
        item["album"] = {"cover": None, **item["album"]}
    return item, duration


async def connected_client(quality, credentials):
    from streamrip.client.tidal import TidalClient  # ty: ignore[unresolved-import] - Isolated runtime.
    from streamrip.config import Config  # ty: ignore[unresolved-import] - Isolated runtime.

    class Client(TidalClient):
        async def _api_request(self, path, *args, **kwargs):
            # Lyrics are optional; never hide errors from metadata/media endpoints.
            if path.endswith("/lyrics"):
                return {}
            return await provider_read(super()._api_request, path, *args, **kwargs)

        async def get_metadata(self, item_id, media_type):
            # Validate the same response PendingSingle parses. A second lookup
            # can disagree with the first and doubles the catalogue traffic.
            item = await super().get_metadata(item_id, media_type)
            prepared, self.duration = prepare_metadata(item, item_id)
            return prepared

    if not credentials.get("access_token") or not credentials.get("user_id"):
        raise DownloadFailure("auth")
    config = Config.defaults()
    config.session.tidal.quality = quality
    client = Client(config)
    client.session = await client.get_session()
    try:
        # Refresh belongs to the existing provider connection, never to Streamrip's OAuth client.
        await provider_read(
            client._login_by_access_token, credentials["access_token"], credentials["user_id"]
        )
        client.logged_in = True
    except DownloadFailure:
        await client.session.close()
        raise
    except Exception:
        await client.session.close()
        raise DownloadFailure("auth") from None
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
        track = await PendingSingle(
            request["external_id"], client, config, Database(Dummy(), Dummy())
        ).resolve()
        if track is None:
            raise DownloadFailure("metadata")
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
            "duration": client.duration,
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
    except DownloadFailure as error:
        emit({"failure": str(error), "blocked": str(error) == "auth"})
        raise SystemExit(1) from None
    except Exception:
        emit({"failure": "transfer"})
        raise SystemExit(1) from None
