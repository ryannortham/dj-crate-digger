from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event, get_ident
from types import SimpleNamespace

import pytest
from conftest import add_set, cache_assessments, legacy_track, own, track_id

from crate_digger.app.config import AppConfig
from crate_digger.app.runner import Runner
from crate_digger.app.services import Services
from crate_digger.integrations import REGISTRY
from crate_digger.integrations.tidal.plugin import Tidal, TidalConfig, artwork_url
from crate_digger.providers import artwork, links
from crate_digger.providers.provider import (
    ArtworkProvider,
    BiographyProvider,
    Candidate,
    LookupBudget,
    LookupDeferred,
    PersonArtwork,
    PersonBiography,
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
    with service.db.connect() as conn:
        service.db.reviews.refresh_taste(conn)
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


def test_artist_collection_enrichment_matches_owned_tracks_and_reads_saved_links(svc):
    own(svc.db, "Artist - Owned Song")
    tid = track_id(svc.db, "Artist - Owned Song")
    person = svc.people_list(role="dj", search="Artist")["items"][0]
    profile = svc.people_show(person["person_id"], "dj")
    assert profile["collection"]["items"][0]["links"] == []
    assert Store.calls == []

    result = svc.artwork_enrich([tid])
    assert result["status"] == "done", str(result)
    assert result["enrichment"]["providers"]["art"]["tracks"]["matched"] == 1
    calls = Store.calls.copy()
    item = svc.people_show(person["person_id"], "dj")["collection"]["items"][0]
    assert item["track_id"] == tid
    assert item["links"][0]["artwork_url"] == COVER
    assert item["links"][0]["url"] == "https://example.test/track"
    assert svc.artwork_show([tid])["items"][0]["links"] == item["links"]
    svc.artwork_enrich([tid])
    assert Store.calls == calls


def test_artwork_refresh_reuses_artist_index_and_updates_tracks_and_directory(svc, monkeypatch):
    from crate_digger.app import affinities
    from crate_digger.app.reads import LibraryReads
    from crate_digger.ranking.library import LibraryRanker

    cache = svc._library_cache
    svc.delivered(svc.queue_list(offline=True), "web")
    directory = cache.directory("dj")
    pid = directory[0]["person_id"]
    before = svc.people_recommendations(pid, "dj")
    assert before["total"] == 2
    tid = before["items"][0]["track_id"]
    with svc.db.read() as conn:
        original = cache.people(conn)

    def unexpected(*args, **kwargs):
        pytest.fail("A display update must not rebuild artist or ranking inputs")

    with monkeypatch.context() as patch:
        patch.setattr(cache, "_load_catalogue", unexpected)
        patch.setattr(LibraryReads, "_index_people", unexpected)
        patch.setattr(affinities, "evidence", unexpected)
        patch.setattr(LibraryRanker, "refresh_reviews", unexpected)
        with svc.db.connect() as conn:
            conn.execute(
                "INSERT INTO person_artwork (person_id, provider, external_id, url, outcome, "
                "checked_at) VALUES (?, 'art', 'dj', ?, 'matched', '2026-12-01')",
                (pid, PHOTO),
            )
            svc.db.links.set(conn, tid, "art", "1", "https://example.test/1", 100)
            conn.execute(
                "INSERT INTO track_artwork (track_id, provider, url, outcome, checked_at) "
                "VALUES (?, 'art', ?, 'matched', '2026-12-01')",
                (tid, COVER),
            )
        # An artwork poll can see the change before the artist screen does.
        assert svc.artwork_show([tid], [pid])["people"][0]["artwork"][0]["url"] == PHOTO
        after = svc.people_recommendations(pid, "dj")
        assert [t["score"] for t in after["items"]] == [t["score"] for t in before["items"]]
        first = after["items"][0]
        assert first["track_id"] == tid
        assert first["links"][0]["fallback_artwork"][0]["url"] == COVER
        assert first["facts"]["dj_people"][0]["artwork"][0]["url"] == PHOTO
        assert svc.people_list("dj")["items"][0]["artwork"][0]["url"] == PHOTO
        assert svc.people_show(pid, "dj")["recommendations"] == after
        with svc.db.read() as conn:
            refreshed = cache.people(conn)
            assert cache.artist_evidence(conn, refreshed.corpus) is original.artist_evidence
        assert original.corpus.links(tid) == []
        assert original.corpus.person(pid)["artwork"] == directory[0]["artwork"] == []

    # A review and a presentation change can arrive between the same two reads.
    with svc.db.connect() as conn:
        svc.db.reviews.set(conn, tid, "up")
        conn.execute("DELETE FROM person_artwork")
        conn.execute("DELETE FROM track_links")
    profile = svc.people_show(pid, "dj")
    assert profile["liked_tracks"] == 1
    assert profile["artwork"] == []
    reviewed = next(t for t in profile["recommendations"]["items"] if t["track_id"] == tid)
    assert reviewed["verdict"] == "up"
    assert reviewed["links"] == []
    assert refreshed.corpus.person(pid)["artwork"][0]["url"] == PHOTO
    assert not Store.calls


def test_parallel_covers_and_photos_keep_persistence_on_caller(svc, monkeypatch):
    monkeypatch.setattr(Store, "lookup_workers", 4)
    barrier = Barrier(2)
    search, photo = Store.search_artwork, Store.person_artwork
    caller = get_ident()
    workers, progress_threads = set(), set()

    def parallel_search(self, track, budget):
        workers.add(get_ident())
        barrier.wait(timeout=5)
        return search(self, track, budget)

    def parallel_photo(self, name, budget):
        workers.add(get_ident())
        barrier.wait(timeout=5)
        return photo(self, name, budget)

    monkeypatch.setattr(Store, "search_artwork", parallel_search)
    monkeypatch.setattr(Store, "person_artwork", parallel_photo)
    report = svc.links_match(progress=lambda *args: progress_threads.add(get_ident()))
    assert report["providers"]["art"]["matched"] == 2
    assert report["enrichment"]["completed"] == 4
    assert report["enrichment"]["failed"] == 0
    assert report["enrichment"]["used"] == 4
    assert len(workers) >= 2 and caller not in workers
    assert progress_threads == {caller}
    assert all(item["links"][0]["artwork_url"] == COVER for item in svc.queue_list()["items"])


def test_parallel_lookup_publishes_fast_cover_before_slow_cover(svc, monkeypatch):
    monkeypatch.setattr(Store, "lookup_workers", 4)
    slow_started, release = Event(), Event()
    search = Store.search_artwork
    [provider] = svc.providers()
    ids = [track_id(svc.db, f"Artist - {title}") for title in ("One", "Two")]

    def lookup(self, track, budget):
        if track.title == "One":
            slow_started.set()
            assert release.wait(5)
        else:
            assert slow_started.wait(5)
        return search(self, track, budget)

    def progress(event, payload):
        if payload["track"].endswith("Two"):
            # The slow request is still waiting while the fast result is already saved.
            assert not release.is_set()
            assert svc.tracks_show(ids[1])["facts"]["links"][0]["artwork_url"] == COVER
            release.set()

    monkeypatch.setattr(Store, "search_artwork", lookup)
    try:
        result = links.match(svc.db, provider, ids, progress=progress, budget=LookupBudget(2))
        assert result["matched"] == 2
        assert result["outcomes"][0]["track_id"] == ids[1]
    finally:
        release.set()


def test_parallel_requests_cannot_exceed_shared_budget():
    budget = LookupBudget(17)
    barrier = Barrier(8)

    def spend(_):
        barrier.wait(timeout=5)
        accepted = 0
        for _ in range(100):
            try:
                budget.take()
                accepted += 1
            except LookupDeferred:
                pass
        return accepted

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(spend, range(8))) == 17
    assert budget.used == 17


def test_tidal_workers_reuse_separate_sessions(tmp_path, monkeypatch):
    import tidalapi

    path = tmp_path / "session.json"
    path.touch()
    provider = Tidal(TidalConfig(session_path=path))
    barrier = Barrier(4)

    class Session:
        def load_session_from_file(self, path):
            return True

    monkeypatch.setattr(tidalapi, "Session", Session)

    def session(_):
        first = provider.session()
        barrier.wait(timeout=5)
        assert provider.session() is first
        return first

    with ThreadPoolExecutor(max_workers=4) as pool:
        sessions = list(pool.map(session, range(4)))
    assert len({id(session) for session in sessions}) == 4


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


def sync_saved_sets(svc, monkeypatch):
    monkeypatch.setattr(svc, "collection_sync", lambda **kw: {})
    with svc.db.connect() as conn:
        set_ids = [row[0] for row in conn.execute("SELECT id FROM tracklists")]
    monkeypatch.setattr(
        svc,
        "tracklists_fetch",
        lambda **kw: {
            "status": "done",
            "sources": {"test": {"measurement": {"tracklist_ids": set_ids}}},
        },
    )
    result = Runner(svc).run("sync", {})
    assert result["status"] == "done", str(result)
    return result


def test_optional_failure_keeps_queue_but_explicit_match_fails(svc, monkeypatch):
    Store.broken.update(["One", "Two", "Artist", "DJ"])
    result = sync_saved_sets(svc, monkeypatch)
    assert result["result"]["enrichment"]["failed"] == 4
    assert len(result["result"]["queue"]["items"]) == 2
    result = Runner(svc).run("links-match", {"force": True})
    assert result["status"] == "failed"
    assert result["result"]["enrichment"]["failed"] == 4


def test_sync_enriches_saved_ids_in_same_run(svc, monkeypatch):
    sync_saved_sets(svc, monkeypatch)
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


@pytest.mark.parametrize("hours,expected", [(11, 0), (13, 1)])
@pytest.mark.parametrize("linked", [False, True])
def test_missing_artwork_retries_after_twelve_hours(svc, hours, expected, linked):
    from datetime import UTC, datetime, timedelta

    [provider] = svc.providers()
    tid = track_id(svc.db, "Artist - One")
    checked = (datetime.now(UTC) - timedelta(hours=hours)).isoformat()
    with svc.db.connect() as conn:
        svc.db.links.set(
            conn,
            tid,
            "art",
            "One" if linked else None,
            "https://example.test/track" if linked else None,
            100 if linked else None,
            {"artwork_checked": True, "candidate": {"artwork_url": None}} if linked else None,
        )
        conn.execute("UPDATE track_links SET checked_at=?", (checked,))
        unknown = svc.db.people.get_or_create(conn, "Unknown")
    artwork.people(svc.db, provider, [unknown], LookupBudget(2))
    with svc.db.connect() as conn:
        conn.execute("UPDATE person_artwork SET checked_at=?", (checked,))
    assert (
        links.match(svc.db, provider, [tid], budget=LookupBudget(2), artwork=True)["checked"]
        == expected
    )
    assert artwork.people(svc.db, provider, [unknown], LookupBudget(2))["missed"] == expected


def test_page_enrichment_is_scoped_cache_only_and_preserves_existing_images(svc, monkeypatch):
    tid = track_id(svc.db, "Artist - One")
    with svc.db.connect() as conn:
        svc.db.people.get_or_create(conn, "Unrelated")
        svc.db.people.set_pref(conn, "Unrelated", "dj", "more")
    monkeypatch.setattr(svc, "judge", lambda **kw: pytest.fail("Artwork must not judge"))
    assert svc.artwork_show([tid])["items"] == [{"track_id": tid, "links": []}]
    assert svc.artwork_show([tid])["pending"]["tracks"] == [tid]
    assert Store.calls == []
    result = Runner(svc).run("artwork-enrich", {"track_ids": [tid, tid]})
    assert result["status"] == "done", str(result)
    assert Store.calls == ["One", "Artist", "DJ"]
    snapshot = svc.artwork_show([tid])
    assert snapshot["items"][0]["links"][0]["artwork_url"] == COVER
    assert all(p["artwork"][0]["url"] == PHOTO for p in snapshot["people"])
    assert snapshot["pending"] == {"tracks": [], "people": []}
    with svc.db.connect() as conn:
        conn.execute("UPDATE person_artwork SET checked_at='2020-01-01T00:00:00+00:00'")
    svc.artwork_enrich([tid])
    assert Store.calls == ["One", "Artist", "DJ"]


def test_page_enrichment_misses_and_errors_survive_repeated_runs(svc, monkeypatch):
    tid = track_id(svc.db, "Artist - One")

    def miss(self, track, budget):
        budget.take()
        self.calls.append(track.title)
        return []

    monkeypatch.setattr(Store, "search_artwork", miss)
    Store.broken.add("DJ")
    assert svc.artwork_enrich([tid])["status"] == "partial"
    before = list(Store.calls)
    assert svc.artwork_show([tid])["pending"] == {"tracks": [], "people": []}
    assert svc.artwork_enrich([tid])["enrichment"]["used"] == 0
    assert Store.calls == before
    with svc.db.connect() as conn:
        conn.execute("UPDATE track_links SET checked_at='2020-01-01T00:00:00+00:00'")
        conn.execute("UPDATE person_artwork SET checked_at='2020-01-01T00:00:00+00:00'")
    svc.artwork_enrich([tid])
    assert Store.calls == before + ["One", "DJ"]


def test_listen_cooldown_follows_each_provider_lookup_across_refreshes(svc, monkeypatch):
    class Other(Store):
        name = "other"

    first, second = [row["track_id"] for row in svc.queue_list(offline=True)["items"]]
    providers = [Store(ProviderConfig(search_cooldown_days=0, lookup_budget=1))]
    monkeypatch.setattr(svc, "providers", lambda: providers)
    calls = []

    def miss(self, track, budget):
        budget.take()
        calls.append((self.name, track.title))
        return []

    monkeypatch.setattr(Store, "search_artwork", miss)
    svc.artwork_enrich([first, second])
    one, two = svc.queue_list(offline=True)["items"]
    assert one["artwork_retry_at"] and "artwork_retry_at" not in two
    assert "artwork_retry_at" not in one["facts"]["dj_people"][0]
    assert calls == [("art", "One")]

    # The same recording is still due on a newly enabled provider.
    providers.append(Other(ProviderConfig(search_cooldown_days=0)))
    assert "artwork_retry_at" not in svc.queue_list(offline=True)["items"][0]
    svc.artwork_enrich([first, second])
    assert sorted(calls) == [("art", "One"), ("art", "Two"), ("other", "One"), ("other", "Two")]
    assert all(item.get("artwork_retry_at") for item in svc.queue_list(offline=True)["items"])

    # Age only one lookup. A refresh must not extend the others' deadlines.
    old = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    with svc.db.connect() as conn:
        conn.execute(
            "UPDATE link_attempts SET attempted_at=? WHERE track_id=? AND provider='art'",
            (old, first),
        )
        conn.execute(
            "UPDATE track_links SET checked_at=? WHERE track_id=? AND provider='art'",
            (old, first),
        )
    one, two = svc.queue_list(offline=True)["items"]
    assert "artwork_retry_at" not in one and two["artwork_retry_at"]
    calls.clear()
    svc.artwork_enrich([first, second])
    assert calls == [("art", "One")]


def test_page_artwork_looks_up_every_provider_despite_saved_playback_preference(svc, monkeypatch):
    class Fallback(Store):
        name = "fallback"

    monkeypatch.setattr(
        svc,
        "providers",
        lambda: [
            Fallback(ProviderConfig(fallback_only=True)),
            Store(ProviderConfig()),
        ],
    )
    tid = track_id(svc.db, "Artist - One")
    assert svc.artwork_enrich([tid])["status"] == "done"
    assert Store.calls.count("One") == 2


def test_spending_budget_without_completing_an_image_is_not_progress(svc, monkeypatch):
    tid = track_id(svc.db, "Artist - One")
    svc.artwork_enrich([tid])
    with svc.db.connect() as conn:
        conn.execute("DELETE FROM person_artwork")

    def needs_two_requests(self, name, budget):
        budget.take()
        budget.take()
        return PersonArtwork(name, name, PHOTO)

    monkeypatch.setattr(Store, "person_artwork", needs_two_requests)
    svc.config.enrichment.lookup_budget = 1
    report = svc.artwork_enrich([tid])["enrichment"]
    assert report["used"] == 1
    assert report["completed"] == 0
    assert report["deferred"] == 2


@pytest.mark.parametrize("outcome", ["matched", "missed", "failed"])
def test_page_artwork_api_returns_arrivals_before_run_finishes(svc, monkeypatch, outcome):
    import threading

    from auth_helpers import create_owner_app as create_app
    from fastapi.testclient import TestClient

    tid = track_id(svc.db, "Artist - One")
    if outcome == "missed":
        monkeypatch.setattr(Store, "search_artwork", lambda *args: [])
    elif outcome == "failed":
        Store.broken.add("One")
    started, release = threading.Event(), threading.Event()
    original = Store.person_artwork

    def wait_for_photo(self, name, budget):
        started.set()
        assert release.wait(5)
        return original(self, name, budget)

    monkeypatch.setattr(Store, "person_artwork", wait_for_photo)
    auth = {"Authorization": "Bearer secret"}
    with TestClient(create_app(svc, token="secret")) as client:
        assert client.get(f"/api/artwork?track_ids={tid}").status_code == 401
        run = client.post(
            "/api/runs",
            headers=auth,
            json={
                "kind": "artwork-enrich",
                "params": {"track_ids": [tid]},
            },
        ).json()
        try:
            assert started.wait(5)
            snapshot = client.get(f"/api/artwork?track_ids={tid}", headers=auth).json()
            if outcome == "matched":
                assert snapshot["items"][0]["links"][0]["artwork_url"] == COVER
            else:
                assert snapshot["items"][0]["links"] == []
            assert all(not p["artwork"] for p in snapshot["people"])
            assert snapshot["pending"]["tracks"] == []
            assert snapshot["pending"]["people"] == sorted(
                p["person_id"] for p in snapshot["people"]
            )
            assert client.get(f"/api/runs/{run['id']}", headers=auth).json()["status"] == "running"
            assert (
                client.post(
                    "/api/runs",
                    headers=auth,
                    json={
                        "kind": "artwork-enrich",
                        "params": {"track_ids": [tid]},
                    },
                ).status_code
                == 409
            )
        finally:
            release.set()
            # Wait for the runner to release its operation lock before tearing down the DB.
            assert svc.operation_lock.acquire(timeout=5)
            svc.operation_lock.release()
        snapshot = client.get(f"/api/artwork?track_ids={tid}", headers=auth).json()
        assert all(p["artwork"][0]["url"] == PHOTO for p in snapshot["people"])


@pytest.mark.parametrize("ids", [[], [0], [-1], ["1"], [True], list(range(1, 202))])
def test_artwork_rejects_invalid_batches(svc, ids):
    with pytest.raises(ValueError):
        svc.artwork_enrich(ids)
    with pytest.raises(ValueError):
        svc.artwork_show(ids)
    assert Store.calls == []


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


def test_standalone_portrait_uses_saved_search_matches(svc, monkeypatch):
    with svc.db.connect() as conn:
        pid = svc.db.people.find(conn, "Artist")["id"]
        tid = track_id(svc.db, "Artist - One")
        svc.db.links.set(
            conn,
            tid,
            "art",
            "verified",
            "https://example.test/track",
            100,
            {"method": "search", "candidate": {"artists": ["Artist"]}},
        )
    calls = []

    def verified(self, name, ids, budget):
        calls.append((name, ids))
        return PersonArtwork("artist-id", name, PHOTO)

    monkeypatch.setattr(Store, "person_artwork_from_tracks", verified)
    monkeypatch.setattr(Store, "person_artwork", lambda *a: pytest.fail("Name-only lookup"))
    result = svc.artwork_enrich(person_ids=[pid])
    assert result["status"] == "done"
    assert calls == [("Artist", ["verified"])]
    with svc.db.read() as conn:
        assert (
            conn.execute("SELECT url FROM person_artwork WHERE person_id=?", (pid,)).fetchone()[0]
            == PHOTO
        )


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


def test_standalone_people_save_tidal_portraits_profiles_and_cooldowns(svc, monkeypatch):
    provider = Tidal(TidalConfig())
    monkeypatch.setattr(provider, "person_biography", lambda *_: None)
    calls = []

    def search(query, **kwargs):
        calls.append(query)
        return (
            {
                "artists": [
                    SimpleNamespace(
                        id=18308401, name="OOTORO", picture="photo", image=lambda size: PHOTO
                    )
                ]
            }
            if query == "OOTORO"
            else {"artists": []}
        )

    monkeypatch.setattr(provider, "session", lambda: SimpleNamespace(search=search))
    monkeypatch.setattr(svc, "providers", lambda: [provider])
    with svc.db.connect() as conn:
        pid = svc.db.people.get_or_create(conn, "OOTORO")
        missing = svc.db.people.get_or_create(conn, "Unknown")
    from auth_helpers import create_owner_app as create_app
    from fastapi.testclient import TestClient

    with TestClient(create_app(svc, token="fixture")) as client:
        monkeypatch.setattr(svc, "judge", lambda **kw: pytest.fail("Artwork must not judge"))
        before = svc.db.path.read_bytes()
        assert svc.artwork_show(person_ids=[pid, missing])["pending"] == {
            "tracks": [],
            "people": sorted([pid, missing]),
        }
        assert svc.db.path.read_bytes() == before
        assert calls == []
        run = Runner(svc).run("artwork-enrich", {"person_ids": [pid, missing, pid]})
        assert run["status"] == "done"
        assert sorted(calls) == ["OOTORO", "Unknown"]
        snapshot = svc.artwork_show(person_ids=[pid, missing])
        assert snapshot["items"] == []
        assert snapshot["pending"] == {"tracks": [], "people": []}
        person = next(p for p in snapshot["people"] if p["person_id"] == pid)
        assert person["artwork"][0]["url"] == PHOTO
        assert person["artwork"][0]["profile_url"] == "https://tidal.com/browse/artist/18308401"
        with svc.db.read() as conn:
            saved = conn.execute(
                "SELECT * FROM person_artwork WHERE person_id=?", (pid,)
            ).fetchone()
            assert saved["external_id"] == "18308401"
            assert saved["outcome"] == "matched"
        svc.artwork_enrich(person_ids=[pid, missing])
        assert len(calls) == 2
        url = f"/api/artwork?person_ids={pid}"
        assert client.get(url).status_code == 401
        response = client.get(url, headers={"Authorization": "Bearer fixture"})
        assert response.status_code == 200
        assert response.json()["people"][0]["artwork"][0]["profile_url"].endswith("/18308401")
    with pytest.raises(ValueError):
        svc.artwork_show([1] * 100, [pid] * 101)
    with pytest.raises(KeyError):
        svc.artwork_enrich(person_ids=[999999])
    with pytest.raises(KeyError):
        svc.artwork_show(person_ids=[999999])


def test_lookups_uses_top_down_sliding_window_without_stalling_on_slow_item():
    import threading

    from crate_digger.providers.lookups import lookups

    release_first = threading.Event()
    started, yielded = [], []
    lock = threading.Lock()
    in_flight = 0
    max_in_flight = 0

    def lookup(item):
        nonlocal in_flight, max_in_flight
        with lock:
            started.append(item)
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
        try:
            if item == 1:
                assert release_first.wait(5)
            return item * 10
        finally:
            with lock:
                in_flight -= 1

    provider = SimpleNamespace(lookup_workers=2)
    for item, future in lookups(provider, [1, 2, 3, 4], lookup):
        yielded.append((item, future.result()))
        if item == 4:
            release_first.set()

    # Item 1 stays blocked while items 2, 3, and 4 all start in order and yield ahead of it.
    assert max_in_flight <= 2
    assert started[:2] == [1, 2]
    assert [item for item, _ in yielded] == [2, 3, 4, 1]
    assert [value for _, value in yielded] == [20, 30, 40, 10]


@pytest.mark.parametrize("ids", [[], [0], [-1], ["1"], [True], list(range(1, 202))])
def test_artwork_rejects_invalid_person_batches(svc, ids):
    with pytest.raises(ValueError):
        svc.artwork_enrich(person_ids=ids)
    with pytest.raises(ValueError):
        svc.artwork_show(person_ids=ids)
    assert Store.calls == []


class BiographyStore(Store, BiographyProvider):
    def person_biography(self, external_id, budget):
        budget.take()
        return PersonBiography("A saved biography.", "Catalogue editor")


@pytest.mark.parametrize("primary_fails", [False, True])
def test_independent_biographies_keep_primary_display_precedence_and_disabled_cache(
    svc, monkeypatch, primary_fails
):
    class FallbackBiographyStore(BiographyStore):
        name = "fallback"
        biography_fallback = True

    primary = BiographyStore(ProviderConfig())
    fallback = FallbackBiographyStore(ProviderConfig(fallback_only=False))
    # Biography priority is independent of configuration order and listening fallback.
    providers = [fallback, primary]
    monkeypatch.setattr(svc, "providers", lambda: providers)
    with svc.db.connect() as conn:
        pid = svc.db.people.find(conn, "DJ")["id"]
    monkeypatch.setattr(
        fallback, "person_artwork", lambda name, budget: PersonArtwork("fallback-id", name, None)
    )
    for provider in providers:
        artwork.people(svc.db, provider, [pid], LookupBudget(1))
    calls = []

    def primary_bio(external_id, budget):
        budget.take()
        calls.append("primary")
        if primary_fails:
            raise RuntimeError("Catalogue unavailable")
        return None

    def fallback_bio(external_id, budget):
        budget.take()
        calls.append("fallback")
        assert external_id == "fallback-id"
        return PersonBiography("Fallback biography.", "Fallback editor")

    monkeypatch.setattr(primary, "person_biography", primary_bio)
    monkeypatch.setattr(fallback, "person_biography", fallback_bio)
    assert svc.people_show(pid, "dj")["biography_pending"]
    report = artwork.enrich(svc, [], person_ids=[pid])
    assert sorted(calls) == ["fallback", "primary"]
    assert report["providers"]["fallback"]["biographies"]["matched"] == 1
    person = svc.people_show(pid, "dj")
    bio = next(image for image in person["artwork"] if image.get("biography"))
    assert bio["provider"] == "fallback"
    assert bio["url"] is None
    assert bio["biography"] == "Fallback biography."
    assert not person["biography_pending"]
    assert svc.artwork_show(person_ids=[pid])["people"][0]["artwork"] == person["artwork"]
    svc.artwork_enrich(person_ids=[pid])
    assert sorted(calls) == ["fallback", "primary"]

    def available(external_id, budget):
        budget.take()
        calls.append("primary")
        return PersonBiography("Primary biography.", "Primary editor")

    monkeypatch.setattr(primary, "person_biography", available)
    artwork.enrich(svc, [], person_ids=[pid], match_tracks=False, force=True)
    assert sorted(calls) == ["fallback", "fallback", "primary", "primary"]
    person = svc.people_show(pid, "dj")
    assert [image["biography"] for image in person["artwork"] if image.get("biography")] == [
        "Primary biography."
    ]
    assert not person["biography_pending"]
    assert svc.artwork_show(person_ids=[pid])["people"][0]["artwork"] == person["artwork"]
    # A saved fallback remains available when the primary is disabled or changes identity.
    providers[:] = [fallback]
    assert svc.people_show(pid, "dj")["artwork"][0]["biography"] == "Fallback biography."
    providers.append(primary)
    with svc.db.connect() as conn:
        conn.execute(
            "UPDATE person_artwork SET external_id='replacement' WHERE person_id=? AND provider=?",
            (pid, primary.name),
        )
    person = svc.people_show(pid, "dj")
    assert [image["biography"] for image in person["artwork"] if image.get("biography")] == [
        "Fallback biography."
    ]
    assert person["biography_pending"]


def test_biographies_budget_cache_failure_and_identity(svc, monkeypatch):
    from crate_digger.providers import biographies

    provider = BiographyStore(ProviderConfig())
    monkeypatch.setattr(svc, "providers", lambda: [provider])
    with svc.db.connect() as conn:
        pid = svc.db.people.get_or_create(conn, "DJ")
    artwork.people(svc.db, provider, [pid], LookupBudget(1))
    assert svc.people_show(pid, "dj")["biography_pending"]
    report = biographies.enrich(svc.db, provider, [pid], LookupBudget(0))
    assert report["deferred"] == 1
    assert svc.people_show(pid, "dj")["biography_pending"]
    svc.artwork_enrich(person_ids=[pid])
    person = svc.people_show(pid, "dj")
    assert not person["biography_pending"]
    assert person["artwork"][0]["biography"] == "A saved biography."
    assert person["artwork"][0]["biography_source"] == "Catalogue editor"

    def fail(*args):
        raise RuntimeError("Catalogue unavailable")

    monkeypatch.setattr(provider, "person_biography", fail)
    # Refresh snapshots replace the profile's artwork, so they must carry saved text too.
    snapshot = svc.artwork_show(person_ids=[pid])
    assert snapshot["people"][0]["artwork"] == person["artwork"]
    assert biographies.enrich(svc.db, provider, [pid], LookupBudget(1))["failed"] == 0
    assert biographies.enrich(svc.db, provider, [pid], LookupBudget(1), force=True)["failed"] == 1
    assert svc.people_show(pid, "dj")["artwork"][0]["biography"] == "A saved biography."
    assert not svc.people_show(pid, "dj")["biography_pending"]
    with svc.db.connect() as conn:
        conn.execute(
            "UPDATE person_artwork SET external_id='replacement' WHERE person_id=?", (pid,)
        )
    assert "biography" not in svc.people_show(pid, "dj")["artwork"][0]
    assert "biography" not in svc.artwork_show(person_ids=[pid])["people"][0]["artwork"][0]
    assert svc.people_show(pid, "dj")["biography_pending"]
    monkeypatch.setattr(provider, "person_biography", lambda *_: None)
    assert biographies.enrich(svc.db, provider, [pid], LookupBudget(1))["missed"] == 1
    assert not svc.people_show(pid, "dj")["biography_pending"]


def test_tidal_biography_strips_markup_preserves_credit_and_counts_requests(monkeypatch):
    from tidalapi.exceptions import ObjectNotFound

    provider = Tidal(TidalConfig())
    calls = []

    def request(method, path):
        calls.append((method, path))
        return SimpleNamespace(
            json=lambda: {
                "text": '[wimpLink artistId="7"]Artist[/wimpLink] &amp; friends.<br/><b>More</b><script>bad()</script>',
                "source": "TiVo",
            }
        )

    monkeypatch.setattr(
        provider, "session", lambda: SimpleNamespace(request=SimpleNamespace(request=request))
    )
    budget = LookupBudget(1)
    result = provider.person_biography("7", budget)
    assert result == PersonBiography("Artist & friends.\n\nMore", "TiVo")
    assert budget.used == 1
    assert calls == [("GET", "artists/7/bio")]
    with pytest.raises(LookupDeferred):
        provider.person_biography("7", budget)
    assert len(calls) == 1

    def missing(*args):
        raise ObjectNotFound("No biography")

    monkeypatch.setattr(
        provider, "session", lambda: SimpleNamespace(request=SimpleNamespace(request=missing))
    )
    assert provider.person_biography("7", LookupBudget(1)) is None


@pytest.mark.parametrize("operation", ["dig", "dig_recheck", "links", "artwork"])
def test_all_providers_start_together_and_spend_independent_link_budgets(
    svc, monkeypatch, operation
):
    barrier = Barrier(3)
    calls = {"art": [], "second": [], "third": []}

    class Second(Store):
        name = "second"
        label = "Second"

    class Third(Store):
        name = "third"
        label = "Third"

    providers = [
        Store(ProviderConfig(lookup_budget=1)),
        Second(ProviderConfig(fallback_only=True, lookup_budget=2)),
        Third(ProviderConfig(fallback_only=True, lookup_budget=2)),
    ]
    monkeypatch.setattr(svc, "providers", lambda *args: providers)
    svc.config.enrichment.lookup_budget = 0
    ids = [track_id(svc.db, f"Artist - {title}") for title in ("One", "Two")]
    search = Store.search_artwork

    def lookup(self, track, budget):
        if not calls[self.name]:
            barrier.wait(timeout=5)
        calls[self.name].append(track.title)
        return search(self, track, budget)

    monkeypatch.setattr(Store, "search_artwork", lookup)
    if operation == "dig":
        report = artwork.optional(svc, ids)
    elif operation == "dig_recheck":
        report = artwork.optional(svc, ids[:1], recheck_track_ids=ids)
    elif operation == "links":
        report = svc.links_match()["enrichment"]
    else:
        report = svc.artwork_enrich(ids)["enrichment"]
    assert report["failed"] == 0
    assert report["used"] == report["budget"] == 5
    assert Store.calls.count("One") == 3
    assert Store.calls.count("Two") == 2
    assert "Artist" not in Store.calls and "DJ" not in Store.calls
    for name, limit in [("art", 1), ("second", 2), ("third", 2)]:
        result = report["providers"][name]
        assert result["used"] == result["budget"] == limit
        assert result["tracks"]["matched"] == limit
        assert result["people"]["deferred"] == 2


def test_provider_failure_does_not_discard_concurrent_provider_results(svc, monkeypatch):
    class Broken(Store):
        name = "broken"

    providers = [Store(ProviderConfig()), Broken(ProviderConfig())]
    monkeypatch.setattr(svc, "providers", lambda: providers)
    match = artwork.match_visible_tracks

    def lookup(services, provider, *args, **kwargs):
        if provider.name == "broken":
            raise RuntimeError("Provider could not prepare its lookups")
        return match(services, provider, *args, **kwargs)

    monkeypatch.setattr(artwork, "match_visible_tracks", lookup)
    report = artwork.optional(svc, [track_id(svc.db, "Artist - One")])
    assert report["failed"] == 1
    assert report["providers"]["art"]["tracks"]["matched"] == 1
    assert report["providers"]["broken"]["error"].endswith("could not prepare its lookups")


def test_new_listening_matches_take_budget_before_existing_missing_covers(svc):
    first, second = [track_id(svc.db, f"Artist - {title}") for title in ("One", "Two")]
    with svc.db.connect() as conn:
        svc.db.links.set(conn, first, "art", "One", "https://example.test/one", 100)
    svc.config.enrichment.lookup_budget = 1
    report = artwork.enrich(svc, [first, second])
    assert Store.calls == ["Two"]
    assert report["providers"]["art"]["tracks"]["matched"] == 1
    assert report["providers"]["art"]["covers"]["deferred"] == 1
    assert report["used"] == 1


@pytest.mark.parametrize("has_cover", [False, True])
def test_provider_trace_counts_successes_and_survives_event_pruning(svc, monkeypatch, has_cover):
    from dataclasses import replace

    from crate_digger.db import runs

    search = Store.search_artwork

    def lookup(self, track, budget):
        return [
            replace(candidate, artwork_url=candidate.artwork_url if has_cover else None)
            for candidate in search(self, track, budget)
        ]

    monkeypatch.setattr(Store, "search_artwork", lookup)
    monkeypatch.setattr(runs, "KEPT_EVENTS", 2)
    run = Runner(svc).run("links-match", {})
    assert run["status"] == "done"
    [stage] = [s for s in run["progress"]["stages"] if s["id"].startswith("enrichment:")]
    assert stage["id"] == "enrichment:art"
    assert stage["track_links"] == 2
    assert stage["track_images"] == (2 if has_cover else 0)
    assert stage["artist_images"] == 2
    assert stage["warning"] == ""
    assert run["events_truncated"]
    assert Runner(svc).show(run["id"])["progress"] == run["progress"]


def test_automatic_enrichment_excludes_reviewed_backlog_and_unrelated_preferences(svc):
    one, two = [track_id(svc.db, f"Artist - {title}") for title in ("One", "Two")]
    with svc.db.connect() as conn:
        svc.db.links.set(conn, two, "art", "Two", "https://example.test/two", 100)
    svc.tracks_review(two, "up")
    svc.prefs_set("Unrelated DJ", "dj", "more")
    report = artwork.optional(svc, [one])
    assert report["providers"]["art"]["tracks"]["matched"] == 1
    assert "One" in Store.calls
    assert "Two" not in Store.calls and "Unrelated DJ" not in Store.calls

    # The explicit manual action retains historical reviewed-track backfill.
    Store.calls.clear()
    svc.links_match()
    assert "Two" in Store.calls


def test_empty_automatic_enrichment_never_constructs_providers(svc, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("An empty dig must not perform provider work")

    monkeypatch.setattr(svc, "providers", unexpected)
    result = artwork.optional(svc, [])
    assert result["used"] == result["failed"] == result["completed"] == 0
    assert result["providers"] == {}


def test_post_dig_ranked_links_preserve_existing_aliases_and_scope_images_to_fresh_finds(svc):
    one, two = [track_id(svc.db, f"Artist - {title}") for title in ("One", "Two")]
    with svc.db.connect() as conn:
        saved = svc.db.tracks.upsert(conn, "Artist", "Saved")
        alias = legacy_track(conn, "Artist", "Saved (Extended Mix)")
        svc.db.tracks.observe(conn, alias, "legacy", "Artist", "Saved (Extended Mix)")
        svc.db.links.set(conn, saved, "art", "original", "https://example.test/original", 90)
        older = svc.db.tracks.upsert(conn, "Older Artist", "Ranked older song")
    report = artwork.optional(svc, [one], recheck_track_ids=[one, two, alias, saved, older])
    assert report["providers"]["art"]["tracks"]["matched"] == 3
    assert "Saved" not in Store.calls and "Saved (Extended Mix)" not in Store.calls
    assert "Ranked older song" in Store.calls and "Older Artist" not in Store.calls
    with svc.db.read() as conn:
        link = svc.db.links.for_provider(conn, "art")[saved]
        assert (link.external_id, link.url, link.score) == (
            "original",
            "https://example.test/original",
            90,
        )


def test_ranked_recheck_without_new_finds_respects_miss_and_error_cooldowns(svc):
    current = datetime.now(UTC)
    with svc.db.connect() as conn:
        ids = {
            name: svc.db.tracks.upsert(conn, "Older Artist", name)
            for name in ("Recent miss", "Expired miss", "Recent error", "Expired error")
        }
        for name in ("Recent miss", "Expired miss"):
            svc.db.links.set(conn, ids[name], "art", None, None, None)
        for name in ("Recent error", "Expired error"):
            svc.db.links.attempt(conn, ids[name], "art", "failed", "Temporary failure")
        conn.execute(
            "UPDATE track_links SET checked_at=? WHERE track_id=? AND provider='art'",
            ((current - timedelta(days=8)).isoformat(), ids["Expired miss"]),
        )
        conn.execute(
            "UPDATE link_attempts SET attempted_at=? WHERE track_id=? AND provider='art'",
            ((current - timedelta(hours=2)).isoformat(), ids["Expired error"]),
        )
    report = artwork.optional(svc, [], recheck_track_ids=list(ids.values()))
    assert report["providers"]["art"]["tracks"]["matched"] == 2
    assert report["providers"]["art"]["tracks"]["skipped"] == 2
    assert Store.calls == ["Expired miss", "Expired error"]
    assert report["used"] == 2
    Store.calls.clear()
    assert artwork.optional(svc, [], recheck_track_ids=list(ids.values()))["used"] == 0
    assert Store.calls == []


def test_fresh_recommendations_take_budget_before_ranked_backlog_and_later_dig_continues(svc):
    one, two = [track_id(svc.db, f"Artist - {title}") for title in ("One", "Two")]
    svc.config.enrichment.lookup_budget = 1
    report = artwork.optional(svc, [two], recheck_track_ids=[one, two])
    assert Store.calls == ["Two"] and report["used"] == 1
    assert report["providers"]["art"]["tracks"]["deferred"] == 1
    with svc.db.read() as conn:
        assert one not in svc.db.links.for_provider(conn, "art")
    Store.calls.clear()
    report = artwork.optional(svc, [], recheck_track_ids=[one, two])
    assert Store.calls == ["One"] and report["used"] == 1
