"""Accessible artist bars, HTTP ambiguity and navigation using local routes."""

import json

import pytest
from playwright.sync_api import expect
from test_web_people_tuning import mock_app


@pytest.mark.parametrize("width", [390, 1440])
def test_artist_bars_keyboard_boundaries_and_saved_response(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    data = mock_app(page)
    data["artist_mode"] = True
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
    expect(producer).to_have_attribute("aria-valuetext", "+0.9")
    expect(selector).to_have_attribute("aria-valuetext", "-1")
    expect(page.get_by_role("button", name="Decrease Selector affinity for Both")).to_be_disabled()
    page.get_by_role("button", name="Increase Producer affinity for Both").click()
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
    page.get_by_role("button", name="Recommendations", exact=True).click()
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
    expect(selector).to_have_attribute("aria-valuetext", "-0.9")
    expect(producer).to_have_attribute("aria-valuetext", "+0.9")
    assert not any(path == "/api/prefs" and method != "GET" for method, path, _ in data["calls"])
    assert not any(
        path.startswith("/api/runs") and method == "POST" for method, path, _ in data["calls"]
    )


@pytest.mark.parametrize("width", [390, 1440])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_stepper_has_centred_bars_and_framework_button_tooltips(browser_page, width, theme):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    data = mock_app(page)
    data["artist_mode"] = True
    if theme == "light":
        page.get_by_role("button", name="Light theme", exact=True).click()
    state = {"producer": 0.5, "selector": -0.5}
    writes = []

    def route(request):
        if request.request.method != "GET":
            writes.append(request.request.method)
        request.fulfill(
            json={
                "person_id": 1,
                "name": "Both",
                "roles": {
                    role: {"value": value, "automatic": value, "adjustment": 0}
                    for role, value in state.items()
                },
                "collection_song_count": 2,
                "average_plays_per_song": 1,
                "applied": False,
            }
        )

    page.route("**/api/affinities/**", route)
    page.get_by_role("button", name="Artists", exact=True).click()
    producer = page.get_by_role("meter", name="Producer affinity for Both")
    selector = page.get_by_role("meter", name="Selector affinity for Both")
    expect(producer).to_have_attribute("aria-valuetext", "+0.5")
    expect(selector).to_have_attribute("aria-valuetext", "-0.5")
    expect(
        page.locator(".artist-affinities").locator("[role=slider], meter, progress, input")
    ).to_have_count(0)
    expect(page.locator(".artist-affinity-zero")).to_have_count(2)
    expect(producer).to_have_text("")
    expect(selector).to_have_text("")
    assert producer.evaluate("el => !el.isContentEditable && el.tabIndex === -1")
    assert producer.evaluate("el => getComputedStyle(el).color") != selector.evaluate(
        "el => getComputedStyle(el).color"
    )
    for meter, negative in ((producer, False), (selector, True)):
        track = meter.locator(".artist-affinity-track").bounding_box()
        fill = meter.locator(".artist-affinity-fill").bounding_box()
        zero = meter.locator(".artist-affinity-zero").bounding_box()
        midpoint = track["x"] + track["width"] / 2
        assert abs(zero["x"] + zero["width"] / 2 - midpoint) < 1
        assert abs(fill["width"] - track["width"] / 4) < 1
        assert abs(fill["x"] + (fill["width"] if negative else 0) - midpoint) < 1
        assert meter.evaluate(
            """(el, token) => getComputedStyle(el.querySelector('.artist-affinity-fill'))
                .backgroundColor === (() => {
                    const probe = document.createElement('span');
                    probe.style.color = `var(${token})`;
                    el.append(probe);
                    const colour = getComputedStyle(probe).color;
                    probe.remove();
                    return colour;
                })()""",
            "--destructive" if negative else "--primary",
        )
    card = page.locator(".person-row")
    identity = card.locator(".person-identity").bounding_box()
    controls = card.locator(".person-preference").bounding_box()
    if width > 1000:
        assert card.bounding_box()["width"] >= 640
        assert controls["x"] >= identity["x"] + identity["width"]
    else:
        assert controls["y"] >= identity["y"] + identity["height"]
    producer.click()
    box = producer.bounding_box()
    page.mouse.move(box["x"], box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"], box["y"] + box["height"] / 2, steps=5)
    page.mouse.up()
    expect(producer).to_have_attribute("aria-valuetext", "+0.5")
    assert writes == []
    state["producer"] = 0
    page.reload()
    expect(producer).to_have_attribute("aria-valuetext", "0")
    for name, tooltip in (
        ("Increase Producer affinity for Both", "Trust more"),
        ("Decrease Producer affinity for Both", "Trust less"),
        ("Increase Selector affinity for Both", "Trust more"),
        ("Decrease Selector affinity for Both", "Trust less"),
    ):
        button = page.get_by_role("button", name=name)
        expect(button).to_have_attribute("data-slot", "button")
        expect(button).to_have_attribute("data-variant", "ghost")
        expect(button).to_have_attribute("data-size", "icon-sm")
        page.mouse.move(0, 0, steps=10)
        expect(page.get_by_role("tooltip")).to_have_count(0)
        background = button.evaluate("el => getComputedStyle(el).backgroundColor")
        card.hover(position={"x": 8, "y": 8})
        # Finish the card transition before crossing into its nested controls.
        card.evaluate("async el => await Promise.all(el.getAnimations().map(a => a.finished))")
        card_background = card.evaluate("el => getComputedStyle(el).backgroundColor")
        button.hover()
        expect(page.get_by_role("tooltip")).to_have_text(tooltip)
        assert card.evaluate("el => getComputedStyle(el).backgroundColor") == card_background
        assert button.evaluate("el => getComputedStyle(el).backgroundColor") != background
        page.wait_for_function(
            """name => {
                const button = [...document.querySelectorAll('.artist-affinity button')]
                    .find(el => el.getAttribute('aria-label') === name);
                return getComputedStyle(button).backgroundColor !==
                    getComputedStyle(button.closest('.person-row')).backgroundColor;
            }""",
            arg=name,
        )
        assert button.evaluate(
            """el => {
                const probe = document.createElement('span');
                probe.style.backgroundColor = 'var(--accent)';
                el.append(probe);
                const expected = getComputedStyle(probe).backgroundColor;
                probe.remove();
                return getComputedStyle(el).backgroundColor === expected;
            }"""
        )
        box = button.bounding_box()
        assert box["width"] == 32 and box["height"] == 32
        card.hover(position={"x": 8, "y": 8})
        assert card.evaluate("el => getComputedStyle(el).backgroundColor") == card_background
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_artist_mode_preserves_direction_fields_and_explains_their_scope(browser_page):
    page = browser_page
    data = mock_app(page)
    data["settings"]["taste_model"] = "artist"
    data["settings"]["more_of"] = "My saved direction"
    page.get_by_role("button", name="Settings", exact=True).click()
    expect(page.get_by_label("More of", exact=True)).to_have_value("My saved direction")
    expect(page.locator("#workspace")).to_contain_text(
        "These directions are saved for your other taste modes."
    )
    page.get_by_label("More of", exact=True).fill("Updated direction")
    page.get_by_role("tab", name="Connections", exact=True).click()
    page.get_by_role("tab", name="Discovery", exact=True).click()
    expect(page.get_by_label("More of", exact=True)).to_have_value("Updated direction")
