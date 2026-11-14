"""Person affinity aggregates and controls; mock transport only."""

import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from auth_helpers import create_owner_app as create_app
from conftest import FakeApi, add_set, judge, legacy_track, track_id
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.collection.source import CollectionRead, CollectionSource, LibraryConfig
from crate_digger.collection.sync import sync
from crate_digger.interfaces.cli.commands import app
from crate_digger.models.owned import OwnedTrack
from crate_digger.ranking import artists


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
    first.ask(None, "same", [ACTIVITY_FIT])
    second.ask(None, "another", [ACTIVITY_FIT])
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
    third.ask(None, "long", [ACTIVITY_FIT])
    assert third.spend()["usd_exact"] == pytest.approx(2 * expected)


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
