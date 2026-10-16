from __future__ import annotations

import math
from datetime import date

import pytest
from conftest import FakeApi, add_set, enable, judge, own, review, track_id, tracklist

from crate_digger.db import Database
from crate_digger.db.traits import Trait
from crate_digger.integrations.tracklists_1001.plugin import Tracklists1001
from crate_digger.ranking.cards import evidence_card
from crate_digger.ranking.corpus import tracklist_date
from crate_digger.ranking.scorer import Ranker

SIGNALS = Tracklists1001.signals
POPULARITY = "popularity_1001tracklists"


def plays(db: Database, conn, track: str, value: int) -> None:
    track_id = db.tracks.upsert(conn, *track.split(" - ", 1))
    db.signals.observe(conn, track_id, "1001tracklists", "plays", value)


def seed_people(db: Database) -> None:
    own(db, "Owned - Tune")
    add_set(
        db, "https://example.test/pat", ["Pat"], ["Pat - Banger", "Owned - Tune", "Other - Track"]
    )
    add_set(db, "https://example.test/sam", ["Sam"], ["Pat - Banger", "Third - Track"])


def queue_ids(db: Database, **kwargs) -> list[int]:
    return [item["track_id"] for item in Ranker(db, **kwargs).queue()["items"]]


def test_producer_block_excludes_even_with_high_fit(db: Database) -> None:
    seed_people(db)
    enable(db)
    with db.connect() as conn:
        db.people.set_pref(conn, "Pat", "producer", "block")

    result = Ranker(db, judge(db, FakeApi(fit=4.0))).queue()

    ids = [item["track_id"] for item in result["items"]]
    assert track_id(db, "Pat - Banger") not in ids
    assert result["excluded"] == 1
    assert Ranker(db).breakdown(track_id(db, "Pat - Banger"))["excluded"] == "producer blocked: Pat"


def test_dj_block_leaves_their_productions_eligible(db: Database) -> None:
    seed_people(db)
    with db.connect() as conn:
        db.people.set_pref(conn, "Pat", "dj", "block")

    ranker = Ranker(db)

    assert track_id(db, "Pat - Banger") in queue_ids(db)
    # Pat's own set no longer counts as evidence; Sam's still does.
    assert ranker.corpus.features(track_id(db, "Pat - Banger"))["djs"] == pytest.approx(
        0.6931, abs=1e-3
    )
    # Tracks found only through Pat's sets have no evidence left.
    assert track_id(db, "Other - Track") not in queue_ids(db)


def test_favourite_dj_always_helps_whatever_popularity_learns(db: Database) -> None:
    seed_people(db)
    with db.connect() as conn:
        plays(db, conn, "Third - Track", 1)
        db.people.set_pref(conn, "Sam", "dj", "favourite")
        db.settings.put(conn, "model", {"weights": {POPULARITY: -2.0}, "version": 1})

    ranker = Ranker(db, signals=SIGNALS)
    banger = ranker.breakdown(track_id(db, "Pat - Banger"))
    third = ranker.breakdown(track_id(db, "Third - Track"))

    assert third["contributions"][POPULARITY] == pytest.approx(-2.0 * math.log(2), abs=1e-4)
    assert third["contributions"]["dj_preferences"] == 0.25
    assert banger["contributions"]["dj_preferences"] == 0.25


def test_neutral_ordering_is_deterministic_with_labelled_exploration(db: Database) -> None:
    for index in range(40):
        add_set(
            db, f"https://example.test/{index}", [f"DJ {index % 7}"], [f"Artist {index} - Track"]
        )
    with db.connect() as conn:
        db.settings.set_taste(conn, "queue_size", 10)
        db.settings.set_taste(conn, "exploration_share", 0.2)

    first = Ranker(db).queue()
    second = Ranker(db).queue()

    assert [i["track_id"] for i in first["items"]] == [i["track_id"] for i in second["items"]]
    assert len(first["items"]) == 10
    assert [i["exploration"] for i in first["items"]] == [False] * 8 + [True] * 2
    assert [i["track_id"] for i in first["items"][:8]] == sorted(
        i["track_id"] for i in first["items"][:8]
    )


@pytest.mark.parametrize("liked_popular", [False, True])
def test_learned_popularity_follows_reviews(db: Database, liked_popular: bool) -> None:
    for index in range(12):
        add_set(db, f"https://example.test/{index}", ["DJ"], [f"Artist {index} - Track"])
        with db.connect() as conn:
            plays(db, conn, f"Artist {index} - Track", 5 if index < 6 else 500)
    for index in range(12):
        popular = index >= 6
        review(db, f"Artist {index} - Track", "up" if popular == liked_popular else "down")

    model = Ranker(db, signals=SIGNALS).train()

    assert model["status"] == "trained"
    assert (model["weights"][POPULARITY] > 0) is liked_popular
    assert model["popularity"] == {POPULARITY: "positive" if liked_popular else "negative"}


def test_breakdown_contributions_sum_to_the_score(db: Database) -> None:
    seed_people(db)
    enable(db)
    with db.connect() as conn:
        db.people.set_pref(conn, "Other", "producer", "favourite")
        db.traits.save(conn, Trait(name="vocal", question="Does it have vocals?", weight=0.5))
    review(db, "Third - Track", "up")
    review(db, "Pat - Banger", "down")
    ranker = Ranker(db, judge(db, FakeApi(fit=3.0)))

    for track in ranker.corpus.tracks:
        breakdown = ranker.breakdown(track)
        assert sum(breakdown["contributions"].values()) == pytest.approx(
            breakdown["score"], abs=1e-9
        )
    other = ranker.breakdown(track_id(db, "Other - Track"))
    assert other["contributions"]["producer_preferences"] == 1.0
    assert other["contributions"]["trait:vocal"] == pytest.approx(0.5 * 2.0 * 0.8)
    assert "Owned - Tune" in other["facts"]["co_played_owned"]


def test_intent_rescoring_saves_nothing(db: Database) -> None:
    seed_people(db)
    enable(db)
    ranker = Ranker(db, judge(db, FakeApi(fit=4.0), persist=False))

    result = ranker.queue(intent="sunset set, deeper")

    assert any("no crate saved" in note for note in result["notes"])
    assert all(item["contributions"].get("intent") == 2.0 for item in result["items"])
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM judgements").fetchone()[0] == 0


def test_a_multi_dj_set_counts_as_one_line_up(db: Database) -> None:
    add_set(db, "https://example.test/radio", ["A", "B", "C", "D"], ["Radio - Track"])
    add_set(db, "https://example.test/a", ["A"], ["Solo - Track"])
    add_set(db, "https://example.test/e", ["E"], ["Solo - Track"])

    corpus = Ranker(db).corpus

    assert corpus.features(track_id(db, "Radio - Track"))["djs"] == pytest.approx(math.log(2))
    assert corpus.features(track_id(db, "Solo - Track"))["djs"] == pytest.approx(math.log(3))


def test_every_candidate_is_judged_and_fit_counts_as_log_odds(db: Database) -> None:
    for index in range(200):
        add_set(db, f"https://example.test/{index}", [f"DJ {index}"], [f"Artist {index} - Track"])
    enable(db)
    api = FakeApi(fit=3.0)

    result = Ranker(db, judge(db, api)).queue()

    assert len(api.requests) == 200
    assert result["items"][0]["contributions"]["fit"] == pytest.approx(math.log(3), abs=1e-4)


def test_popularity_comes_from_global_plays_not_fetched_sets(db: Database) -> None:
    seed_people(db)
    with db.connect() as conn:
        plays(db, conn, "Other - Track", 999)
    ranker = Ranker(db, signals=SIGNALS)

    # Pat - Banger is in two fetched sets but no set page reported its plays.
    assert ranker.corpus.features(track_id(db, "Pat - Banger"))[POPULARITY] is None
    assert ranker.corpus.features(track_id(db, "Other - Track"))[POPULARITY] == pytest.approx(
        math.log(1000)
    )
    other = track_id(db, "Other - Track")
    assert "\nPlays across all 1001tracklists sets: 999\n" in evidence_card(ranker.corpus, other)
    assert "\nPlays across all 1001tracklists sets: unknown\n" in evidence_card(
        ranker.corpus, track_id(db, "Pat - Banger")
    )
    assert ranker.breakdown(other)["facts"]["signals"] == [
        {"source": "1001tracklists", "name": "plays", "label": "1001tracklists plays", "value": 999}
    ]


def test_co_occurrence_counts_owned_tracks_in_the_same_sets(db: Database) -> None:
    seed_people(db)
    ranker = Ranker(db)
    banger = track_id(db, "Pat - Banger")

    assert ranker.corpus.features(banger)["cooccurrence"] == pytest.approx(math.log(2))
    assert "same sets: Owned - Tune" in evidence_card(ranker.corpus, banger)
    assert ranker.corpus.features(track_id(db, "Third - Track"))["cooccurrence"] == 0


def test_freshness_halves_every_half_life_and_follows_the_latest_set(db: Database) -> None:
    add_set(db, "https://example.test/new", ["DJ"], ["Fresh - Track"], "DJ @ Club 2026-10-03")
    add_set(db, "https://example.test/old", ["DJ"], ["Old - Track"], "DJ @ Club 2026-07-05")
    add_set(db, "https://example.test/undated", ["DJ"], ["Undated - Track"], "Radio Show")
    today = date(2026, 10, 3)

    ranker = Ranker(db, today=today)
    fresh = ranker.breakdown(track_id(db, "Fresh - Track"))["contributions"]
    old = ranker.breakdown(track_id(db, "Old - Track"))["contributions"]
    undated = ranker.breakdown(track_id(db, "Undated - Track"))["contributions"]

    assert fresh["freshness"] == 1.0
    assert old["freshness"] == pytest.approx(0.5)
    assert "freshness" not in undated

    add_set(db, "https://example.test/replay", ["DJ"], ["Old - Track"], "DJ @ Club 2026-10-03")
    assert (
        Ranker(db, today=today).breakdown(track_id(db, "Old - Track"))["contributions"]["freshness"]
        == 1.0
    )
    assert tracklist_date("2026-09-01") == date(2026, 9, 1) and tracklist_date(None) is None


def test_charts_make_candidates_and_count_apart_from_dj_sets(db: Database) -> None:
    add_set(db, "https://example.test/set", ["DJ"], ["Set - Tune", "Both - Tune"])
    chart = tracklist(
        "https://charts.test/1",
        [],
        ["Chart - Tune", "Both - Tune"],
        title="Tech House Top 100 2026-10-14",
        source="charts",
    )
    chart.kind = "chart"
    with db.connect() as conn:
        db.tracklists.save(conn, chart)
    ranker = Ranker(db, today=date(2026, 10, 14))
    chart_only, both = track_id(db, "Chart - Tune"), track_id(db, "Both - Tune")

    assert chart_only in ranker.corpus.candidates()
    assert ranker.corpus.features(chart_only)["charts"] == pytest.approx(math.log(2))
    assert ranker.corpus.features(chart_only)["djs"] == 0
    facts = ranker.breakdown(chart_only)["facts"]
    assert (facts["sets"], facts["djs"], facts["last_seen"]) == (0, [], "2026-10-14")
    assert facts["charts"] == ["Tech House Top 100 2026-10-14"]
    assert ranker.breakdown(chart_only)["contributions"]["freshness"] == 1.0
    card = evidence_card(ranker.corpus, chart_only)
    assert "\nListed in 1 charts and playlists: Tech House Top 100 2026-10-14\n" in card
    assert "Played in 0 fetched sets by 0 DJs" in card
    assert ranker.breakdown(both)["facts"]["sets"] == 1
    assert "Listed in" not in evidence_card(ranker.corpus, track_id(db, "Set - Tune"))


@pytest.mark.parametrize("failure", ["unavailable", "error", "refusal"])
def test_intent_failures_are_reported_without_claiming_success(db: Database, monkeypatch, failure):
    from crate_digger.judging.backend import JudgeError, JudgeUnavailable

    add_set(db, "https://example.test/intent", ["Selector"], ["Artist - Track"])
    enable(db)
    base = judge(db, FakeApi(), persist=False)
    original = base.backend.ask

    def ask(text, questions):
        if questions[0].name == "intent":
            if failure == "unavailable":
                raise JudgeUnavailable("Intent key rejected")
            if failure == "error":
                raise JudgeError("Intent request failed")
            return {"intent": None}, 20
        return original(text, questions)

    monkeypatch.setattr(base.backend, "ask", ask)
    result = Ranker(db, base).queue(intent="sunset")

    assert result["notes"] == [
        "intent scored 0 of 1 tracks; 1 received no intent answer; no crate saved"
    ]
    assert "intent" not in result["items"][0]["contributions"]
    assert result["spend"]["errors"] == (0 if failure == "refusal" else 1)
    if failure == "unavailable":
        assert result["spend"]["unavailable"] == "Intent key rejected"
        assert result["spend"]["first_error"] == "Intent key rejected"
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM judgements").fetchone()[0] == 0


def test_intent_spend_includes_both_base_and_intent_requests(db: Database) -> None:
    add_set(db, "https://example.test/intent", ["Selector"], ["Artist - Track"])
    enable(db)
    api = FakeApi()
    result = Ranker(db, judge(db, api, persist=False)).queue(intent="sunset")
    assert len(api.requests) == result["spend"]["requests"] == 2
    assert result["spend"]["input_tokens"] == 200
    assert result["notes"] == ["intent scored 1 tracks; no crate saved"]


def test_latest_set_is_chronological_not_most_frequent_event(db: Database) -> None:
    for index in range(2):
        add_set(
            db,
            f"https://example.test/old-{index}",
            ["DJ"],
            ["Artist - Track"],
            "DJ @ Frequent Venue 2026-09-01",
        )
    add_set(
        db, "https://example.test/new", ["DJ"], ["Artist - Track"], "DJ @ Recent Venue 2026-10-15"
    )
    item = Ranker(db).queue()["items"][0]
    assert item["facts"]["events"][0] == "Frequent Venue"
    assert item["facts"]["latest_set"] == "Recent Venue"
