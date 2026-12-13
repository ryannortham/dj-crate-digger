"""Accessible artist bars, HTTP ambiguity and navigation using local routes."""

import json

from playwright.sync_api import expect
from test_web_people_tuning import mock_app


def test_artist_bars_keyboard_boundaries_and_saved_response(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 390, "height": 900})
    data = mock_app(page)
    state = {"producer": 0.9, "selector": -1.0}
    applied = set()
    calls = []
    held = []

    def route(request):
        path = request.request.url
        if request.request.method in ("POST", "PUT"):
            body = json.loads(request.request.post_data)
            calls.append(body)
            if request.request.method == "PUT":
                state[body["role"]] = body["adjustment"]
            elif body["operation_id"] not in applied:
                state[body["role"]] = round(
                    min(1, max(-1, state[body["role"]] + body["direction"] / 10)), 10
                )
                applied.add(body["operation_id"])
            # Deliberately fail AFTER saving the first mutation.
            if len(calls) == 1:
                request.fulfill(status=500, json={"detail": "response lost"})
                return
        if request.request.method in ("POST", "PUT") and len(calls) == 3:
            held.append(request)
            return
        request.fulfill(
            json={
                "person_id": 1,
                "name": "Both",
                "roles": {
                    role: {"value": value, "automatic": 0, "adjustment": value}
                    for role, value in state.items()
                },
                "collection_song_count": 2,
                "average_plays_per_song": 1,
                "applied": any(key in path for key in applied),
            }
        )

    page.route("**/api/affinities/**", route)
    page.get_by_role("button", name="Artists", exact=True).click()
    producer = page.get_by_role("meter", name="Producer affinity for Both")
    selector = page.get_by_role("meter", name="Selector affinity for Both")
    # The compact directory only contains the profile and next-dig targets.
    expect(page.get_by_role("meter")).to_have_count(0)
    expect(page.get_by_role("button", name="Decrease Selector affinity for Both")).to_have_count(0)
    page.get_by_role("button", name="Both", exact=True).click()
    expect(producer).to_have_attribute("aria-valuetext", "+0.9")
    expect(selector).to_have_attribute("aria-valuetext", "-1")
    expect(page.get_by_role("button", name="Decrease Selector affinity for Both")).to_be_disabled()
    # Both directions share the centre line, including the negative boundary.
    expect(page.locator(".artist-affinity-zero")).to_have_count(2)
    for meter, fraction in ((producer, 0.45), (selector, 0.5)):
        track = meter.locator(".artist-affinity-track").bounding_box()
        fill = meter.locator(".artist-affinity-fill").bounding_box()
        zero = meter.locator(".artist-affinity-zero").bounding_box()
        midpoint = track["x"] + track["width"] / 2
        assert abs(zero["x"] + zero["width"] / 2 - midpoint) < 1
        assert abs(fill["width"] - track["width"] * fraction) < 1
        assert abs(fill["x"] + (fill["width"] if meter is selector else 0) - midpoint) < 1
    increase = page.get_by_role("button", name="Increase Producer affinity for Both")
    increase.hover()
    expect(page.get_by_role("tooltip")).to_have_text("Trust more")
    box = increase.bounding_box()
    assert box["width"] == box["height"] == 44
    increase.click()
    expect(producer).to_have_attribute("aria-valuetext", "+1")
    expect(page.get_by_role("button", name="Increase Producer affinity for Both")).to_be_disabled()
    expect(page.get_by_role("button", name="Decrease Producer affinity for Both")).to_be_enabled()
    page.get_by_role("button", name="Decrease Producer affinity for Both").press("Enter")
    expect(producer).to_have_attribute("aria-valuetext", "+0.9")
    expect(page.get_by_role("button", name="Increase Selector affinity for Both")).to_be_enabled()
    page.get_by_role("button", name="Increase Selector affinity for Both").press("Space")
    expect(selector).to_have_attribute("aria-valuetext", "-0.9")
    expect(page.locator(".artist-affinities")).not_to_contain_text("%")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert len(calls) == 3
    assert state == {"producer": 0.9, "selector": -0.9}
    page.get_by_role("button", name="Listen", exact=True).click()
    assert len(held) == 1
    held[0].fulfill(
        json={
            "person_id": 1,
            "name": "Both",
            "roles": {
                role: {"value": value, "automatic": 0, "adjustment": value}
                for role, value in state.items()
            },
            "collection_song_count": 2,
            "average_plays_per_song": 1,
            "applied": True,
        }
    )
    page.get_by_role("button", name="Artists", exact=True).click()
    page.get_by_role("button", name="Both", exact=True).click()
    expect(selector).to_have_attribute("aria-valuetext", "-0.9")
    expect(producer).to_have_attribute("aria-valuetext", "+0.9")
    assert not any(path == "/api/prefs" and method != "GET" for method, path, _ in data["calls"])
    assert not any(
        path.startswith("/api/runs") and method == "POST" for method, path, _ in data["calls"]
    )
