"""Prepared searches never import tracks or repeat discovery when a dig starts."""

import json
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest
from auth_helpers import create_owner_app as create_app
from conftest import own, tracklist
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.runner import Runner
from crate_digger.app.services import Services
from crate_digger.db import Database, searches
from crate_digger.db import digs as storage
from crate_digger.db.identity import TrackIdentity
from crate_digger.db.migrations import MIGRATIONS
from crate_digger.discovery.search_plan import search_candidates
from crate_digger.discovery.source import SearchResult, SourceBlocked, TracklistSource
from crate_digger.integrations import REGISTRY
from crate_digger.plugins import PluginConfig


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    class Source(TracklistSource):
        name, label, capabilities = "test", "Test source", ("people", "url")
        config_model = PluginConfig

        def __init__(self, *args, **kwargs):
            super().__init__(PluginConfig(enabled=True))
            self.calls, self.results = [], {}
            self.started, self.release = threading.Event(), threading.Event()
            self.hold = False

        def search(self, people, known_urls, stop_after, progress=None):
            self.calls.extend(people)
            if self.hold:
                self.started.set()
                assert self.release.wait(5)
            name = people[0]
            result = self.results.get(
                name,
                [
                    tracklist(
                        f"https://test/{name}", [name], [f"Producer - {name}"], source=self.name
                    )
                ],
            )
            if isinstance(result, Exception):
                raise result
            if isinstance(result, SearchResult):
                return result
            return SearchResult(
                tracklists=[s for s in result if s.url not in known_urls],
                checks=[{"artist": name, "outcome": "productive" if result else "empty"}],
            )

    monkeypatch.setitem(REGISTRY.plugins, ("source", "test"), Source)
    services = Services(
        AppConfig.model_validate(
            {
                "database": {"path": str(tmp_path / "test.db")},
                "sources": {"1001tracklists": {"enabled": False}, "test": {"enabled": True}},
            }
        )
    )
    source = Source()
    monkeypatch.setattr(services, "tracklist_sources", lambda only=None, headed=False: [source])
    monkeypatch.setattr(services, "providers", lambda *args: [])
    monkeypatch.setattr(
        services, "collection_sync", lambda **kwargs: {"owned_tracks": 1, "collections": {}}
    )
    monkeypatch.setattr(services, "model_train", lambda **kwargs: {})
    monkeypatch.setattr(services, "queue_list", lambda *args, **kwargs: {"items": [], "total": 0})
    monkeypatch.setattr("crate_digger.app.services.artwork.optional", lambda *args, **kwargs: {})
    return services, source


def selector(state, name):
    return next(row for row in state["selectors"] if row["name"] == name)


def test_on_deck_genres_match_artist_profiles_and_refresh_from_current_copies(prepared):
    services, source = prepared
    own(services.db, "Selector - Owned", "Original - Song (Selector Remix)")
    with services.db.connect() as conn:
        first = services.db.tracks.find(conn, "Selector", "Owned")["id"]
        remix = services.db.tracks.find(conn, "Original", "Song (Selector Remix)")["id"]
        services.db.owned.replace(
            conn, "rekordbox", {first: {"genre": "House"}, remix: {"genre": "Garage"}}
        )
        services.db.owned.apply(conn, ["rekordbox"])
    services.digs_add("Selector")
    services.digs_add("No collection")
    before = services.db.path.read_bytes()
    state = services.digs_show()
    person = selector(state, "Selector")
    assert person["genre_tags"] == ["Garage", "House"]
    assert person["genre_tags"] == services.people_show(person["person_id"])["genre_tags"]
    assert selector(state, "No collection")["genre_tags"] == []
    assert services.db.path.read_bytes() == before
    assert source.calls == []
    with services.db.connect() as conn:
        services.db.owned.replace(conn, "rekordbox", {first: {"genre": "Techno"}})
        services.db.owned.apply(conn, ["rekordbox"])
    assert selector(services.digs_show(), "Selector")["genre_tags"] == ["Techno"]
    services.digs_prepare(queued_only=True)
    runner = Runner(services)
    assert runner.run("digs-start", {})["status"] == "done"
    worker = runner._dig_thread
    if worker:
        worker.join(timeout=5)
        assert not worker.is_alive()
    before = services.db.path.read_bytes()
    calls = source.calls.copy()
    history = {row["name"]: row for row in services.people_history()["items"]}
    assert history["Selector"]["genre_tags"] == ["Techno"]
    assert history["No collection"]["genre_tags"] == []
    assert history["Selector"]["set_count"] == len(history["Selector"]["sets"])
    assert services.db.path.read_bytes() == before
    assert source.calls == calls


def test_dig_creation_stamp_survives_edits_and_advances_with_the_next_batch(prepared):
    from crate_digger.app import prepared_digs

    services, _ = prepared
    services.digs_add("First")
    services.digs_prepare(queued_only=True)
    first = services.digs_show()["created_at"]
    services.digs_add("Next")
    assert services.digs_show()["created_at"] == first
    prepared_digs.reserve_start(services, "test")
    prepared_digs.finish(services, "test")
    next_dig = services.digs_show()
    assert next_dig["created_at"] != first
    assert [person["name"] for person in next_dig["selectors"]] == ["Next"]
    assert services.digs_show()["created_at"] == next_dig["created_at"]


@pytest.mark.parametrize("manual", [False, True])
def test_dig_shows_stored_profile_photo_without_catalogue_lookup(prepared, monkeypatch, manual):
    from crate_digger.integrations.tidal.plugin import Tidal, TidalConfig

    services, source = prepared
    own(services.db, "Selector - Owned")
    tidal = Tidal(TidalConfig())
    monkeypatch.setattr(tidal, "session", lambda: pytest.fail("Stored photos need no lookup"))
    monkeypatch.setattr(services, "providers", lambda *args: [tidal])
    photo = "https://resources.tidal.com/images/selector/320x320.jpg"
    with services.db.connect() as conn:
        pid = services.db.people.find(conn, "Selector")["id"]
        conn.execute(
            "INSERT INTO person_artwork VALUES "
            "(?, 'tidal', '7', 'Selector', ?, 'matched', NULL, '2026-10-18')",
            (pid, photo),
        )
    if manual:
        services.digs_add("Selector")
    else:
        services.digs_prepare(enqueue_only=True)
    before = services.db.path.read_bytes()
    person = selector(services.digs_show(), "Selector")
    assert person["artwork"] == services.people_show(pid, "dj")["artwork"]
    assert person["artwork"][0]["url"] == photo
    assert person["artwork"][0]["profile_url"] == "https://tidal.com/browse/artist/7"
    assert services.db.path.read_bytes() == before
    assert source.calls == []


def test_preparation_is_isolated_and_start_imports_exactly_once(prepared):
    services, source = prepared
    own(services.db, "Selector - Owned")
    result = services.digs_prepare()
    assert result["status"] == "done"
    state = result["dig"]
    assert state["can_start"] and state["set_count"] == 1
    with services.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tracklists").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM tracks WHERE owned=0").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM judgements").fetchone()[0] == 0
    before = source.calls.copy()
    events = []

    def progress(event, payload):
        events.append((event, payload))
        if event == "set_imported":
            # The progress writer opens a separate connection; import must have committed.
            with services.db.connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                assert conn.execute("SELECT COUNT(*) FROM tracklists").fetchone()[0] == 1

    result = services.digs_start(progress=progress)
    imported = [p for event, p in events if event == "set_imported"]
    assert len(imported) == 1
    assert imported[0]["title"] == "Selector @ Test Venue 2026-10-01"
    assert imported[0]["tracks"] == imported[0]["done"] == imported[0]["total"] == 1
    assert result["tracklists"]["tracklists"] == 1 and source.calls == before
    with services.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tracklists").fetchone()[0] == 1
        assert conn.execute("SELECT commit_result FROM dig_drafts").fetchone()[0] is None
        assert conn.execute("SELECT recommendations FROM person_searches").fetchone()[0] == "[]"
    with pytest.raises(ValueError):
        services.digs_start()


@pytest.mark.parametrize(
    "kind,status,prepare_only",
    [
        ("digs-start", "running", False),
        ("digs-start", "failed", False),
        ("digs-start", "blocked", False),
        ("digs-prepare", "done", False),
        ("sync", "done", True),
    ],
)
def test_history_keeps_last_completed_dig_until_a_later_dig_completes(
    prepared, kind, status, prepare_only
):
    services, source = prepared
    for name in ("First artist", "Second artist"):
        services.digs_add(name)
    services.digs_prepare(queued_only=True)
    assert services.people_history()["total"] == 0
    runner = Runner(services)
    finished = runner.run("digs-start", {})
    # The synchronous dig wakes an asynchronous preparation worker. Finish that
    # wake-up before arranging new pending work and checking a read-only snapshot.
    worker = runner._dig_thread
    if worker:
        worker.join(timeout=5)
        assert not worker.is_alive()
    assert finished["status"] == "done"
    original = {row["name"]: row for row in services.people_history()["items"]}
    assert set(original) == {"First artist", "Second artist"}
    assert original["First artist"]["completed_at"] == finished["finished_at"]

    newer = tracklist(
        "https://test/newer", ["First artist"], ["New producer - New song"], source="test"
    )
    source.results["First artist"] = [newer]
    services.digs_add("First artist", refresh=True)
    services.digs_add("Preparation only")
    services.digs_prepare(queued_only=True)
    with services.db.connect() as conn:
        pid = services.db.people.find(conn, "First artist")["id"]
        receipt = conn.execute(
            "SELECT id FROM person_searches WHERE person_id=? ORDER BY id DESC LIMIT 1", (pid,)
        ).fetchone()[0]
        sid = services.db.tracklists.save(conn, newer)
        track_id = services.db.tracks.find(conn, "New producer", "New song")["id"]
        searches.recommendations(
            conn, [receipt], [{"track_id": track_id}], TrackIdentity.load(conn)
        )
        run_id = services.db.runs.start(conn, kind, {})
        result = {
            "tracklists": {
                "sources": {
                    "test": {
                        "searched": [
                            {
                                "search_id": receipt,
                                "artist": "First artist",
                                "outcome": "productive",
                                "sets": [{"url": newer.url, "tracklist_id": sid}],
                            }
                        ]
                    }
                }
            },
            "queue": {"items": [{"track_id": track_id}]},
        }
        if prepare_only:
            result["prepared"] = True
        if status == "running":
            conn.execute("UPDATE runs SET result=? WHERE id=?", (json.dumps(result), run_id))
        else:
            services.db.runs.finish(conn, run_id, status, result)
    before = services.db.path.read_bytes()
    rows = {row["name"]: row for row in services.people_history()["items"]}
    for name, previous in original.items():
        assert rows[name]["sets"] == previous["sets"]
        assert rows[name]["recommendations"] == previous["recommendations"]
        assert rows[name]["completed_at"] == previous["completed_at"]
    assert set(rows) == set(original)
    assert services.people_history(limit=1)["total"] == 2
    assert len(services.people_history(limit=1, offset=1)["items"]) == 1
    assert services.people_history(search="FIRST")["total"] == 1
    assert services.people_history(search="Preparation only")["items"] == []
    assert services.db.path.read_bytes() == before

    with services.db.connect() as conn:
        result.pop("prepared", None)
        conn.execute("UPDATE runs SET kind='digs-start' WHERE id=?", (run_id,))
        services.db.runs.finish(conn, run_id, "done", result)
    latest = services.people_history(search="First artist")["items"][0]
    assert latest["sets"][0]["url"] == newer.url
    assert [track["track_id"] for track in latest["recommendations"]] == [track_id]
    assert services.people_history()["total"] == 2


def test_start_while_loading_freezes_ready_subset_and_keeps_unfinished_selectors(
    prepared, monkeypatch
):
    services, source = prepared
    runner = Runner(services)
    services.digs_add("Ready")
    services.digs_prepare(queued_only=True)
    source.hold = True
    services.digs_add("Loading")
    runner.wake_digs()
    assert source.started.wait(2)
    # Readiness, adding and feedback remain available during the source request.
    assert services.digs_show()["can_start"]
    services.digs_add("Queued")
    queued = selector(services.digs_show(), "Queued")
    services.digs_review(queued["person_id"], "up")
    # Prefetch can briefly make both selectors ready before requeuing them for
    # portraits. Wait for the foreground worker's final wake, then join the drain.
    resumed = threading.Event()
    wake = runner.wake_digs

    def wake_remaining():
        wake()
        resumed.set()

    monkeypatch.setattr(runner, "wake_digs", wake_remaining)
    run = runner.submit("digs-start", {})
    assert run["status"] == "running"
    assert services.digs_show()["locked"]
    source.release.set()
    assert resumed.wait(3)
    assert runner.show(run["id"])["status"] == "done"
    worker = runner._dig_thread
    if worker:
        worker.join(3)
        assert not worker.is_alive()
    with services.db.read() as conn:
        assert [r[0] for r in conn.execute("SELECT title FROM tracklists")] == [
            "Ready @ Test Venue 2026-10-01"
        ]
    state = services.digs_show()
    assert {r["name"] for r in state["selectors"]} == {"Loading", "Queued"}
    assert state["can_start"] and state["selector_count"] == 2
    assert source.calls == ["Ready", "Loading", "Queued"]


def test_fresh_searches_and_prepared_contents_survive_restart(prepared):
    services, source = prepared
    services.digs_add("Manual")
    services.digs_prepare(queued_only=True)
    calls = source.calls.copy()
    services.digs_remove(selector(services.digs_show(), "Manual")["person_id"])
    state = services.digs_add("MANUAL")
    assert len(state["selectors"]) == 1 and state["can_start"]
    services.digs_prepare(queued_only=True)
    assert source.calls == calls
    Runner(services)
    state = services.digs_show()
    assert state["set_count"] == 1
    with services.db.read() as conn:
        saved = storage.sets(conn, "test")
        assert saved["https://test/Manual"].entries[0].track.title == "Manual"


def test_automatic_selection_counts_ready_rows_not_all_fresh_cached_rows(prepared):
    services, source = prepared
    own(services.db, "A - Owned", "B - Owned", "C - Owned")
    for name in ("A", "B", "C"):
        services.digs_add(name)
    services.digs_prepare(queued_only=True)
    with services.db.connect() as conn:
        conn.execute("DELETE FROM dig_drafts")
        conn.execute("DELETE FROM search_target_checks")
    services.config.fetch.max_search_targets = 1
    calls = source.calls.copy()
    state = services.digs_prepare()["dig"]
    assert state["selector_count"] == 1 and state["can_start"]
    assert source.calls == calls


def test_next_batch_excludes_reserves_and_replaces_empty_results(prepared, monkeypatch):
    services, source = prepared
    services.config.fetch.max_search_targets = 2
    own(services.db, *(f"Selector {i} - Owned" for i in range(6)))
    initial = services.digs_prepare(enqueue_only=True)
    ordered = [row["name"] for row in initial["selectors"]]
    assert len(ordered) == 6
    assert [row["name"] for row in initial["selectors"] if row["in_batch"]] == ordered[:2]
    assert all(row["status"] == "queued" for row in initial["selectors"])
    assert source.calls == []
    source.results[ordered[0]] = []
    observations = []
    search = source.search

    def observe(*args, **kwargs):
        observations.append(services.digs_show())
        return search(*args, **kwargs)

    monkeypatch.setattr(source, "search", observe)
    result = services.digs_prepare(queued_only=True)["dig"]
    assert [row["name"] for row in observations[1]["selectors"] if row["in_batch"]] == ordered[1:3]
    assert [row["name"] for row in result["selectors"] if row["in_batch"]] == ordered[1:3]
    assert result["selector_count"] == 2
    assert source.calls == ordered[:3]

    manual = services.digs_add("Manual addition")
    assert selector(manual, "Manual addition")["in_batch"]
    assert len([row for row in manual["selectors"] if row["in_batch"] and not row["manual"]]) == 2


def test_reopening_partial_batch_reuses_next_reserves_without_rechecking_saved_sets(prepared):
    services, source = prepared
    services.config.fetch.max_search_targets = 14
    own(services.db, *(f"Selector {i:02} - Owned" for i in range(18)))
    initial = services.digs_prepare()["dig"]
    ready = [r for r in initial["selectors"] if r["in_batch"]]
    assert len(ready) == 14
    original_calls = source.calls.copy()
    for row in ready[:2]:
        services.digs_remove(row["person_id"])
    queued = services.digs_prepare(enqueue_only=True)
    assert queued["target_count"] == 14
    assert len([r for r in queued["selectors"] if r["in_batch"]]) == 14
    assert source.calls == original_calls
    result = services.digs_prepare(queued_only=True)["dig"]
    assert result["selector_count"] == 14
    assert source.calls[:14] == original_calls
    assert len(source.calls) == len(set(source.calls)) == 16
    assert all(selector(result, r["name"])["removed"] for r in ready[:2])
    services.digs_prepare()
    assert len(source.calls) == 16
    with services.db.read() as conn:
        assert not conn.execute("SELECT 1 FROM tracklists").fetchone()
        assert not conn.execute("SELECT 1 FROM judgements").fetchone()


def test_reopening_exhausted_partial_batch_appends_next_eligible_people(prepared):
    services, source = prepared
    services.config.fetch.max_search_targets = 2
    own(services.db, *(f"Selector {i:02} - Owned" for i in range(10)))
    first = services.digs_prepare(enqueue_only=True)
    original = [r["name"] for r in first["selectors"]]
    assert len(original) == 6
    source.results.update({name: [] for name in original})
    assert services.digs_prepare(queued_only=True)["dig"]["selector_count"] == 0
    queued = services.digs_prepare(enqueue_only=True, fill_only=True)
    remaining = sorted({f"Selector {i:02}" for i in range(10)} - set(original))
    assert [row["name"] for row in queued["selectors"] if row["in_batch"]] == remaining[:2]
    assert not set(original).intersection(row["name"] for row in queued["selectors"])
    with services.db.read() as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM search_target_checks WHERE outcome='empty' AND source='test'"
        ).fetchone()[0] == len(original)
    result = services.digs_prepare(queued_only=True)["dig"]
    assert result["selector_count"] == 2
    assert source.calls[:6] == original
    assert len(source.calls) == len(set(source.calls)) == 8


def test_automatic_top_up_does_not_recheck_expired_ready_or_manual_empty_rows(prepared):
    services, source = prepared
    services.config.fetch.max_search_targets = 2
    own(services.db, "Saved - Owned")
    source.results["Manual empty"] = []
    services.digs_add("Manual empty")
    services.digs_prepare()
    with services.db.connect() as conn:
        conn.execute("UPDATE dig_search_cache SET checked_at='2000-01-01'")
        conn.execute("UPDATE search_target_checks SET checked_at='2000-01-01'")
    before = source.calls.copy()
    own(services.db, "Next - Owned")
    state = services.digs_prepare(fill_only=True)["dig"]
    assert selector(state, "Saved")["status"] == "ready"
    assert all(row["name"] != "Manual empty" for row in state["selectors"])
    assert selector(state, "Next")["status"] == "ready"
    assert source.calls == before + ["Next"]


def test_topping_up_preserves_blocked_lookups_and_removed_people(prepared):
    services, source = prepared
    services.config.fetch.max_search_targets = 2
    services.digs_add("Blocked")
    source.results["Blocked"] = SearchResult(blocked=True, reason="Verification required")
    services.digs_prepare(queued_only=True)
    own(services.db, "Next - Owned", "Removed - Owned")
    removed = services.digs_add("Removed")
    services.digs_remove(selector(removed, "Removed")["person_id"])
    state = services.digs_prepare()["dig"]
    assert selector(state, "Blocked")["status"] == "blocked"
    assert selector(state, "Removed")["removed"]
    assert selector(state, "Next")["status"] == "ready"
    assert source.calls == ["Blocked", "Next"]


def test_start_imports_only_the_visible_batch_when_more_ready_sets_exist(prepared):
    services, source = prepared
    for name in ("First", "Second", "Third", "Fourth"):
        services.digs_add(name)
    services.digs_prepare(queued_only=True)
    with services.db.connect() as conn:
        conn.execute("UPDATE dig_selectors SET manual=0")
    services.config.fetch.max_search_targets = 2
    state = services.digs_show()
    names = [row["name"] for row in state["selectors"] if row["in_batch"]]
    assert names == ["First", "Second"]
    assert state["selector_count"] == 2
    assert services.digs_start()["tracklists"]["tracklists"] == 2
    assert [row["name"] for row in services.digs_show()["selectors"] if row["in_batch"]] == [
        "Third",
        "Fourth",
    ]


def test_manual_add_overrides_cooldown_and_stale_cache_is_rechecked(prepared):
    services, source = prepared
    state = services.digs_add("Manual")
    pid = selector(state, "Manual")["person_id"]
    services.digs_prepare(queued_only=True)
    services.digs_review(pid, "dismiss")
    assert not selector(services.digs_show(), "Manual")["included"]
    assert selector(services.digs_add("Manual"), "Manual")["status"] == "ready"
    assert len(source.calls) == 1
    with services.db.read() as conn:
        assert not conn.execute("SELECT 1 FROM selector_cooldowns").fetchone()
        assert conn.execute("SELECT 1 FROM search_target_checks").fetchone()
    with services.db.connect() as conn:
        conn.execute(
            "UPDATE dig_search_cache SET checked_at=?",
            ((datetime.now(UTC) - timedelta(hours=25)).isoformat(),),
        )
    assert selector(services.digs_add("Manual"), "Manual")["status"] == "queued"
    services.digs_prepare(queued_only=True)
    assert len(source.calls) == 2


def test_search_cache_expiry_does_not_bypass_automatic_cooldowns(prepared):
    services, source = prepared
    own(services.db, "Selector - Owned")
    services.digs_prepare()
    with services.db.connect() as conn:
        conn.execute(
            "UPDATE dig_search_cache SET checked_at=?",
            ((datetime.now(UTC) - timedelta(hours=25)).isoformat(),),
        )
    services.digs_prepare()
    assert source.calls == ["Selector"]
    with services.db.connect() as conn:
        conn.execute(
            "UPDATE search_target_checks SET checked_at=?",
            ((datetime.now(UTC) - timedelta(days=8)).isoformat(),),
        )
    services.digs_prepare()
    assert source.calls == ["Selector", "Selector"]


def test_explicit_readd_refreshes_an_existing_selector_without_duplicating_it(prepared):
    services, source = prepared
    state = services.digs_add("Fisher")
    pid = selector(state, "Fisher")["person_id"]
    services.digs_prepare(queued_only=True)
    services.digs_review(pid, "dismiss")
    state = services.digs_add("Fisher", refresh=True)
    assert len(state["selectors"]) == 1
    assert selector(state, "Fisher")["status"] == "queued"
    assert selector(state, "Fisher")["included"]
    services.digs_prepare(queued_only=True)
    assert source.calls == ["Fisher", "Fisher"]
    with services.db.read() as conn:
        assert not conn.execute("SELECT 1 FROM selector_cooldowns").fetchone()
        assert conn.execute("SELECT COUNT(*) FROM person_searches").fetchone()[0] == 2


def test_like_dislike_and_skip_are_independent_of_producer_preferences(prepared):
    services, _ = prepared
    own(services.db, "Selector - Owned")
    services.prefs_set("Selector", "producer", "more")
    state = services.digs_add("Selector")
    pid = selector(state, "Selector")["person_id"]
    services.digs_review(pid, "down")
    assert {p["role"]: p["preference"] for p in services.prefs_list()} == {
        "producer": "more",
        "dj": "less",
    }
    services.digs_review(pid, "clear")
    assert services.prefs_list("dj") == []
    services.digs_review(pid, "up")
    assert services.prefs_list("dj")[0]["preference"] == "more"
    services.digs_review(pid, "dismiss")
    assert services.prefs_list("dj") == []
    with services.db.read() as conn:
        assert not search_candidates(
            conn, services.config.fetch, services.db.settings.taste(conn), "test"
        )
    services.digs_review(pid, "clear")
    with services.db.read() as conn:
        assert search_candidates(
            conn, services.config.fetch, services.db.settings.taste(conn), "test"
        )
    services.digs_review(pid, "down")
    services.prefs_set("Selector", "dj", "favourite")
    services.digs_review(pid, "clear")
    assert services.prefs_list("dj")[0]["preference"] == "favourite"


def test_failures_do_not_create_empty_search_caches_or_cooldowns(prepared):
    services, source = prepared
    source.results["Broken"] = RuntimeError("Unavailable")
    services.digs_add("Broken")
    result = services.digs_prepare(queued_only=True)
    assert result["status"] == "failed"
    assert selector(result["dig"], "Broken")["status"] == "failed"
    with services.db.read() as conn:
        assert not conn.execute("SELECT 1 FROM dig_search_cache").fetchone()
        assert not conn.execute("SELECT 1 FROM search_target_checks").fetchone()
    source.results["Broken"] = []
    services.digs_add("Broken", refresh=True)
    result = services.digs_prepare(queued_only=True)
    assert selector(result["dig"], "Broken")["status"] == "empty"
    with services.db.read() as conn:
        assert conn.execute("SELECT outcome FROM search_target_checks").fetchone()[0] == "empty"


def test_history_reports_the_skip_deadline_instead_of_an_earlier_search_deadline(prepared):
    services, _ = prepared
    services.digs_add("Selector")
    services.digs_prepare(queued_only=True)
    assert Runner(services).run("digs-start", {})["status"] == "done"
    services.digs_add("Selector", refresh=True)
    pid = selector(services.digs_show(), "Selector")["person_id"]
    with services.db.connect() as conn:
        conn.execute(
            "UPDATE search_target_checks SET checked_at=?",
            ((datetime.now(UTC) - timedelta(days=6)).isoformat(),),
        )
    services.digs_review(pid, "dismiss")
    with services.db.read() as conn:
        until = conn.execute("SELECT until FROM selector_cooldowns").fetchone()[0]
    assert services.people_history("test")["items"][0]["waiting_until"] == until


def test_source_challenge_stops_attempt_but_retry_can_search_immediately(prepared):
    services, source = prepared
    source.results["Blocked"] = SearchResult(blocked=True, reason="Challenge")
    services.digs_add("Blocked")
    services.digs_add("Later")
    assert services.digs_prepare(queued_only=True)["status"] == "blocked"
    assert source.calls == ["Blocked"]
    with services.db.read() as conn:
        assert services.db.settings.get(conn, "backoff:test") is None
    services.digs_add("Later", refresh=True)
    result = services.digs_prepare(queued_only=True)
    assert result["status"] == "done"
    assert selector(result["dig"], "Later")["status"] == "ready"
    assert source.calls == ["Blocked", "Later"]
    source.results.pop("Blocked")
    services.digs_prepare(refresh=True)
    assert source.calls == ["Blocked", "Later", "Blocked", "Later"]


@pytest.mark.parametrize("status", ["blocked", "failed"])
def test_ordinary_preparation_preserves_failed_drafts_until_explicit_retry(prepared, status):
    services, source = prepared
    source.results["Retry later"] = (
        SearchResult(blocked=True, reason="Challenge")
        if status == "blocked"
        else RuntimeError("Search timed out")
    )
    services.digs_add("Retry later")
    services.digs_prepare(queued_only=True)
    before = selector(services.digs_show(), "Retry later")
    assert before["status"] == status
    Runner(services)
    for _ in range(3):
        state = services.digs_prepare()["dig"]
        assert selector(state, "Retry later") == before
    assert source.calls == ["Retry later"]

    source.results.pop("Retry later")
    services.digs_add("Retry later", refresh=True)
    result = services.digs_prepare(queued_only=True)
    assert selector(result["dig"], "Retry later")["status"] == "ready"
    assert source.calls == ["Retry later", "Retry later"]


def test_preparation_ignores_existing_source_backoff(prepared):
    services, source = prepared
    own(services.db, "Automatic - Owned")
    with services.db.connect() as conn:
        services.db.settings.put(
            conn, "backoff:test", (datetime.now(UTC) + timedelta(days=1)).isoformat()
        )
    services.digs_add("Manual")
    with services.db.connect() as conn:
        conn.execute(
            "UPDATE dig_selectors SET status='blocked', error=?",
            ("Searching is paused until 2099-10-23T00:00:00+00:00",),
        )
    result = services.digs_prepare(refresh=True)
    assert result["status"] == "done"
    assert selector(result["dig"], "Manual")["error"] is None
    with services.db.connect() as conn:
        conn.execute("DELETE FROM dig_drafts")
    result = services.digs_prepare()
    assert result["status"] == "done"
    assert source.calls == ["Manual", "Automatic"]
    assert "blocked_until" not in result["dig"]


def test_pause_removal_migration_releases_saved_timer_errors(prepared):
    services, _ = prepared
    # Start from an actual old schema; changing only user_version leaves newer tables behind.
    services.db = Database(services.db.path.with_name("schema-25.db"))
    with services.db.connect() as conn:
        for number, script in enumerate(MIGRATIONS[:25], 1):
            conn.executescript(f"{script}\nPRAGMA user_version={number};")
        conn.execute(
            "INSERT INTO dig_drafts(source,created_at) VALUES ('test', ?)",
            (datetime.now(UTC).isoformat(),),
        )
        for position, (name, error) in enumerate(
            (
                ("Paused", "Searching is paused until 2099-10-23T00:00:00+00:00"),
                ("Challenge", "Source challenge"),
            )
        ):
            pid = services.db.people.get_or_create(conn, name)
            conn.execute(
                "INSERT INTO dig_selectors(source, person_id, position, manual, status, error) "
                "VALUES ('test', ?, ?, 1, 'blocked', ?)",
                (pid, position, error),
            )
        services.db.settings.put(conn, "backoff:test", "2099-10-23T00:00:00+00:00")
    services.db.migrate()
    state = services.digs_show()
    assert selector(state, "Paused")["status"] == "queued"
    assert selector(state, "Paused")["error"] is None
    assert selector(state, "Challenge")["error"] == "Source challenge"
    with services.db.read() as conn:
        assert services.db.settings.get(conn, "backoff:test") is None
    services.db.migrate()
    assert services.digs_show() == state


def test_exclusion_during_background_search_cannot_be_resurrected(prepared):
    services, source = prepared
    runner = Runner(services)
    source.hold = True
    state = services.digs_add("Slow")
    pid = selector(state, "Slow")["person_id"]
    runner.wake_digs()
    assert source.started.wait(3)
    services.digs_add("Slow")
    services.digs_review(pid, "down")
    source.release.set()
    deadline = time.monotonic() + 5
    while runner._dig_thread is not None and time.monotonic() < deadline:
        time.sleep(0.01)
    state = services.digs_show()
    assert source.calls == ["Slow"]
    assert selector(state, "Slow")["status"] == "ready"
    assert not selector(state, "Slow")["included"]
    services.digs_review(pid, "clear")
    assert services.digs_show()["can_start"]


def test_manual_add_is_prepared_before_the_remaining_automatic_backlog(prepared):
    services, source = prepared
    own(services.db, "A - Owned", "B - Owned", "C - Owned")
    services.config.fetch.max_search_targets = 2
    runner = Runner(services)
    source.hold = True
    services.digs_prepare(enqueue_only=True)
    runner.wake_digs()
    assert source.started.wait(3)
    services.digs_add("Manual")
    source.release.set()
    deadline = time.monotonic() + 5
    while runner._dig_thread is not None and time.monotonic() < deadline:
        time.sleep(0.01)
    assert source.calls == ["A", "Manual", "B"]


def test_skipped_sets_stay_cached_and_shared_sets_import_once(prepared):
    services, source = prepared
    shared = tracklist("https://test/shared", ["A", "B"], ["Producer - Shared"], source="test")
    source.results.update(A=[shared], B=[shared])
    services.digs_add("A")
    services.digs_add("B")
    services.digs_prepare(queued_only=True)
    state = services.digs_show()
    assert state["set_count"] == 1 and state["selector_count"] == 2
    services.digs_add("Skipped")
    services.digs_prepare(queued_only=True)
    services.digs_review(selector(services.digs_show(), "Skipped")["person_id"], "dismiss")
    result = services.digs_start()
    assert result["tracklists"]["tracklists"] == 1
    receipts = result["tracklists"]["sources"]["test"]["searched"]
    assert len(receipts) == 2 and all(len(r["sets"]) == 1 for r in receipts)
    with services.db.read() as conn:
        assert "https://test/Skipped" in storage.sets(conn, "test")
    services.digs_add("Skipped")
    assert services.digs_show()["can_start"]


def test_failed_assessment_can_retry_imported_dig_without_refetch(prepared, monkeypatch):
    from crate_digger.ranking import refresh

    services, source = prepared
    services.digs_add("Manual")
    services.digs_prepare(queued_only=True)

    original = refresh.select

    def fail(*args, **kwargs):
        raise RuntimeError("Assessment failed")

    monkeypatch.setattr(refresh, "select", fail)
    with pytest.raises(RuntimeError):
        services.digs_start()
    assert services.digs_show()["imported"] and services.digs_show()["can_start"]
    monkeypatch.setattr(refresh, "select", original)
    services.digs_start()
    assert source.calls == ["Manual"]
    with services.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tracklists").fetchone()[0] == 1


def test_missing_assessments_finish_import_and_release_selectors_for_next_dig(
    prepared, monkeypatch
):
    from conftest import FakeApi, judge

    services, source = prepared
    api = FakeApi(refuse=True)
    services.settings_set("judge_enabled", True)
    monkeypatch.setattr(services, "judge", lambda **kwargs: judge(services.db, api, **kwargs))
    monkeypatch.setattr(services, "queue_list", Services.queue_list.__get__(services))
    services.digs_add("Manual")
    services.digs_prepare(queued_only=True)
    result = services.digs_start()
    assert result["status"] == "partial"
    assert result["queue"]["assessment"]["withheld"] == 1
    assert not services.digs_show()["imported"]
    assert services.digs_show()["selectors"] == []
    with services.db.read() as conn:
        assert conn.execute("SELECT recommendations FROM person_searches").fetchone()[0] == "[]"
    assert services.people_history()["items"] == []
    services.digs_add("Next selector")
    pid = selector(services.digs_show(), "Next selector")["person_id"]
    services.digs_review(pid, "dismiss")
    assert services.assessments_retry()["status"] == "failed"
    api.refuse = False
    assert services.assessments_retry()["status"] == "done"
    assert source.calls == ["Manual"]


def test_api_read_is_cache_only_and_add_returns_pending_card(prepared):
    services, source = prepared
    source.hold = True
    with TestClient(create_app(services, token="test")) as client:
        headers = {"Authorization": "Bearer test"}
        assert client.get("/api/digs").status_code == 401
        assert client.get("/api/digs", headers=headers).json()["selectors"] == []
        assert source.calls == []
        response = client.post("/api/digs/selectors", headers=headers, json={"name": "Manual"})
        assert response.status_code == 202
        assert selector(response.json(), "Manual")["status"] == "queued"
        assert source.started.wait(3)
        assert (
            client.delete(
                f"/api/digs/selectors/{selector(response.json(), 'Manual')['person_id']}",
                headers=headers,
            ).status_code
            == 200
        )
        source.release.set()
        deadline = time.monotonic() + 5
        while (
            client.get("/api/digs", headers=headers).json()["selectors"][0]["status"] == "preparing"
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)


def test_assessment_retry_preserves_taste_and_valid_cached_answers(prepared, monkeypatch):
    from conftest import FakeApi, add_set, enable, judge

    services, source = prepared
    enable(services.db)
    add_set(services.db, "https://test/previous", ["Selector"], ["New - One", "New - Two"])
    api = FakeApi()
    monkeypatch.setattr(services, "judge", lambda **kwargs: judge(services.db, api, **kwargs))
    monkeypatch.setattr(services, "queue_list", Services.queue_list.__get__(services))
    ranker = services.ranker(services.judge())
    candidates = sorted(ranker.corpus.candidates())
    ranker.judgements(candidates)
    api.requests.clear()
    with services.db.connect() as conn:
        keys = {
            r["track_id"]: r["input_hash"] for r in conn.execute("SELECT * FROM track_assessments")
        }
        conn.execute("UPDATE judgements SET value=NULL WHERE input_hash=?", (keys[candidates[1]],))
        valid_before = tuple(
            conn.execute(
                "SELECT * FROM judgements WHERE input_hash=?", (keys[candidates[0]],)
            ).fetchone()
        )
        services.db.settings.put(conn, "assessment_refresh_retry", [candidates[1]])
        before = [tuple(r) for r in conn.execute("SELECT * FROM taste_reviews")]

    def forbidden(**kwargs):
        raise AssertionError("Retry must not refresh taste, retrain, or sync collections")

    monkeypatch.setattr(services, "model_train", forbidden)
    monkeypatch.setattr(services, "collection_sync", forbidden)
    result = services.assessments_retry()
    assert result["status"] == "done"
    assert len(api.requests) == 1
    assert source.calls == []
    with services.db.read() as conn:
        assert [tuple(r) for r in conn.execute("SELECT * FROM taste_reviews")] == before
        assert (
            tuple(
                conn.execute(
                    "SELECT * FROM judgements WHERE input_hash=?", (keys[candidates[0]],)
                ).fetchone()
            )
            == valid_before
        )


def test_completion_recommendations_are_top_ten_from_imported_sets_only(prepared, monkeypatch):
    from conftest import add_set

    services, source = prepared
    services.settings_set("judge_enabled", False)
    add_set(
        services.db,
        "https://test/older",
        ["Old selector"],
        ["Producer - Older track", *[f"Producer - Older {i}" for i in range(1000)]],
    )
    source.results["Selector"] = [
        tracklist(
            "https://test/new",
            ["Selector"],
            [f"Producer - New {i}" for i in range(12)],
            source="test",
        )
    ]
    services.digs_add("Selector")
    services.digs_prepare(queued_only=True)

    def queue(**kwargs):
        with services.db.read() as conn:
            rows = [
                dict(row) | {"track_id": row["id"]}
                for row in conn.execute("SELECT id, title, artist FROM tracks ORDER BY id")
            ]
        return {"items": rows, "total": len(rows)}

    monkeypatch.setattr(services, "queue_list", queue)
    lookups = []
    rechecks = []

    def capture(service, ids, *args, **kwargs):
        lookups.append(list(ids))
        rechecks.append(kwargs["recheck_track_ids"])
        return {}

    monkeypatch.setattr(
        "crate_digger.app.services.artwork.optional",
        capture,
    )
    result = services.digs_start()
    assert len(result["recommendations"]) == 10
    assert [row["title"] for row in result["recommendations"]] == [f"New {i}" for i in range(10)]
    assert all("links" in row for row in result["recommendations"])
    assert result["queue"]["items"][0]["title"] == "Older track"

    assert len(lookups) == 1 and len(lookups[0]) == 12
    assert result["queue"]["items"][0]["track_id"] not in lookups[0]
    assert rechecks == [[item["track_id"] for item in result["queue"]["items"][:1000]]]
    assert len(rechecks[0]) == 1000
    assert not set(lookups[0]) & set(rechecks[0])


def test_successful_dig_prepares_next_sets_and_portrait_after_completion(prepared, monkeypatch):
    from crate_digger.providers.provider import (
        ArtworkProvider,
        PersonArtwork,
        Provider,
        ProviderConfig,
    )

    services, source = prepared
    own(services.db, "Next - Owned")
    services.settings_set("judge_enabled", False)
    services.digs_add("Finished")
    services.digs_prepare(queued_only=True)
    started, release = threading.Event(), threading.Event()
    calls = []

    class Images(Provider, ArtworkProvider):
        name, label = "images", "Images"
        config_model = ProviderConfig

        def person_artwork(self, name, budget):
            budget.take()
            calls.append(name)
            started.set()
            assert release.wait(5)
            return PersonArtwork(name, name, "https://resources.tidal.com/next.jpg")

    monkeypatch.setattr(services, "providers", lambda *args: [Images(ProviderConfig())])
    runner = Runner(services)
    completed = runner.run("digs-start", {})
    try:
        assert started.wait(5)
        assert completed["status"] == runner.show(completed["id"])["status"] == "done"
        next_person = selector(services.digs_show(), "Next")
        assert next_person["status"] == "ready" and next_person["sets"]
        assert services.digs_show()["can_start"]
        with services.db.read() as conn:
            assert conn.execute("SELECT COUNT(*) FROM tracks WHERE title='Next'").fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(*) FROM judgements").fetchone()[0] == 0
    finally:
        release.set()
        worker = runner._dig_thread
        if worker:
            worker.join(5)
            assert not worker.is_alive()
    assert calls == ["Next"]
    assert source.calls == ["Finished", "Next"]
    assert selector(services.digs_show(), "Next")["artwork"][0]["url"].endswith("next.jpg")
    with services.db.read() as conn:
        assert [
            tuple(row) for row in conn.execute("SELECT kind, status FROM runs ORDER BY id")
        ] == [
            ("digs-start", "done"),
            ("digs-prepare", "done"),
            ("digs-prepare", "done"),
        ]


def test_ready_next_batch_reuses_sets_and_photo_cache(prepared, monkeypatch):
    from crate_digger.app import prepared_digs
    from crate_digger.providers.provider import (
        ArtworkProvider,
        PersonArtwork,
        Provider,
        ProviderConfig,
    )

    services, source = prepared
    services.digs_add("Cached")
    services.digs_prepare(queued_only=True)
    calls = []

    class Images(Provider, ArtworkProvider):
        name, label = "images", "Images"
        config_model = ProviderConfig

        def person_artwork(self, name, budget):
            budget.take()
            calls.append(name)
            return PersonArtwork(name, name, "https://resources.tidal.com/cached.jpg")

    monkeypatch.setattr(services, "providers", lambda *args: [Images(ProviderConfig())])
    monkeypatch.setattr(
        services, "judge", lambda **kwargs: pytest.fail("Preparation must not judge")
    )
    prepared_digs.prepare_next(services, "test")
    assert selector(services.digs_show(), "Cached")["status"] == "queued"
    services.digs_prepare(queued_only=True)
    services.digs_prepare(queued_only=True)
    assert source.calls == ["Cached"] and calls == ["Cached"]
    assert selector(services.digs_show(), "Cached")["status"] == "ready"


def test_next_batch_queue_failure_does_not_fail_completed_dig(prepared, monkeypatch):
    services, source = prepared
    services.digs_add("Finished")
    services.digs_prepare(queued_only=True)

    def fail(*args):
        raise RuntimeError("Next batch could not be planned")

    monkeypatch.setattr("crate_digger.app.prepared_digs.prepare_next", fail)
    result = Runner(services).run("digs-start", {})
    assert result["status"] == "done"
    assert result["result"]["next_dig"]["status"] == "failed"
    assert any(event["event"] == "dig_prefetch_failed" for event in result["events"])
    assert source.calls == ["Finished"]


@pytest.mark.parametrize(
    "failure", [None, RuntimeError("Search failed"), SourceBlocked("Challenge")]
)
@pytest.mark.parametrize("finish_source_first", [False, True])
def test_next_batch_caches_during_assessment_without_delaying_completion(
    prepared, monkeypatch, failure, finish_source_first
):
    services, source = prepared
    own(services.db, "Next - Owned")
    services.digs_add("Current")
    services.digs_prepare(queued_only=True)
    source.hold = True
    if failure:
        source.results["Next"] = failure
    assessment_started, finish_assessment = threading.Event(), threading.Event()

    def assess(result, fetched, progress, **kwargs):
        assessment_started.set()
        assert source.started.wait(5)
        assert finish_assessment.wait(5)
        result["queue"] = {"items": [], "total": 0}

    monkeypatch.setattr(services, "_refresh_recommendations", assess)
    runner = Runner(services)
    # The foreground run publishes "done" before it starts the final drain.
    # Observing the thread handle can race both its creation and its start.
    drained = threading.Event()
    drain = runner._drain_digs

    def drain_remaining():
        drain()
        drained.set()

    monkeypatch.setattr(runner, "_drain_digs", drain_remaining)
    run = runner.submit("digs-start", {})
    try:
        assert assessment_started.wait(5)
        assert source.started.wait(5)
        assert runner.current == run["id"]
        assert runner.show(run["id"])["status"] == "running"
        if finish_source_first:
            source.release.set()
            runner._dig_prefetch.join(5)
            assert not runner._dig_prefetch.is_alive()
            # Preparing the next batch must not replace the frozen current selection.
            assert services.digs_show()["set_count"] == 1
        finish_assessment.set()
        deadline = time.monotonic() + 5
        while runner.show(run["id"])["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.01)
        assert runner.show(run["id"])["status"] == "done"
        assert source.release.is_set() == finish_source_first
        with services.db.read() as conn:
            assert conn.execute("SELECT COUNT(*) FROM tracks WHERE title='Next'").fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(*) FROM judgements").fetchone()[0] == 0
    finally:
        finish_assessment.set()
        source.release.set()
        assert drained.wait(5)
    assert source.calls == ["Current", "Next"]
    state = services.digs_show()
    assert selector(state, "Next")["status"] == (
        "blocked" if isinstance(failure, SourceBlocked) else "failed" if failure else "ready"
    )
    if not failure:
        services.digs_prepare(queued_only=True)
        assert source.calls == ["Current", "Next"]


def test_assessment_retry_preserves_imported_selection_and_prefetched_sets(prepared, monkeypatch):
    services, source = prepared
    own(services.db, "Next - Owned")
    services.settings_set("judge_enabled", False)
    services.digs_add("Current")
    services.digs_prepare(queued_only=True)
    runner = Runner(services)
    refresh = services._refresh_recommendations

    def fail_assessment(*args, **kwargs):
        runner._dig_prefetch.join(5)
        assert not runner._dig_prefetch.is_alive()
        raise RuntimeError("Assessment unavailable")

    monkeypatch.setattr(services, "_refresh_recommendations", fail_assessment)
    failed = runner.run("digs-start", {})
    assert failed["status"] == "failed"
    assert services.digs_show()["imported"]
    assert services.digs_show()["set_count"] == 1
    assert selector(services.digs_show(), "Next")["status"] == "ready"
    monkeypatch.setattr(services, "_refresh_recommendations", refresh)
    completed = runner.run("digs-start", {})
    if runner._dig_thread:
        runner._dig_thread.join(5)
    assert completed["status"] == "done"
    assert source.calls == ["Current", "Next"]
    assert selector(services.digs_show(), "Next")["sets"]
    with services.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tracks WHERE title='Next'").fetchone()[0] == 0


def test_shared_imported_set_does_not_fill_next_batch_slots(prepared):
    from crate_digger.app import prepared_digs

    services, source = prepared
    services.config.fetch.max_search_targets = 1
    own(services.db, "Next - Owned", "Shared - Owned")
    services.digs_add("Current")
    services.digs_prepare(queued_only=True)
    prepared_digs.reserve_start(services)
    # An earlier preparation request can finish after the visible selection freezes.
    # Its shared set is imported by Current and cannot count towards the next batch.
    with services.db.connect() as conn:
        pid = services.db.people.get_or_create(conn, "Shared")
        current = services.db.people.get_or_create(conn, "Current")
        prepared_digs._insert(services, conn, source, pid)
        conn.execute(
            "INSERT INTO dig_search_cache SELECT source, ?, checked_at, outcome, urls, "
            "config_hash, search_id FROM dig_search_cache WHERE source=? AND person_id=?",
            (pid, source.name, current),
        )
        conn.execute("UPDATE dig_selectors SET status='ready' WHERE person_id=?", (pid,))
    prepared_digs.consume(services, source.name)
    result = prepared_digs.cache_next(services, source.name)
    assert result["status"] == "done"
    assert source.calls == ["Current", "Next"]
    assert selector(services.digs_show(), "Next")["status"] == "ready"


@pytest.mark.parametrize("preference", [None, "favourite"])
def test_empty_manual_removal_keeps_selector_preference_and_cooldown(prepared, preference):
    services, source = prepared
    source.results["Manual empty"] = []
    services.digs_add("Manual empty")
    services.digs_prepare(queued_only=True)
    if preference:
        services.prefs_set("Manual empty", "dj", preference)
    before = services.prefs_list("dj")
    headers = {"Authorization": "Bearer test"}
    with TestClient(create_app(services, token="test")) as client:
        url = "/api/digs?source=test"
        initial = client.get(url, headers=headers).json()
        person = selector(initial, "Manual empty")
        assert person["status"] == "empty"
        response = client.delete(
            f"/api/digs/selectors/{person['person_id']}?source=test", headers=headers
        )
        assert response.status_code == 200
        saved = selector(client.get(url, headers=headers).json(), "Manual empty")
        assert saved["removed"] and not saved["included"] and saved["verdict"] is None
    assert services.prefs_list("dj") == before
    with services.db.read() as conn:
        assert not conn.execute("SELECT 1 FROM selector_cooldowns").fetchone()
    assert source.calls == ["Manual empty"]
