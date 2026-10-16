"""Judged discovery changes normal selection only; reads and fallback remain honest."""

import hashlib
import json
import sqlite3
from datetime import UTC, datetime

import httpx
import pytest
from conftest import judge, own

from crate_digger.discovery.search_plan import plan_searches
from crate_digger.discovery.search_selection import plan
from crate_digger.discovery.source import FetchConfig

AT = datetime(2026, 10, 16, 12, tzinfo=UTC)
CONFIG = FetchConfig()


class Scores:
    def __init__(self, values=None, missing=None, unavailable=False):
        self.values = values or {}
        self.missing = missing
        self.unavailable = unavailable
        self.requests = []

    def __call__(self, request):
        body = json.loads(request.content)
        self.requests.append(body)
        if self.unavailable:
            return httpx.Response(401, json={"error": "rejected"})
        return httpx.Response(
            200,
            json={
                "answers": [
                    {"name": q["name"], "type": "refusal"}
                    if q["name"] == self.missing
                    else {
                        "name": q["name"],
                        "type": "score",
                        "score": self.values.get(q["name"], 2),
                    }
                    for q in body["questions"]
                ],
                "usage": {"input_tokens": 100},
            },
        )


def select(db, cached, refresh=False, limit=10, source="1001tracklists"):
    with db.read() as conn:
        return plan(
            db, conn, CONFIG, db.settings.taste(conn), limit, source, cached, refresh=refresh, at=AT
        )


def seed(db, count=3):
    for n in range(count):
        own(db, f"Person {n:03} - Owned {n:03}")
    with db.connect() as conn:
        db.settings.set_taste(conn, "judge_enabled", True)
        db.settings.set_taste(conn, "search_target_exploration_share", 0)
        return {r["name"]: r["id"] for r in conn.execute("SELECT id,name FROM people")}


def test_batched_scores_rank_whole_population_with_preferences_once(db):
    ids = seed(db, 60)
    first, last = ids["Person 000"], ids["Person 059"]
    api = Scores({f"search_target_{first}": 0.5, f"search_target_{last}": 4})
    cached = judge(db, api)
    with db.connect() as conn:
        db.people.set_pref(conn, "Person 000", "dj", "favourite")
        db.people.set_pref(conn, "Person 059", "producer", "less")
    result = select(db, cached, refresh=True, limit=60)
    assert len(api.requests) == 2
    assert all(len(r["questions"]) <= 50 for r in api.requests)
    assert sum(len(r["questions"]) for r in api.requests) == 60
    assert result["selection"]["method"] == "judged"
    assert result["plan"][0]["person_id"] == last
    row = next(r for r in result["plan"] if r["person_id"] == first)
    assert row["score"] == 1.5  # raw rubric 0.5 + favourite 1, exactly once
    assert row["judgement"] == 0.125
    assert all("preference" not in r["input"] and '"yield"' not in r["input"] for r in api.requests)
    before = len(api.requests)
    assert select(db, judge(db, api, offline=True), limit=60)["plan"] == result["plan"]
    assert len(api.requests) == before


def test_empty_cache_reads_make_no_writes_or_network_calls(db):
    seed(db)
    api = Scores()
    cached = judge(db, api)
    before = hashlib.sha256(db.path.read_bytes()).hexdigest()
    result = select(db, cached)
    assert result["selection"]["method"] == "deterministic"
    assert result["selection"]["unknown"] == 3
    assert api.requests == []
    assert hashlib.sha256(db.path.read_bytes()).hexdigest() == before
    with db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM judgements").fetchone()[0] == 0
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM people")


def test_null_partial_invalid_and_unavailable_answers_fallback_for_entire_source(db):
    ids = seed(db)
    api = Scores(missing=f"search_target_{ids['Person 001']}")
    cached = judge(db, api)
    result = select(db, cached, refresh=True)
    with db.read() as conn:
        baseline = plan_searches(conn, CONFIG, db.settings.taste(conn), 10, "1001tracklists", AT)
    assert result["selection"]["method"] == "deterministic"
    assert [r["person_id"] for r in result["plan"]] == [r["person_id"] for r in baseline]
    assert all(r["judgement"] is None for r in result["plan"])
    assert result["selection"]["cache_coverage"] == 2
    with db.connect() as conn:
        conn.execute("DELETE FROM judgements")
    api.unavailable = True
    select(db, cached, refresh=True)
    calls = len(api.requests)
    select(db, cached, refresh=True)
    assert len(api.requests) == calls and cached.unavailable


def test_changed_batch_evidence_invalidates_only_its_group_and_cooldowns_do_not_shift_groups(db):
    ids = seed(db, 60)
    cached = judge(db, Scores())
    select(db, cached, refresh=True, limit=60)
    with db.connect() as conn:
        db.people.record_search_target_check(
            conn, ids["Person 001"], "1001tracklists", "productive"
        )
    # One eligible member disappears, but the other group's exact input is unchanged.
    result = select(db, cached, limit=60)
    assert result["selection"]["cache_coverage"] == 10
    assert result["selection"]["unknown"] == 49
    select(db, cached, refresh=True, limit=60)
    calls = (
        len(cached.backend.transport.requests)
        if hasattr(cached.backend.transport, "requests")
        else cached.requests
    )
    assert calls == 3


def test_blocks_and_cooldowns_apply_before_judging_and_exploration_is_retained(db):
    ids = seed(db, 12)
    api = Scores()
    with db.connect() as conn:
        db.people.set_pref(conn, "Person 000", "dj", "block")
        db.people.record_search_target_check(
            conn, ids["Person 001"], "1001tracklists", "productive"
        )
        db.settings.set_taste(conn, "search_target_exploration_share", 0.5)
    result = select(db, judge(db, api), refresh=True, limit=10)
    assert len(result["plan"]) == 10
    assert sum(r["pool"] == "explore" for r in result["plan"]) == 5
    names = {q["name"] for req in api.requests for q in req["questions"]}
    assert f"search_target_{ids['Person 000']}" not in names
    assert f"search_target_{ids['Person 001']}" not in names
    for req in api.requests:
        person_cards = req["input"].split("\n\nPerson evidence:\n")[1].splitlines()
        assert ids["Person 000"] not in {json.loads(card)["person_id"] for card in person_cards}


def test_disabled_judging_does_not_call_backend_and_other_source_cache_is_distinct(db):
    seed(db)
    api = Scores()
    with db.connect() as conn:
        db.settings.set_taste(conn, "judge_enabled", False)
    assert select(db, judge(db, api), refresh=True)["selection"]["method"] == "deterministic"
    assert not api.requests
    with db.connect() as conn:
        db.settings.set_taste(conn, "judge_enabled", True)
    cached = judge(db, api)
    select(db, cached, refresh=True)
    assert select(db, cached, source="other")["selection"]["cache_coverage"] == 0


def test_backend_unavailability_stops_further_judges_in_the_same_operation(db):
    from crate_digger.judging.judge import OPERATION_FAILURES
    from crate_digger.judging.questions import FIT

    seed(db)
    api = Scores(unavailable=True)
    token = OPERATION_FAILURES.set({})
    try:
        select(db, judge(db, api), refresh=True)
        before = len(api.requests)
        # A later sync phase constructs a different Judge: it must not retry a rejected key.
        assert judge(db, api).ask(None, "new track fit", [FIT]) == {"fit": None}
        assert len(api.requests) == before == 1
    finally:
        OPERATION_FAILURES.reset(token)


@pytest.mark.parametrize("bad", [-4, 8])
def test_out_of_range_judgements_cause_whole_source_fallback(db, bad):
    ids = seed(db)
    api = Scores({f"search_target_{ids['Person 000']}": bad})
    result = select(db, judge(db, api), refresh=True)
    assert result["selection"]["method"] == "deterministic"
    assert result["selection"]["cache_coverage"] == 2
    assert all(r["judgement"] is None for r in result["plan"])


def test_fetch_records_selected_vs_searched_and_logical_find_measurements(db):
    from conftest import tracklist
    from test_tracklists import OneSource

    from crate_digger.discovery.fetch import fetch
    from crate_digger.discovery.source import SearchResult

    seed(db)
    page = tracklist(
        "test:new", ["Person 000"], ["New Producer - Find"], plays={"New Producer - Find": 123}
    )
    source = OneSource(
        SearchResult(tracklists=[page], checks=[{"artist": "Person 000", "outcome": "productive"}])
    )
    result = fetch(db, CONFIG, [source], judge=judge(db, Scores()))["sources"][source.name]
    assert result["selection"]["method"] == "judged"
    measurement = result["measurement"]
    assert measurement["selected_people"] == 3 and measurement["actually_searched"] == 1
    assert measurement["searched_top"] == 1
    assert measurement["logical_tracklists"] == 1
    assert len(measurement["new_eligible_find_ids"]) == 1
    assert measurement["unknown_outcomes"] == 1
    assert measurement["reported_signals"] == {"plays": 1}


def test_source_backoff_and_named_requests_never_start_fresh_judging(db):
    from test_tracklists import OneSource

    from crate_digger.discovery.fetch import fetch
    from crate_digger.discovery.source import SearchResult

    seed(db)
    api = Scores()
    source = OneSource(SearchResult())
    with db.connect() as conn:
        db.settings.put(conn, "backoff:1001tracklists", "2099-01-01T00:00:00+00:00")
    result = fetch(db, CONFIG, [source], judge=judge(db, api))
    assert result["status"] == "blocked" and not api.requests
    with db.connect() as conn:
        conn.execute("DELETE FROM settings WHERE key = 'backoff:1001tracklists'")
    fetch(db, CONFIG, [source], artists=["Named"], judge=judge(db, api))
    assert not api.requests and source.calls == [["Named"]]


def test_zero_prior_without_source_sets_remains_a_valid_search_setting(db):
    seed(db)
    with db.connect() as conn:
        db.settings.set_taste(conn, "search_target_prior_sets", 0)
    assert select(db, judge(db, Scores()), refresh=True)["selection"]["method"] == "judged"


def test_full_400_person_population_is_assessed_without_a_shortlist(db):
    seed(db, 400)
    api = Scores()
    result = select(db, judge(db, api), refresh=True, limit=30)
    assert result["selection"]["population"] == 400
    assert result["selection"]["cache_coverage"] == 400
    assert len(api.requests) == 8
    assert sum(len(r["questions"]) for r in api.requests) == 400
    assert len(result["plan"]) == 30
