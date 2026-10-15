from __future__ import annotations

from types import SimpleNamespace

from conftest import add_set, track_id

from crate_digger.app.config import TidalConfig
from crate_digger.db import Database
from crate_digger.integrations.tidal.client import Tidal, version_credits_match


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
            db.tracks.set_tidal(conn, track, str(100 + index), "https://tidal.com/browse/track/1")
    session = SimpleNamespace(user=FakeUser())
    tidal = Tidal(TidalConfig())
    monkeypatch.setattr(tidal, "session", lambda: session)

    first = tidal.sync(db, ids)
    second = tidal.sync(db, ids)
    shrunk = tidal.sync(db, ids[1:])

    assert (first["added"], first["removed"]) == (2, 0)
    assert (second["added"], second["removed"]) == (0, 0)
    assert (shrunk["added"], shrunk["removed"]) == (0, 1)
    assert session.user.lists[0].ids == ["101"]


def test_remix_credits_must_match() -> None:
    assert version_credits_match("Track (Artist B Remix)", "Track - Artist B Remix")
    assert not version_credits_match("Track (Artist B Remix)", "Track - Original Mix")
    assert version_credits_match("Track (Artist B Remix)", "Track", ["Artist B"])
    assert version_credits_match("Track", "Track - Extended Mix")
