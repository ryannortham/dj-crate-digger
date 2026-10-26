"""Relay an API-provided MP3 preview from Beatport's exact sample host."""

from urllib.parse import urlsplit

import httpx

from crate_digger.providers.playback import PlaybackResponse, PlaybackUnavailable, validate_range


def preview_url(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        url = urlsplit(value)
        if (
            url.scheme == "https"
            and url.hostname == "geo-samples.beatport.com"
            and not url.username
            and not url.password
            and not url.port
            and url.path.lower().endswith(".mp3")
        ):
            return value
    except ValueError:
        pass
    return None


def playback(provider, external_id: str, byte_range: str | None) -> PlaybackResponse:
    validate_range(byte_range)
    upstream = client = None
    try:
        track = provider.track(external_id)
        url = preview_url(track.get("sample_url"))
        if not url:
            raise PlaybackUnavailable(
                "Beatport did not provide a supported preview for this track."
            )
        client = httpx.Client(
            timeout=provider.config.timeout_seconds,
            follow_redirects=False,
            trust_env=False,
            transport=provider.transport,
        )
        upstream = client.send(
            client.build_request(
                "GET",
                url,
                headers={
                    "Accept-Encoding": "identity",
                    **({"Range": byte_range} if byte_range else {}),
                },
            ),
            stream=True,
        )
        if upstream.status_code not in (200, 206, 416):
            raise PlaybackUnavailable("Beatport could not open this preview. Try Play again.")
        if upstream.headers.get("content-encoding", "identity").lower() != "identity":
            raise PlaybackUnavailable("Beatport returned an unsupported preview encoding.")
        if upstream.status_code != 416 and upstream.headers.get("content-type", "").split(";")[
            0
        ] not in (
            "audio/mpeg",
            "audio/mp3",
        ):
            raise PlaybackUnavailable("Beatport returned an unsupported preview format.")
        headers = {
            name: upstream.headers[name]
            for name in ("Content-Length", "Content-Range", "Accept-Ranges")
            if name in upstream.headers
        }
        headers["Content-Type"] = "audio/mpeg"

        def close():
            upstream.close()
            client.close()

        if upstream.status_code == 416:
            headers.pop("Content-Length", None)
            close()
            return PlaybackResponse(416, headers, iter(()), lambda: None)

        def chunks():
            try:
                yield from upstream.iter_bytes(64 * 1024)
            except httpx.HTTPError:
                return
            finally:
                close()

        return PlaybackResponse(upstream.status_code, headers, chunks(), close)
    except Exception as error:
        if upstream is not None:
            upstream.close()
        if client is not None:
            client.close()
        if isinstance(error, PlaybackUnavailable):
            raise
        raise PlaybackUnavailable(
            "Beatport preview is unavailable. Check the Beatport connection in Settings."
        ) from None
