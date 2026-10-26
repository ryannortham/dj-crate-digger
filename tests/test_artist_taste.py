"""Mechanical artist-mode contracts; mock transport only, no quality claims."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import httpx
import pytest
from conftest import FakeApi, add_set, judge, legacy_track, track_id
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.collection.source import CollectionRead, CollectionSource, LibraryConfig
from crate_digger.collection.sync import sync
from crate_digger.db import Database
from crate_digger.db.migrations import MIGRATIONS
from crate_digger.db.settings import TasteSettings
from crate_digger.interfaces.api.app import create_app
from crate_digger.interfaces.cli.commands import app
from crate_digger.judging.inputs import StructuredInput
from crate_digger.models.owned import OwnedTrack
from crate_digger.ranking import artists
from crate_digger.ranking.requests import fit_requests
from crate_digger.ranking.scorer import model_semantics


class Collection(CollectionSource):
    name = "rekordbox"
    label = "Fixture"

    def __init__(self, tracks):
        self.tracks = tracks

    def read(self):
        return CollectionRead(self.tracks, "isolated copy")


def collect(db, tracks):
    sync(db, LibraryConfig(), [Collection(tracks)], ["rekordbox"])


def freeze(db):
    with db.connect() as conn:
        db.reviews.refresh_taste(conn)
        return artists.load(conn)


@pytest.fixture
def library(tmp_path, monkeypatch):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    services.settings_set("taste_model", "artist")
    services.settings_set("judge_enabled", True)
    api = FakeApi()
    monkeypatch.setattr(services, "judge", lambda **kwargs: judge(services.db, api, **kwargs))
    add_set(
        services.db,
        "https://fixture.test/one",
        ["Selector", "Maker"],
        ["Maker - Owned", "Maker - Like", "Other - Dislike", "Maker - Candidate"],
    )
    collect(services.db, [OwnedTrack("rekordbox", "Maker", "Owned", play_count=0)])
    with services.db.connect() as conn:
        services.db.reviews.set(conn, track_id(services.db, "Maker - Like"), "up")
        services.db.reviews.set(conn, track_id(services.db, "Other - Dislike"), "down")
        maker = services.db.people.find(conn, "Maker")["id"]
        selector = services.db.people.find(conn, "Selector")["id"]
    freeze(services.db)
    return services, api, maker, selector


def test_frozen_roles_source_counts_and_self_exclusion(library):
    services, _, maker, selector = library
    detail = services.affinities_show(maker)
    assert detail["roles"]["producer"]["value"] == 1 / 3
    # Maker selected another person's dislike; own recordings cannot vote as selection.
    assert detail["roles"]["selector"]["value"] == -1 / 3
    assert services.affinities_show(selector)["roles"]["selector"]["value"] == 0
    assert detail["collection_song_count"] == 1
    assert detail["average_plays_per_song"] == 0
    ranker = services.ranker()
    tid = track_id(services.db, "Maker - Like")
    before = ranker.taste(None)
    excluded = ranker.taste(tid).data["artists"]
    assert excluded["Maker"]["producer"] == 0
    assert excluded["Selector"]["selector"] == -1 / 3
    assert isinstance(before, StructuredInput)
    assert set(before.data) == {"artists"}
    assert set(before.data["artists"]["Maker"]) == {
        "producer",
        "selector",
        "collection_song_count",
        "average_plays_per_song",
    }
    assert "Owned" not in json.dumps(before.data)
    services.tracks_review(tid, "clear")
    assert services.ranker().taste(None) == before
    assert services.ranker().taste(tid).data == {"artists": excluded}
    assert artists.question(ranker.corpus, tid).instructions.endswith("Selectors: Selector")


def test_unknown_zero_copies_collaborators_and_fetched_pollution(db):
    collect(
        db,
        [
            OwnedTrack("rekordbox", "A, B", "Unknown", play_count=None),
            OwnedTrack("rekordbox", "A", "Zero", play_count=0),
            OwnedTrack("rekordbox", "A", "Played", play_count=6),
            OwnedTrack("rekordbox", "Original", "Version (Remixer Remix)", play_count=4),
        ],
    )
    with db.connect() as conn:
        # Merged fetched fields must never fill a missing collection lifetime count.
        tid = track_id(db, "A, B - Unknown")
        db.tracks.upsert(conn, "A, B", "Unknown", play_count=999)
        alias = legacy_track(conn, "A & B", "Unknown (Original Mix)", owned=1)
        db.owned.replace(conn, "other", {alias: {"play_count": 1000}})
    snapshot = freeze(db)
    values = artists.profile(snapshot)["input"]["artists"]
    assert values["A"]["collection_song_count"] == 3
    assert values["A"]["average_plays_per_song"] == 3
    assert values["B"]["average_plays_per_song"] is None
    assert values["B"]["collection_song_count"] == 1
    assert "Original" not in values
    assert values["Remixer"]["collection_song_count"] == 1
    assert snapshot == freeze(db)
    with db.connect() as conn:
        conn.execute("UPDATE owned_copies SET aggregate_play_count=9 WHERE track_id=?", (tid,))
    assert artists.profile(snapshot)["input"]["artists"] == values
    assert artists.profile(freeze(db))["input"]["artists"]["A"]["average_plays_per_song"] == 5


def test_equivalent_votes_conflicts_and_multiple_selectors(db):
    add_set(db, "https://fixture.test/a", ["A", "S", "T"], ["A - Song"])
    tid = track_id(db, "A - Song")
    with db.connect() as conn:
        alias = legacy_track(conn, "A", "Song (Original Mix)")
        db.reviews.set(conn, tid, "up")
        db.reviews.set(conn, alias, "up")
    snapshot = freeze(db)
    values = artists.profile(snapshot)["input"]["artists"]
    assert values["A"]["producer"] == 1 / 3
    assert values["A"]["selector"] == 0
    assert values["S"]["selector"] == values["T"]["selector"] == 1 / 3
    assert artists.profile(snapshot, excluded=[alias])["input"] == {"artists": {}}
    with db.connect() as conn:
        db.reviews.set(conn, alias, "dismiss")
    assert artists.profile(freeze(db))["input"] == {"artists": {}}


def test_exact_inputs_batch_independence_and_invalidation(library):
    services, api, maker, _ = library
    tid = track_id(services.db, "Maker - Candidate")
    ranker = services.ranker(services.judge())
    requests = list(fit_requests(ranker, ranker.corpus.candidates()))
    assert ranker.judgements([tid])[tid]["fit"] == 0.9
    assert len(api.requests) == 1
    request = api.requests[0]
    assert request["input"][0]["content"][1] == {
        "type": "input_json",
        "data": ranker.taste(None).data,
    }
    assert "prompt_cache_options" not in request
    assert "prompt_cache_breakpoint" not in json.dumps(request)
    q = artists.question(ranker.corpus, tid)
    h = ranker.judge.input_hash(q, ranker.taste(None))
    for group, shared, questions in requests:
        if tid in group:
            assert ranker.judge.input_hash(questions[group.index(tid)], shared) == h
    assert (
        ranker.judge.input_hash(replace(q, instructions=q.instructions + "!"), ranker.taste(None))
        != h
    )
    assert ranker.judge.input_hash(q, StructuredInput("changed", ranker.taste(None).data)) != h
    services.queue_list(offline=True)
    services.tracks_show(tid)
    services.affinities_step(maker, "producer", 1)
    assert len(api.requests) == 1
    assert services.queue_list(offline=True)["assessment"]["withheld"] == 1
    assert services.ranker(services.judge(offline=True)).judgements([tid])[tid]["fit"] is None
    services.assessments_retry()
    assert len(api.requests) == 2
    assert services.queue_list(offline=True)["assessment"]["withheld"] == 0
    services.tracks_review(tid, "up")
    services.tracks_review(tid, "clear")
    assert len(api.requests) == 2


def test_batches_assess_every_candidate_without_limits(library):
    services, api, _, _ = library
    add_set(
        services.db, "https://fixture.test/many", ["S"], [f"Unknown - Song {i}" for i in range(405)]
    )
    ranker = services.ranker(services.judge())
    ids = ranker.corpus.candidates()
    answers = ranker.judgements(list(reversed(ids)))
    assert len(answers) == len(ids) == 406
    assert len(api.requests) == 3
    assert sorted(len(r["questions"]) for r in api.requests) == [6, 200, 200]
    assert all(row["fit"] == 0.9 for row in answers.values())
    assert services.ranker(services.judge(offline=True)).judgements(ids) == answers


def test_relative_zero_decimal_boundaries_concurrency_and_idempotency(library):
    services, api, maker, _ = library
    services.affinities_set(maker, "producer", 0)
    assert services.affinities_show(maker)["roles"]["producer"]["adjustment"] == 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: services.affinities_step(maker, "producer", 1), range(12)))
    assert services.affinities_show(maker)["roles"]["producer"]["value"] == 1
    assert services.affinities_step(maker, "producer", -1)["roles"]["producer"]["value"] == 0.9
    services.affinities_set(maker, "producer", -4 / 3)
    services.affinities_step(maker, "producer", -1)
    assert services.affinities_step(maker, "producer", 1)["roles"]["producer"]["value"] == -0.9
    services.affinities_step(maker, "producer", 1, "retry-key")
    assert (
        services.affinities_step(maker, "producer", 1, "retry-key")["roles"]["producer"]["value"]
        == -0.8
    )
    assert services.affinities_show(maker, "retry-key")["applied"]
    with pytest.raises(ValueError, match="another step"):
        services.affinities_step(maker, "selector", 1, "retry-key")
    for invalid in [float("nan"), float("inf"), 2.01, -2.01]:
        with pytest.raises(ValueError):
            services.affinities_set(maker, "selector", invalid)
    freeze(services.db)
    assert services.affinities_show(maker)["roles"]["producer"]["value"] == -0.8
    assert services.affinities_show(maker)["roles"]["selector"]["adjustment"] == 0
    assert api.requests == []


def test_compatibility_blocks_person_offsets_and_settings(library):
    services, _, maker, _ = library
    tid = track_id(services.db, "Maker - Candidate")
    services.prefs_set("Maker", "producer", "less")
    services.prefs_set("Selector", "dj", "favourite")
    services.settings_set("more_of", "Keep my custom direction")
    services.settings_set("notes", "Keep notes")
    ranker = services.ranker()
    before = ranker.taste(None)
    scored = ranker.score(tid, {"fit": 0.8})
    assert scored.values["fit"] == 0.8
    assert all(
        scored.contributions[k] == 0
        for k in ("producer_preferences", "remixer_preferences", "dj_preferences")
    )
    services.settings_set("more_of", "Another direction")
    assert services.ranker().taste(None) == before
    services.prefs_set("Maker", "producer", "block")
    assert services.ranker().score(tid, {"fit": 0.8}).excluded == "producer blocked: Maker"
    services.settings_set("taste_model", "activity")
    assert services.ranker().settings.notes == "Keep notes"
    assert services.prefs_list("dj")[0]["preference"] == "favourite"
    assert model_semantics(TasteSettings(taste_model="artist")) != model_semantics(
        TasteSettings(taste_model="activity")
    )


def test_http_cli_and_mcp_operations(library, monkeypatch):
    from crate_digger.interfaces.cli import commands
    from crate_digger.interfaces.mcp.server import create_mcp

    services, api, maker, _ = library
    with TestClient(create_app(services, "test")) as client:
        headers = {"Authorization": "Bearer test"}
        assert client.get(f"/api/affinities/{maker}").status_code == 401
        response = client.post(
            f"/api/affinities/{maker}/step",
            headers=headers,
            json={"role": "selector", "direction": 1, "operation_id": "http"},
        )
        assert response.status_code == 200
        assert response.json()["applied"]
        response = client.put(
            f"/api/affinities/{maker}", headers=headers, json={"role": "producer", "adjustment": 0}
        )
        assert response.json()["roles"]["producer"]["value"] == 1 / 3
    monkeypatch.setattr(commands, "services", lambda: services)
    runner = CliRunner()
    result = runner.invoke(app, ["affinities", "show", str(maker), "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["roles"]["producer"]["adjustment"] == 0
    result = runner.invoke(app, ["affinities", "step", str(maker), "producer", "1"])
    assert result.exit_code == 0 and "producer: +0.4" in result.stdout
    result = runner.invoke(app, ["affinities", "step", str(maker), "producer", "--", "-1"])
    assert result.exit_code == 0, result.output
    assert services.affinities_show(maker)["roles"]["producer"]["value"] == 1 / 3
    from crate_digger.app.runner import Runner

    server = create_mcp(services, Runner(services))
    import asyncio

    async def exercise_mcp():
        tools = {t.name: t for t in await server.list_tools()}
        assert {"affinities_show", "affinities_set", "affinities_step"} <= set(tools)
        arguments = {
            "person_id": maker,
            "role": "selector",
            "direction": 1,
            "operation_id": "mcp-step",
        }
        result = await server.call_tool("affinities_step", arguments)
        assert not result.is_error
        first = services.affinities_show(maker)["roles"]["selector"]["value"]
        await server.call_tool("affinities_step", arguments)
        assert services.affinities_show(maker)["roles"]["selector"]["value"] == first

    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(asyncio.run, exercise_mcp()).result()

    assert api.requests == []


@pytest.mark.parametrize("previous_version", [27, 28, 29])
def test_migration_preserves_runtime_state(tmp_path, previous_version):
    db = Database(tmp_path / "old.db")
    with db.connect() as conn:
        for migration in MIGRATIONS[:previous_version]:
            conn.executescript(migration)
        conn.execute(f"PRAGMA user_version={previous_version}")
        tid = db.tracks.upsert(conn, "A", "Song")
        db.reviews.set(conn, tid, "up")
        db.people.set_pref(conn, "A", "producer", "less")
        db.settings.set_taste(conn, "notes", "custom")
        if previous_version >= 28:
            pid = db.people.find(conn, "A")["id"]
            conn.execute(
                "INSERT INTO artist_overrides VALUES (?, 'producer', '0.8', 'old')", (pid,)
            )
        before = {
            table: [tuple(r) for r in conn.execute(f"SELECT * FROM {table}")]
            for table in (
                "tracks",
                "reviews",
                "review_history",
                "person_prefs",
                "judgements",
                "settings",
                *(["artist_overrides"] if previous_version >= 28 else []),
            )
        }
    db.migrate()
    db.migrate()
    with db.read() as conn:
        assert all(
            [tuple(r) for r in conn.execute(f"SELECT * FROM {table}")] == values
            for table, values in before.items()
        )
        assert not conn.execute("SELECT * FROM artist_adjustments").fetchall()


@pytest.mark.parametrize("failure", ["refusal", "invalid", "missing", "unavailable"])
def test_failed_structured_answers_are_withheld_and_reads_stay_free(library, failure):
    services, _, _, _ = library
    calls = []

    def respond(request):
        calls.append(request)
        if failure == "unavailable":
            return httpx.Response(401, json={"error": "no key"})
        q = json.loads(request.content)["questions"][0]
        answer = {"name": q["name"], "type": "predicate", "probability": "nan"}
        if failure == "refusal":
            answer = {"name": q["name"], "type": "refusal"}
        return httpx.Response(
            200,
            json={
                "answers": [] if failure == "missing" else [answer],
                "usage": {"input_tokens": 100},
            },
        )

    cached = services.judge()
    cached.backend.transport = httpx.MockTransport(respond)
    result = services.ranker(cached).queue()
    assert result["assessment"]["withheld"] == 1
    assert result["items"] == []
    cached.offline = True
    assert services.ranker(cached).queue()["assessment"]["status"] == "blocked"
    assert len(calls) == 1


def test_cache_portions_and_cost_are_disjoint_and_request_local(db):
    from crate_digger.integrations.openai_decisions.plugin import (
        OpenAIDecisions,
        OpenAIDecisionsConfig,
    )
    from crate_digger.judging.judge import Judge
    from crate_digger.judging.questions import ACTIVITY_FIT

    def respond(request):
        return httpx.Response(
            200,
            json={
                "answers": [{"name": "fit", "type": "predicate", "probability": 0.8}],
                "usage": {
                    "input_tokens": 10000,
                    "input_tokens_details": {
                        "cached_tokens": 2000,
                        "cache_write_tokens": 5000,
                        "cache_write_tokens_details": {
                            "ttl_30m_tokens": 3000,
                            "ttl_12h_tokens": 2000,
                        },
                    },
                },
            },
        )

    backend = OpenAIDecisions(
        OpenAIDecisionsConfig.model_validate({"api_key": {"env": "CRATE_DIGGER_TEST_KEY"}}),
        httpx.MockTransport(respond),
    )
    first, second = Judge(db, backend), Judge(db, backend)
    first.ask(None, StructuredInput("same", {"artists": {}}), [ACTIVITY_FIT])
    second.ask(None, StructuredInput("another", {"artists": {}}), [ACTIVITY_FIT])
    expected = (3000 * 0.1 + 2000 * 0.01 + 3000 * 0.125 + 2000 * 0.25) / 1e6
    for receipt in [first.spend(), second.spend()]:
        assert (
            receipt["input_tokens"]
            == receipt["ordinary_tokens"]
            + receipt["cached_tokens"]
            + receipt["cache_write_30m_tokens"]
            + receipt["cache_write_12h_tokens"]
        )
        assert receipt["usd_exact"] == pytest.approx(expected)
    backend.config.long_context_threshold = 1
    third = Judge(db, backend)
    third.ask(None, StructuredInput("long", {"artists": {}}), [ACTIVITY_FIT])
    assert third.spend()["usd_exact"] == pytest.approx(2 * expected)


def test_incompatible_weights_are_not_reused(library):
    services, _, _, _ = library
    with services.db.connect() as conn:
        services.db.settings.put(
            conn,
            "model",
            {
                "semantics": model_semantics(TasteSettings(taste_model="activity")),
                "bias": 100,
                "weights": {"fit": -20},
                "version": 50,
            },
        )
    ranker = services.ranker()
    assert ranker.model.bias == 0
    assert ranker.model.weights["fit"] == 1
    assert ranker.model.version == 50


def test_duplicate_collection_entries_use_maximum_known_plays(db):
    collect(
        db,
        [
            OwnedTrack("rekordbox", "A", "Song", play_count=9),
            OwnedTrack("rekordbox", "A", "Song", play_count=0),
            OwnedTrack("rekordbox", "A", "Song", play_count=None),
        ],
    )
    values = artists.profile(freeze(db))["input"]["artists"]
    assert values["A"]["collection_song_count"] == 1
    assert values["A"]["average_plays_per_song"] == 9
    with db.read() as conn:
        # Existing collection merging keeps its historical latest-known value.
        assert conn.execute("SELECT play_count FROM owned_copies").fetchone()[0] == 0
        assert conn.execute("SELECT play_count FROM tracks").fetchone()[0] == 0


def test_unfrozen_mode_does_not_buy_incomplete_context(library):
    services, api, maker, _ = library
    with services.db.connect() as conn:
        conn.execute("DELETE FROM settings WHERE key=?", (artists.SNAPSHOT_KEY,))
    services.affinities_set(maker, "producer", 0)
    assert services.queue_list()["assessment"]["status"] == "blocked"
    assert api.requests == []


def test_equivalent_owned_sources_use_maximum_never_sum(db):
    collect(db, [OwnedTrack("rekordbox", "A", "Song", play_count=4)])
    tid = track_id(db, "A - Song")
    with db.connect() as conn:
        alias = legacy_track(conn, "A", "Song (Original Mix)", owned=1)
        db.tracks.observe(conn, alias, "collection:rekordbox", "A", "Song (Original Mix)")
        db.owned.replace(conn, "rekordbox", {tid: {"play_count": 4}, alias: {"play_count": 8}})
    values = artists.profile(freeze(db))["input"]["artists"]
    assert values["A"]["collection_song_count"] == 1
    assert values["A"]["average_plays_per_song"] == 8
    assert artists.profile(freeze(db), excluded=[alias])["input"] == {"artists": {}}


def test_affinity_adjustments_do_not_change_search_selection(library):
    from datetime import UTC, datetime

    from crate_digger.discovery.search_plan import plan_searches
    from crate_digger.discovery.source import FetchConfig

    services, api, maker, selector = library

    def plan():
        with services.db.read() as conn:
            return plan_searches(
                conn,
                FetchConfig(),
                services.db.settings.taste(conn),
                10,
                "1001tracklists",
                datetime(2026, 10, 25, tzinfo=UTC),
            )

    before = plan()
    services.affinities_set(maker, "producer", -1)
    services.affinities_set(selector, "selector", 1)
    assert plan() == before
    assert api.requests == []
