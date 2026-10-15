from __future__ import annotations

from pathlib import Path

import pytest
from conftest import own, tracklist

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.db import Database
from crate_digger.discovery.fetch import fetch
from crate_digger.discovery.manual import add, parse_pasted_tracklist
from crate_digger.discovery.source import FetchConfig, SearchResult, SetSource
from crate_digger.integrations import REGISTRY
from crate_digger.integrations.tracklists_1001.plugin import Tracklists1001
from crate_digger.models.tracklist import Tracklist

TL_URL = "https://www.1001tracklists.com/tracklist/x/a.html"


class Stub:
    """Canned search results and fetched pages per source, with the calls made."""

    def __init__(self) -> None:
        self.results: dict[str, SearchResult] = {}
        self.pages: dict[str, Tracklist] = {}
        self.calls: list[tuple[str, list[str]]] = []

    def search(self, source: SetSource, people: list[str]) -> SearchResult:
        self.calls.append((source.name, people))
        return self.results.get(source.name, SearchResult())

    def fetch(self, source: SetSource, url: str) -> Tracklist:
        self.calls.append((source.name, [url]))
        return self.pages[url]


class Crates(SetSource):
    """A second set source registered only in tests."""

    name = "crates"
    label = "crate charts"
    url_patterns = (r"https://crates\.test/",)
    stub: Stub

    def search(self, people, known_urls, stop_after, progress=None) -> SearchResult:
        return self.stub.search(self, people)

    def fetch(self, url: str) -> Tracklist:
        return self.stub.fetch(self, url)


@pytest.fixture
def stub(monkeypatch) -> Stub:
    stub = Stub()
    monkeypatch.setitem(REGISTRY.plugins, ("source", "crates"), Crates)
    monkeypatch.setattr(Crates, "stub", stub, raising=False)
    monkeypatch.setattr(
        Tracklists1001, "search", lambda self, people, *args, **kw: stub.search(self, people)
    )
    monkeypatch.setattr(Tracklists1001, "fetch", lambda self, url: stub.fetch(self, url))
    return stub


def services(tmp_path: Path, **sources: dict) -> Services:
    config = {"database": {"path": str(tmp_path / "db.sqlite")}, "sources": sources}
    return Services(AppConfig.model_validate(config))


def found(source: str, url: str, track: str = "New - Tune") -> SearchResult:
    return SearchResult(
        tracklists=[tracklist(url, ["DJ One"], ["Owned - Tune", track], source=source)],
        checks=[{"artist": "Owned", "outcome": "productive"}],
    )


class OneSource(SetSource):
    name = "1001tracklists"
    label = "1001tracklists"

    def __init__(self, result: SearchResult):
        super().__init__(None)
        self.result = result
        self.calls: list[list[str]] = []

    def search(self, people, known_urls, stop_after, progress=None) -> SearchResult:
        self.calls.append(people)
        return self.result


def test_fetch_stores_whole_sets_with_owned_tracks_flagged(db: Database) -> None:
    own(db, "Owned - Tune")
    source = OneSource(
        SearchResult(
            tracklists=[tracklist(TL_URL, ["DJ One"], ["Owned - Tune", "New - Tune", "ID - ID"])],
            checks=[{"artist": "Owned", "outcome": "productive"}],
        )
    )
    source.result.tracklists[0].entries[1].cue = "12:00"

    result = fetch(db, FetchConfig(), [source])["sources"]["1001tracklists"]

    assert source.calls == [["Owned"]]
    assert result["status"] == "done" and result["tracks"] == 2
    assert result["unidentified_tracks"] == 1
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT t.artist, t.owned, st.cue FROM set_tracks st JOIN tracks t ON t.id = st.track_id "
            "ORDER BY st.position"
        ).fetchall()
        person = db.people.find(conn, "Owned")
        checks = db.people.anchor_checks(conn, "1001tracklists")
    assert [tuple(row) for row in rows] == [("Owned", 1, None), ("New", 0, "12:00")]
    assert checks[person["id"]]["outcome"] == "productive"


def test_blocked_fetch_backs_off(db: Database) -> None:
    own(db, "Owned - Tune")
    source = OneSource(SearchResult(blocked=True, reason="challenge page"))

    first = fetch(db, FetchConfig(), [source], artists=["Owned"])
    second = fetch(db, FetchConfig(), [source], artists=["Owned"])
    plan = fetch(db, FetchConfig(), [source], dry_run=True)["sources"]["1001tracklists"]

    assert first["status"] == "blocked"
    assert second["status"] == "blocked"
    assert "backing off" in second["sources"]["1001tracklists"]["reason"]
    assert len(source.calls) == 1
    assert plan["blocked_until"] and [entry["name"] for entry in plan["plan"]] == ["Owned"]


def test_dry_run_shows_the_plan_without_searching_or_storing(db: Database) -> None:
    own(db, "Owned - Tune")
    source = OneSource(SearchResult())

    plan = fetch(db, FetchConfig(), [source], dry_run=True)["sources"]["1001tracklists"]

    assert source.calls == []
    assert plan["plan"][0]["name"] == "Owned" and plan["plan"][0]["pool"] in ("yield", "explore")
    assert {"yield", "sets", "collection"} <= set(plan["plan"][0])
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM sets").fetchone()[0] == 0


def test_every_enabled_source_runs_in_one_fetch(tmp_path, stub) -> None:
    app = services(tmp_path)
    own(app.db, "Owned - Tune")
    stub.results = {
        "1001tracklists": found("1001tracklists", TL_URL),
        "crates": found("crates", "https://crates.test/chart/1", "Chart - Tune"),
    }

    result = app.sets_fetch()

    assert stub.calls == [("1001tracklists", ["Owned"]), ("crates", ["Owned"])]
    assert result["status"] == "done" and result["sets"] == 2
    assert {name: s["sets"] for name, s in result["sources"].items()} == {
        "1001tracklists": 1,
        "crates": 1,
    }
    assert [s["source"] for s in app.sets_list()] == ["crates", "1001tracklists"]


def test_a_disabled_source_is_not_searched(tmp_path, stub) -> None:
    app = services(tmp_path, **{"1001tracklists": {"enabled": False}})
    own(app.db, "Owned - Tune")

    result = app.sets_fetch()

    assert list(result["sources"]) == ["crates"] and stub.calls == [("crates", ["Owned"])]
    with pytest.raises(ValueError, match="'1001tracklists' is not enabled"):
        app.sets_fetch(source="1001tracklists")


def test_a_blocked_source_leaves_the_others_running(tmp_path, stub) -> None:
    app = services(tmp_path)
    own(app.db, "Owned - Tune")
    stub.results = {
        "1001tracklists": found("1001tracklists", TL_URL),
        "crates": SearchResult(blocked=True, reason="challenge page"),
    }

    first = app.sets_fetch()
    plans = app.sets_fetch(dry_run=True)["sources"]
    again = app.sets_fetch(source="crates")

    assert first["status"] == "blocked" and first["sets"] == 1
    assert first["sources"]["1001tracklists"]["status"] == "done"
    # 1001tracklists searched Owned, so only its plan holds the cooldown; only crates backs off.
    assert plans["1001tracklists"]["blocked_until"] is None
    assert "Owned" not in [entry["name"] for entry in plans["1001tracklists"]["plan"]]
    assert plans["crates"]["blocked_until"]
    assert "Owned" in [entry["name"] for entry in plans["crates"]["plan"]]
    assert "backing off" in again["sources"]["crates"]["reason"]
    assert len(stub.calls) == 2


def test_sets_add_routes_by_url(tmp_path, stub) -> None:
    app = services(tmp_path)
    chart = "https://crates.test/chart/1"
    stub.pages = {
        chart: tracklist(chart, ["Chart Author"], ["Chart - Tune"], source="crates"),
        TL_URL: tracklist(TL_URL, ["DJ One"], ["New - Tune"]),
    }

    added = app.sets_add(url=chart)
    app.sets_add(url=TL_URL)

    assert added["tracks"] == 1
    assert stub.calls == [("crates", [chart]), ("1001tracklists", [TL_URL])]
    with pytest.raises(ValueError, match="No enabled source reads .*1001tracklists, crate charts"):
        app.sets_add(url="https://elsewhere.test/set")


def test_pasted_tracklist_import(db: Database) -> None:
    text = "01. Artist A - First\n[12:30] Artist B - Second (Remix)\nw/ something\nID - ID\n"
    assert [t.artist for t in parse_pasted_tracklist(text)] == ["Artist A", "Artist B", "ID"]

    result = add(db, text=text, title="Me @ Home 2026-10-01")
    again = add(db, text=text, title="Me @ Home 2026-10-01")

    assert result["tracks"] == 2 and result["set_id"] == again["set_id"]
    with db.connect() as conn:
        row = conn.execute("SELECT source, event, recorded_at FROM sets").fetchone()
        djs = conn.execute("SELECT p.name FROM set_djs JOIN people p ON p.id = person_id")
        assert tuple(row) == ("manual", "Home", "2026-10-01")
        assert [r["name"] for r in djs] == ["Me"]
