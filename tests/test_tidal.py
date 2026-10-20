from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import add_set, cache_assessments, track_id

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.db import Database
from crate_digger.integrations import REGISTRY
from crate_digger.integrations.tidal.plugin import Tidal, TidalConfig
from crate_digger.models.tracklist import TrackRef
from crate_digger.providers import links
from crate_digger.providers.matching import best_match, version_credits_match
from crate_digger.providers.provider import Candidate, PlaylistTarget, Provider


class FakePlaylist:
    def __init__(self, name: str):
        self.name = name
        self.ids: list[str] = []

    def tracks_paginated(self):
        return [SimpleNamespace(id=int(i)) for i in self.ids]

    def add(self, ids):
        self.ids += [str(i) for i in ids]

    def delete_by_id(self, ids):
        self.ids = [i for i in self.ids if i not in ids]


class FakeUser:
    def __init__(self):
        self.lists: list[FakePlaylist] = []

    def playlists(self):
        return self.lists

    def create_playlist(self, name, description):
        self.lists.append(FakePlaylist(name))
        return self.lists[-1]


def test_sync_is_idempotent_and_follows_the_queue(db: Database, monkeypatch) -> None:
    add_set(db, "https://example.test/1", ["DJ"], ["A - One", "B - Two", "C - Three"])
    ids = [track_id(db, t) for t in ("A - One", "B - Two", "C - Three")]
    with db.connect() as conn:
        for index, track in enumerate(ids[:2]):
            url = "https://tidal.com/browse/track/1"
            db.links.set(conn, track, "tidal", str(100 + index), url, 90)
    session = SimpleNamespace(user=FakeUser())
    tidal = Tidal(TidalConfig())
    monkeypatch.setattr(tidal, "session", lambda: session)

    first = links.sync_playlist(db, tidal, ids)
    second = links.sync_playlist(db, tidal, ids)
    shrunk = links.sync_playlist(db, tidal, ids[1:])

    assert (first["added"], first["removed"]) == (2, 0)
    assert (second["added"], second["removed"]) == (0, 0)
    assert (shrunk["added"], shrunk["removed"]) == (0, 1)
    assert session.user.lists[0].ids == ["101"]


def test_remix_credits_must_match() -> None:
    assert version_credits_match("Track (Artist B Remix)", "Track - Artist B Remix")
    assert not version_credits_match("Track (Artist B Remix)", "Track - Original Mix")
    assert not version_credits_match("Track (Artist B Remix)", "Track", ["Artist B"])
    assert version_credits_match("Track", "Track - Extended Mix")


def test_tidal_search_turns_results_into_candidates(monkeypatch) -> None:
    found = SimpleNamespace(
        id=7, name="Losing It", version="Extended Mix", artists=[SimpleNamespace(name="FISHER")]
    )
    session = SimpleNamespace(search=lambda query, models, limit: {"tracks": [found, found]})
    tidal = Tidal(TidalConfig())
    monkeypatch.setattr(tidal, "session", lambda: session)

    [candidate] = tidal.search(TrackRef("FISHER", "Losing It"))

    assert candidate == Candidate(
        "7",
        "https://tidal.com/browse/track/7",
        "Losing It",
        ["FISHER"],
        "Extended Mix",
        embed_url="https://embed.tidal.com/tracks/7",
    )
    assert best_match([candidate], "FISHER", "Losing It")[1] == 100


class StoreConfig(TidalConfig):
    pass


class Store(Provider):
    """A provider registered only in tests, without a playlist."""

    name = "store"
    label = "Record Store"
    config_model = StoreConfig
    searches: list[str] = []

    def search(self, track: TrackRef) -> list[Candidate]:
        self.searches.append(track.artist)
        return [
            Candidate(
                f"s-{track.artist}",
                f"https://store.test/{track.artist}",
                track.title,
                [track.artist],
            )
        ]


@pytest.fixture
def store(monkeypatch) -> type[Store]:
    monkeypatch.setitem(REGISTRY.plugins, ("provider", "store"), Store)
    monkeypatch.setattr(Store, "searches", [])
    tidal_searches: list[str] = []

    def tidal_search(self, track: TrackRef) -> list[Candidate]:
        tidal_searches.append(track.artist)
        return [
            Candidate(
                f"t-{track.artist}",
                f"https://tidal.test/{track.artist}",
                track.title,
                [track.artist],
            )
        ]

    monkeypatch.setattr(Tidal, "search", tidal_search)
    monkeypatch.setattr(
        Tidal, "search_artwork", lambda self, track, budget: tidal_search(self, track)
    )
    monkeypatch.setattr(Tidal, "person_artwork", lambda self, name, budget: None)
    monkeypatch.setattr(Store, "tidal_searches", tidal_searches, raising=False)
    return Store


def services(tmp_path: Path, tracks: int = 3, **providers: dict) -> Services:
    config = {
        "database": {"path": str(tmp_path / "db.sqlite")},
        "providers": {"tidal": {"queue_tracks": 2}, "store": {"queue_tracks": 3}} | providers,
    }
    app = Services(AppConfig.model_validate(config))
    if tracks:
        names = [f"Artist {index} - Track" for index in range(tracks)]
        add_set(app.db, "https://example.test/1", ["DJ"], names)
    cache_assessments(app)
    return app


def test_links_match_every_enabled_provider_over_its_top_tracks(tmp_path, store) -> None:
    app = services(tmp_path)

    result = app.links_match()

    assert {name: p["checked"] for name, p in result["providers"].items()} == {
        "tidal": 2,
        "store": 3,
    }
    assert len(store.tidal_searches) == 2 and len(store.searches) == 3
    top = app.queue_list()["items"][0]
    assert [link["label"] for link in top["links"]] == ["Tidal", "Record Store"]
    assert app.links_match()["providers"]["tidal"]["checked"] == 0


def test_playlist_sync_links_first_and_skips_providers_without_a_playlist(
    tmp_path, store, monkeypatch
) -> None:
    app = services(tmp_path)
    session = SimpleNamespace(user=FakeUser())
    monkeypatch.setattr(Tidal, "session", lambda self: session)
    queue = [item["artist"] for item in app.queue_list()["items"]]

    result = app.playlist_sync()

    assert list(result["providers"]) == ["tidal"] and store.searches == []
    assert result["providers"]["tidal"]["matched"]["matched"] == 2
    assert session.user.lists[0].ids == [f"t-{artist}" for artist in queue[:2]]
    with pytest.raises(ValueError, match="Record Store has no playlist"):
        app.playlist_sync(provider="store")
    assert not isinstance(Store(StoreConfig()), PlaylistTarget)


def test_a_disabled_provider_keeps_its_links_hidden_until_enabled(tmp_path, store) -> None:
    services(tmp_path).links_match()
    store.searches.clear()

    hidden = services(tmp_path, tracks=0, store={"enabled": False})
    shown = services(tmp_path, tracks=0)

    def labels(app: Services) -> list[str]:
        facts = app.tracks_show(app.queue_list()["items"][0]["track_id"])["facts"]
        return [link["label"] for link in facts["links"]]

    assert labels(hidden) == ["Tidal"]
    assert [i["name"] for i in hidden.integrations_list() if i["enabled"]][-1] == "tidal"
    assert labels(shown) == ["Tidal", "Record Store"] and store.searches == []


def test_each_provider_gets_a_prefix_of_the_same_current_ranking(tmp_path, store) -> None:
    app = services(tmp_path, tracks=30, tidal={"queue_tracks": 10}, store={"queue_tracks": 20})

    result = app.links_match()

    def queue(size: int) -> list[str]:
        return [item["artist"] for item in app.queue_list(size)["items"]]

    # Provider limits never change recommendation order.
    assert queue(10) == queue(20)[:10]
    assert result["providers"]["tidal"]["checked"] == 10
    assert sorted(store.tidal_searches) == sorted(queue(10))
    assert sorted(store.searches) == sorted(queue(20))
