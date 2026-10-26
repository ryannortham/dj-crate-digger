"""Real HTTP and browser feedback controls using isolated song data and a forbidden judge."""

from urllib.parse import urlsplit

import pytest
from conftest import FakeApi, track_id
from fastapi.testclient import TestClient
from playwright.sync_api import expect
from test_local_feedback import songs as songs

from crate_digger.interfaces.api.app import create_app


@pytest.mark.parametrize("width", [390, 1440])
def test_song_reviews_and_bars_rerank_without_assessment_requests(
    songs, browser_page, monkeypatch, width
):
    app, api, maker, _ = songs
    calls = len(api.requests)

    def forbidden(*args, **kwargs):
        pytest.fail("A browser review, read or bar edit attempted a paid assessment")

    monkeypatch.setattr(FakeApi, "__call__", forbidden)
    tid = track_id(app.db, "Maker - Vote")
    sibling = track_id(app.db, "Maker - Sibling")
    baseline = app.tracks_show(sibling)["score"]
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    errors = []
    affinity_reads = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    with TestClient(create_app(app, token="fixture"), base_url="http://crate.test") as client:

        def route(request):
            url = urlsplit(request.request.url)
            assert url.netloc == "crate.test"
            if request.request.method == "GET" and url.path.startswith("/api/affinities/"):
                affinity_reads.append(url.path)
            response = client.request(
                request.request.method,
                url.path + (f"?{url.query}" if url.query else ""),
                headers=request.request.headers,
                content=request.request.post_data,
            )
            request.fulfill(
                status=response.status_code,
                body=response.content,
                content_type=response.headers.get("content-type", "text/plain"),
            )

        page.route("**/*", route)
        page.goto("http://crate.test/?view=queue#token=fixture")
        expect(page.locator(".track-row")).to_have_count(6)
        page.locator(f'[data-track-id="{tid}"]').click()
        up = page.locator("#detail-actions .review-up")
        up.click()
        expect(up).to_have_attribute("aria-pressed", "true")
        expect(up).to_be_enabled()
        assert app.tracks_show(sibling)["score"] > baseline
        up.click()
        expect(up).to_have_attribute("aria-pressed", "false")
        expect(up).to_be_enabled()
        assert app.tracks_show(sibling)["score"] == baseline
        down = page.locator("#detail-actions .review-down")
        down.click()
        expect(down).to_have_attribute("aria-pressed", "true")
        expect(down).to_be_enabled()
        assert app.tracks_show(sibling)["score"] < baseline
        if width == 390:
            page.locator("#close-detail").click()
        page.get_by_role("button", name="Artists", exact=True).click()
        producer = page.get_by_role("meter", name="Producer affinity for Maker")
        expect(producer).to_have_attribute("aria-valuetext", "-0.33")
        with page.expect_response(lambda r: "/affinities/" in r.url and r.request.method == "POST"):
            page.get_by_role("button", name="Increase Producer affinity for Maker").click()
        expect(
            page.get_by_role("button", name="Increase Producer affinity for Maker")
        ).to_be_enabled()
        value = app.affinities_show(maker)["roles"]["producer"]["value"]
        assert value == pytest.approx(-1 / 3 + 0.1)
        page.reload()
        expect(producer).to_have_attribute("aria-valuetext", f"{value:+.2f}")
        assert affinity_reads == []  # Initial People loads supply all bars together.
        adjustment = app.affinities_show(maker)["roles"]["producer"]["adjustment"]
        before_like = app.tracks_show(sibling)["score"]
        page.get_by_role("button", name="Recommendations", exact=True).click()
        page.get_by_role("tab", name="Reviewed", exact=True).click()
        page.locator(f'[data-track-id="{tid}"]').click()
        page.locator("#detail-actions .review-up").click()
        expect(page.locator("#detail-actions .review-up")).to_have_attribute("aria-pressed", "true")
        expect(page.locator("#detail-actions .review-up")).to_be_enabled()
        changed = app.affinities_show(maker)["roles"]["producer"]
        assert changed["value"] == pytest.approx(1 / 3 + adjustment)
        assert changed["adjustment"] == adjustment
        assert app.tracks_show(sibling)["score"] > before_like
        if width == 390:
            page.locator("#close-detail").click()
        page.get_by_role("button", name="Artists", exact=True).click()
        expect(producer).to_have_attribute("aria-valuetext", f"{changed['value']:+.2f}")
        assert not errors
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert app.queue_list(offline=True)["assessment"]["withheld"] == 0
        assert len(api.requests) == calls
        page.context.close()
