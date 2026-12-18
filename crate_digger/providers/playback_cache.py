"""Short-lived file openers and bounded HLS relay buffers, held only in memory."""

import re
from collections import OrderedDict
from collections.abc import Hashable, Iterator
from dataclasses import dataclass, replace
from threading import Lock
from time import monotonic

from crate_digger.providers.playback import (
    FilePlaybackSource,
    HLSPlaybackSource,
    PlaybackResponse,
    PlaybackSource,
    PlaybackUnavailable,
    PreparedFile,
)


@dataclass
class BufferedPlayback:
    stream: PlaybackResponse
    body: bytes
    expires: float
    created: float


class PlaybackCache:
    """Keep bounded HLS buffers for the current recording and the next two."""

    def __init__(
        self,
        max_bytes: int = 32 * 1024 * 1024,
        max_entry: int = 2 * 1024 * 1024,
        seconds: float = 300,
        tracks: int = 3,
    ) -> None:
        self.max_bytes = max_bytes
        self.max_entry = max_entry
        self.seconds = seconds
        self.tracks = tracks
        self.entries: OrderedDict[tuple[Hashable, str | None], BufferedPlayback] = OrderedDict()
        self.files: OrderedDict[Hashable, tuple[float, PreparedFile]] = OrderedDict()
        self.lock = Lock()

    def _file(
        self,
        provider: FilePlaybackSource,
        name: str,
        external_id: str,
        byte_range: str | None,
        prepare: bool,
    ) -> PlaybackResponse:
        identity = provider.playback_cache_identity()
        key = (name, identity, external_id)
        with self.lock:
            now = monotonic()
            for old, (expiry, _) in list(self.files.items()):
                if expiry <= now:
                    del self.files[old]
            saved = self.files.get(key)
        if saved:
            _, file = saved
        else:
            file = provider.prepare_file(external_id)
            # Do not associate an in-flight resolution with a replacement account.
            if identity is not None and identity == provider.playback_cache_identity():
                with self.lock:
                    self.files[key] = (monotonic() + min(60, self.seconds), file)
                    self.files.move_to_end(key)
                    while len(self.files) > self.tracks:
                        self.files.popitem(last=False)
        if prepare:
            return PlaybackResponse(
                200,
                {},
                iter(()),
                lambda: None,
                codec=file.codec,
                cache_identity=(identity, external_id) if identity is not None else None,
            )
        try:
            return file.open(byte_range)
        except PlaybackUnavailable:
            # A rejected signed location must not poison the next attempt.
            with self.lock:
                current = self.files.get(key)
                if current and current[1] is file:
                    del self.files[key]
            raise

    def relay(
        self,
        provider: PlaybackSource,
        name: str,
        external_id: str,
        byte_range: str | None,
        resource: str | None,
        *,
        prepare: bool = False,
    ) -> PlaybackResponse:
        """Buffer opted-in providers after callers validate current enabled recording links."""
        if resource is None and isinstance(provider, FilePlaybackSource):
            return self._file(provider, name, external_id, byte_range, prepare)
        identity = (
            provider.playback_cache_identity() if isinstance(provider, HLSPlaybackSource) else None
        )
        recording = (name, identity, external_id)
        if identity is not None:
            buffered = self.get(recording, resource, byte_range)
            if buffered is not None:
                if prepare:
                    buffered.cache_identity = (identity, external_id)
                return buffered
        if resource is not None:
            if not isinstance(provider, HLSPlaybackSource):
                raise PlaybackUnavailable("This provider does not support HLS resources.")
            stream = provider.playback_resource(external_id, resource, byte_range)
        else:
            stream = provider.playback(external_id, byte_range)
        if identity is None:
            return stream
        wrapped = self.wrap(recording, resource, stream)
        if prepare and stream.format == "hls":
            wrapped.cache_identity = (identity, external_id)
            # Commit the already fetched playlist to the VOD cache before POST closes it.
            try:
                for _ in wrapped.chunks:
                    pass
            except Exception:
                wrapped.close()
                raise
        return wrapped

    def get(
        self, recording: Hashable, resource: str | None, byte_range: str | None
    ) -> PlaybackResponse | None:
        """Return a fresh response, including byte-range semantics, for a complete buffer."""
        with self.lock:
            self._prune()
            key = (recording, resource)
            saved = self.entries.get(key)
            if saved is None:
                return None
            self.entries.move_to_end(key)
            stream, body = saved.stream, saved.body
        headers = stream.headers | {"Content-Length": str(len(body))}
        headers.pop("Content-Range", None)
        status = 200
        if byte_range and stream.format != "hls":
            first, last = byte_range.removeprefix("bytes=").split("-")
            start = int(first) if first else max(0, len(body) - int(last))
            end = min(int(last), len(body) - 1) if first and last else len(body) - 1
            if start >= len(body) or end < start:
                body, status = b"", 416
                headers["Content-Range"] = f"bytes */{len(saved.body)}"
            else:
                body, status = body[start : end + 1], 206
                headers["Content-Range"] = f"bytes {start}-{end}/{len(saved.body)}"
            headers["Content-Length"] = str(len(body))
        return replace(
            stream, status=status, headers=headers, chunks=iter([body]), close=lambda: None
        )

    def wrap(
        self, recording: Hashable, resource: str | None, stream: PlaybackResponse
    ) -> PlaybackResponse:
        """Capture only fully consumed, successful responses; partial/error bodies stay uncached."""
        content_range = stream.headers.get("Content-Range", "")
        complete_range = re.fullmatch(r"bytes 0-(\d+)/(\d+)", content_range)
        if stream.status != 200 and not (
            stream.status == 206
            and complete_range
            and int(complete_range[1]) + 1 == int(complete_range[2])
        ):
            return stream
        original = stream.chunks

        def chunks() -> Iterator[bytes]:
            body = bytearray()
            oversized = False
            for chunk in original:
                if not oversized:
                    if len(body) + len(chunk) > self.max_entry:
                        body.clear()
                        oversized = True
                    else:
                        body.extend(chunk)
                yield chunk
            expected = stream.headers.get("Content-Length")
            if stream.complete is not None and not stream.complete():
                return
            if oversized or not body or (expected and int(expected) != len(body)):
                return
            if complete_range and len(body) != int(complete_range[2]):
                return
            # Live playlists must keep refreshing. Rewritten VOD references outlive this cache.
            if stream.format == "hls" and not any(
                tag in body for tag in (b"#EXT-X-ENDLIST", b"#EXT-X-STREAM-INF", b"#EXT-X-MEDIA:")
            ):
                return
            with self.lock:
                now = monotonic()
                self.entries[(recording, resource)] = BufferedPlayback(
                    replace(wrapped, chunks=iter(()), close=lambda: None, complete=None),
                    bytes(body),
                    now + self.seconds,
                    now,
                )
                self.entries.move_to_end((recording, resource))
                self._prune()

        wrapped = replace(stream, chunks=chunks())
        return wrapped

    def _prune(self) -> None:
        now = monotonic()
        active = {key[0] for key, saved in self.entries.items() if saved.expires > now}
        for key, saved in list(self.entries.items()):
            # Keep the original opaque segment references while recently played audio remains.
            # A hard hour limit stays below the provider's two-hour reference lifetime.
            active_manifest = (
                saved.stream.format == "hls" and key[0] in active and saved.created + 3600 > now
            )
            if saved.expires <= now and not active_manifest:
                del self.entries[key]
        recordings = list(dict.fromkeys(key[0] for key in reversed(self.entries)))
        for key in list(self.entries):
            if key[0] not in recordings[: self.tracks]:
                del self.entries[key]
        size = sum(len(saved.body) for saved in self.entries.values())
        while size > self.max_bytes and self.entries:
            _, saved = self.entries.popitem(last=False)
            size -= len(saved.body)
