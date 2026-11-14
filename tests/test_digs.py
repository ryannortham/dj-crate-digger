"""Dig plans, catalogue selection and exact search history use isolated fixtures."""

from types import SimpleNamespace

import pytest
from auth_helpers import create_owner_app as create_app
from conftest import FakeApi, add_set, enable, judge, own, review, track_id, tracklist
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.runner import Runner
from crate_digger.app.services import Services
from crate_digger.db import searches
from crate_digger.db.identity import TrackIdentity
from crate_digger.discovery.source import SearchResult
from crate_digger.integrations.tidal.plugin import Tidal, TidalConfig


@pytest.fixture
def services(tmp_path):
    return Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))


def test_catalogue_search_hides_library_duplicates_without_attaching_unverified_profiles(
    services, monkeypatch
):
    own(services.db, "Mara - Owned")
    tidal = Tidal(TidalConfig())
    artists = [
        SimpleNamespace(id=i, name=name, picture=None)
        for i, name in [(7, "Mara"), (8, "MÁRA"), (9, "Mara Vale")]
    ]
    monkeypatch.setattr(
        tidal,
        "session",
        lambda: SimpleNamespace(search=lambda query, models, limit: {"artists": artists}),
    )
    monkeypatch.setattr(services, "providers", lambda *args: [tidal])
    before = services.db.path.read_bytes()
    found = services.people_search("Mara")
    assert [p.get("external_id") for p in found["items"]] == [None, "9"]
    assert found["items"][0]["name"] == "Mara"
    assert found["items"][0]["artwork"] == []
    assert found["items"][1]["profile_url"] == "https://tidal.com/browse/artist/9"
    assert found["items"][1]["artwork"][0]["url"] is None
    assert all(p.get("person_id") is None for p in found["items"][1:])
    assert services.db.path.read_bytes() == before
    monkeypatch.setattr(
        tidal, "session", lambda: (_ for _ in ()).throw(ValueError("private error"))
    )
    failed = services.people_search("Mara")
    assert failed["items"][0]["name"] == "Mara"
    assert failed["errors"] == [{"provider": "tidal", "message": "Tidal search is unavailable."}]
    with pytest.raises(ValueError):
        services.people_search(" ")


def test_plan_exposes_saved_photo_and_profile_without_lookup(services, monkeypatch):
    own(services.db, "Mara - Owned")
    tidal = Tidal(TidalConfig())
    monkeypatch.setattr(tidal, "session", lambda: pytest.fail("Plan must not contact catalogue"))
    monkeypatch.setattr(services, "providers", lambda *args: [tidal])
    with services.db.connect() as conn:
        pid = services.db.people.find(conn, "Mara")["id"]
        conn.execute(
            "INSERT INTO person_artwork VALUES (?, 'tidal', '7', 'Mara', ?, 'matched', NULL, '2026-10-18')",
            (pid, "https://resources.tidal.com/images/portrait/320x320.jpg"),
        )
    before = services.db.path.read_bytes()
    plan = services.tracklists_fetch(dry_run=True)["sources"]["1001tracklists"]["plan"]
    assert plan[0]["name"] == "Mara"
    assert plan[0]["artwork"][0]["profile_url"] == "https://tidal.com/browse/artist/7"
    assert services.db.path.read_bytes() == before


def test_search_keeps_database_before_exact_catalogue_matches(services, monkeypatch):
    own(services.db, "Jeff Mills Tribute - Owned")
    tidal = Tidal(TidalConfig())
    artists = [
        SimpleNamespace(id=i, name=name, picture=None)
        for i, name in [(7, "Richie Hawtin"), (8, "Jeff Mills"), (9, "Jéff Mills")]
    ]
    monkeypatch.setattr(
        tidal,
        "session",
        lambda: SimpleNamespace(search=lambda query, models, limit: {"artists": artists}),
    )
    monkeypatch.setattr(services, "providers", lambda *args: [tidal])
    before = services.db.path.read_bytes()
    found = services.people_search("Jeff Mills", limit=2)
    assert [p["name"] for p in found["items"]] == ["Jeff Mills Tribute", "Jeff Mills"]
    partial = services.people_search("jeff")
    assert [p["name"] for p in partial["items"]] == [
        "Jeff Mills Tribute",
        "Jeff Mills",
        "Jéff Mills",
    ]
    assert services.people_search("Nobody")["items"] == []
    assert services.db.path.read_bytes() == before


def test_search_preserves_stored_profile_and_hides_same_name_alternatives(services, monkeypatch):
    own(services.db, "Mara - Owned")
    with services.db.connect() as conn:
        pid = services.db.people.find(conn, "Mara")["id"]
        conn.execute(
            "INSERT INTO person_artwork VALUES (?, 'tidal', '7', 'Mara', ?, 'matched', NULL, '2026-10-18')",
            (pid, "https://resources.tidal.com/images/portrait/320x320.jpg"),
        )
    tidal = Tidal(TidalConfig())
    monkeypatch.setattr(
        tidal,
        "session",
        lambda: SimpleNamespace(
            search=lambda query, models, limit: {
                "artists": [SimpleNamespace(id=i, name="Mara", picture=None) for i in (7, 8)]
            }
        ),
    )
    monkeypatch.setattr(services, "providers", lambda *args: [tidal])
    found = services.people_search("Mara")["items"]
    assert len(found) == 1
    assert found[0]["person_id"] == pid
    assert found == services.people_search("Mara", catalogue=False)["items"]
    assert found[0]["artwork"][0]["profile_url"] == "https://tidal.com/browse/artist/7"


def test_search_returns_best_three_external_matches_across_catalogues(services, monkeypatch):
    from crate_digger.integrations.beatport.plugin import Beatport, BeatportConfig
    from crate_digger.providers.provider import PersonCandidate

    own(services.db, "Dom Local - Owned")
    tidal, beatport = Tidal(TidalConfig()), Beatport(BeatportConfig())
    for provider, names in (
        (tidal, ["Related Artist", "Dom Local", "Disco Dom", "Dom Very Long", "Domino"]),
        (beatport, ["Dom X", "Dom"]),
    ):
        candidates = [
            PersonCandidate(str(i), name, f"https://test/{provider.name}/{i}")
            for i, name in enumerate(names)
        ]
        monkeypatch.setattr(
            provider, "search_people", lambda query, limit, items=candidates: items + items[-1:]
        )
    monkeypatch.setattr(services, "providers", lambda *args: [tidal, beatport])
    before = services.db.path.read_bytes()
    found = services.people_search("dom", limit=20)["items"]
    assert [p["name"] for p in found] == ["Dom Local", "Dom", "Dom X", "Domino"]
    assert [p["provider"] for p in found[1:]] == ["beatport", "beatport", "tidal"]
    assert services.people_search("dom", limit=2)["items"] == found[:2]
    assert services.db.path.read_bytes() == before


def test_local_search_uses_current_selector_trust_without_network_or_writes(services, monkeypatch):

    own(services.db, "Maker - Owned")
    add_set(services.db, "first", ["Dom Trusted"], ["Maker - Owned"])
    add_set(services.db, "second", ["Dom"], ["Other - Unknown"])
    with services.db.connect() as conn:
        unknown = services.db.people.get_or_create(conn, "Dom Unknown")
        trusted = services.db.people.find(conn, "Dom Trusted")["id"]
        exact = services.db.people.find(conn, "Dom")["id"]
        services.db.people.record_search_target_check(conn, trusted, "1001tracklists", "empty")
        conn.execute(
            "INSERT INTO selector_cooldowns VALUES ('1001tracklists', ?, '2099-01-01')",
            (trusted,),
        )
    services.affinities_set(exact, "producer", 1.0)
    services.affinities_set(unknown, "selector", -0.2)
    tidal = Tidal(TidalConfig())
    monkeypatch.setattr(
        tidal, "search_people", lambda *args: pytest.fail("Local search went online")
    )
    monkeypatch.setattr(services, "providers", lambda *args: [tidal])
    monkeypatch.setattr(
        services, "judge", lambda **kwargs: pytest.fail("Search constructed a judge")
    )
    app = create_app(services, token="fixture")
    before = services.db.path.read_bytes()
    found = services.people_search("dom", catalogue=False)
    assert [p["person_id"] for p in found["items"]] == [trusted, exact, unknown]
    for person in found["items"]:
        detail = services.affinities_show(person["person_id"], display=True)
        assert (
            person["selector_trust"]
            == detail.get("display_roles", detail["roles"])["selector"]["value"]
        )
    assert services.people_search("dom", limit=1, catalogue=False)["items"] == found["items"][:1]
    with TestClient(app) as client:
        response = client.get(
            "/api/people/search?query=dom&catalogue=false",
            headers={"Authorization": "Bearer fixture"},
        )
        assert response.status_code == 200
        assert response.json() == found
    assert services.db.path.read_bytes() == before


@pytest.mark.parametrize("model_fit", [None, 0.0, 0.873, 1.0])
def test_history_freezes_membership_and_reads_current_feedback(services, monkeypatch, model_fit):
    db = services.db
    tidal = Tidal(TidalConfig())
    monkeypatch.setattr(tidal, "session", lambda: pytest.fail("History must not contact catalogue"))
    monkeypatch.setattr(services, "providers", lambda *args: [tidal])
    sid = add_set(db, "https://test/1", ["Mara"], ["A - One", "B - Two"])
    add_set(db, "https://test/2", ["Mara"], ["A - One"])
    with db.connect() as conn:
        pid = db.people.find(conn, "Mara")["id"]
        stamp = "2026-10-18T00:00:00+00:00"
        db.people.record_search_target_check(conn, pid, "1001tracklists", "productive", stamp)
        receipt = searches.record(
            conn,
            pid,
            "1001tracklists",
            stamp,
            {
                "outcome": "productive",
                "sets": [{"url": "https://test/1"}, {"url": "https://test/2"}],
            },
        )
        one = db.tracks.find(conn, "A", "One")["id"]
        searches.recommendations(
            conn, [receipt], [{"track_id": one}, {"track_id": one}], TrackIdentity.load(conn)
        )
        run = db.runs.start(conn, "sync", {})
        db.runs.finish(
            conn,
            run,
            "done",
            {
                "tracklists": {
                    "sources": {
                        "1001tracklists": {
                            "searched": [
                                {
                                    "search_id": receipt,
                                    "outcome": "productive",
                                }
                            ]
                        }
                    }
                },
                "queue": {
                    "items": [
                        {"track_id": one}
                        | ({"model_fit": model_fit} if model_fit is not None else {})
                    ]
                },
            },
        )
        db.links.set(conn, one, "tidal", "1", "https://tidal.com/browse/track/1", 100, {})
        newer = db.runs.start(conn, "sync", {})
        db.runs.finish(
            conn,
            newer,
            "done",
            {"queue": {"items": [{"track_id": one, "model_fit": 0.42}]}},
        )
    review(db, "A - One", "down")
    app = create_app(services, token="fixture")
    before = db.path.read_bytes()
    row = services.people_history()["items"][0]
    assert services.people_history(artists=[row["person_id"]])["total"] == 1
    assert services.people_history(artists=[999999])["total"] == 0
    assert services.people_history(contains=[row["name"]])["total"] == 1
    assert services.people_history(contains=["missing"])["total"] == 0
    assert services.people_history(genres=["missing"])["total"] == 0
    assert row["sets"][0]["tracklist_id"] == sid
    assert len(row["sets"]) == 2
    assert [(t["title"], t["verdict"]) for t in row["recommendations"]] == [("One", "down")]
    assert row["recommendations"][0]["model_fit"] == model_fit
    assert row["waiting_until"] == "2026-10-25T00:00:00+00:00"
    with TestClient(app) as client:
        response = client.get("/api/people/history", headers={"Authorization": "Bearer fixture"})
        assert response.status_code == 200
        assert response.json()["items"][0]["recommendations"][0]["links"][0]["label"] == "Tidal"
        assert response.json()["items"][0]["recommendations"][0]["model_fit"] == model_fit
        filtered = client.get(
            "/api/people/history",
            params={"artists": 999999},
            headers={"Authorization": "Bearer fixture"},
        )
        assert filtered.status_code == 200
        assert filtered.json()["total"] == 0

    assert db.path.read_bytes() == before
    with db.connect() as conn:
        db.reviews.clear(conn, one)
    assert services.people_history()["items"][0]["recommendations"][0]["verdict"] is None
    assert services.people_history()["items"][0]["recommendations"][0]["model_fit"] == model_fit
    assert services.people_history(search="missing")["total"] == 0


def test_history_orders_by_saved_raw_model_fit_with_missing_values_last(services):
    db = services.db
    titles = ["Lower", "First tie", "Highest", "Second tie", "Missing", "Zero"]
    add_set(db, "https://test/order", ["Mara"], [f"Producer - {title}" for title in titles])
    with db.connect() as conn:
        tracks = {row["title"]: row["id"] for row in conn.execute("SELECT id, title FROM tracks")}
        items = [
            {"track_id": tracks[title], "model_fit": fit, "score": index}
            for index, (title, fit) in enumerate(
                zip(titles, [0.6, 0.8, 0.95, 0.8, None, 0.0], strict=True)
            )
        ]
        run = db.runs.start(conn, "sync", {})
        db.runs.finish(
            conn,
            run,
            "done",
            {
                "tracklists": {
                    "sources": {
                        "1001tracklists": {
                            "searched": [
                                {
                                    "artist": "Mara",
                                    "outcome": "productive",
                                    "sets": [{"url": "https://test/order"}],
                                }
                            ]
                        }
                    }
                },
                "queue": {"items": items},
            },
        )
    app = create_app(services, token="fixture")
    before = db.path.read_bytes()
    with TestClient(app) as client:
        response = client.get("/api/people/history", headers={"Authorization": "Bearer fixture"})
    assert response.status_code == 200
    recommendations = response.json()["items"][0]["recommendations"]
    assert [t["title"] for t in recommendations] == [
        "Highest",
        "First tie",
        "Second tie",
        "Lower",
        "Zero",
        "Missing",
    ]
    assert [t["model_fit"] for t in recommendations] == [0.95, 0.8, 0.8, 0.6, 0.0, None]
    assert db.path.read_bytes() == before


def test_history_omits_searches_without_a_completed_dig(services):
    with services.db.connect() as conn:
        pid = services.db.people.get_or_create(conn, "Legacy")
        services.db.people.record_search_target_check(conn, pid, "1001tracklists", "empty")
    assert services.people_history()["items"] == []
    assert services.people_history(offset=1)["items"] == []
    with TestClient(create_app(services, token="fixture")) as client:
        assert client.get("/api/people/history").status_code == 401
        assert client.get("/api/people/search?query=x").status_code == 401
        assert (
            client.get(
                "/api/people/history?limit=0", headers={"Authorization": "Bearer fixture"}
            ).status_code
            == 422
        )
        assert (
            client.get("/api/people/history", headers={"Authorization": "Bearer fixture"}).json()[
                "total"
            ]
            == 0
        )


def test_sync_records_only_exact_searched_sets_and_recommendations(services, monkeypatch):
    source = services.tracklist_sources()[0]
    set_a = tracklist("https://test/a", ["Mara"], ["A - One"])
    set_b = tracklist("https://test/b", ["Other"], ["B - Two"])
    monkeypatch.setattr(
        type(source),
        "search",
        lambda *args: SearchResult(
            tracklists=[set_a, set_b],
            checks=[
                {"artist": "Mara", "outcome": "productive", "sets": [{"url": set_a.url}]},
                {"artist": "Other", "outcome": "productive", "sets": [{"url": set_b.url}]},
            ],
        ),
    )
    monkeypatch.setattr(services, "collection_sync", lambda **kwargs: {})
    monkeypatch.setattr(services, "model_train", lambda **kwargs: {})
    enable(services.db)
    decisions = judge(services.db, FakeApi())
    original_ask = decisions.backend.ask

    def ask(text, questions):
        answers, tokens = original_ask(text, questions)
        if "B - Two" in text:
            answers[f"fit_{track_id(services.db, 'B - Two')}"] = 0.25
        return answers, tokens

    monkeypatch.setattr(decisions.backend, "ask", ask)
    monkeypatch.setattr(services, "judge", lambda **kwargs: decisions)
    monkeypatch.setattr("crate_digger.app.services.artwork.optional", lambda *args, **kwargs: {})
    assert Runner(services).run("sync", {"artists": ["Mara", "Other"]})["status"] == "done"
    rows = {p["name"]: p for p in services.people_history()["items"]}
    assert [t["title"] for t in rows["Mara"]["recommendations"]] == ["One"]
    assert rows["Other"]["recommendations"] == []
    assert [s["url"] for s in rows["Mara"]["sets"]] == [set_a.url]
    with TestClient(create_app(services, token="fixture")) as client:
        response = client.get("/api/queue", headers={"Authorization": "Bearer fixture"})
        assert response.status_code == 200
        assert [t["title"] for t in response.json()["items"]] == ["One"]
        assert response.json()["assessment"]["not_recommended"] == 1


def test_blocked_search_preserves_loaded_sets_without_fabricating_recommendations(
    services, monkeypatch
):
    source = services.tracklist_sources()[0]
    loaded = tracklist("https://test/a", ["Mara"], ["A - One"])
    monkeypatch.setattr(
        type(source),
        "search",
        lambda *args: SearchResult(
            tracklists=[loaded],
            checks=[{"artist": "Mara", "outcome": "blocked", "sets": [{"url": loaded.url}]}],
            blocked=True,
            reason="Challenge",
        ),
    )
    monkeypatch.setattr(services, "collection_sync", lambda **kwargs: {})
    monkeypatch.setattr(
        services, "model_train", lambda **kwargs: pytest.fail("Blocked sync must not train")
    )
    assert services.sync(artists=["Mara"])["status"] == "blocked"
    assert services.people_history()["items"] == []
    with services.db.read() as conn:
        row = conn.execute("SELECT sets, recommendations FROM person_searches").fetchone()
        assert loaded.url in row["sets"]
        assert row["recommendations"] is None


def test_source_receipts_keep_search_target_separate_from_set_curators(monkeypatch):
    from crate_digger.integrations.tracklists_1001.extractor import (
        OneThousandOneTracklistsExtractor,
    )
    from crate_digger.integrations.tracklists_1001.plugin import (
        Tracklists1001,
        Tracklists1001Config,
    )

    def fake_search(self, progress):
        progress(
            "set_loaded",
            {"artist": "Search name", "url": "https://test/set", "title": "Different curator"},
        )
        return SimpleNamespace(
            discoveries=[],
            stats=SimpleNamespace(
                artist_checks=[
                    {"artist": "Search name", "outcome": "productive"},
                    {"artist": "Other", "outcome": "empty"},
                ],
                blocked=False,
                abort_reason="",
            ),
        )

    monkeypatch.setattr(OneThousandOneTracklistsExtractor, "search", fake_search)
    result = Tracklists1001(Tracklists1001Config()).search(["Search name", "Other"], set(), 2)
    assert result.checks[0]["sets"] == [{"url": "https://test/set", "title": "Different curator"}]
    assert result.checks[1]["sets"] == []


def test_empty_dig_does_not_spend_on_next_plan_photos(services, monkeypatch):
    from crate_digger.providers import artwork
    from crate_digger.providers.provider import (
        ArtworkProvider,
        PersonArtwork,
        Provider,
        ProviderConfig,
    )

    class Photos(Provider, ArtworkProvider):
        name = "photos"
        label = "Photos"
        config_model = ProviderConfig
        seen = []

        def person_artwork(self, name, budget):
            budget.take()
            self.seen.append(name)
            return PersonArtwork("7", name, "https://resources.tidal.com/images/photo/320x320.jpg")

    own(services.db, "Next person - Owned")
    photo = Photos(ProviderConfig())
    monkeypatch.setattr(services, "providers", lambda *args: [photo])
    services.config.enrichment.lookup_budget = 1
    report = artwork.optional(services, [])
    assert photo.seen == []
    assert report["used"] == report["budget"] == 0
    assert report["providers"] == {}


@pytest.mark.parametrize(
    "pruned,blocked,multiple_sources,labelled",
    [
        (False, False, False, False),
        (True, False, False, False),
        (False, True, False, False),
        (False, False, True, False),
        (True, False, False, True),
        (True, False, True, True),
    ],
)
def test_legacy_history_recovers_only_complete_exact_search_evidence(
    services, pruned, blocked, multiple_sources, labelled
):
    db = services.db
    # The search target is deliberately not a set curator.
    sid = add_set(db, "https://test/legacy", ["Different curator"], ["A - One", "B - Two"])
    add_set(db, "https://test/unrelated", ["Search target"], ["C - Other"])
    with db.connect() as conn:
        pid = db.people.get_or_create(conn, "Search target")
        db.people.record_search_target_check(
            conn, pid, "1001tracklists", "productive", "2026-10-18T01:00:00+00:00"
        )
        one = db.tracks.find(conn, "A", "One")["id"]
        other = db.tracks.find(conn, "C", "Other")["id"]
        sources = {
            "1001tracklists": {
                "searched": [{"artist": "Search target", "outcome": "productive", "loaded": 1}]
            }
        }
        if multiple_sources:
            sources["another"] = {}
        saved = {
            "tracklists": {"sources": sources},
            "queue": {"items": [{"track_id": one}, {"track_id": other}]},
        }
        run = db.runs.start(conn, "sync", {})
        db.runs.finish(conn, run, "blocked" if blocked else "done", saved)
        conn.execute(
            "UPDATE runs SET started_at = ?, finished_at = ? WHERE id = ?",
            ("2026-10-18T00:00:00+00:00", "2026-10-18T02:00:00+00:00", run),
        )
        if not pruned:
            db.runs.record(conn, run, "artist_start", 0, "", {"artist": "Search target"})
            db.runs.record(conn, run, "set_loading", 1, "", {"url": "https://test/legacy"})
        payload = {"title": "Set"}
        if labelled:
            payload.update(
                source="1001tracklists", artist="Search target", url="https://test/legacy"
            )
        db.runs.record(conn, run, "set_loaded", 2, "", payload)
        db.runs.record(conn, run, "artist_done", 3, "", {"artist": "Search target", "loaded": 1})
    review(db, "A - One", "down")
    before = db.path.read_bytes()
    if blocked:
        assert services.people_history()["items"] == []
        assert db.path.read_bytes() == before
        return
    row = services.people_history()["items"][0]
    assert row["set_count"] == 1
    if not labelled and (pruned or multiple_sources):
        assert row["sets"] is row["recommendations"] is None
    else:
        assert [s["tracklist_id"] for s in row["sets"]] == [sid]
        if blocked:
            assert row["recommendations"] is None
        else:
            assert [(t["track_id"], t["verdict"]) for t in row["recommendations"]] == [
                (one, "down")
            ]
    assert db.path.read_bytes() == before
    # A later search must not replace the last completed dig.
    with db.connect() as conn:
        conn.execute("UPDATE search_target_checks SET checked_at = '2026-10-19T01:00:00+00:00'")
    assert services.people_history()["items"][0] == row | {
        "waiting_until": "2026-10-26T01:00:00+00:00"
    }


def test_legacy_empty_search_uses_saved_zero_even_without_events(services):
    db = services.db
    with db.connect() as conn:
        pid = db.people.get_or_create(conn, "Empty search")
        db.people.record_search_target_check(
            conn, pid, "1001tracklists", "empty", "2026-10-18T01:00:00+00:00"
        )
        run = db.runs.start(conn, "sync", {})
        db.runs.finish(
            conn,
            run,
            "done",
            {
                "tracklists": {
                    "sources": {
                        "1001tracklists": {
                            "searched": [
                                {"artist": "Empty search", "outcome": "empty", "loaded": 0}
                            ]
                        }
                    }
                }
            },
        )
        conn.execute(
            "UPDATE runs SET started_at = ?, finished_at = ? WHERE id = ?",
            ("2026-10-18T00:00:00+00:00", "2026-10-18T02:00:00+00:00", run),
        )
    row = services.people_history()["items"][0]
    assert row["sets"] == row["recommendations"] == []
    assert row["set_count"] == 0


def test_added_artist_profile_is_visible_and_idempotent_without_taste_or_dig(services, monkeypatch):
    tidal = Tidal(TidalConfig())
    monkeypatch.setattr(services, "providers", lambda *args: [tidal])
    monkeypatch.setattr(tidal, "session", lambda: pytest.fail("Adding must stay local"))
    with TestClient(create_app(services, "secret")) as client:
        headers = {"Authorization": "Bearer secret"}
        payload = {
            "name": "New Artist",
            "provider": "tidal",
            "external_id": "42",
            "artwork_url": "https://resources.tidal.com/images/portrait/320x320.jpg",
        }
        assert client.post("/api/people", json=payload).status_code == 401
        response = client.post("/api/people", json=payload, headers=headers)
        assert response.status_code == 201
        saved = response.json()
        pid = saved["person_id"]
        assert saved["artwork"][0]["external_id"] == "42"
        again = client.post("/api/people", json=payload, headers=headers).json()
        assert again["person_id"] == pid
        listing = client.get(f"/api/people?role=dj&artists={pid}", headers=headers).json()
        assert [r["person_id"] for r in listing["items"]] == [pid]
        assert listing["items"][0]["tracks"] == 0
        assert client.get(f"/api/people/{pid}?role=dj", headers=headers).status_code == 200
    with services.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM artist_profiles").fetchone()[0] == 1
        for table in (
            "person_prefs",
            "artist_adjustments",
            "dig_selectors",
            "search_target_checks",
        ):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    assert services.people_list(role="dj")["items"][0]["person_id"] == pid


def test_saved_catalogue_artist_is_not_suggested_again(services, monkeypatch):
    tidal = Tidal(TidalConfig())
    monkeypatch.setattr(services, "providers", lambda *args: [tidal])
    monkeypatch.setattr(
        tidal,
        "session",
        lambda: SimpleNamespace(
            search=lambda *args, **kwargs: {
                "artists": [SimpleNamespace(id=42, name="New Artist", picture=None)]
            }
        ),
    )
    services.people_add("New Artist", "tidal", "42")
    found = services.people_search("New Artist")
    assert len(found["items"]) == 1
    assert found["items"][0]["person_id"] is not None


def test_artist_profile_migration_preserves_existing_people(tmp_path):
    from crate_digger.db import Database
    from crate_digger.db.migrations import MIGRATIONS

    db = Database(tmp_path / "old.db")
    with db.connect() as conn:
        for number, script in enumerate(MIGRATIONS[:-1], 1):
            conn.executescript(f"{script}\nPRAGMA user_version = {number};")
        conn.execute("INSERT INTO people(name, canonical_name) VALUES ('Existing', 'existing')")
    db.migrate()
    db.migrate()
    with db.read() as conn:
        assert conn.execute("SELECT name FROM people").fetchone()[0] == "Existing"
        assert conn.execute("SELECT COUNT(*) FROM artist_profiles").fetchone()[0] == 0
        revision = conn.execute("SELECT value FROM library_revision").fetchone()[0]
    with db.connect() as conn:
        conn.execute("INSERT INTO artist_profiles VALUES (1, '2026-11-04')")
    with db.read() as conn:
        assert conn.execute("SELECT value FROM library_revision").fetchone()[0] > revision


def test_catalogue_search_hides_saved_identity_even_when_name_changes(services, monkeypatch):
    tidal = Tidal(TidalConfig())
    monkeypatch.setattr(services, "providers", lambda *args: [tidal])
    services.people_add("Old Name", "tidal", "42")
    monkeypatch.setattr(
        tidal,
        "session",
        lambda: SimpleNamespace(
            search=lambda *args, **kwargs: {
                "artists": [SimpleNamespace(id=42, name="New Name", picture=None)]
            }
        ),
    )
    assert services.people_search("New Name")["items"] == []
