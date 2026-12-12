"""Visible rows, rather than background API reads, produce display receipts."""

import time

from conftest import add_set, cache_assessments
from playwright.sync_api import expect
from test_web_roundtrip import library_page as library_page


def test_visible_rows_and_reload_are_deduplicated(library_page):
    page, services = library_page
    add_set(services.db, "test:more", ["DJ"], [f"Artist - Track {i}" for i in range(35)])
    cache_assessments(services)
    completed = set()

    def receipt_finished(response):
        if response.url.endswith("/api/outcomes/display") and response.ok:
            completed.update(response.request.post_data_json["track_ids"])

    page.on("response", receipt_finished)

    def visible_ids():
        # Use the same real viewport/50% rule as the UI. Row count alone does not
        # mean IntersectionObserver or the display requests have completed.
        return set(
            page.locator(".track-row").evaluate_all("""rows => new Promise(resolve => {
            const observations = new Map();
            const observer = new IntersectionObserver(entries => {
                for (const entry of entries) observations.set(entry.target, entry);
                if (observations.size !== rows.length) return;
                observer.disconnect();
                resolve([...observations.values()]
                    .filter(entry => entry.isIntersecting && entry.intersectionRatio >= 0.5)
                    .map(entry => Number(entry.target.dataset.outcomeTrackId)));
            }, {threshold: 0.5});
            rows.forEach(row => observer.observe(row));
        })""")
        )

    def wait_for_receipts(track_ids):
        deadline = time.monotonic() + 5
        while not track_ids <= completed and time.monotonic() < deadline:
            page.wait_for_timeout(25)
        assert track_ids <= completed, (track_ids, completed)

    def receipts(stage):
        with services.db.connect() as conn:
            return {
                row["track_id"]: dict(row)
                for row in conn.execute(
                    "SELECT * FROM recommendation_exposures WHERE stage = ?", (stage,)
                )
            }

    page.reload()
    rows = page.locator(".track-row")
    expect(rows).to_have_count(12)
    first_visible = visible_ids()
    assert first_visible
    wait_for_receipts(first_visible)
    first = receipts("displayed")
    assert first_visible <= first.keys()
    assert len(first) < len(receipts("delivered")) == 12

    # A reload can reveal another row as the layout settles. That is a new valid
    # exposure, not a duplicate. Compare the actual repeated track receipts, not
    # an aggregate count captured while other requests may still be in flight.
    completed.clear()
    page.reload()
    expect(rows).to_have_count(12)
    second_visible = visible_ids()
    wait_for_receipts(second_visible)
    repeated = first_visible & second_visible
    assert repeated
    after_reload = receipts("displayed")
    for track_id in repeated:
        assert after_reload[track_id] == first[track_id]
    with services.db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM recommendation_presentations").fetchone()[0] == 1

    page.locator("main").evaluate("element => element.scrollTop = element.scrollHeight")
    expect(rows).to_have_count(37)
    assert len(receipts("delivered")) == 37
    last = rows.last
    last_id = int(last.get_attribute("data-outcome-track-id"))
    assert last_id not in after_reload
    last.scroll_into_view_if_needed()
    wait_for_receipts({last_id})
    assert last_id in receipts("displayed")
