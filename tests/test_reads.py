from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from auth_helpers import create_owner_app as create_app
from conftest import add_set, cache_assessments, own, review, track_id, tracklist
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.collection.source import CollectionRead
from crate_digger.collection.sync import sync
from crate_digger.models.owned import OwnedTrack

AUTH = {"Authorization": "Bearer secret"}


@pytest.fixture
def services(tmp_path: Path) -> Services:
    return Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))


def test_appearances_counting_and_queue_date(services: Services) -> None:
    db = services.db
    add_set(db, "https://test/blocked", ["Blocked"], ["Producer - Track"])
    add_set(db, "https://test/mixed", ["Blocked", "Other"], ["Producer - Track"])
    chart = tracklist("https://test/chart", [], ["Producer - Track"])
    chart.kind, chart.recorded_at = "chart", "2026-10-15"
    with db.connect() as conn:
        db.tracklists.save(conn, chart)
        db.people.set_pref(conn, "Blocked", "dj", "block")
    detail = services.tracks_show(track_id(db, "Producer - Track"))
    assert len(detail["appearances"]) == 3
    counted = [a for a in detail["appearances"] if a["counted"] and a["kind"] == "set"]
    assert detail["facts"]["sets"] == len(counted) == 1
    assert (
        next(a for a in detail["appearances"] if a["url"].endswith("blocked"))["counted"] is False
    )
    cache_assessments(services)
    assert services.queue_list()["items"][0]["facts"]["last_seen"] == "2026-10-15"


def test_reviewed_filter_paging_and_api_validation(services: Services) -> None:
    db = services.db
    add_set(db, "https://test/list", ["Selector"], ["A - One", "B - Two", "C - Three"])
    for name, verdict, stamp in [
        ("A - One", "up", "2026-10-01"),
        ("B - Two", "down", "2026-10-02"),
        ("C - Three", "up", "2026-10-03"),
    ]:
        review(db, name, verdict)
        with db.connect() as conn:
            conn.execute(
                "UPDATE reviews SET reviewed_at = ? WHERE track_id = ?", (stamp, track_id(db, name))
            )
    with TestClient(create_app(services, token="secret")) as client:
        result = client.get("/api/tracks/reviewed?verdict=up&limit=1&offset=1", headers=AUTH).json()
        assert result["total"] == 2 and result["items"][0]["artist"] == "A"
        assert result["items"][0]["facts"]["sets"] == 1
        assert "score" not in result["items"][0]
        assert services.tracks_reviewed()["items"][0]["artist"] == "C"
        assert services.tracks_reviewed(offset=5)["items"] == []
        for query in ("limit=0", "limit=201", "offset=-1", "verdict=clear"):
            assert client.get(f"/api/tracks/reviewed?{query}", headers=AUTH).status_code == 422


@pytest.mark.parametrize(
    ("name", "role", "titles"),
    [
        ("Selector", "dj", {"Production", "Song (Version Maker Remix)"}),
        ("Producer", "producer", {"Production"}),
        ("Version Maker", "remixer", {"Song (Version Maker Remix)"}),
    ],
)
def test_person_profile_resolves_an_available_role(services, name, role, titles):
    db = services.db
    add_set(
        db,
        "https://test/roles",
        ["Selector"],
        ["Producer - Production", "Original - Song (Version Maker Remix)"],
    )
    review(db, "Producer - Production", "up")
    review(db, "Original - Song (Version Maker Remix)", "up")
    with db.read() as conn:
        person_id = db.people.find(conn, name)["id"]

    profile = services.people_show(person_id)
    assert profile["role"] == "dj"
    scoped = services.people_show(person_id, role)
    assert scoped["role"] == role
    assert {track["title"] for track in scoped["reviews"]["items"]} == titles
    with TestClient(create_app(services, token="secret")) as client:
        response = client.get(f"/api/people/{person_id}", headers=AUTH)
        assert response.status_code == 200
        assert response.json()["role"] == "dj"
        assert client.get("/api/people/999999", headers=AUTH).status_code == 404
        assert client.get(f"/api/people/{person_id}?role=other", headers=AUTH).status_code == 422


def test_profile_only_builds_requested_person_summary(services, monkeypatch):
    from crate_digger.app.reads import LibraryReads

    own(services.db, "Artist - Song", "Other - Song")
    reads = LibraryReads(services, people=True)
    expected = next(row for row in reads.directory(None, None, "") if row["name"] == "Artist")
    original = reads.corpus.person
    requested = []

    def person(pid):
        requested.append(pid)
        return original(pid)

    monkeypatch.setattr(reads.corpus, "person", person)
    profile = reads.person(expected["person_id"], None, 20, 0)
    assert {key: profile[key] for key in expected if key != "tracklists"} == {
        key: value for key, value in expected.items() if key != "tracklists"
    }
    assert profile["tracklists"]["total"] == expected["tracklists"]
    assert requested and set(requested) == {expected["person_id"]}


def test_people_independent_roles_evidence_filters_and_detail(services: Services) -> None:
    db = services.db
    add_set(db, "https://test/1", ["Both"], ["Other - Discovery", "Both - Production"])
    add_set(db, "https://test/2", ["Blocked"], ["Other - Discovery"])
    own(db, "Both - Production")
    review(db, "Other - Discovery", "up")
    review(db, "Both - Production", "down")
    with db.connect() as conn:
        db.people.set_pref(conn, "Both", "producer", "less")
        db.people.set_pref(conn, "Only preference", "dj", "more")
        db.people.set_pref(conn, "Blocked", "dj", "block")
    rows = services.people_list(search="both")["items"]
    assert len(rows) == 2
    producer = next(r for r in rows if r["role"] == "producer")
    selector = next(r for r in rows if r["role"] == "dj")
    assert producer["preference"] == "less" and selector["preference"] is None
    assert producer["liked_tracks"] == 0 and selector["liked_tracks"] == 1
    assert producer["disliked_tracks"] == selector["disliked_tracks"] == 1
    assert producer["skipped_tracks"] == selector["skipped_tracks"] == 0
    assert producer["reviewed_tracks"] == 1 and selector["reviewed_tracks"] == 2
    blocked = services.people_list(preference="block")["items"][0]
    assert blocked["tracks"] == blocked["tracklists"] == 0
    only_pref = services.people_list(preference="more")["items"][0]
    assert only_pref["tracks"] == only_pref["liked_tracks"] == only_pref["owned_tracks"] == 0
    with db.connect() as conn:
        conn.execute(
            "UPDATE tracks SET bpm=128, musical_key='Am', genre='House', rating=4, play_count=12 WHERE id=?",
            (track_id(db, "Both - Production"),),
        )
    detail = services.people_show(selector["person_id"], "dj", limit=1)
    assert services.people_show(selector["person_id"], limit=1) == detail
    assert detail["reviews"]["total"] == 2 and len(detail["reviews"]["items"]) == 1
    assert detail["tracklists"]["total"] == 1
    assert detail["collection"]["total"] == 1
    assert detail["collection"]["items"][0]["owned"] is True
    assert detail["collection"]["items"][0]["date_added"] == "2026-09-01"
    assert {
        key: detail["collection"]["items"][0][key]
        for key in ("bpm", "musical_key", "genre", "rating", "play_count")
    } == {"bpm": 128, "musical_key": "Am", "genre": "House", "rating": 4, "play_count": 12}
    assert detail["collection"]["items"][0]["title"] == "Production"
    assert (
        services.people_show(selector["person_id"], "dj", limit=1, offset=1)["collection"]["items"]
        == []
    )
    assert services.people_list(role="producer", limit=1)["total"] == 2
    assert (
        services.people_list(role="producer", limit=1, offset=1)["items"][0]["person_id"]
        == producer["person_id"]
    )
    with TestClient(create_app(services, token="secret")) as client:
        assert client.get("/api/people?role=other", headers=AUTH).status_code == 422
        assert client.get("/api/people/999?role=dj", headers=AUTH).status_code == 404
        result = client.get(f"/api/people/{selector['person_id']}?role=dj", headers=AUTH)
        assert result.status_code == 200 and result.json()["reviews"]["total"] == 2


def test_profile_genre_tags_follow_current_collection_without_judging(services, monkeypatch):
    songs = [
        OwnedTrack(artist="Artist", title="One", genre=" House ", collection="rekordbox"),
        OwnedTrack(artist="Artist", title="Two", genre="house", collection="rekordbox"),
        OwnedTrack(
            artist="Original", title="Three (Artist Remix)", genre="Garage", collection="rekordbox"
        ),
        OwnedTrack(artist="Artist", title="Four", genre="Tech House", collection="rekordbox"),
        OwnedTrack(artist="Artist", title="Five", genre="  ", collection="rekordbox"),
    ]
    source = SimpleNamespace(
        instance_id="rekordbox",
        collection_label="Collection",
        read=lambda: CollectionRead(songs, "test"),
    )

    def refresh():
        sync(services.db, services.config.library, [source], ["rekordbox"])

    original_judge = services.judge

    def offline_judge(**kwargs):
        assert kwargs.get("offline") is True
        cached = original_judge(**kwargs)
        monkeypatch.setattr(
            type(cached.backend), "ask", lambda *a, **kw: pytest.fail("Profile must stay local")
        )
        return cached

    monkeypatch.setattr(services, "judge", offline_judge)
    refresh()
    add_set(services.db, "https://test/genres", ["Selector"], ["Artist - Unowned"])
    with services.db.connect() as conn:
        person_id = services.db.people.find(conn, "Artist")["id"]
        selector_id = services.db.people.find(conn, "Selector")["id"]
        services.db.tracks.upsert(conn, "Artist", "Unowned", genre="Disco")
    for role in ("dj", "producer", "remixer"):
        profile = services.people_show(person_id, role, limit=1, offset=1)
        assert profile["genre_tags"] == ["House", "Garage", "Tech House"]
        listed = services.people_list(role=role, search="Artist")["items"]
        assert (
            next(p for p in listed if p["person_id"] == person_id)["genre_tags"]
            == profile["genre_tags"]
        )
    assert services.people_show(selector_id)["genre_tags"] == []

    # A sync clears source genres even though tracks retain their last non-null metadata.
    songs[:] = [replace(song, genre=None) for song in songs]
    refresh()
    assert services.people_show(person_id)["genre_tags"] == []
    songs[0] = replace(songs[0], genre="Breaks")
    refresh()
    assert services.people_show(person_id)["genre_tags"] == ["Breaks"]
    songs.clear()
    refresh()
    assert services.people_show(person_id, "producer")["genre_tags"] == []


def test_profile_genres_deduplicate_recordings_and_respect_collection_precedence(services):
    db = services.db
    with db.connect() as conn:
        one = db.tracks.upsert(conn, "Artist", "One")
        two = db.tracks.upsert(conn, "Artist", "Two")
        three = db.tracks.upsert(conn, "Artist", "Three")
        # An older source spelling may retain a separate raw ID for the same recording.
        alias = conn.execute(
            "INSERT INTO tracks (artist, title, canonical_key, created_at, updated_at) "
            "SELECT artist, title, 'old-source-key', created_at, updated_at FROM tracks WHERE id=?",
            (three,),
        ).lastrowid
        db.owned.replace(
            conn,
            "rekordbox",
            {
                one: {"genre": "Garage"},
                two: {"genre": "Garage"},
                three: {"genre": "House"},
                alias: {"genre": "House"},
            },
        )
        db.owned.replace(conn, "legacy", {three: {"genre": "Disco"}})
        db.owned.apply(conn, ["rekordbox", "legacy"])
        person_id = db.people.find(conn, "Artist")["id"]
    assert services.people_show(person_id)["genre_tags"] == ["Garage", "House"]
    with db.connect() as conn:
        db.owned.replace(conn, "rekordbox", {one: {"genre": "Garage"}})
        db.owned.apply(conn, ["rekordbox", "legacy"])
    assert services.people_show(person_id)["genre_tags"] == ["Disco", "Garage"]


def test_api_search_dry_run_has_reasons_and_no_run_or_browser(
    services: Services, monkeypatch
) -> None:
    add_set(services.db, "https://test/1", ["Selector"], ["Artist - Track"])

    def no_search(*args, **kwargs):
        pytest.fail("A dry run must not search")

    for source in services.tracklist_sources():
        monkeypatch.setattr(type(source), "search", no_search)
    with TestClient(create_app(services, token="secret")) as client:
        result = client.get("/api/tracklists/fetch?dry_run=true", headers=AUTH)
        assert result.status_code == 200 and result.json()["dry_run"]
        assert all(a["reason"] for s in result.json()["sources"].values() for a in s["plan"])
        assert client.get("/api/runs", headers=AUTH).json() == []
        assert client.get("/api/tracklists/fetch?dry_run=false", headers=AUTH).status_code == 422


def test_owned_producer_can_be_a_planned_selector_without_sets(services: Services) -> None:
    own(services.db, "Unsearched - Owned")
    rows = services.people_list(role="dj", search="Unsearched")["items"]
    assert len(rows) == 1 and rows[0]["tracklists"] == rows[0]["tracks"] == 0
    assert rows[0]["preference"] is None
    assert rows[0]["collection_tracks"] == rows[0]["owned_productions"] == 1


def test_directory_keeps_entire_collection_including_cooldowns_and_remix_credits(
    services, monkeypatch
):
    own(services.db, *(f"Artist {i:03d} - Song" for i in range(70)))
    own(services.db, "Original - Song (Version Maker Remix)")
    with services.db.connect() as conn:
        p = services.db.people.find(conn, "Artist 069")
        services.db.people.record_search_target_check(conn, p["id"], "1001tracklists", "empty")
    monkeypatch.setattr(services, "judge", lambda **kwargs: pytest.fail("Directory must not judge"))
    rows = services.people_list(role="dj", limit=200)["items"]
    assert len(rows) == 72
    by_name = {r["name"]: r for r in rows}
    assert by_name["Artist 069"]["search_waits"]
    assert by_name["Original"]["collection_tracks"] == 1
    assert by_name["Original"]["owned_productions"] == 0
    assert by_name["Version Maker"]["owned_remixes"] == 1
    assert services.people_list(role="dj", search="Artist 069")["total"] == 1


def test_people_rank_artists_without_cooldown_or_exploration_rotation(services, monkeypatch):
    from crate_digger.discovery.search_plan import rank_candidates, search_candidates

    db = services.db
    services.config.fetch.max_search_targets = 2
    own(db, *(f"Artist {i:02d} - Song" for i in range(18)))
    own(db, "Original - Song (Version Maker Remix)", "Blocked - Song", "Cooling - Song")
    add_set(db, "https://test/liked", ["Source only"], ["Discovery - Song"])
    review(db, "Discovery - Song", "up")
    with db.connect() as conn:
        db.settings.set_taste(conn, "search_target_exploration_share", 0.5)
        db.people.set_pref(conn, "Favourite", "dj", "favourite")
        db.people.set_pref(conn, "Blocked", "dj", "block")
        db.people.record_search_target_check(
            conn, db.people.find(conn, "Cooling")["id"], "1001tracklists", "empty"
        )
        conn.execute("UPDATE tracks SET play_count=100 WHERE artist='Artist 17'")
        conn.execute("UPDATE tracks SET play_count=200 WHERE artist='Cooling'")
    with db.read() as conn:
        ranked = rank_candidates(
            search_candidates(
                conn,
                services.config.fetch,
                db.settings.taste(conn),
                "1001tracklists",
                include_cooling=True,
            )
        )
    monkeypatch.setattr(services, "judge", lambda **kwargs: pytest.fail("People must not judge"))
    for source in services.tracklist_sources():
        monkeypatch.setattr(
            type(source), "search", lambda *a, **kw: pytest.fail("People must not search")
        )
    rows = services.people_list(role="dj", limit=200)["items"]
    names = [p["name"] for p in rows]
    assert names[: len(ranked)] == [p["name"] for p in ranked]
    assert names[0] == "Cooling" and rows[0]["search_waits"]
    assert names.index("Artist 17") < names.index("Artist 00")
    assert names[-3:] == ["Blocked", "Discovery", "Source only"]
    assert set(names[:-3]) == {f"Artist {i:02d}" for i in range(18)} | {
        "Cooling",
        "Favourite",
        "Original",
        "Version Maker",
    }
    assert len(names) == len(set(names))
    assert services.people_list(role="dj", limit=3, offset=3)["items"] == rows[3:6]
    filtered = services.people_list(role="dj", search="Artist", limit=200)["items"]
    assert filtered == [p for p in rows if "Artist" in p["name"]]
    with db.connect() as conn:
        db.settings.set_taste(conn, "search_target_exploration_share", 0)
        conn.execute("DELETE FROM search_target_checks")
    services.config.fetch.max_search_targets = 1
    assert [p["name"] for p in services.people_list(role="dj", limit=200)["items"]] == names


def test_people_without_a_search_source_remain_accessible(services, monkeypatch):
    own(services.db, "Zed - Song", "Alpha - Song")
    with services.db.connect() as conn:
        services.db.people.set_pref(conn, "Zed", "dj", "favourite")
    monkeypatch.setattr(services, "tracklist_sources", lambda: [])
    assert [p["name"] for p in services.people_list(role="dj")["items"]] == ["Zed", "Alpha"]


def test_person_profile_links_use_saved_provider_identity_without_lookup(services, monkeypatch):
    from crate_digger.providers.provider import PersonSearch

    class Catalogue(PersonSearch):
        name = "catalogue"
        label = "Catalogue"

        def person_url(self, external_id):
            return f"https://example.test/artist/{external_id}"

        def search_people(self, *args, **kwargs):
            pytest.fail("Profile reads must not search")

    own(services.db, "Artist - Song")
    with services.db.connect() as conn:
        person = services.db.people.find(conn, "Artist")
        conn.execute(
            "INSERT INTO person_artwork VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                person["id"],
                "catalogue",
                "123",
                "Artist",
                "https://example.test/photo",
                "done",
                None,
                "2026-10-21",
            ),
        )
    monkeypatch.setattr(services, "providers", lambda: [Catalogue()])
    original_judge = services.judge

    def cached_judge(**kwargs):
        assert kwargs.get("offline") is True
        return original_judge(**kwargs)

    monkeypatch.setattr(services, "judge", cached_judge)
    profile = services.people_show(person["id"], "dj")
    assert profile["artwork"][0]["profile_url"] == "https://example.test/artist/123"
    assert profile["artwork"][0]["provider_label"] == "Catalogue"
    assert profile["collection"]["total"] == 1


def test_profile_collection_dates_only_use_active_enabled_listening_history(services):
    own(services.db, "Artist - Song", "Artist - Zed", "Other - Unrelated")
    tid = track_id(services.db, "Artist - Song")
    with services.db.connect() as conn:
        pid = services.db.people.find(conn, "Artist")["id"]
        conn.execute("UPDATE tracks SET date_added='2026-09-01' WHERE id=?", (tid,))
        for collection, entry, day, active in [
            ("rekordbox", "1", "2026-10-01", 1),
            ("rekordbox", "2", "2026-10-03", 1),
            ("rekordbox", "3", "2026-10-05", 0),
            ("disabled", "4", "2026-10-07", 1),
            ("rekordbox", "invalid", "unknown", 1),
        ]:
            conn.execute(
                "INSERT INTO listening_entries VALUES (?, 'library', ?, 'session', 'track', ?, 1, ?, ?, 'day', '2026-10-01', '2026-10-01', ?)",
                (collection, entry, tid, day, day, active),
            )
        for entry, track, day in [
            ("latest", "Artist - Zed", "2026-10-04"),
            ("unrelated", "Other - Unrelated", "2026-10-08"),
        ]:
            conn.execute(
                "INSERT INTO listening_entries VALUES ('rekordbox', 'library', ?, 'session', 'track', ?, 1, ?, ?, 'day', '2026-10-01', '2026-10-01', 1)",
                (entry, track_id(services.db, track), day, day),
            )
    profile = services.people_show(pid, "dj", limit=1, offset=1)
    item = profile["collection"]["items"][0]
    assert item["date_added"] == "2026-09-01"
    assert item["last_played"] == "2026-10-03"
    assert profile["last_played"] == "2026-10-04"
    assert profile["last_played_track"] == {
        "track_id": track_id(services.db, "Artist - Zed"),
        "artist": "Artist",
        "title": "Zed",
    }
    assert services.people_show(pid, "dj", offset=2)["last_played"] == "2026-10-04"
    assert (
        services.people_show(pid, "dj", offset=2)["last_played_track"]
        == profile["last_played_track"]
    )
    with services.db.connect() as conn:
        conn.execute("UPDATE listening_entries SET active=0")
    assert services.people_show(pid, "dj")["last_played"] is None
    assert services.people_show(pid, "dj")["last_played_track"] is None


def test_profile_collection_orders_last_played_then_added_descending_before_paging(services):
    rows = [
        ("Old play", "2026-10-01", 99, "2026-10-20"),
        ("Fewer plays", "2026-10-03", 1, "2026-10-20"),
        ("Older addition", "2026-10-03", 3, "2026-09-01"),
        ("Newer addition", "2026-10-03", 3, "2026-10-01"),
        ("Unplayed", None, 0, "2026-10-21"),
        ("Missing metadata", None, 0, None),
        ("Missing addition", None, 0, None),
        ("No history", None, 4, "2026-10-01"),
    ]
    own(services.db, *(f"Artist - {title}" for title, *_ in rows))
    with services.db.connect() as conn:
        pid = services.db.people.find(conn, "Artist")["id"]
        for title, played, plays, added in rows:
            tid = track_id(services.db, f"Artist - {title}")
            conn.execute(
                "UPDATE tracks SET play_count=?, date_added=? WHERE id=?", (plays, added, tid)
            )
            if played:
                conn.execute(
                    "INSERT INTO listening_entries VALUES ('rekordbox', 'library', ?, "
                    "'session', 'track', ?, 1, ?, ?, 'day', '2026-10-01', '2026-10-01', 1)",
                    (title, tid, played, played),
                )
    expected = [
        "Fewer plays",
        "Newer addition",
        "Older addition",
        "Old play",
        "Unplayed",
        "No history",
        "Missing metadata",
        "Missing addition",
    ]
    assert [
        item["title"]
        for offset in range(0, len(rows), 2)
        for item in services.people_show(pid, "dj", limit=2, offset=offset)["collection"]["items"]
    ] == expected


def test_profile_review_counts_follow_current_verdicts_across_pages(services):
    add_set(
        services.db,
        "https://test/review-counts",
        ["Selector"],
        ["A - Like", "B - Skip", "C - Dislike", "D - Unreviewed"],
    )
    for track, verdict in [("A - Like", "up"), ("B - Skip", "dismiss"), ("C - Dislike", "down")]:
        review(services.db, track, verdict)
    with services.db.read() as conn:
        pid = services.db.people.find(conn, "Selector")["id"]
    profile = services.people_show(pid, "dj", limit=1, offset=2)
    assert [profile[key] for key in ("liked_tracks", "skipped_tracks", "disliked_tracks")] == [
        1,
        1,
        1,
    ]
    review(services.db, "B - Skip", "up")
    profile = services.people_show(pid, "dj", limit=1)
    assert [profile[key] for key in ("liked_tracks", "skipped_tracks", "disliked_tracks")] == [
        2,
        0,
        1,
    ]


def test_people_chip_filters_combine_before_pagination(services, monkeypatch):
    own(services.db, *(f"Artist {i:03d} - Song" for i in range(70)))
    rows = services.people_list(role="dj", limit=200)["items"]
    ids = {row["name"]: row["person_id"] for row in rows}
    monkeypatch.setattr(
        "crate_digger.app.reads.artist_genre_tags",
        lambda *args: {
            pid: ["Deep House" if name.endswith("9") else "Techno"] for name, pid in ids.items()
        },
    )
    monkeypatch.setattr(services, "judge", lambda **kwargs: pytest.fail("Filters must not judge"))
    result = services.people_list(
        role="dj",
        artists=[ids["Artist 001"]],
        name_contains=["  ARTIST 06  "],
        genres=["deep house"],
        limit=1,
        filter_options=True,
    )
    assert result["total"] == 1
    assert result["items"][0]["name"] == "Artist 069"
    assert len(result["filter_options"]["artists"]) == 70
    assert result["filter_options"]["genres"] == ["Deep House", "Techno"]
    result = services.people_list(role="dj", genre_contains=["HOUSE"], limit=2, offset=6)
    assert result["total"] == 7
    assert len(result["items"]) == 1
    assert services.people_list(role="dj", genres=["missing"])["total"] == 0
    assert services.people_list(role="dj", name_contains=["   "])["total"] == 70
    combined = services.people_list(role="dj", contains=[" HOUSE ", "artist 001"], limit=100)
    assert {row["name"] for row in combined["items"]} == {
        "Artist 001",
        *(f"Artist {i:03d}" for i in range(9, 70, 10)),
    }
    assert services.people_list(role="dj", contains=["   "])["total"] == 70
    assert services.people_list(role="dj", genres=["Techno"], contains=["house"])["total"] == 0

    from auth_helpers import create_owner_app as create_app
    from fastapi.testclient import TestClient

    with TestClient(create_app(services, token="secret")) as client:
        response = client.get(
            "/api/people",
            params=[
                ("role", "dj"),
                ("artists", str(ids["Artist 001"])),
                ("name_contains", "ARTIST 06"),
                ("genres", "Deep House"),
                ("genres", "missing"),
                ("filter_options", "true"),
            ],
            headers={"Authorization": "Bearer secret"},
        )
        assert response.status_code == 200
        assert response.json()["total"] == 1
        assert response.json()["items"][0]["name"] == "Artist 069"
        response = client.get(
            "/api/people",
            params=[
                ("role", "dj"),
                ("contains", "HOUSE"),
                ("contains", "artist 001"),
                ("limit", "2"),
                ("offset", "6"),
            ],
            headers={"Authorization": "Bearer secret"},
        )
        assert response.status_code == 200
        assert response.json()["total"] == 8
        assert len(response.json()["items"]) == 2
