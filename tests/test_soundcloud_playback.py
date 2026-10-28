"""SoundCloud OAuth and AAC HLS relay without credentials, CDN access or paid calls."""

import json
import re
from urllib.parse import parse_qs

import httpx
import pytest
from conftest import add_set, track_id
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.integrations.soundcloud import playback as media
from crate_digger.integrations.soundcloud.auth import ApplicationSession
from crate_digger.integrations.soundcloud.plugin import SoundCloud, SoundCloudConfig
from crate_digger.interfaces.api.app import create_app
from crate_digger.providers.playback import PlaybackUnavailable

HOST = "https://playback.media-streaming.soundcloud.cloud"
PLAYLIST = (
    '#EXTM3U\n#EXT-X-TARGETDURATION:6\n#EXT-X-MAP:URI="init.mp4?signature=private"\n'
    "#EXTINF:6,\nsegment.m4s?signature=private\n#EXT-X-ENDLIST\n"
)


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("CRATE_DIGGER_SOUNDCLOUD_CLIENT_ID", "application")
    monkeypatch.setenv("CRATE_DIGGER_SOUNDCLOUD_CLIENT_SECRET", "application-secret")
    return SoundCloudConfig(enabled=True, session_path=tmp_path / "session.json")


def upstream(request, *, track_changes=None, playlist=PLAYLIST):
    if request.url.host == "secure.soundcloud.com":
        return httpx.Response(
            200,
            json={
                "access_token": "private-token",
                "refresh_token": "refresh-one",
                "expires_in": 3600,
            },
        )
    if request.url.host == "api.soundcloud.com":
        assert request.headers["authorization"] == "OAuth private-token"
        if request.url.path.endswith("/streams"):
            return httpx.Response(
                200, json={"hls_aac_160_url": HOST + "/track/playlist.m3u8?signature=private"}
            )
        return httpx.Response(
            200,
            json={
                "urn": "soundcloud:tracks:7",
                "streamable": True,
                "access": "playable",
                "user": {
                    "username": "Uploader",
                    "permalink_url": "https://soundcloud.com/uploader",
                },
            }
            | (track_changes or {}),
        )
    assert request.url.host == "playback.media-streaming.soundcloud.cloud"
    assert "authorization" not in request.headers
    if request.url.path.endswith(".m3u8"):
        assert "range" not in request.headers
        return httpx.Response(
            200, text=playlist, headers={"Content-Type": "application/vnd.apple.mpegurl"}
        )
    return httpx.Response(
        206,
        content=b"aac",
        headers={
            "Content-Type": "audio/mp4",
            "Content-Range": "bytes 0-2/30",
            "Accept-Ranges": "bytes",
            "Location": "private-location",
            "Set-Cookie": "private-cookie",
        },
    )


def test_playlists_relay_init_and_segments_with_ranges_without_leaking_credentials(config):
    requests = []

    def respond(request):
        requests.append(request)
        return upstream(request)

    provider = SoundCloud(config, httpx.MockTransport(respond))
    root = provider.playback("7", "bytes=0-0")
    assert root.format == "hls" and root.attribution["uploader"] == "Uploader"
    playlist = b"".join(root.chunks).decode()
    assert "signature" not in playlist and HOST not in playlist
    assert "private" not in playlist and "token" not in playlist
    references = re.findall(r"resource=([A-Za-z0-9_-]+)", playlist)
    assert len(references) == 2
    for resource in references:
        segment = provider.playback_resource("7", resource, "bytes=0-2")
        assert segment.status == 206 and b"".join(segment.chunks) == b"aac"
        assert segment.headers["Content-Range"] == "bytes 0-2/30"
        assert "Location" not in segment.headers and "Set-Cookie" not in segment.headers
        assert requests[-1].headers["range"] == "bytes=0-2"
    assert sum(request.url.host == "secure.soundcloud.com" for request in requests) == 1
    assert json.loads(config.session_path.read_text())["refresh_token"] == "refresh-one"
    assert config.session_path.stat().st_mode & 0o777 == 0o600


def test_tokens_are_reused_refreshed_and_replaced_when_credentials_change(config, monkeypatch):
    calls = []

    def exchange(request):
        calls.append(request)
        if len(calls) == 1:
            assert request.headers["authorization"].startswith("Basic ")
            assert request.content == b"grant_type=client_credentials"
        if len(calls) == 2:
            assert "authorization" not in request.headers
            assert parse_qs(request.content.decode())["refresh_token"] == ["refresh-one"]
        return httpx.Response(
            200,
            json={
                "access_token": f"token-{len(calls)}",
                "expires_in": 3600,
                "refresh_token": "refresh-one" if len(calls) == 1 else "refresh-two",
            },
        )

    auth = ApplicationSession(config, httpx.MockTransport(exchange))
    assert auth.token() == auth.token() == "token-1"
    saved = json.loads(config.session_path.read_text())
    saved["expires_at"] = 0
    config.session_path.write_text(json.dumps(saved))
    assert auth.token() == "token-2"
    assert json.loads(config.session_path.read_text())["refresh_token"] == "refresh-two"
    monkeypatch.setenv("CRATE_DIGGER_SOUNDCLOUD_CLIENT_SECRET", "replacement-secret")
    assert auth.token() == "token-3"
    assert calls[-1].content == b"grant_type=client_credentials"


def test_failed_refresh_is_consumed_and_errors_never_expose_secrets(config):
    auth = ApplicationSession(config)
    config.session_path.write_text(
        json.dumps(
            {
                "application": auth.identity(),
                "access_token": "old-token",
                "refresh_token": "single-use-secret",
                "expires_at": 0,
            }
        )
    )

    def timeout(request):
        raise httpx.ReadTimeout("private upstream details with application-secret", request=request)

    auth.transport = httpx.MockTransport(timeout)
    with pytest.raises(PlaybackUnavailable) as error:
        auth.token()
    assert "application-secret" not in str(error.value)
    assert json.loads(config.session_path.read_text()) == {"application": auth.identity()}


def test_api_rejection_refreshes_once_and_uses_the_replacement_token(config):
    grants, api_calls = [], []

    def respond(request):
        if request.url.host == "secure.soundcloud.com":
            grants.append(request)
            return httpx.Response(
                200,
                json={
                    "access_token": f"token-{len(grants)}",
                    "expires_in": 3600,
                    "refresh_token": "refresh-secret",
                },
            )
        api_calls.append(request)
        return (
            httpx.Response(401)
            if len(api_calls) == 1
            else httpx.Response(200, json={"urn": "soundcloud:tracks:7"})
        )

    provider = SoundCloud(config, httpx.MockTransport(respond))
    assert media.api_json(provider, "/tracks/soundcloud%3Atracks%3A7") == {
        "urn": "soundcloud:tracks:7"
    }
    assert [request.headers["authorization"] for request in api_calls] == [
        "OAuth token-1",
        "OAuth token-2",
    ]
    assert len(grants) == 2


@pytest.mark.parametrize("status", [200, 401, 403, 429])
def test_connection_check_validates_cached_tokens_with_the_api(config, status):
    requests = []

    def respond(request):
        requests.append(request)
        if request.url.host == "secure.soundcloud.com":
            return upstream(request)
        assert request.url.host == "api.soundcloud.com"
        assert request.url.path == "/tracks"
        assert request.url.params["limit"] == "1"
        assert request.url.params["linked_partitioning"] == "true"
        assert request.headers["authorization"] == "OAuth private-token"
        return httpx.Response(status, json={"collection": []})

    provider = SoundCloud(config, httpx.MockTransport(respond))
    provider.auth.token()
    requests.clear()
    if status == 200:
        assert "API access verified" in provider.check()
    else:
        with pytest.raises(PlaybackUnavailable):
            provider.check()
    assert requests[0].url.host == "api.soundcloud.com"


@pytest.mark.parametrize("status", [400, 401, 403, 429])
def test_connection_check_rejects_invalid_application_credentials(config, status):
    def respond(request):
        assert request.url.host == "secure.soundcloud.com"
        return httpx.Response(status, json={"error": "application-secret"})

    provider = SoundCloud(config, httpx.MockTransport(respond))
    with pytest.raises(PlaybackUnavailable) as error:
        provider.check()
    assert "application-secret" not in str(error.value)


def test_missing_credentials_do_not_make_playback_network_calls(tmp_path, monkeypatch):
    monkeypatch.delenv("CRATE_DIGGER_SOUNDCLOUD_CLIENT_ID", raising=False)
    monkeypatch.delenv("CRATE_DIGGER_SOUNDCLOUD_CLIENT_SECRET", raising=False)
    provider = SoundCloud(
        SoundCloudConfig(session_path=tmp_path / "session"),
        httpx.MockTransport(lambda request: pytest.fail("Network called")),
    )
    with pytest.raises(PlaybackUnavailable, match="client ID and secret"):
        provider.playback("7")


@pytest.mark.parametrize(
    "change",
    [
        {"access": "preview"},
        {"access": "blocked"},
        {"streamable": False},
        {"urn": "soundcloud:tracks:8"},
    ],
)
def test_restricted_or_mismatched_tracks_never_reach_media_host(config, change):
    def respond(request):
        assert request.url.host != "playback.media-streaming.soundcloud.cloud"
        return upstream(request, track_changes=change)

    with pytest.raises(PlaybackUnavailable):
        SoundCloud(config, httpx.MockTransport(respond)).playback("7")


@pytest.mark.parametrize(
    "value",
    [
        "http://playback.media-streaming.soundcloud.cloud/a",
        "https://127.0.0.1/a",
        HOST + ".evil.test/a",
        "https://private@playback.media-streaming.soundcloud.cloud/a",
        HOST + ":8443/a",
        "https://api.soundcloud.com.evil.test/a",
    ],
)
def test_media_locations_are_allowlisted(value):
    with pytest.raises(PlaybackUnavailable):
        media.safe_url(value)


def test_resource_references_are_bound_to_track_credentials_and_expiry(config, monkeypatch):
    provider = SoundCloud(
        config, httpx.MockTransport(lambda request: pytest.fail("Network called"))
    )
    resource = media.remember(provider.auth.identity(), "7", HOST + "/segment.m4s").split(
        "resource="
    )[1]
    with pytest.raises(PlaybackUnavailable, match="expired"):
        provider.playback_resource("8", resource)
    with pytest.raises(PlaybackUnavailable, match="expired"):
        provider.playback_resource("7", "unknown")
    identity = provider.auth.identity()
    monkeypatch.setenv("CRATE_DIGGER_SOUNDCLOUD_CLIENT_SECRET", "new-secret")
    with pytest.raises(PlaybackUnavailable, match="expired"):
        provider.playback_resource("7", resource)
    monkeypatch.setattr(media, "monotonic", lambda: float("inf"))
    with pytest.raises(PlaybackUnavailable, match="expired"):
        media.resource_url(identity, "7", resource)


@pytest.mark.parametrize(
    "playlist",
    [
        "<html>error</html>",
        '#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="key"\n',
        "#EXTM3U\nhttps://127.0.0.1/private\n",
        '#EXTM3U\n#EXT-X-MAP:URI="https://evil.test/a"\n',
        '#EXTM3U\n#EXT-X-DEFINE:NAME="url",VALUE="private"\n',
    ],
)
def test_invalid_encrypted_and_external_playlists_are_refused(config, playlist):
    provider = SoundCloud(
        config, httpx.MockTransport(lambda request: upstream(request, playlist=playlist))
    )
    with pytest.raises(PlaybackUnavailable):
        provider.playback("7")


def test_media_redirects_are_validated_before_following_and_errors_are_redacted(config):
    def respond(request):
        if request.url.host == "playback.media-streaming.soundcloud.cloud":
            return httpx.Response(
                302, headers={"Location": "https://127.0.0.1/private?token=secret"}
            )
        return upstream(request)

    with pytest.raises(PlaybackUnavailable) as error:
        SoundCloud(config, httpx.MockTransport(respond)).playback("7")
    assert "secret" not in str(error.value) and "127.0.0.1" not in str(error.value)


def test_soundcloud_playback_uses_existing_authenticated_player_and_disabling_stops_resources(
    config, tmp_path, monkeypatch
):
    initialise = SoundCloud.__init__
    monkeypatch.setattr(
        SoundCloud,
        "__init__",
        lambda self, settings: initialise(self, settings, httpx.MockTransport(upstream)),
    )
    services = Services(
        AppConfig.model_validate(
            {
                "database": {"path": str(tmp_path / "db")},
                "providers": {"soundcloud": config},
            }
        )
    )
    add_set(services.db, "https://example.test/set", ["DJ"], ["A - Track"])
    tid = track_id(services.db, "A - Track")
    with services.db.connect() as conn:
        services.db.links.set(
            conn, tid, "soundcloud", "7", "https://soundcloud.com/uploader/track", 100
        )
    path = f"/api/tracks/{tid}/playback"
    with TestClient(create_app(services, token="secret")) as client:
        assert client.post(path).status_code == 401
        client.get("/")
        prepared = client.post(path, headers={"X-Crate-Digger-Web": "1"}).json()
        assert prepared == {
            "url": path + "?provider=soundcloud",
            "provider": "soundcloud",
            "label": "SoundCloud",
            "mode": "full",
            "format": "hls",
            "attribution": {
                "uploader": "Uploader",
                "uploader_url": "https://soundcloud.com/uploader",
            },
        }
        media_headers = {"Sec-Fetch-Dest": "empty", "Sec-Fetch-Site": "same-origin"}
        response = client.get(prepared["url"], headers=media_headers)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        reference = re.findall(r"resource=([A-Za-z0-9_-]+)", response.text)[0]
        segment_url = path + f"?provider=soundcloud&resource={reference}"
        assert client.get(segment_url).status_code == 401
        assert (
            client.get(
                segment_url, headers=media_headers | {"Sec-Fetch-Site": "cross-site"}
            ).status_code
            == 401
        )
        assert (
            client.get(segment_url, headers=media_headers | {"Range": "bytes=0-2"}).content
            == b"aac"
        )
        assert client.get(path + f"?resource={reference}", headers=media_headers).status_code == 422
        services.config.providers["soundcloud"].enabled = False
        assert client.get(segment_url, headers=media_headers).status_code == 502
        with services.db.connect() as conn:
            assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
