"""Relay public AAC HLS through opaque, recording-bound resource references."""

import re
import secrets
from collections import OrderedDict
from threading import Lock
from time import monotonic
from urllib.parse import urljoin, urlsplit

import httpx

from crate_digger.integrations.media import stream_response
from crate_digger.providers.playback import PlaybackResponse, PlaybackUnavailable, validate_range

MEDIA_HOST = "playback.media-streaming.soundcloud.cloud"
PLAYLIST_TYPES = {"application/vnd.apple.mpegurl", "application/x-mpegurl", "audio/mpegurl"}
# Only metadata lives in memory. Never cache audio, tokens or returned embed HTML here.
_resources: OrderedDict[str, tuple[str, str, str, float]] = OrderedDict()
_resource_lock = Lock()
RESOURCE_LIMIT = 8192
RESOURCE_SECONDS = 7200


def safe_url(value: object) -> str:
    if isinstance(value, str):
        try:
            parsed = urlsplit(value)
            if (
                parsed.scheme == "https"
                and parsed.hostname == MEDIA_HOST
                and not parsed.username
                and not parsed.password
                and not parsed.port
                and not parsed.fragment
            ):
                return value
        except ValueError:
            pass
    raise PlaybackUnavailable("SoundCloud returned an unsupported media location.")


def remember(identity: str, external_id: str, url: str) -> str:
    safe_url(url)
    now = monotonic()
    with _resource_lock:
        for key in list(_resources):
            if _resources[key][3] <= now:
                del _resources[key]
        key = secrets.token_urlsafe(24)
        _resources[key] = (identity, external_id, url, now + RESOURCE_SECONDS)
        while len(_resources) > RESOURCE_LIMIT:
            _resources.popitem(last=False)
    return f"?provider=soundcloud&resource={key}"


def resource_url(identity: str, external_id: str, resource: str) -> str:
    with _resource_lock:
        saved = _resources.get(resource)
        if saved and saved[:2] == (identity, external_id) and saved[3] > monotonic():
            _resources.move_to_end(resource)
            return saved[2]
    raise PlaybackUnavailable("SoundCloud playback expired. Press Play to reconnect.")


def rewrite_playlist(text: str, base: str, identity: str, external_id: str) -> bytes:
    if not text.startswith("#EXTM3U") or len(text) > 1024 * 1024:
        raise PlaybackUnavailable("SoundCloud returned an invalid HLS playlist.")

    def relay(value: str) -> str:
        return remember(identity, external_id, urljoin(base, value))

    lines = []
    for line in text.splitlines():
        line = line.strip()
        if (
            line.startswith(("#EXT-X-KEY:", "#EXT-X-SESSION-KEY:"))
            and line.split(":", 1)[1] != "METHOD=NONE"
        ):
            raise PlaybackUnavailable(
                "SoundCloud returned an encrypted stream that is unsupported."
            )
        if line.startswith("#"):
            # Only playback URIs are forwarded. Reject variable substitution and unknown URI tags.
            if line.startswith("#EXT-X-DEFINE:") or "{$" in line:
                raise PlaybackUnavailable("SoundCloud returned an unsupported HLS playlist.")
            line = re.sub(r'URI="([^"]+)"', lambda match: f'URI="{relay(match[1])}"', line)
            # Prevent upstream locations in comments and unrecognised attribute spellings.
            if "https:" in line or "http:" in line or "URI='" in line:
                raise PlaybackUnavailable("SoundCloud returned an unsupported HLS playlist.")
        elif line:
            line = relay(line)
        lines.append(line)
    return ("\n".join(lines) + "\n").encode()


def playback(
    provider, external_id: str, byte_range: str | None, resource: str | None = None
) -> PlaybackResponse:
    validate_range(byte_range)
    if not external_id.isascii() or not external_id.isdigit() or int(external_id) <= 0:
        raise PlaybackUnavailable("This SoundCloud link has no valid track identity. Recheck it.")
    client = upstream = None
    try:
        identity = provider.auth.identity()
        attribution = {}
        if resource:
            url = resource_url(identity, external_id, resource)
        else:
            url, attribution = provider.auth.stream(external_id)
            url = safe_url(url)
        client = httpx.Client(
            transport=provider.transport,
            timeout=provider.config.timeout_seconds,
            follow_redirects=False,
            trust_env=False,
        )
        # Each redirect is validated before any request; account tokens never reach media hosts.
        upstream, url = open_stream(client, url, resource, byte_range)
        if upstream.status_code not in (200, 206, 416):
            raise PlaybackUnavailable(
                "SoundCloud could not deliver this stream. Press Play to retry."
            )
        if upstream.headers.get("content-encoding", "identity").lower() != "identity":
            raise PlaybackUnavailable("SoundCloud returned an unsupported stream encoding.")
        mime = upstream.headers.get("content-type", "").split(";", 1)[0].lower()
        if not resource or mime in PLAYLIST_TYPES or urlsplit(url).path.endswith(".m3u8"):
            body = bytearray()
            for chunk in upstream.iter_bytes():
                body.extend(chunk)
                if len(body) > 1024 * 1024:
                    raise PlaybackUnavailable("SoundCloud returned an oversized playlist.")
            playlist = rewrite_playlist(body.decode("utf-8"), url, identity, external_id)
            upstream.close()
            client.close()
            return PlaybackResponse(
                200,
                {"Content-Type": "application/vnd.apple.mpegurl"},
                iter([playlist]),
                lambda: None,
                format="hls",
                codec="aac",
                attribution=attribution,
            )
        if upstream.status_code != 416 and mime not in (
            "audio/aac",
            "audio/mp4",
            "video/mp4",
            "video/mp2t",
            "audio/mpeg",
            "application/octet-stream",
        ):
            raise PlaybackUnavailable("SoundCloud returned an unsupported audio format.")
        headers = {
            name: upstream.headers[name]
            for name in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges")
            if name in upstream.headers
        }

        return stream_response(upstream, client, headers)
    except Exception as error:
        if upstream is not None:
            upstream.close()
        if client is not None:
            client.close()
        if isinstance(error, PlaybackUnavailable):
            raise
        raise PlaybackUnavailable(
            "SoundCloud playback is unavailable. Check its connection in Settings."
        ) from None


def open_stream(client, url, resource, byte_range):
    for _ in range(5):
        safe_url(url)
        headers = {"Accept-Encoding": "identity"}
        if resource and byte_range:
            headers["Range"] = byte_range
        upstream = client.send(client.build_request("GET", url, headers=headers), stream=True)
        if upstream.status_code not in (301, 302, 303, 307, 308):
            break
        location = upstream.headers.get("location")
        upstream.close()
        if not location:
            raise PlaybackUnavailable("SoundCloud returned an invalid playback redirect.")
        url = safe_url(urljoin(url, location))
    return upstream, url
