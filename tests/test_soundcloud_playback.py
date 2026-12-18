"""SoundCloud account AAC HLS relay without credentials, CDN access or paid calls."""

import re

import httpx
import pytest
from auth_helpers import create_owner_app as create_app
from conftest import add_set, track_id
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.integrations.soundcloud import playback as media
from crate_digger.integrations.soundcloud.account import AccountSession
from crate_digger.integrations.soundcloud.plugin import SoundCloud, SoundCloudConfig
from crate_digger.providers.playback import PlaybackUnavailable

HOST = "https://playback.media-streaming.soundcloud.cloud"
PLAYLIST = (
    '#EXTM3U\n#EXT-X-TARGETDURATION:6\n#EXT-X-MAP:URI="init.mp4?signature=private"\n'
    "#EXTINF:6,\nsegment.m4s?signature=private\n#EXT-X-ENDLIST\n"
)


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("CRATE_DIGGER_SOUNDCLOUD_ACCOUNT_TOKEN", "private-token")
    monkeypatch.setattr(AccountSession, "stream", lambda self, external_id: account_stream())
    return SoundCloudConfig(enabled=True, session_path=tmp_path / "session.json")


def account_stream():
    return HOST + "/track/playlist.m3u8?signature=private", {
        "uploader": "Uploader",
        "uploader_url": "https://soundcloud.com/uploader",
    }


def upstream(request, *, playlist=PLAYLIST):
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


def test_missing_credentials_do_not_make_playback_network_calls(tmp_path, monkeypatch):
    monkeypatch.delenv("CRATE_DIGGER_SOUNDCLOUD_ACCOUNT_TOKEN", raising=False)
    provider = SoundCloud(
        SoundCloudConfig(session_path=tmp_path / "session"),
        httpx.MockTransport(lambda request: pytest.fail("Network called")),
    )
    with pytest.raises(PlaybackUnavailable, match="Sign in to SoundCloud"):
        provider.playback("7")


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
    monkeypatch.setenv("CRATE_DIGGER_SOUNDCLOUD_ACCOUNT_TOKEN", "new-account")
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
    requests = []

    def relay(request):
        requests.append(request)
        return upstream(request)

    initialise = SoundCloud.__init__
    monkeypatch.setattr(
        SoundCloud,
        "__init__",
        lambda self, settings: initialise(self, settings, httpx.MockTransport(relay)),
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
        from auth_helpers import login_owner

        web = login_owner(client)
        prepared = client.post(path, headers=web).json()
        assert prepared == {
            "url": path + "?provider=soundcloud",
            "provider": "soundcloud",
            "label": "SoundCloud",
            "mode": "full",
            "format": "hls",
            "codec": "aac",
            "attribution": {
                "uploader": "Uploader",
                "uploader_url": "https://soundcloud.com/uploader",
            },
        }
        mobile = web | {"X-Playback-Cache": "1"}
        key = client.post(path, headers=mobile).json()["cache_key"]
        assert len(bytes.fromhex(key)) == 32
        assert client.post(path, headers=mobile).json()["cache_key"] == key
        media_headers = {"Sec-Fetch-Dest": "empty", "Sec-Fetch-Site": "same-origin"}
        response = client.get(prepared["url"], headers=media_headers)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert len(requests) == 1
        reference = re.findall(r"resource=([A-Za-z0-9_-]+)", response.text)[0]
        segment_url = path + f"?provider=soundcloud&resource={reference}"
        assert client.get(segment_url).status_code == 206
        assert (
            client.get(
                segment_url, headers=media_headers | {"Sec-Fetch-Site": "cross-site"}
            ).status_code
            == 403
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
