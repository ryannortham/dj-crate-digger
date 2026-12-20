"""Accessible artist sliders, HTTP ambiguity and navigation using local routes."""

import json

from playwright.sync_api import expect
from test_web_people_tuning import mock_app


def test_artist_sliders_keyboard_boundaries_and_saved_response(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 390, "height": 900})
    data = mock_app(page)
    state = {"producer": 0.9, "selector": -1.0}
    calls = []
    held = []

    def route(request):
        if request.request.method == "PUT":
            body = json.loads(request.request.post_data)
            calls.append(body)
            state[body["role"]] = body["adjustment"]
            # Deliberately fail AFTER saving the first mutation.
            if len(calls) == 1:
                request.fulfill(status=500, json={"detail": "response lost"})
                return
            if len(calls) == 3:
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
            }
        )

    page.route("**/api/affinities/**", route)
    page.get_by_role("button", name="Artists", exact=True).click()
    producer = page.get_by_role("slider", name="Producer trust for Both")
    selector = page.get_by_role("slider", name="Selector trust for Both")
    expect(producer).to_have_count(0)
    expect(selector).to_have_count(0)
    page.get_by_role("button", name="Both", exact=True).click()
    controls = page.locator(".artist-affinities")
    expect(controls.locator(".artist-affinity")).to_have_text(["Producer:", "Selector:"])
    expect(producer).to_have_attribute("aria-valuetext", "+0.9")
    expect(selector).to_have_attribute("aria-valuetext", "-1")
    expect(producer).to_have_attribute("aria-valuemin", "-1")
    expect(producer).to_have_attribute("aria-valuemax", "1")
    producer.press("End")
    expect(controls).to_have_attribute("aria-busy", "false")
    expect(producer).to_have_attribute("aria-valuetext", "+1")
    # Drag through neutral. Preview the change but write just once, on release.
    track = controls.locator(".artist-trust-slider").first
    box = track.bounding_box()
    assert box["height"] >= 44
    y = box["y"] + box["height"] / 2
    producer.hover()
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] / 2, y, steps=3)
    expect(producer).to_have_attribute("aria-valuetext", "0")
    page.mouse.move(box["x"] + box["width"] / 4, y, steps=3)
    expect(producer).to_have_attribute("aria-valuetext", "-0.5")
    assert len(calls) == 1
    page.mouse.up()
    expect(controls).to_have_attribute("aria-busy", "false")
    selector.press("ArrowRight")
    expect(selector).to_have_attribute("aria-valuetext", "-0.99")
    expect(controls).to_have_attribute("aria-busy", "true")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert len(calls) == 3
    assert state == {"producer": -0.5, "selector": -0.99}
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
    expect(selector).to_have_attribute("aria-valuetext", "-0.99")
    expect(producer).to_have_attribute("aria-valuetext", "-0.5")
    assert not any(path == "/api/prefs" and method != "GET" for method, path, _ in data["calls"])
    assert not any(
        path.startswith("/api/runs") and method == "POST" for method, path, _ in data["calls"]
    )
