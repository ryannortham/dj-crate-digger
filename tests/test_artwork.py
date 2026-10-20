from types import SimpleNamespace

import pytest
from conftest import add_set, cache_assessments, track_id

from crate_digger.app.config import AppConfig
from crate_digger.app.runner import Runner
from crate_digger.app.services import Services
from crate_digger.integrations import REGISTRY
from crate_digger.integrations.tidal.plugin import Tidal, TidalConfig, artwork_url
from crate_digger.providers import artwork, links
from crate_digger.providers.provider import (
    ArtworkProvider,
    Candidate,
    LookupBudget,
    PersonArtwork,
    Provider,
    ProviderConfig,
)

COVER = "https://resources.tidal.com/images/cover/320x320.jpg"
PHOTO = "https://resources.tidal.com/images/person/320x320.jpg"


class Store(Provider, ArtworkProvider):
    name = "art"
    label = "Art"
    config_model = ProviderConfig
    calls = []
    broken = set()

    def search_artwork(self, track, budget):
        budget.take()
        self.calls.append(track.title)
        if track.title in self.broken:
            raise RuntimeError("Login expired; run integrations login art")
        return [
            Candidate(
                track.title,
                "https://example.test/track",
                track.title,
                [track.artist],
                artwork_url=COVER,
                embed_url="https://embed.tidal.com/tracks/7",
            )
        ]

    def person_artwork(self, name, budget):
        budget.take()
        self.calls.append(name)
        if name in self.broken:
            raise RuntimeError("photo failed")
        return PersonArtwork(name, name, PHOTO) if name != "Unknown" else None


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setitem(REGISTRY.plugins, ("provider", "art"), Store)
    monkeypatch.setattr(Store, "calls", [])
    monkeypatch.setattr(Store, "broken", set())
    service = Services(
        AppConfig.model_validate(
            {
                "database": {"path": str(tmp_path / "art.db")},
                "providers": {"tidal": {"enabled": False}, "art": {}},
            }
        )
    )
    add_set(service.db, "url", ["DJ"], ["Artist - One", "Artist - Two"])
    cache_assessments(service)
    return service


def test_budget_defers_without_recording_misses_or_capping_queue(svc):
    svc.config.enrichment.lookup_budget = 1
    result = {
        "enrichment": artwork.optional(svc, [i["track_id"] for i in svc.queue_list()["items"]])
    }
    result["items"] = svc.queue_list()["items"]
    assert len(result["items"]) == 2
    assert Store.calls == ["One"]
    assert result["enrichment"]["used"] == 1
    assert result["enrichment"]["deferred"] >= 3
    assert result["items"][0]["links"][0]["artwork_url"] == COVER
    with svc.db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM track_links").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM person_artwork").fetchone()[0] == 0


def test_all_reads_return_art_and_people_without_provider_calls(svc, monkeypatch):
    tid = track_id(svc.db, "Artist - One")
    svc.links_match()
    assert set(Store.calls) == {"One", "Two", "DJ", "Artist"}
    before = list(Store.calls)
    monkeypatch.setattr(Store, "search_artwork", lambda *a: pytest.fail("Read called provider"))
    monkeypatch.setattr(Store, "person_artwork", lambda *a: pytest.fail("Read called provider"))
    queue = svc.queue_list()["items"][0]
    detail = svc.tracks_show(tid)
    svc.tracks_review(tid, "up")
    reviewed = svc.tracks_reviewed()["items"][0]
    for item in (queue, detail, reviewed):
        facts = item["facts"]
        assert facts["links"][0]["artwork_url"] == COVER
        assert facts["links"][0]["embed_url"] == "https://embed.tidal.com/tracks/7"
        assert facts["credits"][0]["person_id"]
        assert facts["credits"][0]["artwork"][0]["url"] == PHOTO
        assert facts["dj_people"][0]["name"] == "DJ"
    assert detail["appearances"][0]["curator_people"][0]["person_id"]
    person = svc.people_list(role="dj")["items"][0]
    assert svc.people_show(person["person_id"], "dj")["artwork"][0]["url"] == PHOTO
    assert Store.calls == before


def test_refresh_covers_and_preserve_on_errors(svc):
    [provider] = svc.providers()
    tid = track_id(svc.db, "Artist - One")
    links.match(svc.db, provider, [tid], budget=LookupBudget(2), artwork=True)
    Store.broken.add("One")
    failed = links.match(svc.db, provider, [tid], force=True, budget=LookupBudget(2), artwork=True)
    assert failed["failed"] == 1
    assert svc.tracks_show(tid)["facts"]["links"][0]["artwork_url"] == COVER
    Store.broken.clear()
    provider.search_artwork = lambda track, budget: [
        Candidate("new", "https://example.test/new", track.title, [track.artist])
    ]
    assert links.match(svc.db, provider, [tid], force=True, budget=LookupBudget(2))["replaced"] == 1
    assert svc.tracks_show(tid)["facts"]["links"][0]["artwork_url"] is None


def test_photo_misses_errors_and_cooldowns(svc):
    [provider] = svc.providers()
    with svc.db.connect() as conn:
        unknown = svc.db.people.get_or_create(conn, "Unknown")
        dj = svc.db.people.find(conn, "DJ")["id"]
    budget = LookupBudget(10)
    assert artwork.people(svc.db, provider, [unknown, dj], budget)["missed"] == 1
    assert artwork.people(svc.db, provider, [unknown, dj], budget)["skipped"] == 2
    Store.broken.add("DJ")
    assert artwork.people(svc.db, provider, [dj], budget, force=True)["failed"] == 1
    assert artwork.people(svc.db, provider, [dj], budget)["skipped"] == 1
    assert svc.people_show(dj, "dj")["artwork"][0]["url"] == PHOTO


def test_optional_failure_keeps_queue_but_explicit_match_fails(svc, monkeypatch):
    Store.broken.update(["One", "Two", "Artist", "DJ"])
    monkeypatch.setattr(svc, "collection_sync", lambda **kw: {})
    monkeypatch.setattr(svc, "tracklists_fetch", lambda **kw: {"status": "done"})
    result = Runner(svc).run("sync", {})
    assert result["status"] == "done" and result["result"]["enrichment"]["failed"] == 4
    assert len(result["result"]["queue"]["items"]) == 2
    result = Runner(svc).run("links-match", {"force": True})
    assert result["status"] == "failed"
    assert result["result"]["enrichment"]["failed"] == 4


def test_sync_enriches_saved_ids_in_same_run(svc, monkeypatch):
    monkeypatch.setattr(svc, "collection_sync", lambda **kwargs: {})
    monkeypatch.setattr(svc, "tracklists_fetch", lambda **kwargs: {"status": "done"})
    result = Runner(svc).run("sync", {})
    assert result["status"] == "done"
    assert svc.queue_list(offline=True)["items"][0]["links"][0]["artwork_url"] == COVER
    assert set(Store.calls) == {"One", "Two", "DJ", "Artist"}
    with svc.db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1


def test_tidal_photo_collision_duos_and_placeholder(monkeypatch):
    p = Tidal(TidalConfig())
    artists = [SimpleNamespace(id=1, name="Artist", picture="pic", image=lambda n: PHOTO)]
    monkeypatch.setattr(
        p, "session", lambda: SimpleNamespace(search=lambda *a, **kw: {"artists": artists})
    )
    assert p.person_artwork("Artist & Friend", LookupBudget(3)) is None
    assert p.person_artwork("Artist", LookupBudget(3)).url == PHOTO
    artists.append(SimpleNamespace(id=2, name="Artist", picture="other", image=lambda n: PHOTO))
    assert p.person_artwork("Artist", LookupBudget(3)) is None
    from tidalapi.album import DEFAULT_ALBUM_IMG
    from tidalapi.artist import DEFAULT_ARTIST_IMG

    for value in (None, DEFAULT_ARTIST_IMG, DEFAULT_ALBUM_IMG):
        assert (
            artwork_url(SimpleNamespace(picture=value, image=lambda n: pytest.fail("placeholder")))
            is None
        )


def test_zero_budget_reports_deferred_with_progress_and_no_calls(svc):
    svc.config.enrichment.lookup_budget = 0
    events = []
    result = svc.links_match(progress=lambda event, payload: events.append((event, payload)))
    assert result["enrichment"]["used"] == 0 and Store.calls == []
    assert result["providers"]["art"]["checked"] == 0
    assert result["enrichment"]["deferred"] == 4
    assert all(
        payload["outcome"] == "deferred" for event, payload in events if event == "link_matched"
    )


def test_track_backlog_leaves_budget_for_people(svc):
    svc.config.enrichment.lookup_budget = 3
    result = svc.links_match()
    assert result["enrichment"]["used"] == 3
    assert result["enrichment"]["providers"]["art"]["people"]["matched"] == 1


def test_link_matching_uses_cached_ranking_and_reserves_photos(svc, monkeypatch):
    calls = []
    original = svc.judge

    def judge(**kwargs):
        calls.append(kwargs)
        return original(**kwargs)

    monkeypatch.setattr(svc, "judge", judge)
    svc.config.enrichment.lookup_budget = 3
    result = svc.links_match()
    assert calls and all(c.get("offline") is True for c in calls)
    assert result["enrichment"]["used"] == 3
    assert result["enrichment"]["providers"]["art"]["people"]["matched"] == 1


def test_missing_cover_retries_after_cooldown(svc):
    [provider] = svc.providers()
    tid = track_id(svc.db, "Artist - One")
    with svc.db.connect() as conn:
        svc.db.links.set(
            conn,
            tid,
            "art",
            "One",
            "https://example.test/track",
            100,
            {"artwork_checked": True, "candidate": {"artwork_url": None}},
        )
    assert (
        links.match(svc.db, provider, [tid], budget=LookupBudget(2), artwork=True)["checked"] == 0
    )
    with svc.db.connect() as conn:
        conn.execute("UPDATE track_links SET checked_at='2020-01-01T00:00:00+00:00'")
    assert (
        links.match(svc.db, provider, [tid], budget=LookupBudget(2), artwork=True)["matched"] == 1
    )
    assert svc.tracks_show(tid)["facts"]["links"][0]["artwork_url"] == COVER


def test_old_person_photo_refreshes_and_errors_keep_photo(svc):
    [provider] = svc.providers()
    with svc.db.connect() as conn:
        pid = svc.db.people.find(conn, "DJ")["id"]
    artwork.people(svc.db, provider, [pid], LookupBudget(3))
    with svc.db.connect() as conn:
        conn.execute("UPDATE person_artwork SET checked_at='2020-01-01T00:00:00+00:00'")
    Store.broken.add("DJ")
    assert artwork.people(svc.db, provider, [pid], LookupBudget(3))["failed"] == 1
    assert svc.people_show(pid, "dj")["artwork"][0]["url"] == PHOTO


def test_namesake_without_photo_still_blocks_name_only_match(monkeypatch):
    p = Tidal(TidalConfig())
    artists = [
        SimpleNamespace(id=1, name="Artist", picture="pic", image=lambda n: PHOTO),
        SimpleNamespace(id=2, name="Artist", picture=None),
    ]
    monkeypatch.setattr(
        p, "session", lambda: SimpleNamespace(search=lambda *a, **kw: {"artists": artists})
    )
    assert p.person_artwork("Artist", LookupBudget(2)) is None


def test_photo_identity_comes_from_matched_track_not_popular_namesake(monkeypatch):
    p = Tidal(TidalConfig())
    artist = SimpleNamespace(id=7, name="Artist", picture=None)
    photo = SimpleNamespace(id=7, name="Artist", picture="pic", image=lambda n: PHOTO)
    monkeypatch.setattr(
        p,
        "session",
        lambda: SimpleNamespace(
            track=lambda tid: SimpleNamespace(artists=[artist]),
            artist=lambda aid: photo,
            search=lambda *a, **kw: pytest.fail("Should use the matched track identity"),
        ),
    )
    budget = LookupBudget(2)
    assert p.person_artwork_from_tracks("Artist", ["123"], budget).external_id == "7"
    assert budget.used == 2


def test_track_corroboration_preserves_budget_and_rejects_conflicting_ids(monkeypatch):
    p = Tidal(TidalConfig())
    monkeypatch.setattr(
        p,
        "session",
        lambda: SimpleNamespace(
            track=lambda tid: SimpleNamespace(artists=[SimpleNamespace(id=tid, name="Artist")])
        ),
    )
    assert p.person_artwork_from_tracks("Artist", ["1", "2"], LookupBudget(2)) is None
    from crate_digger.providers.provider import LookupDeferred

    with pytest.raises(LookupDeferred):
        p.person_artwork_from_tracks("Artist", ["1"], LookupBudget(0))


@pytest.mark.parametrize("name", ["FISHER", "FENIK"])
def test_track_verified_photo_falls_back_to_search_by_id(monkeypatch, name):
    from tidalapi.artist import DEFAULT_ARTIST_IMG

    p = Tidal(TidalConfig())
    artist = SimpleNamespace(id=7, name=name, picture=DEFAULT_ARTIST_IMG)
    calls = []

    def search(query, models, limit):
        calls.append(query)
        return {
            "artists": [
                SimpleNamespace(id=8, name=name, picture="wrong", image=lambda n: COVER),
                SimpleNamespace(id=7, name=name, picture="right", image=lambda n: PHOTO),
            ]
        }

    monkeypatch.setattr(
        p,
        "session",
        lambda: SimpleNamespace(
            track=lambda tid: SimpleNamespace(artists=[artist]),
            artist=lambda aid: artist,
            search=search,
        ),
    )
    budget = LookupBudget(3)
    result = p.person_artwork_from_tracks(name, ["123"], budget)
    assert result == PersonArtwork("7", name, PHOTO)
    assert calls == [name]
    assert budget.used == 3


@pytest.mark.parametrize(
    "external_id,name,picture",
    [(8, "Artist", "pic"), (7, "Other artist", "pic"), (7, "Artist", None)],
)
def test_photo_search_fallback_never_substitutes_namesake_or_placeholder(
    monkeypatch, external_id, name, picture
):
    p = Tidal(TidalConfig())
    artist = SimpleNamespace(id=7, name="Artist", picture=None)
    candidate = SimpleNamespace(id=external_id, name=name, picture=picture, image=lambda n: PHOTO)
    monkeypatch.setattr(
        p,
        "session",
        lambda: SimpleNamespace(
            track=lambda tid: SimpleNamespace(artists=[artist]),
            artist=lambda aid: artist,
            search=lambda *args, **kwargs: {"artists": [candidate]},
        ),
    )
    assert p.person_artwork_from_tracks("Artist", ["123"], LookupBudget(3)) is None


def test_photo_search_fallback_obeys_budget_and_propagates_errors(monkeypatch):
    from crate_digger.providers.provider import LookupDeferred

    p = Tidal(TidalConfig())
    artist = SimpleNamespace(id=7, name="Artist", picture=None)
    calls = []

    def search(*args, **kwargs):
        calls.append("search")
        raise RuntimeError("Catalogue unavailable")

    monkeypatch.setattr(
        p,
        "session",
        lambda: SimpleNamespace(
            track=lambda tid: SimpleNamespace(artists=[artist]),
            artist=lambda aid: artist,
            search=search,
        ),
    )
    budget = LookupBudget(2)
    with pytest.raises(LookupDeferred):
        p.person_artwork_from_tracks("Artist", ["123"], budget)
    assert budget.used == 2
    assert calls == []
    with pytest.raises(RuntimeError, match="Catalogue unavailable"):
        p.person_artwork_from_tracks("Artist", ["123"], LookupBudget(3))
    assert calls == ["search"]
