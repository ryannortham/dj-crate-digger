"""Choice comparison probabilities are cached as one exact population."""

import json

import httpx
import pytest
from conftest import judge

from crate_digger.judging.backend import JudgeUnavailable
from crate_digger.judging.questions import FIT, ChoiceQuestion

CHOICE = ChoiceQuestion(
    "search_choice", "Choose the next search", (("1", "First"), ("2", "Second"))
)


class ChoiceAPI:
    def __init__(self, probabilities=None):
        self.calls = 0
        self.probabilities = probabilities or [
            {"value": "1", "probability": 0.7},
            {"value": "2", "probability": 0.3},
        ]

    def __call__(self, request):
        self.calls += 1
        payload = json.loads(request.content)
        assert payload["questions"][0]["choices"] == [
            {"value": "1", "description": "First"},
            {"value": "2", "description": "Second"},
        ]
        return httpx.Response(
            200,
            json={
                "answers": [
                    {"type": "choice", "name": "search_choice", "probabilities": self.probabilities}
                ],
                "usage": {"input_tokens": 200},
            },
        )


def test_choice_exact_input_cache_is_atomic_and_preserves_existing_fit_cache_material(db):
    api = ChoiceAPI()
    cached = judge(db, api)
    old_hash = cached.input_hash(FIT, "existing input")
    assert cached.choose("raw evidence", CHOICE) == {"1": 0.7, "2": 0.3}
    assert cached.choose("raw evidence", CHOICE) == {"1": 0.7, "2": 0.3}
    assert api.calls == 1 and cached.requests == 1
    assert judge(db, api, offline=True).choose("raw evidence", CHOICE) == {"1": 0.7, "2": 0.3}
    assert cached.input_hash(FIT, "existing input") == old_hash
    cached.choose("changed evidence", CHOICE)
    assert api.calls == 2
    assert judge(db, api, offline=True).choose("uncached", CHOICE) == {"1": None, "2": None}


@pytest.mark.parametrize(
    "rows",
    [
        [{"value": "1", "probability": 1}],
        [{"value": "1", "probability": 0.8}, {"value": "2", "probability": 0.8}],
        [{"value": "1", "probability": -1}, {"value": "2", "probability": 2}],
        [{"value": "1", "probability": float("nan")}, {"value": "2", "probability": 0.3}],
    ],
)
def test_incomplete_or_invalid_distributions_are_wholly_unknown(db, rows):
    assert judge(db, ChoiceAPI(rows)).choose("raw evidence", CHOICE) == {"1": None, "2": None}


def test_unavailable_backend_stops_later_choice_requests(db, monkeypatch):
    cached = judge(db, ChoiceAPI())
    calls = []

    def unavailable(*args):
        calls.append(True)
        raise JudgeUnavailable("rejected key")

    monkeypatch.setattr(cached.backend, "choose", unavailable)
    assert cached.choose("raw evidence", CHOICE) == {"1": None, "2": None}
    assert cached.choose("different", CHOICE) == {"1": None, "2": None}
    assert len(calls) == 1


def test_cached_empty_choice_can_retry_and_valid_distribution_is_reused(db):
    api = ChoiceAPI([{"value": "1", "probability": 1}])
    cached = judge(db, api)
    assert cached.choose("evidence", CHOICE) == {"1": None, "2": None}
    assert judge(db, api, offline=True).choose("evidence", CHOICE) == {"1": None, "2": None}
    assert api.calls == 1
    api.probabilities = [{"value": "1", "probability": 0.7}, {"value": "2", "probability": 0.3}]
    assert cached.choose("evidence", CHOICE) == {"1": 0.7, "2": 0.3}
    assert cached.choose("evidence", CHOICE) == {"1": 0.7, "2": 0.3}
    assert api.calls == 2
