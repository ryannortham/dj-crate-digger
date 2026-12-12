"""Selector trust changes leave search planning and producer preferences alone."""

from conftest import add_set, own

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services


def test_selector_trust_preserves_independent_search_plan(tmp_path):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    add_set(services.db, "https://test/alpha", ["Alpha"], ["Beta - First"])
    add_set(services.db, "https://test/beta", ["Beta"], ["Other - Second"])
    own(services.db, "Alpha - Collected", "Beta - Collected")

    def plan():
        return services.tracklists_fetch(dry_run=True)["sources"]["1001tracklists"]["plan"]

    assert plan()[0]["name"] == "Alpha"
    services.prefs_set("Beta", "producer", "less")
    with services.db.read() as conn:
        pid = services.db.people.find(conn, "Beta")["id"]
    services.affinities_set(pid, "selector", 0.1)
    assert services.affinities_show(pid)["roles"]["selector"]["adjustment"] == 0.1
    assert plan()[0]["name"] == "Alpha"  # Trust tuning is independent of search priority.
    assert services.prefs_list("producer")[0]["preference"] == "less"
    assert services.prefs_list("dj") == []
