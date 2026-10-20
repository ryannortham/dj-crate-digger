"""Visible rows, rather than background API reads, produce display receipts."""

import time

from conftest import add_set, cache_assessments
from playwright.sync_api import expect
from test_web_roundtrip import library_page as library_page


def test_visible_rows_and_reload_are_deduplicated(library_page):
    page, services = library_page
    add_set(services.db, "test:more", ["DJ"], [f"Artist - Track {i}" for i in range(35)])
    services.settings_set("queue_size", 35)
    services.settings_set("exploration_share", 0)
    cache_assessments(services)
    page.reload()
    expect(page.locator(".track-row")).to_have_count(37)
    page.wait_for_function("document.querySelectorAll('.track-row').length === 37")

    # Wait for the real visibility receipt to finish through the HTTP adapter.
    def counts():
        with services.db.connect() as conn:
            return {
                r[0]: r[1]
                for r in conn.execute(
                    "SELECT stage, COUNT(*) FROM recommendation_exposures GROUP BY stage"
                )
            }

    def wait_for_counts(predicate):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            value = counts()
            if predicate(value):
                return value
            page.wait_for_timeout(50)
        with services.db.connect() as conn:
            presentations = [
                dict(r) for r in conn.execute("SELECT * FROM recommendation_presentations")
            ]
        raise AssertionError(
            (counts(), presentations, page.evaluate("JSON.stringify(sessionStorage)"))
        )

    first = wait_for_counts(lambda c: c.get("delivered", 0) >= 37 and c.get("displayed", 0) > 2)
    assert 0 < first["displayed"] < first["delivered"]
    page.reload()
    expect(page.locator(".track-row")).to_have_count(37)
    assert wait_for_counts(lambda c: c == first) == first
    page.locator(".track-row").last.scroll_into_view_if_needed()
    wait_for_counts(lambda c: c["displayed"] > first["displayed"])
