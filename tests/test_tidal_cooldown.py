import sys
from types import ModuleType
from unittest.mock import MagicMock

import pytest


@pytest.fixture
def tidal_loader(monkeypatch: pytest.MonkeyPatch):
    # Mock tidalapi to avoid ImportErrors during testing.
    tidalapi_mock = ModuleType("tidalapi")
    tidalapi_mock.Session = MagicMock()
    monkeypatch.setitem(sys.modules, "tidalapi", tidalapi_mock)

    from crate_digger.config import TidalConfig
    from crate_digger.loaders.tidal import TidalLoader

    mock_db = MagicMock()
    config = TidalConfig(tidal_search_cooldown_days=1)
    return TidalLoader(config, mock_db), mock_db


def test_lookup_candidates_respects_cooldown(tidal_loader) -> None:
    loader, mock_db = tidal_loader
    row = {"id": 1, "artist": "Artist", "title": "Title", "tidal_track_id": None}

    mock_db.candidates.candidate_rows_by_ids.return_value = [row]
    mock_db.tidal.can_search_tidal.return_value = False

    matched = loader.lookup_candidates([1], force=False)

    assert matched == 0
    mock_db.tidal.can_search_tidal.assert_called_with(1, 1)


def test_lookup_candidates_ignores_cooldown_with_force(tidal_loader) -> None:
    loader, mock_db = tidal_loader
    row = {"id": 1, "artist": "Artist", "title": "Title", "tidal_track_id": None}

    mock_db.candidates.candidate_rows_by_ids.return_value = [row]
    loader._best_match = MagicMock(return_value=(MagicMock(id="123"), 100))
    loader._track_artist_names = MagicMock(return_value=["Artist"])
    loader._track_url = MagicMock(return_value="url")
    loader._load_session = MagicMock(return_value=True)

    matched = loader.lookup_candidates([1], force=True)

    assert matched == 1
    mock_db.tidal.can_search_tidal.assert_not_called()
    mock_db.tidal.clear_tidal_search_attempts.assert_called_with(1)
