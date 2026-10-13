from __future__ import annotations

import math
from datetime import date

import pytest
from conftest import FakeApi, add_set, enable, judge, own, review, track_id

from crate_digger.cards import evidence_card
from crate_digger.corpus import set_date
from crate_digger.db import Database
from crate_digger.db.sets import ScrapedSet, SetTrack
from crate_digger.db.traits import Trait
from crate_digger.ranking import Ranker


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
    assert Ranker(db).explain(track_id(db, "Pat - Banger"))["excluded"] == "producer blocked: Pat"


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
        db.people.set_pref(conn, "Sam", "dj", "favourite")
        db.settings.put(conn, "model", {"weights": {"popularity": -2.0}, "version": 1})

    ranker = Ranker(db)
    banger = ranker.explain(track_id(db, "Pat - Banger"))
    third = ranker.explain(track_id(db, "Third - Track"))

    assert ranker.corpus.features(track_id(db, "Third - Track"))["popularity"] == pytest.approx(
        math.log(2)
    )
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
        sets = 1 if index < 6 else 6
        for copy in range(sets):
            add_set(
                db,
                f"https://example.test/{index}/{copy}",
                [f"DJ {copy}"],
                [f"Artist {index} - Track"],
            )
    for index in range(12):
        popular = index >= 6
        review(db, f"Artist {index} - Track", "up" if popular == liked_popular else "down")

    model = Ranker(db).train()

    assert model["status"] == "trained"
    assert (model["weights"]["popularity"] > 0) is liked_popular
    assert model["popularity_direction"] == ("positive" if liked_popular else "negative")


def test_explain_contributions_sum_to_the_score(db: Database) -> None:
    seed_people(db)
    enable(db)
    with db.connect() as conn:
        db.people.set_pref(conn, "Other", "producer", "favourite")
        db.traits.save(conn, Trait(name="vocal", question="Does it have vocals?", weight=0.5))
    review(db, "Third - Track", "up")
    review(db, "Pat - Banger", "down")
    ranker = Ranker(db, judge(db, FakeApi(fit=3.0)))

    for track in ranker.corpus.tracks:
        explained = ranker.explain(track)
        assert sum(explained["contributions"].values()) == pytest.approx(
            explained["score"], abs=1e-9
        )
    other = ranker.explain(track_id(db, "Other - Track"))
    assert other["contributions"]["producer_preferences"] == 1.0
    assert other["contributions"]["trait:vocal"] == pytest.approx(0.5 * 2.0 * 0.8)
    assert "Owned - Tune" in other["facts"]["co_played_owned"]


def test_intent_rescoring_saves_nothing(db: Database) -> None:
    seed_people(db)
    enable(db)
    ranker = Ranker(db, judge(db, FakeApi(fit=4.0), persist=False))

    result = ranker.queue(intent="sunset set, deeper")

    assert any("nothing saved" in note for note in result["notes"])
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


def test_sets_missing_owned_tracks_leave_co_occurrence_unknown(db: Database) -> None:
    own(db, "Owned - Tune")
    with db.connect() as conn:
        db.sets.save(
            conn,
            ScrapedSet(
                source="1001tracklists",
                url="https://example.test/v1",
                title="DJ @ Club",
                tracks=[SetTrack("New", "Tune"), SetTrack("Owned", "Tune")],
                complete=False,
            ),
        )
        known = db.sets.known_urls(conn, "1001tracklists")
    ranker = Ranker(db)
    new = track_id(db, "New - Tune")

    assert ranker.corpus.features(new)["cooccurrence"] is None
    assert "unknown" in evidence_card(ranker.corpus, new)
    assert known == set()


def test_v1_reviews_do_not_train_weights(db: Database) -> None:
    for index in range(8):
        add_set(db, f"https://example.test/{index}", ["DJ"], [f"Artist {index} - Track"])
        with db.connect() as conn:
            verdict = "up" if index < 4 else "down"
            db.reviews.set(conn, track_id(db, f"Artist {index} - Track"), verdict, source="v1")

    model = Ranker(db).train()

    assert model["status"] == "neutral" and model["labels"] == {"up": 0, "down": 0, "dismiss": 0}
    assert len(Ranker(db).labelled()) == 8


def test_freshness_halves_every_half_life_and_follows_the_latest_set(db: Database) -> None:
    add_set(db, "https://example.test/new", ["DJ"], ["Fresh - Track"], "DJ @ Club 2026-10-03")
    add_set(db, "https://example.test/old", ["DJ"], ["Old - Track"], "DJ @ Club 2026-07-05")
    add_set(db, "https://example.test/undated", ["DJ"], ["Undated - Track"], "Radio Show")
    today = date(2026, 10, 3)

    ranker = Ranker(db, today=today)
    fresh = ranker.explain(track_id(db, "Fresh - Track"))["contributions"]
    old = ranker.explain(track_id(db, "Old - Track"))["contributions"]
    undated = ranker.explain(track_id(db, "Undated - Track"))["contributions"]

    assert fresh["freshness"] == 1.0
    assert old["freshness"] == pytest.approx(0.5)
    assert "freshness" not in undated

    add_set(db, "https://example.test/replay", ["DJ"], ["Old - Track"], "DJ @ Club 2026-10-03")
    assert (
        Ranker(db, today=today).explain(track_id(db, "Old - Track"))["contributions"]["freshness"]
        == 1.0
    )
    assert set_date("2026-09-01", "DJ @ Club 2026-01-01") == date(2026, 9, 1)
