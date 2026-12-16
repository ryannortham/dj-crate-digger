"""Account access, catalogue identities and previews without live credentials."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from urllib.parse import parse_qs

import httpx
import pytest
from auth_helpers import create_owner_app as create_app
from conftest import add_set, track_id
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.integrations.beatport.auth import BeatportError, read_session, write_session
from crate_digger.integrations.beatport.plugin import Beatport, BeatportConfig, candidate, image_url
from crate_digger.integrations.tidal.plugin import Tidal
from crate_digger.models.tracklist import TrackRef
from crate_digger.providers import artwork, links
from crate_digger.providers.matching import best_match
from crate_digger.providers.playback import PlaybackUnavailable
from crate_digger.providers.provider import LookupBudget, LookupDeferred, PersonBiography
from crate_digger.ranking.corpus import Corpus


def artist(identity=42, name="Producer", photo=True):
    return {
        "id": identity,
        "name": name,
        "slug": "producer",
        "image": {"dynamic_uri": "https://geo-media.beatport.com/image_size/{w}x{h}/photo.jpg"}
        if photo
        else None,
    }


def song(**changes):
    return {
        "id": 7,
        "name": "Track",
        "slug": "track",
        "mix_name": "Original Mix",
        "artists": [artist()],
        "remixers": [],
        "image": {"uri": "https://geo-media.beatport.com/waveform.png"},
        "release": {"image": {"uri": "https://geo-media.beatport.com/cover.jpg"}},
        "sample_url": "https://geo-samples.beatport.com/track/7.LOFI.mp3",
    } | changes


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("FIXTURE_BP_USER", "fixture-user")
    monkeypatch.setenv("FIXTURE_BP_PASSWORD", "fixture-password")
    return BeatportConfig(
        enabled=True,
        session_path=tmp_path / "session.json",
        username={"env": "FIXTURE_BP_USER"},
        password={"env": "FIXTURE_BP_PASSWORD"},
    )


class Catalogue:
    def __init__(self):
        self.requests = []
        self.people = [artist()]
        self.artist = artist() | {"bio": "An artist biography."}
        self.track = song()
        self.status = 200
        self.media_status = 206
        self.grants = []

    def __call__(self, request):
        self.requests.append(request)
        if request.url.path == "/v4/docs/":
            return httpx.Response(200, text='<script src="/static/docs.js"></script>')
        if request.url.path == "/static/docs.js":
            return httpx.Response(200, text="API_CLIENT_ID: 'public-docs-id'")
        if request.url.path == "/v4/auth/login/":
            return httpx.Response(200, json={"username": "fixture-user"})
        if request.url.path == "/v4/auth/o/authorize/":
            return httpx.Response(
                302,
                headers={
                    "location": "https://api.beatport.com/v4/auth/o/post-message/?code=private-code"
                },
            )
        if request.url.path == "/v4/auth/o/token/":
            self.grants.append(parse_qs(request.content.decode()))
            return httpx.Response(
                200,
                json={
                    "access_token": f"private-token-{len(self.grants)}",
                    "expires_in": 600,
                    "refresh_token": f"private-refresh-{len(self.grants)}",
                    "scope": "app:catalogue",
                },
            )
        if request.url.host == "geo-samples.beatport.com":
            assert "authorization" not in request.headers and "cookie" not in request.headers
            return httpx.Response(
                self.media_status,
                headers={
                    "Content-Type": "audio/mpeg",
                    "Content-Range": "bytes 0-2/3",
                    "Accept-Ranges": "bytes",
                    "Location": "https://evil.test/secret",
                },
                content=b"mp3",
            )
        if self.status != 200:
            return httpx.Response(self.status, json={"detail": "private-token-1 response secret"})
        if request.url.path.endswith("/search/"):
            kind = request.url.params["type"]
            return httpx.Response(
                200, json={kind: self.people if kind == "artists" else [self.track]}
            )
        if request.url.path.endswith("/tracks/"):
            return httpx.Response(200, json={"results": [self.track]})
        if request.url.path.startswith("/v4/catalog/artists/"):
            return httpx.Response(200, json=self.artist)
        return httpx.Response(200, json=self.track)


def provider(config):
    api = Catalogue()
    return Beatport(config, transport=httpx.MockTransport(api)), api


def expire(config):
    saved = read_session(config.session_path)
    saved["expires_at"] = 0
    write_session(config.session_path, saved)


def test_no_account_credentials_means_no_network_or_claimed_access(tmp_path):
    item = Beatport(
        BeatportConfig(session_path=tmp_path / "missing"),
        transport=httpx.MockTransport(lambda request: pytest.fail("No credentials should be sent")),
    )
    assert "username and password" in item.health()[0]
    assert not item.connection_status()["connected"]
    with pytest.raises(BeatportError, match="username and password"):
        item.search(TrackRef("Producer", "Track"))
    assert not (tmp_path / "missing").exists()


def test_preview_connection_verifies_real_requests_and_keeps_tokens_private(config):
    item, api = provider(config)
    assert "unverified" in json.dumps(item.connection_status())
    result = item.login(lambda message: pytest.fail("No interactive listener login needed"))
    assert result["logged_in"]
    features = {f["label"]: f["status"] for f in result["connection"]["features"]}
    assert features == {
        "Catalogue": "verified",
        "Previews": "verified",
        "Artist metadata": "verified",
        "Biographies": "verified",
    }
    assert "private-token" not in json.dumps(result)
    assert config.session_path.stat().st_mode & 0o777 == 0o600
    assert api.grants[0]["grant_type"] == ["authorization_code"]
    assert not item.health()
    before = len(api.requests)
    item.connection_status()
    item.health()
    assert len(api.requests) == before


def test_biography_uses_verified_identity_plain_text_and_request_budget(config):
    item, api = provider(config)
    api.artist["bio"] = (
        "<p>Producer &amp; friends.</p><p><b>More</b><br>Music</p>"
        "<script>bad()</script><style>bad{}</style>"
    )
    budget = LookupBudget(1)
    assert item.person_biography("42", budget) == PersonBiography(
        "Producer & friends.\n\nMore\n\nMusic", "Beatport"
    )
    assert budget.used == 1
    assert api.requests[-1].url.path == "/v4/catalog/artists/42/"
    before = len(api.requests)
    with pytest.raises(LookupDeferred):
        item.person_biography("42", budget)
    assert len(api.requests) == before
    with pytest.raises(BeatportError, match="invalid catalogue identity"):
        item.person_biography("../42", LookupBudget(1))
    assert len(api.requests) == before
    api.artist["id"] = 43
    with pytest.raises(BeatportError, match="different artist identity"):
        item.person_biography("42", LookupBudget(1))


@pytest.mark.parametrize("bio", [None, "", "  ", "<p> </p><script>bad()</script>"])
def test_biography_empty_text_is_a_confirmed_miss(config, bio):
    item, api = provider(config)
    api.artist["bio"] = bio
    assert item.person_biography("42", LookupBudget(1)) is None


def test_biography_invalid_payload_and_provider_errors_are_failures(config):
    item, api = provider(config)
    api.artist["bio"] = {"text": "Unsupported"}
    with pytest.raises(BeatportError, match="invalid artist biography"):
        item.person_biography("42", LookupBudget(1))
    api.status = 403
    with pytest.raises(BeatportError, match="not granted"):
        item.person_biography("42", LookupBudget(1))


def test_rotating_refresh_is_consumed_once_across_concurrent_instances(config):
    item, api = provider(config)
    item.auth.token()
    expire(config)
    with ThreadPoolExecutor(max_workers=4) as pool:
        tokens = list(
            pool.map(lambda _: Beatport(config, transport=item.transport).auth.token(), range(4))
        )
    assert tokens == ["private-token-2"] * 4
    assert len(api.grants) == 2
    assert api.grants[1]["refresh_token"] == ["private-refresh-1"]
    assert read_session(config.session_path)["refresh_token"] == "private-refresh-2"


def test_uncertain_refresh_never_reuses_single_use_token(config):
    item, api = provider(config)
    item.auth.token()
    expire(config)
    attempts = []

    def timeout(request):
        attempts.append(parse_qs(request.content.decode()))
        raise httpx.ReadTimeout("private upstream URL", request=request)

    item.auth.transport = httpx.MockTransport(timeout)
    with pytest.raises(BeatportError, match="Reconnect"):
        item.auth.token()
    assert "refresh_token" not in read_session(config.session_path)
    item.auth.transport = item.transport
    item.auth.token()
    assert api.grants[-1]["grant_type"] == ["authorization_code"]
    assert len(attempts) == 1


@pytest.mark.parametrize("status", [400, 401, 403, 429, 500])
def test_token_errors_do_not_disclose_payload_or_retry(config, status):
    calls = []
    api = Catalogue()

    def respond(request):
        if request.url.path == "/v4/auth/o/token/":
            calls.append(request)
            return httpx.Response(status, json={"secret": "private-password"})
        return api(request)

    item = Beatport(config, transport=httpx.MockTransport(respond))
    with pytest.raises(BeatportError) as error:
        item.auth.token()
    assert len(calls) == 1 and "private-password" not in str(error.value)


def test_changed_credentials_do_not_reuse_saved_tokens_or_verification(config, monkeypatch):
    item, api = provider(config)
    item.login(lambda _: None)
    monkeypatch.setenv("FIXTURE_BP_PASSWORD", "different-password")
    assert not item.connection_status()["connected"]
    item.auth.token()
    assert api.grants[-1]["grant_type"] == ["authorization_code"]
    assert read_session(config.session_path)["verified"] == {}


def test_catalogue_401_renews_once_with_bounded_request_budget(config):
    item, api = provider(config)
    calls = []

    def respond(request):
        if request.url.path.startswith("/v4/catalog/"):
            calls.append(request)
            if len(calls) == 1:
                return httpx.Response(401)
        return api(request)

    item.transport = httpx.MockTransport(respond)
    budget = LookupBudget(2)
    assert item._get("/catalog/tracks/7/", budget=budget)["id"] == 7
    assert budget.used == 2 and len(api.grants) == 2


@pytest.mark.parametrize("status", [403, 404, 429, 503])
def test_lookup_errors_preserve_successful_match(config, db, status):
    item, api = provider(config)
    add_set(db, "https://example.test/set", ["DJ"], ["Producer - Track"])
    tid = track_id(db, "Producer - Track")
    links.match(db, item, [tid])
    api.status = status
    report = links.match(db, item, [tid], force=True)
    assert report["failed"] == 1 and report["outcomes"][0]["preserved_link"]
    assert "private-token" not in json.dumps(report)
    with db.connect() as conn:
        assert db.links.for_provider(conn, "beatport")[tid].external_id == "7"


def test_exact_remix_and_release_cover_not_waveform(config):
    item, api = provider(config)
    api.track = song(mix_name="Remixer Remix", remixers=[artist(43, "Remixer")])
    budget = LookupBudget(10)
    found = item.search_artwork(TrackRef("Producer", "Track (Remixer Remix)"), budget)
    assert found[0].artists == ["Producer", "Remixer"]
    assert found[0].artwork_url == "https://geo-media.beatport.com/cover.jpg"
    assert found[0].playback_mode == "preview"
    assert "sample_url" not in asdict(found[0])
    assert best_match(found, "Producer", "Track (Other Remix)") is None
    assert best_match(found, "Producer", "Track (Remixer Remix)")[1] == 100


@pytest.mark.parametrize(
    "name,mix_name,target",
    [
        ("Billie (loving arms)", "loving arms", "Billie (Loving Arms)"),
        ("BODY DROP (Won't Stop)", "Won't Stop", "Body Drop (Won't Stop)"),
        (
            "Rock 'n' Roll (Will Take You to the Mountain)",
            "Will Take You to the Mountain",
            "Rock 'n Roll (Will Take You To The Mountain)",
        ),
    ],
)
def test_repeated_song_subtitle_is_compared_once(name, mix_name, target):
    found = candidate(song(name=name, mix_name=mix_name))
    assert found.title == name and found.version == ""
    assert best_match([found], "Producer", target)[1] == 100
    assert found.provenance == {"catalogue_name": name, "catalogue_mix_name": mix_name}


def test_trailing_vip_becomes_an_explicit_version_and_never_matches_original():
    found = candidate(song(name="Battle Axe VIP "))
    assert found.title == "Battle Axe (VIP)"
    assert best_match([found], "Producer", "Battle Axe (VIP)")[1] == 100
    assert best_match([found], "Producer", "Battle Axe") is None
    assert found.provenance["catalogue_name"] == "Battle Axe VIP "
    assert candidate(song(name="VIP")).title == "VIP"


@pytest.mark.parametrize("version", ["One Remix", "One Edit", "Radio Edit", "VIP"])
def test_genuine_repeated_version_label_is_preserved(version):
    found = candidate(song(name=f"Song ({version})", mix_name=version))
    assert found.version == version
    assert best_match([found], "Producer", "Song") is None


def test_numbered_subtitle_preserved_and_artist_disambiguation_unchanged():
    found = candidate(song(name="Song (Part One)", mix_name="Part One"))
    assert found.title == "Song (Part One)" and found.version == ""
    assert best_match([found], "Producer", "Song (Part Two)") is None
    found = candidate(song(name="Anaconda", artists=[artist(name="Beltran (BR)")]))
    assert found.artists == ["Beltran (BR)"]
    assert best_match([found], "Beltran", "Anaconda")[1] < 85


def test_subtitle_deduplication_requires_a_complete_phrase():
    found = candidate(song(name="Firearms", mix_name="Arms"))
    assert found.version == "Arms"


def test_exact_match_stops_before_another_paid_budget_request(config):
    item, api = provider(config)
    api.track = song(mix_name="One Remix", remixers=[artist(43, "One")])
    budget = LookupBudget(1)
    found = item.search_artwork(TrackRef("Producer", "Track (One Remix)"), budget)
    assert best_match(found, "Producer", "Track (One Remix)")[1] == 100
    assert budget.used == 1
    assert len([r for r in api.requests if r.url.path.endswith("/search/")]) == 1


@pytest.mark.parametrize(
    "first_name,first_version",
    [
        ("Track Song", "One Remix"),
        ("Track Songs", "Other Remix"),
    ],
)
def test_inexact_or_wrong_version_result_continues_search(config, first_name, first_version):
    api = Catalogue()

    def respond(request):
        if request.url.path.endswith("/search/"):
            api.requests.append(request)
            first = len([r for r in api.requests if r.url.path.endswith("/search/")]) == 1
            row = song(
                id=7 if first else 8,
                name=first_name if first else "Track Songs",
                mix_name=first_version if first else "One Remix",
            )
            return httpx.Response(200, json={"tracks": [row]})
        return api(request)

    item = Beatport(config, transport=httpx.MockTransport(respond))
    budget = LookupBudget(2)
    found = item.search_artwork(TrackRef("Producer", "Track Songs (One Remix)"), budget)
    assert best_match(found, "Producer", "Track Songs (One Remix)")[0].external_id == "8"
    assert budget.used == 2


def test_partial_duo_does_not_early_exit_before_complete_artist_credit(config):
    api = Catalogue()

    def respond(request):
        if request.url.path.endswith("/search/"):
            api.requests.append(request)
            first = len([r for r in api.requests if r.url.path.endswith("/search/")]) == 1
            row = song(
                id=7 if first else 8,
                artists=[artist(name="Chase" if first else "Chase & Status")],
                mix_name="One Remix",
            )
            return httpx.Response(200, json={"tracks": [row]})
        return api(request)

    item = Beatport(config, transport=httpx.MockTransport(respond))
    found = item.search_artwork(TrackRef("Chase & Status", "Track (One Remix)"), LookupBudget(3))
    assert (
        best_match(found, "Chase & Status", "Track (One Remix)", ("Chase & Status",))[0].external_id
        == "8"
    )


def test_budget_zero_makes_no_catalogue_requests(config):
    item, api = provider(config)
    with pytest.raises(LookupDeferred):
        item.search_artwork(TrackRef("Producer", "Track"), LookupBudget(0))
    assert all(not request.url.path.startswith("/v4/catalog/") for request in api.requests)


def test_dj_edit_metadata_uses_explicit_original_credit_and_bsrc_remixer(config):
    item, api = provider(config)
    api.track = song(
        name="Tyla - Water",
        artists=[],
        remixers=None,
        is_ugc_remix=True,
        bsrc_remixer=[artist(43, "James Hype")],
        mix_name="James Hype Edit",
    )
    [found] = item.search(TrackRef("Tyla", "Water (James Hype Edit)"))
    assert found.title == "Water"
    assert found.artists == ["Tyla", "James Hype"]
    assert best_match([found], "Tyla", "Water (James Hype Edit)")[1] == 100
    assert best_match([found], "Tyla", "Water (James Hype Remix)")[1] == 100
    assert best_match([found], "Tyla", "Water (Other Remix)") is None


def test_incomplete_unrelated_row_does_not_discard_valid_search_results(config):
    api = Catalogue()

    def transport(request):
        if request.url.path.endswith("/search/"):
            return httpx.Response(200, json={"tracks": [song(artists=None), song(id=8)]})
        return api(request)

    item = Beatport(config, transport=httpx.MockTransport(transport))
    assert [c.external_id for c in item.search(TrackRef("Producer", "Track"))] == ["8"]


def test_only_incomplete_results_remain_an_error_not_a_confirmed_miss(config):
    item, api = provider(config)
    api.track = song(name="Producer - Track", artists=[None, {}])
    with pytest.raises(BeatportError, match="no usable track metadata"):
        item.search(TrackRef("Producer", "Track"))


def test_namesakes_and_duos_are_not_collapsed_but_identity_survives_missing_photo(config):
    item, api = provider(config)
    api.people = [artist(), artist(43, photo=False)]
    assert item.person_artwork("Producer", LookupBudget(1)) is None
    assert item.person_artwork("Producer & Partner", LookupBudget(1)) is None
    api.people = [artist(photo=False)]
    identity = item.person_artwork("Producer", LookupBudget(1))
    assert identity.external_id == "42" and identity.url is None
    api.people = [artist(43)]
    identity = item.person_artwork_from_tracks("Producer", ["7"], LookupBudget(2))
    assert identity.external_id == "42"


@pytest.mark.parametrize(
    "url",
    [
        "http://geo-media.beatport.com/cover.jpg",
        "https://geo-media.beatport.com.evil.test/x",
        "https://user@geo-media.beatport.com/x",
        "https://geo-media.beatport.com:444/x",
        "https://geo-media.beatport.com/default.jpg",
        "javascript:alert(1)",
    ],
)
def test_artwork_rejects_untrusted_origins_and_placeholders(url):
    assert image_url({"uri": url}) is None


@pytest.mark.parametrize(
    "url",
    [
        "http://geo-samples.beatport.com/7.mp3",
        "https://127.0.0.1/7.mp3",
        "https://geo-samples.beatport.com.evil.test/7.mp3",
        "https://user@geo-samples.beatport.com/7.mp3",
        "https://geo-samples.beatport.com:444/7.mp3",
        "https://geo-samples.beatport.com/7.html",
    ],
)
def test_preview_rejects_untrusted_media_before_contacting_it(config, url):
    item, api = provider(config)
    api.track["sample_url"] = url
    with pytest.raises(PlaybackUnavailable):
        item.playback("7", "bytes=0-2")
    assert all(request.url.host == "api.beatport.com" for request in api.requests)


@pytest.mark.parametrize("status", [200, 206, 302, 416, 500])
def test_preview_relay_range_headers_redirects_and_closure(config, status):
    item, api = provider(config)
    api.media_status = status
    if status in (302, 500):
        with pytest.raises(PlaybackUnavailable):
            item.playback("7", "bytes=0-2")
    else:
        result = item.playback("7", "bytes=0-2")
        assert result.status == status
        assert result.codec == "mp3"
        assert "Location" not in result.headers
        assert list(result.chunks) == ([] if status == 416 else [b"mp3"])
        result.close()
    media = api.requests[-1]
    assert media.headers["range"] == "bytes=0-2"
    assert media.headers["accept-encoding"] == "identity"
    assert media.url.host == "geo-samples.beatport.com"


def test_fallback_playback_is_pinned_and_labelled_without_writes(config, db, monkeypatch):
    services = Services(AppConfig(providers={"beatport": config}, database={"path": db.path}))
    add_set(db, "https://example.test/set", ["DJ"], ["Producer - Track"])
    tid = track_id(db, "Producer - Track")
    with db.connect() as conn:
        for name in ("tidal", "beatport"):
            db.links.set(conn, tid, name, "7", f"https://example.test/{name}", 100)
    monkeypatch.setattr(
        Tidal,
        "prepare_file",
        lambda *args: (_ for _ in ()).throw(PlaybackUnavailable("Tidal unavailable.")),
    )
    api = Catalogue()
    initialise = Beatport.__init__
    monkeypatch.setattr(
        Beatport,
        "__init__",
        lambda self, settings: initialise(self, settings, transport=httpx.MockTransport(api)),
    )
    with TestClient(create_app(services, token="fixture")) as client:
        path = f"/api/tracks/{tid}/playback"
        auth = {"Authorization": "Bearer fixture"}
        prepared = client.post(path, headers=auth).json()
        assert prepared["mode"] == "preview" and prepared["provider"] == "beatport"
        assert prepared["url"] == path + "?provider=beatport"
        assert client.get(prepared["url"], headers=auth).content == b"mp3"
        assert client.get(path + "?provider=tidal", headers=auth).status_code == 502
        services.config.providers["beatport"].enabled = False
        assert client.get(prepared["url"], headers=auth).status_code == 502
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
        assert len(db.links.for_provider(conn, "beatport")) == 1
    assert sum(r.url.path.endswith("/tracks/7/") for r in api.requests) == 1
    media = [r for r in api.requests if r.url.host == "geo-samples.beatport.com"]
    assert len(media) == 1 and "range" not in media[0].headers


def test_beatport_matches_alongside_primary_and_reads_remain_cache_only(config, db, monkeypatch):
    item, api = provider(config)
    services = Services(AppConfig(providers={"beatport": config}, database={"path": db.path}))
    monkeypatch.setattr(
        services, "providers", lambda *args: [Tidal(services.config.providers["tidal"]), item]
    )
    add_set(db, "https://example.test/set", ["DJ"], ["Producer - Track"])
    tid = track_id(db, "Producer - Track")
    with db.connect() as conn:
        db.links.set(conn, tid, "tidal", "10", "https://tidal.com/track/10", 100)
    report = artwork.enrich(services, [tid], providers=[item], budget=LookupBudget(10))
    assert report["providers"]["beatport"]["tracks"]["matched"] == 1
    assert report["providers"]["beatport"]["covers"]["checked"] == 0
    before = len(api.requests)
    with db.connect() as conn:
        assert db.links.for_provider(conn, "beatport")[tid].external_id
        corpus = Corpus(
            conn, db.settings.taste(conn), providers={"tidal": "Tidal", "beatport": "Beatport"}
        )
        saved = corpus.links(tid)
        assert {link["provider"] for link in saved} == {"tidal", "beatport"}
        assert next(link for link in saved if link["provider"] == "beatport")[
            "artwork_url"
        ].endswith("cover.jpg")
    assert len(api.requests) == before


def test_secret_settings_are_write_only_and_defaults_are_disabled(tmp_path):
    services = Services(AppConfig(database={"path": tmp_path / "db"}))
    assert not services.config.providers["beatport"].enabled
    fields = services.integrations_list()
    beatport = next(row for row in fields if row["name"] == "beatport")
    assert not {"auth_mode", "client_id", "client_secret"} & {
        field["key"] for field in beatport["fields"]
    }
    result = services.integrations_configure(
        "provider", "beatport", "password", "private-account-password"
    )
    assert "private-account-password" not in json.dumps(result)
    assert next(f for f in result["fields"] if f["key"] == "password")["configured"]
    assert services.config.providers["beatport"].password.read() == "private-account-password"


def test_failed_recheck_clears_stale_capability_claims(config):
    item, api = provider(config)
    item.login(lambda _: None)
    api.status = 403
    with pytest.raises(BeatportError):
        item.check()
    features = item.connection_status()["features"]
    assert all(feature["status"] == "unverified" for feature in features[:-1])


def test_verified_artist_identity_and_profile_survive_a_missing_photo(config, db):
    item, api = provider(config)
    api.people = [artist(photo=False)]
    add_set(db, "https://example.test/set", ["DJ"], ["Producer - Track"])
    with db.connect() as conn:
        pid = conn.execute("SELECT id FROM people WHERE name='Producer'").fetchone()[0]
    report = artwork.people(db, item, [pid], LookupBudget(1))
    assert report["missed"] == 1 and not report["matched"]
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM person_artwork WHERE person_id=?", (pid,)).fetchone()
        assert row["external_id"] == "42" and row["url"] is None
        corpus = Corpus(conn, db.settings.taste(conn), providers={"beatport": "Beatport"})
        assert (
            corpus.person(pid)["artwork"][0]["profile_url"]
            == "https://www.beatport.com/artist/-/42"
        )


def test_primary_cover_does_not_block_beatport_link_or_biography(config, db, monkeypatch):
    item, api = provider(config)
    services = Services(AppConfig(providers={"beatport": config}, database={"path": db.path}))
    monkeypatch.setattr(
        services, "providers", lambda *args: [Tidal(services.config.providers["tidal"]), item]
    )
    add_set(db, "https://example.test/set", [], ["Producer - Track"])
    tid = track_id(db, "Producer - Track")
    with db.connect() as conn:
        db.links.set(
            conn,
            tid,
            "tidal",
            "10",
            "https://tidal.com/track/10",
            100,
            {"candidate": {"artwork_url": "https://resources.tidal.com/cover.jpg"}},
        )
        pid = conn.execute("SELECT id FROM people WHERE name='Producer'").fetchone()[0]
        conn.execute(
            "INSERT INTO person_artwork VALUES (?, 'beatport', '42', 'Producer', 'https://geo-media.beatport.com/photo.jpg', 'matched', NULL, '2099-01-01')",
            (pid,),
        )
    report = artwork.enrich(
        services, [tid], providers=[item], budget=LookupBudget(10), missing_only=True
    )
    assert report["providers"]["beatport"]["tracks"]["matched"] == 1
    assert report["providers"]["beatport"]["covers"]["checked"] == 0
    assert report["providers"]["beatport"]["biographies"]["matched"] == 1
    paths = [r.url.path for r in api.requests if r.url.host == "api.beatport.com"]
    assert "/v4/catalog/search/" in paths
    assert "/v4/catalog/artists/42/" in paths


@pytest.fixture
def account_config(config):
    return config


def account_api(catalogue, *, redirect=None, login_status=200):
    def respond(request):
        path = request.url.path
        if path == "/v4/docs/":
            return httpx.Response(
                200,
                text='<script src="https://evil.test/x.js"></script>'
                '<script src="/static/docs.js"></script>',
            )
        if path == "/static/docs.js":
            return httpx.Response(200, text="API_CLIENT_ID: 'public-docs-id'")
        if path == "/v4/auth/login/":
            assert json.loads(request.content) == {
                "username": "fixture-user",
                "password": "fixture-password",
            }
            return httpx.Response(
                login_status,
                json={"username": "fixture-user"},
                headers={"set-cookie": "sessionid=private-cookie; Path=/"},
            )
        if path == "/v4/auth/o/authorize/":
            assert "sessionid=private-cookie" in request.headers.get("cookie", "")
            assert request.url.params["client_id"] == "public-docs-id"
            return httpx.Response(
                302,
                headers={
                    "location": redirect
                    or "https://api.beatport.com/v4/auth/o/post-message/?code=private-code"
                },
            )
        if path == "/v4/auth/o/token/":
            assert "client_secret" not in parse_qs(request.content.decode())
            catalogue.grants.append(parse_qs(request.content.decode()))
            return httpx.Response(
                200,
                json={
                    "access_token": "account-token",
                    "refresh_token": "account-refresh",
                    "expires_in": 36000,
                    "scope": "app:docs user:dj",
                },
            )
        assert request.url.host != "evil.test"
        return catalogue(request)

    return respond


def test_account_login_discovery_refresh_and_no_secret_disclosure(account_config):
    api = Catalogue()
    requests = []
    handler = account_api(api)

    def respond(request):
        requests.append(request)
        return handler(request)

    item = Beatport(account_config, transport=httpx.MockTransport(respond))
    result = item.login(lambda _: None)
    assert result["logged_in"]
    assert api.grants[0]["grant_type"] == ["authorization_code"]
    saved = read_session(account_config.session_path)
    assert saved["oauth_client_id"] == "public-docs-id"
    assert "fixture-password" not in account_config.session_path.read_text()
    assert "private-cookie" not in account_config.session_path.read_text()
    before = len(requests)
    item.health()
    item.connection_status()
    assert len(requests) == before
    expire(account_config)
    item.auth.token()
    assert len(requests) == before + 1
    assert api.grants[-1]["grant_type"] == ["refresh_token"]
    assert api.grants[-1]["client_id"] == ["public-docs-id"]
    assert account_config.session_path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    "redirect",
    [
        "https://evil.test/?code=secret",
        "http://api.beatport.com/v4/auth/o/post-message/?code=secret",
        "https://api.beatport.com/other/?code=secret",
        "https://api.beatport.com/v4/auth/o/post-message/?error=access_denied",
    ],
)
def test_account_login_rejects_bad_redirects(account_config, redirect):
    api = Catalogue()
    item = Beatport(
        account_config, transport=httpx.MockTransport(account_api(api, redirect=redirect))
    )
    with pytest.raises(BeatportError):
        item.auth.token()
    assert not api.grants


def test_account_invalid_login_does_not_exchange_tokens(account_config):
    api = Catalogue()
    item = Beatport(
        account_config, transport=httpx.MockTransport(account_api(api, login_status=401))
    )
    with pytest.raises(BeatportError, match="account login failed"):
        item.auth.token()
    assert not api.grants


def test_account_credentials_invalidate_session(account_config, monkeypatch):
    item = Beatport(account_config, transport=httpx.MockTransport(account_api(Catalogue())))
    item.login(lambda _: None)
    monkeypatch.setenv("FIXTURE_BP_PASSWORD", "changed-password")
    assert not item.connection_status()["connected"]


def test_account_username_is_visible_and_password_is_write_only(tmp_path):
    services = Services(AppConfig(database={"path": tmp_path / "db"}))
    result = services.integrations_configure("provider", "beatport", "username", "account-name")
    username = next(f for f in result["fields"] if f["key"] == "username")
    assert username["type"] == "string"
    assert username["value"] == "account-name"
    from crate_digger.app.config import load_config

    assert load_config(services.config._path).providers["beatport"].username == "account-name"
    result = services.integrations_configure("provider", "beatport", "password", "private-value")
    assert "private-value" not in json.dumps(result)
    password = next(f for f in result["fields"] if f["key"] == "password")
    assert password["configured"] and password["value"] == ""
    assert password["type"] == "password"


def test_legacy_username_reference_remains_visible_and_editable(tmp_path, monkeypatch):
    monkeypatch.setenv("LEGACY_BEATPORT_USERNAME", "existing-account")
    config = AppConfig(
        database={"path": tmp_path / "db"},
        providers={"beatport": {"username": {"env": "LEGACY_BEATPORT_USERNAME"}}},
    )
    services = Services(config)
    row = next(row for row in services.integrations_list() if row["name"] == "beatport")
    username = next(f for f in row["fields"] if f["key"] == "username")
    assert username["value"] == "existing-account"
    assert not username.get("readonly")
    services.integrations_configure("provider", "beatport", "username", "new-account")
    assert services.config.providers["beatport"].username == "new-account"
    assert BeatportConfig(username="explicit-account").username == "explicit-account"
