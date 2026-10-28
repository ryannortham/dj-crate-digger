"""Account-session checks and native streams without application credentials or live login."""

from types import SimpleNamespace

import httpx
import pytest

from crate_digger.integrations.soundcloud.account import AccountSession
from crate_digger.integrations.soundcloud.plugin import SoundCloud, SoundCloudConfig
from crate_digger.plugins import SecretRef
from crate_digger.providers.playback import PlaybackUnavailable

HOST = "https://playback.media-streaming.soundcloud.cloud"


@pytest.fixture
def account(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_SC_ACCOUNT_TOKEN", "private-session")
    config = SoundCloudConfig(
        auth_mode="account",
        account_token=SecretRef(env="TEST_SC_ACCOUNT_TOKEN"),
        client_id=SecretRef(env="TEST_SC_NO_APP_ID"),
        client_secret=SecretRef(env="TEST_SC_NO_APP_SECRET"),
        session_path=tmp_path / "session.json",
    )
    state = SimpleNamespace(
        valid=True,
        error=False,
        calls=[],
        downloaders=[],
        info={
            "id": "7",
            "uploader": "Uploader",
            "uploader_url": "https://soundcloud.com/uploader",
            "formats": [
                {
                    "format_id": "hls_aac_96k",
                    "protocol": "m3u8_native",
                    "url": HOST + "/track/playlist.m3u8",
                    "abr": 96,
                }
            ],
        },
    )

    class Downloader:
        def __init__(self, params):
            self.params = params
            state.downloaders.append(params)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    class Extractor:
        # A previously authenticated class must never authenticate a fresh instance.
        _HEADERS = {"Authorization": "OAuth previous-account"}

        def __init__(self, downloader):
            self.downloader = downloader

        def initialize(self):
            assert not self._HEADERS
            state.calls.append("verify")
            if state.error:
                raise RuntimeError("upstream?token=private-session&media=signed-secret")
            if state.valid:
                self._HEADERS["Authorization"] = "OAuth " + self.downloader.params["password"]

        def extract(self, url):
            assert url == "https://api-v2.soundcloud.com/tracks/7"
            state.calls.append("stream")
            return state.info

        def _update_client_id(self):
            assert not self._HEADERS
            state.calls.append("discover")
            self._CLIENT_ID = "refreshedpublicwebclient"

    monkeypatch.setattr("yt_dlp.YoutubeDL", Downloader)
    monkeypatch.setattr("yt_dlp.extractor.soundcloud.SoundcloudIE", Extractor)
    return config, state


def test_account_connection_requires_and_verifies_the_session_not_app_credentials(
    account, monkeypatch
):
    config, state = account
    provider = SoundCloud(config)
    assert isinstance(provider.auth, AccountSession)
    assert "session verified" in provider.check()
    assert state.calls == ["verify"]
    assert state.downloaders[0]["username"] == "oauth"
    assert state.downloaders[0]["password"] == "private-session"
    monkeypatch.delenv("TEST_SC_ACCOUNT_TOKEN")
    with pytest.raises(PlaybackUnavailable, match="Sign in to SoundCloud"):
        provider.check()
    assert state.calls == ["verify"]


def test_invalid_account_session_cannot_silently_fall_back_to_guest(account):
    config, state = account
    state.valid = False
    provider = SoundCloud(config)
    with pytest.raises(PlaybackUnavailable, match="rejected"):
        provider.check()
    with pytest.raises(PlaybackUnavailable, match="rejected"):
        provider.playback("7")
    assert "stream" not in state.calls


def test_account_failures_are_redacted(account):
    config, state = account
    state.error = True
    with pytest.raises(PlaybackUnavailable) as error:
        SoundCloud(config).check()
    assert "private-session" not in str(error.value)
    assert "signed-secret" not in str(error.value)


def test_browser_sign_in_discovers_a_fresh_public_web_client_without_account_credentials(
    account, monkeypatch
):
    config, state = account
    monkeypatch.delenv("TEST_SC_ACCOUNT_TOKEN")
    assert SoundCloud(config).auth.discover_client_id() == "refreshedpublicwebclient"
    assert state.calls == ["discover"]
    assert "password" not in state.downloaders[0] and "username" not in state.downloaders[0]


def test_account_playback_uses_the_same_native_hls_relay_without_sending_token_to_media(account):
    config, state = account
    requests = []

    def respond(request):
        requests.append(request)
        assert request.url.host == "playback.media-streaming.soundcloud.cloud"
        assert "authorization" not in request.headers
        if request.url.path.endswith(".m3u8"):
            return httpx.Response(200, text="#EXTM3U\n#EXTINF:10,\npart.m4s\n#EXT-X-ENDLIST\n")
        return httpx.Response(200, content=b"audio", headers={"Content-Type": "audio/mp4"})

    provider = SoundCloud(config, httpx.MockTransport(respond))
    root = provider.playback("7")
    assert root.format == "hls" and root.attribution["uploader"] == "Uploader"
    playlist = b"".join(root.chunks).decode()
    assert HOST not in playlist and "private-session" not in playlist
    resource = playlist.split("resource=")[1].splitlines()[0]
    segment = provider.playback_resource("7", resource)
    assert b"".join(segment.chunks) == b"audio"
    assert state.calls == ["verify", "stream"]
    assert len(requests) == 2


@pytest.mark.parametrize(
    "formats",
    [
        [],
        [{"format_id": "hls_aac_96k_preview", "protocol": "m3u8_native", "url": HOST + "/preview"}],
        [{"format_id": "ctr-aac", "protocol": "http", "url": HOST + "/encrypted"}],
    ],
)
def test_previews_and_unsupported_formats_are_not_presented_as_full_tracks(account, formats):
    config, state = account
    state.info["formats"] = formats
    with pytest.raises(PlaybackUnavailable, match="full supported stream"):
        SoundCloud(config).playback("7")


def test_identity_and_media_hosts_are_validated_in_account_mode(account):
    config, state = account
    provider = SoundCloud(config)
    state.info["id"] = "8"
    with pytest.raises(PlaybackUnavailable, match="different track"):
        provider.playback("7")
    state.info["id"] = "7"
    state.info["formats"][0]["url"] = "https://127.0.0.1/private"
    with pytest.raises(PlaybackUnavailable, match="unsupported media location"):
        provider.playback("7")


def test_accounts_have_isolated_headers_and_resource_identities(account, monkeypatch):
    config, state = account
    first = SoundCloud(config)
    identity = first.auth.identity()
    assert "verified" in first.check()
    monkeypatch.setenv("TEST_SC_ACCOUNT_TOKEN", "second-account")
    second = SoundCloud(config)
    assert second.auth.identity() != identity
    assert "verified" in second.check()
    assert [options["password"] for options in state.downloaders] == [
        "private-session",
        "second-account",
    ]
