"""Short-lived relay buffers preserve range semantics and isolate recording identities."""

import pytest

from crate_digger.providers import playback_cache as cache_module
from crate_digger.providers.playback import (
    FilePlaybackSource,
    PlaybackResponse,
    PlaybackUnavailable,
    PreparedFile,
)
from crate_digger.providers.playback_cache import PlaybackCache


def stream(body=b"abcdef", **options):
    return PlaybackResponse(
        200,
        {"Content-Type": "audio/mp4", "Content-Length": str(len(body))},
        iter([body]),
        lambda: None,
        provider="source",
        **options,
    )


def save(cache, recording="one", resource="segment", body=b"abcdef", **options):
    response = cache.wrap(recording, resource, stream(body, **options))
    assert b"".join(response.chunks) == body


@pytest.mark.parametrize(
    "value,status,body,content_range",
    [
        (None, 200, b"abcdef", None),
        ("bytes=0-0", 206, b"a", "bytes 0-0/6"),
        ("bytes=2-", 206, b"cdef", "bytes 2-5/6"),
        ("bytes=-2", 206, b"ef", "bytes 4-5/6"),
        ("bytes=99-", 416, b"", "bytes */6"),
    ],
)
def test_cached_ranges(value, status, body, content_range):
    cache = PlaybackCache()
    save(cache)
    response = cache.get("one", "segment", value)
    assert response.status == status
    assert b"".join(response.chunks) == body
    assert response.headers.get("Content-Range") == content_range
    assert response.headers["Content-Length"] == str(len(body))
    assert response.provider == "source"


def test_relay_keeps_current_recording_and_both_preloads():
    cache = PlaybackCache()
    for name in ("current", "next", "following"):
        save(cache, name)
    for name in ("current", "next", "following"):
        assert cache.get(name, "segment", None) is not None
    save(cache, "fourth")
    assert cache.get("current", "segment", None) is None


def test_credentials_recordings_expiry_and_memory_limits(monkeypatch):
    cache = PlaybackCache(max_bytes=12, max_entry=6, tracks=2)
    save(cache, ("account-one", "track-one"))
    assert cache.get(("account-two", "track-one"), "segment", None) is None
    save(cache, "two")
    save(cache, "three")
    assert cache.get(("account-one", "track-one"), "segment", None) is None
    save(cache, "three", resource="another")
    assert cache.get("two", "segment", None) is None
    save(cache, "large", body=b"1234567")
    assert cache.get("large", "segment", None) is None
    monkeypatch.setattr(cache_module, "monotonic", lambda: float("inf"))
    assert cache.get("three", "segment", None) is None


def test_partial_failed_or_unconsumed_streams_are_not_cached():
    cache = PlaybackCache()
    response = cache.wrap("one", "segment", stream())
    next(response.chunks)
    response.chunks.close()
    assert cache.get("one", "segment", None) is None
    partial = stream()
    partial.status = 206
    partial.headers["Content-Range"] = "bytes 0-5/12"
    assert cache.wrap("one", "segment", partial) is partial
    truncated = stream()
    truncated.headers["Content-Length"] = "12"
    list(cache.wrap("one", "segment", truncated).chunks)
    assert cache.get("one", "segment", None) is None
    failed_chunked = stream(complete=lambda: False)
    failed_chunked.headers.pop("Content-Length")
    list(cache.wrap("one", "segment", failed_chunked).chunks)
    assert cache.get("one", "segment", None) is None


def test_vod_manifest_is_reused_but_live_manifests_are_not_frozen():
    cache = PlaybackCache()
    live = b"#EXTM3U\n#EXTINF:6,\n?resource=opaque\n"
    save(cache, resource=None, body=live, format="hls")
    assert cache.get("one", None, None) is None
    save(cache, resource=None, body=live + b"#EXT-X-ENDLIST\n", format="hls")
    response = cache.get("one", None, "bytes=0-0")
    assert response.status == 200
    assert b"#EXT-X-ENDLIST" in b"".join(response.chunks)


def test_active_audio_keeps_manifest_references_for_long_tracks(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(cache_module, "monotonic", lambda: now[0])
    cache = PlaybackCache()
    save(cache, resource=None, body=b"#EXTM3U\n#EXT-X-ENDLIST\n", format="hls")
    now[0] = 290
    save(cache)
    now[0] = 310
    assert cache.get("one", None, None) is not None
    now[0] = 591
    assert cache.get("one", None, None) is None


def test_file_openers_expire_and_failures_invalidate_only_the_matching_recording(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(cache_module, "monotonic", lambda: now[0])
    cache = PlaybackCache(tracks=2)
    lookups = []
    opened = []

    class Files(FilePlaybackSource):
        def playback_cache_identity(self):
            return "account"

        def prepare_file(self, external_id):
            lookups.append(external_id)

            def open_file(byte_range):
                opened.append(byte_range)
                if byte_range == "bytes=4-":
                    raise PlaybackUnavailable("Expired")
                return stream()

            return PreparedFile("mp3", open_file)

    def relay(track, byte_range=None, *, prepare=False):
        return cache.relay(Files(), "files", track, byte_range, None, prepare=prepare)

    for track in ("a", "b", "c"):
        assert relay(track, "bytes=0-0", prepare=True).codec == "mp3"
    assert not opened
    relay("b")
    with pytest.raises(PlaybackUnavailable):
        relay("b", "bytes=4-")
    relay("c")
    relay("b")
    assert lookups == ["a", "b", "c", "b"]
    relay("a")
    assert lookups[-1] == "a"
    now[0] = 61
    relay("a")
    assert lookups == ["a", "b", "c", "b", "a", "a"]
    assert opened == [None, "bytes=4-", None, None, None, None]
