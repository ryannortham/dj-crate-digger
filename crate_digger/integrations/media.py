"""Close an HTTP media stream on completion, disconnect, range miss or upstream failure."""

import httpx

from crate_digger.providers.playback import PlaybackResponse


def stream_response(
    upstream: httpx.Response, client: httpx.Client, headers: dict[str, str]
) -> PlaybackResponse:
    def close():
        upstream.close()
        client.close()

    if upstream.status_code == 416:
        headers.pop("Content-Length", None)
        close()
        return PlaybackResponse(416, headers, iter(()), lambda: None)

    finished = False

    def chunks():
        nonlocal finished
        try:
            yield from upstream.iter_bytes(64 * 1024)
            finished = True
        except httpx.HTTPError:
            return
        finally:
            close()

    return PlaybackResponse(
        upstream.status_code, headers, chunks(), close, complete=lambda: finished
    )
