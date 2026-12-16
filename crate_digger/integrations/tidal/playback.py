"""Tidal's existing device session, restricted to full, unencrypted AAC streams."""

import base64
import json
from urllib.parse import urlsplit

import requests

from crate_digger.providers.playback import (
    PlaybackResponse,
    PlaybackUnavailable,
    PreparedFile,
    validate_range,
)


def playback(session, external_id: str, byte_range: str | None) -> PlaybackResponse:
    validate_range(byte_range)
    return prepare_file(session, external_id).open(byte_range)


def prepare_file(session, external_id: str) -> PreparedFile:
    if not external_id.isascii() or not external_id.isdigit():
        raise PlaybackUnavailable("The saved Tidal link has no valid track ID.")
    try:
        response = session.request.request(
            "GET",
            f"tracks/{external_id}/playbackinfopostpaywall",
            {"playbackmode": "STREAM", "audioquality": "HIGH", "assetpresentation": "FULL"},
        )
        try:
            data = response.json()
        finally:
            response.close()
        # Read the response itself: tidalapi's parsed Stream defaults missing presentation to FULL.
        if data.get("assetPresentation") != "FULL":
            raise PlaybackUnavailable("Tidal did not provide full playback for this track.")
        if data.get("manifestMimeType") != "application/vnd.tidal.bts":
            raise PlaybackUnavailable(
                "This Tidal stream format is not supported. Open it in Tidal."
            )
        manifest = json.loads(base64.b64decode(data["manifest"], validate=True))
        if (
            manifest.get("encryptionType") != "NONE"
            or manifest.get("keyId")
            or manifest.get("mimeType") != "audio/mp4"
            or manifest.get("codecs") != "mp4a.40.2"
        ):
            raise PlaybackUnavailable(
                "This Tidal stream needs an unsupported format or DRM. Open it in Tidal."
            )
        urls = manifest.get("urls", [])
        if not isinstance(urls, list) or len(urls) != 1:
            raise PlaybackUnavailable("Tidal did not provide a supported audio stream.")
        url = urlsplit(urls[0])
        host = url.hostname or ""
        if (
            url.scheme != "https"
            or url.username
            or url.password
            or url.port not in (None, 443)
            or not (host.endswith(".tidal.com") or host.endswith(".tidalcdn.com"))
        ):
            raise PlaybackUnavailable("Tidal returned an unsupported audio host.")
        location = urls[0]
        return PreparedFile(manifest["codecs"], lambda value: _open(location, value))
    except PlaybackUnavailable:
        raise
    except Exception:
        raise PlaybackUnavailable(
            "Tidal playback is unavailable. Check the Tidal login in Sync status and try again."
        ) from None


def _open(location: str, byte_range: str | None) -> PlaybackResponse:
    upstream = None
    try:
        # Never forward the account token, cookies, incoming headers or redirects to the CDN.
        upstream = requests.get(
            location,
            headers={"Range": byte_range} if byte_range else {},
            stream=True,
            timeout=(10, 20),
            allow_redirects=False,
        )
        if upstream.status_code not in (200, 206, 416):
            raise PlaybackUnavailable("Tidal could not open this track. Try Play again.")
        headers = {
            name: upstream.headers[name]
            for name in ("Content-Length", "Content-Range", "Accept-Ranges")
            if name in upstream.headers
        }
        headers["Content-Type"] = "audio/mp4"
        if upstream.status_code == 416:
            headers.pop("Content-Length", None)
            upstream.close()
            return PlaybackResponse(416, headers, iter(()), lambda: None)

        def chunks():
            try:
                yield from upstream.iter_content(64 * 1024)
            except requests.RequestException:
                # End the stream: never surface a signed CDN URL in an ASGI error or log.
                return
            finally:
                upstream.close()

        return PlaybackResponse(
            upstream.status_code, headers, chunks(), upstream.close, codec="mp4a.40.2"
        )
    except PlaybackUnavailable:
        if upstream is not None:
            upstream.close()
        raise
    except Exception:
        if upstream is not None:
            upstream.close()
        raise PlaybackUnavailable(
            "Tidal playback is unavailable. Check the Tidal login in Sync status and try again."
        ) from None
