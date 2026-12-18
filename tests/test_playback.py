import base64
import json
from types import SimpleNamespace

import pytest
from auth_helpers import create_owner_app as create_app
from conftest import add_set, track_id
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.integrations.tidal.playback import playback
from crate_digger.integrations.tidal.plugin import Tidal
from crate_digger.providers.playback import (
    ManagedPlaybackSource,
    PlaybackResponse,
    PlaybackUnavailable,
)


class Reply:
    def __init__(self, body=None, status=206):
        self.body = body
        self.status_code = status
        self.headers = {
            "Content-Length": "3",
            "Content-Range": "bytes 0-2/10",
            "Accept-Ranges": "bytes",
            "Location": "secret",
        }
        self.closed = False

    def json(self):
        return self.body

    def close(self):
        self.closed = True

    def iter_content(self, size):
        yield b"abc"


def manifest(**changes):
    value = {
        "mimeType": "audio/mp4",
        "codecs": "mp4a.40.2",
        "encryptionType": "NONE",
        "urls": ["https://audio.tidal.com/file?secret=hidden"],
    } | changes
    return {
        "assetPresentation": "FULL",
        "manifestMimeType": "application/vnd.tidal.bts",
        "manifest": base64.b64encode(json.dumps(value).encode()).decode(),
    }


def session(data):
    return SimpleNamespace(request=SimpleNamespace(request=lambda *args: Reply(data)))


def test_relay_forwards_range_without_credentials_and_closes(monkeypatch):
    upstream = Reply()
    calls = []

    def get(url, **kwargs):
        calls.append(kwargs)
        return upstream

    monkeypatch.setattr("crate_digger.integrations.tidal.playback.requests.get", get)
    result = playback(session(manifest()), "7", "bytes=0-2")
    assert result.codec == "mp4a.40.2"
    assert list(result.chunks) == [b"abc"]
    assert upstream.closed
    assert result.status == 206 and result.headers["Content-Range"] == "bytes 0-2/10"
    assert "Location" not in result.headers
    assert calls[0]["headers"] == {"Range": "bytes=0-2"}
    assert calls[0]["allow_redirects"] is False


@pytest.mark.parametrize(
    "change",
    [
        {"urls": ["http://audio.tidal.com/file"]},
        {"urls": ["https://127.0.0.1/file"]},
        {"urls": ["https://tidal.com.evil.test/file"]},
        {"urls": ["https://secret@audio.tidal.com/file"]},
        {"encryptionType": "AES"},
        {"keyId": "secret"},
        {"codecs": "flac"},
    ],
)
def test_unsupported_streams_never_reach_cdn(monkeypatch, change):
    monkeypatch.setattr(
        "crate_digger.integrations.tidal.playback.requests.get",
        lambda *a, **kw: pytest.fail("CDN called"),
    )
    with pytest.raises(PlaybackUnavailable):
        playback(session(manifest(**change)), "7", None)


@pytest.mark.parametrize("presentation", [None, "PREVIEW"])
def test_missing_presentation_is_not_treated_as_full(presentation):
    data = manifest() | {"assetPresentation": presentation}
    with pytest.raises(PlaybackUnavailable, match="full playback"):
        playback(session(data), "7", None)


def test_errors_redact_upstream_urls_and_close_redirects(monkeypatch):
    upstream = Reply(status=302)
    monkeypatch.setattr(
        "crate_digger.integrations.tidal.playback.requests.get", lambda *a, **kw: upstream
    )
    with pytest.raises(PlaybackUnavailable) as error:
        playback(session(manifest()), "7", None)
    assert upstream.closed and "secret" not in str(error.value)


def test_playback_api_authentication_ranges_and_no_writes(tmp_path, monkeypatch):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    add_set(services.db, "https://example.test/set", ["DJ"], ["A - Track"])
    tid = track_id(services.db, "A - Track")
    with services.db.connect() as conn:
        services.db.links.set(conn, tid, "tidal", "7", "https://tidal.com/track/7", 100)
    calls, streams = [], []
    credentials = tmp_path / "session"
    credentials.write_text("account")
    services.config.providers["tidal"].session_path = credentials

    def resolve(*args):
        calls.append("manifest")
        return Reply(manifest())

    def open_media(url, **kwargs):
        calls.append(kwargs["headers"].get("Range"))
        streams.append(Reply())
        return streams[-1]

    monkeypatch.setattr(
        Tidal, "session", lambda self: SimpleNamespace(request=SimpleNamespace(request=resolve))
    )
    monkeypatch.setattr("crate_digger.integrations.tidal.playback.requests.get", open_media)
    path = f"/api/tracks/{tid}/playback"
    media = {"Sec-Fetch-Dest": "audio", "Sec-Fetch-Site": "same-origin"}
    with TestClient(create_app(services, token="secret")) as client:
        assert client.get(path, headers=media).status_code == 401
        assert client.post(path).status_code == 401
        from auth_helpers import login_owner

        web = login_owner(client)
        assert client.post(path).status_code == 403
        assert client.post(path, headers=web | {"Origin": "https://evil.test"}).status_code == 403
        assert not calls
        assert client.post(path, headers=web).json() == {
            "url": path + "?provider=tidal",
            "provider": "tidal",
            "label": "Tidal",
            "mode": "full",
            "codec": "mp4a.40.2",
        }
        mobile = web | {"X-Playback-Cache": "1"}
        key = client.post(path, headers=mobile).json()["cache_key"]
        assert len(bytes.fromhex(key)) == 32
        assert client.post(path, headers=mobile).json()["cache_key"] == key
        assert calls == ["manifest"]
        response = client.get(path + "?provider=tidal", headers=media | {"Range": "bytes=0-2"})
        assert response.content == b"abc" and response.status_code == 206
        assert response.headers["cache-control"] == "no-store"
        assert streams[0].closed and calls == ["manifest", "bytes=0-2"]
        assert client.get("/api/queue", headers=media).status_code == 200
        assert client.post(path, headers=media).status_code == 403
        assert client.get(path, headers=media | {"Range": "bytes=0-1,4-6"}).status_code == 422
        assert len(calls) == 2
        assert client.head(path, headers={"Authorization": "Bearer secret"}).content == b""
        assert calls == ["manifest", "bytes=0-2", None]
        credentials.write_text("new account")
        assert client.post(path, headers=mobile).json()["cache_key"] != key
        assert calls == ["manifest", "bytes=0-2", None, "manifest"]
        services.config.providers["tidal"].enabled = False
        assert client.get(path, headers=media).status_code == 502
        with services.db.connect() as conn:
            assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
        check_managed_playback(services, client, web, tid, path, monkeypatch)


def check_managed_playback(services, client, web, tid, path, monkeypatch):
    class Player(ManagedPlaybackSource):
        name = "fixture"
        label = "Fixture"

        def playback_id(self, external_id):
            return external_id

    monkeypatch.setattr(services, "providers", lambda: [Player()])
    assert client.post(path, headers=web).status_code == 502
    with services.db.connect() as conn:
        services.db.links.set(conn, tid, "fixture", "track.42", "https://example.test/42", 100)
    assert client.post(path, headers=web).json() == {
        "format": "managed",
        "track_id": tid,
        "provider": "fixture",
        "mode": "full",
        "label": "Fixture",
        "media_id": "track.42",
    }
    assert client.post(path + "?exclude=fixture", headers=web).status_code == 502
    assert client.get(path + "?provider=fixture", headers=web).status_code == 502
    monkeypatch.setattr(Player, "playback_id", lambda *_: "https://example.test/private")
    response = client.post(path, headers=web)
    assert response.status_code == 502 and "private" not in response.text


def test_relay_unsatisfiable_range_closes_without_body(monkeypatch):
    upstream = Reply(status=416)
    monkeypatch.setattr(
        "crate_digger.integrations.tidal.playback.requests.get", lambda *a, **kw: upstream
    )
    result = playback(session(manifest()), "7", "bytes=100-200")
    assert result.status == 416 and list(result.chunks) == []
    assert "Content-Length" not in result.headers and upstream.closed


def test_relay_closes_on_send_failure():
    import asyncio

    from starlette.requests import ClientDisconnect

    from crate_digger.interfaces.api.app import PlaybackStreamingResponse

    closed = []
    stream = PlaybackResponse(200, {}, iter([b"audio"]), lambda: closed.append(True))

    async def fail(message):
        raise OSError("Disconnected")

    async def receive():
        return {"type": "http.disconnect"}

    async def run():
        await PlaybackStreamingResponse(stream, {})(
            {"type": "http", "asgi": {"spec_version": "2.4"}}, receive, fail
        )

    with pytest.raises(ClientDisconnect):
        asyncio.run(run())
    assert closed == [True]
