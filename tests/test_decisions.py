from __future__ import annotations

from conftest import FakeApi, add_set, enable, judge, own, review, track_id

from crate_digger.db import Database
from crate_digger.judging.questions import FIT, trait_question
from crate_digger.ranking.cards import taste_card
from crate_digger.ranking.corpus import Corpus
from crate_digger.ranking.scorer import Ranker


def seed(db: Database) -> None:
    own(db, "Owned Artist - Owned Tune")
    add_set(
        db,
        "https://example.test/1",
        ["DJ One"],
        ["Owned Artist - Owned Tune", "New - Tune", "Liked - Tune"],
    )


def test_request_shape_and_score_normalisation(db: Database) -> None:
    api = FakeApi(fit=3.0)
    values, tokens = judge(db, api).client.ask(
        "evidence", [FIT, trait_question("vocal", "Has vocals?")]
    )

    request = api.requests[0]
    assert request["path"] == "/v1/decisions"
    assert api.headers[0]["authorization"] == "Bearer test-key"
    assert request["model"] == "gpt-6-luna" and request["input"] == "evidence"
    assert (
        request["questions"][0]["type"] == "score" and len(request["questions"][0]["levels"]) == 5
    )
    assert request["questions"][1] == {
        "type": "predicate",
        "name": "trait_vocal",
        "instructions": "Has vocals?",
    }
    assert values == {"fit": 0.75, "trait_vocal": 0.9} and tokens == 100


def test_refusals_and_errors_give_null_features(db: Database) -> None:
    refused = judge(db, FakeApi(refuse=True)).ask(None, "text", [FIT])
    failing_api = FakeApi(status=500)
    failing = judge(db, failing_api)
    errors = [failing.ask(None, "other text", [FIT]), failing.ask(None, "other text", [FIT])]

    assert refused == {"fit": None}
    assert errors == [{"fit": None}, {"fit": None}]
    assert len(failing_api.requests) == 2  # errors are not cached
    assert failing.spend()["errors"] == 2


def test_taste_card_leaves_out_the_judged_track(db: Database) -> None:
    seed(db)
    review(db, "Liked - Tune", "up")
    with db.connect() as conn:
        corpus = Corpus(conn, db.settings.taste(conn))
        included = taste_card(conn, corpus)
        excluded = taste_card(conn, corpus, track_id(db, "Liked - Tune"))
    assert "Liked - Tune" in included and "Liked - Tune" not in excluded
    assert "Owned Artist" in excluded


def test_preferences_reach_the_score_only_as_adjustments(db: Database) -> None:
    seed(db)
    with db.connect() as conn:
        db.people.set_pref(conn, "DJ One", "dj", "favourite")
        db.people.set_pref(conn, "New", "producer", "less")
        corpus = Corpus(conn, db.settings.taste(conn))
        card = taste_card(conn, corpus)
    assert "favourite" not in card and "less" not in card


def test_cache_hits_for_identical_input_and_misses_when_the_card_changes(db: Database) -> None:
    seed(db)
    enable(db)
    api = FakeApi()
    new = track_id(db, "New - Tune")

    first = Ranker(db, judge(db, api)).judgements([new])
    Ranker(db, judge(db, api)).judgements([new])
    assert len(api.requests) == 1 and first[new]["fit"] == 0.5

    with db.connect() as conn:
        db.settings.set_taste(conn, "notes", "deeper, darker")
    Ranker(db, judge(db, api)).judgements([new])
    assert len(api.requests) == 2

    offline = judge(db, FakeApi(), offline=True)
    with db.connect() as conn:
        db.settings.set_taste(conn, "notes", "changed again")
    assert Ranker(db, offline).judgements([new])[new] == {"fit": None}


def test_rate_limits_are_retried(db: Database) -> None:
    api = FakeApi(fit=4.0, fail_first=2)

    values = judge(db, api, retries=3).ask(None, "text", [FIT])

    assert values == {"fit": 1.0}
    assert len(api.requests) == 3


def test_decisions_switch_on_when_a_key_is_configured(db: Database, monkeypatch) -> None:
    assert Ranker(db, judge(db, FakeApi())).judge is not None
    with db.connect() as conn:
        db.settings.set_taste(conn, "decisions_enabled", False)
    assert Ranker(db, judge(db, FakeApi())).judge is None

    with db.connect() as conn:
        db.settings.set_taste(conn, "decisions_enabled", None)
    monkeypatch.delenv("CRATE_DIGGER_TEST_KEY")
    assert Ranker(db, judge(db, FakeApi())).judge is None
