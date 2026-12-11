"""Prepared dig interactions use durable server-shaped doubles, never live sources."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from auth_helpers import OwnerClient as TestClient
from auth_helpers import create_owner_app as create_app
from conftest import own
from playwright.sync_api import expect
from test_prepared_digs import prepared as prepared
from test_web_browser import open_app
from web_helpers import PreparedDigDouble, fulfil_web_response


def test_dig_sidebars_show_skeletons_until_their_data_arrives(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    open_app(page)
    draft = PreparedDigDouble(page)
    pending = []
    page.route("**/api/digs**", lambda route: pending.append(route))
    page.get_by_role("button", name="New Dig", exact=True).click()
    sidebar = page.locator("#inspector .dig-panel-slot")
    expect(sidebar.get_by_role("status", name="Loading new dig…")).to_be_visible()
    expect(sidebar.locator('[data-slot="skeleton"]').first).to_be_visible()
    page.unroute("**/api/digs**")
    page.route("**/api/digs**", draft.route)
    for route in pending:
        draft.route(route)
    expect(sidebar.get_by_role("heading", name="New Dig", exact=True)).to_be_visible()
    expect(sidebar.get_by_role("status")).to_have_count(0)

    history_requests = []
    page.route("**/api/people/history?*", lambda route: history_requests.append(route))
    page.get_by_role("tab", name="History", exact=True).click()
    expect(sidebar.get_by_role("status", name="Loading dig details…")).to_be_visible()
    expect(sidebar.locator('[data-slot="skeleton"]').first).to_be_visible()
    for route in history_requests:
        route.fulfill(json={"items": [{"person_id": 12, "name": "History DJ"}], "total": 1})
    expect(sidebar.get_by_role("heading", name="History DJ", exact=True)).to_be_visible()
    expect(sidebar.get_by_role("status")).to_have_count(0)


@pytest.mark.parametrize("width", [1440, 390])
def test_on_deck_artist_genres_appear_under_sets_found_without_a_heading(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page)
    PreparedDigDouble(
        page,
        [
            {"person_id": 1, "name": "Selector", "genre_tags": ["Dance", "Bass House", "Garage"]},
            {"person_id": 2, "name": "Untagged"},
        ],
    )
    page.get_by_role("button", name="New Dig", exact=True).click()
    card = page.locator('.dig-selector[data-person-id="1"]')
    tags = card.get_by_role("list", name="Genres", exact=True)
    expect(tags.get_by_role("listitem")).to_have_text(["Dance", "Bass House", "Garage"])
    expect(card.get_by_role("heading", name="Genres", exact=True)).to_have_count(0)
    sets = card.locator(".dig-found-sets").bounding_box()
    assert tags.bounding_box()["y"] >= sets["y"] + sets["height"]
    assert abs(tags.bounding_box()["x"] - card.locator(".dig-sets-label").bounding_box()["x"]) < 1
    assert tags.evaluate("el => Boolean(el.closest('.dig-selector-sets'))")
    label = card.locator(".dig-sets-label").bounding_box()
    assert abs(label["y"] - card.locator(".dig-selector-sets").bounding_box()["y"]) < 1
    if width == 1440:
        assert abs(label["y"] - card.bounding_box()["y"] - 16) < 1
    else:
        heading = card.locator(".dig-selector-heading strong").bounding_box()
        toggle = card.locator(".dig-membership-toggle").bounding_box()
        assert abs(toggle["y"] - card.bounding_box()["y"] - 16) < 1
        assert abs(heading["y"] + heading["height"] / 2 - toggle["y"] - toggle["height"] / 2) < 1
    assert (
        abs(
            tags.bounding_box()["y"]
            + tags.bounding_box()["height"]
            - card.bounding_box()["y"]
            - card.bounding_box()["height"]
            + 16
        )
        < 1
    )
    expect(page.locator('.dig-selector[data-person-id="2"] .dig-selector-genres')).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [1440, 390])
def test_history_pickaxe_toggles_next_dig_and_can_retry_failure(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page)
    draft = PreparedDigDouble(page)
    row = {"person_id": 12, "name": "History DJ", "checked_at": "2026-10-26"}
    page.route(
        "**/api/people/history?*",
        lambda r: r.fulfill(json={"items": [row], "total": 1}),
    )
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.get_by_role("tab", name="History", exact=True).click()
    card = page.locator(".dig-history-person")
    toggle = card.locator(".dig-history-add")
    expect(toggle).to_be_enabled()
    expect(toggle).to_have_attribute("aria-pressed", "false")
    expect(toggle.locator("svg")).to_have_class(re.compile("lucide-pickaxe"))
    button_bounds, card_bounds = toggle.bounding_box(), card.bounding_box()
    assert button_bounds["x"] > card_bounds["x"] + card_bounds["width"] / 2
    assert button_bounds["y"] < card_bounds["y"] + 25

    page.route(
        "**/api/digs/selectors",
        lambda r: r.fulfill(status=503, json={"detail": "Try again"}),
    )
    toggle.click()
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
        "Couldn’t add History DJ"
    )
    expect(toggle).to_be_enabled()
    expect(toggle).to_have_attribute("aria-pressed", "false")
    expect(page.get_by_role("dialog")).to_have_count(0)
    page.unroute("**/api/digs/selectors")
    toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_role("tab", name="History", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    assert len([p for p in draft.rows if p["name"] == "History DJ"]) == 1
    page.reload()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "false")
    toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    page.get_by_role("tab", name="On Deck", exact=True).click()
    expect(page.locator(".dig-selector").filter(has_text="History DJ")).to_be_visible()
    page.get_by_role("button", name="Remove History DJ", exact=True).click()
    expect(page.locator(".dig-selector").filter(has_text="History DJ")).to_have_count(0)
    page.get_by_role("tab", name="History", exact=True).click()
    expect(toggle).to_have_attribute("aria-pressed", "false")


@pytest.mark.parametrize("width", [1440, 390])
def test_history_paginates_on_scroll_and_keeps_rows_when_the_next_page_fails(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page, queue={"items": []})
    PreparedDigDouble(page)
    rows = [
        {
            "person_id": i,
            "name": f"DJ {i:03}",
            "checked_at": "2026-10-26",
            "sets": [{"title": f"Set {i}", "url": f"https://example.test/set/{i}"}],
            "recommendations": [],
        }
        for i in range(1, 71)
    ]
    reads = []
    failure = {"pending": True}

    def history(route):
        params = parse_qs(urlsplit(route.request.url).query)
        search = params.get("contains", [""])[0]
        offset, limit = int(params["offset"][0]), int(params["limit"][0])
        reads.append((search, offset))
        if not search and offset == 30 and failure["pending"]:
            failure["pending"] = False
            return route.fulfill(status=503, json={"detail": "History temporarily unavailable"})
        matches = [row for row in rows if search.casefold() in row["name"].casefold()]
        route.fulfill(json={"items": matches[offset : offset + limit], "total": len(matches)})

    page.route("**/api/people/history?*", history)
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.get_by_role("tab", name="History", exact=True).click()
    cards = page.locator(".dig-history-person")
    expect(cards).to_have_count(30)
    expect(page.get_by_role("button", name="Show more", exact=True)).to_have_count(0)
    toggle = cards.first.locator(".dig-history-select")
    toggle.click()
    expect(page.get_by_role("link", name="Set 1", exact=True)).to_be_visible()
    assert reads == [("", 0)]
    if width < 850:
        page.get_by_role("button", name="Back to history").click()
        expect(toggle).to_be_focused()
    cards.last.scroll_into_view_if_needed()
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
        "Request failed."
    )
    expect(cards).to_have_count(30)
    expect(toggle).to_have_attribute("aria-pressed", "true")
    page.locator('[data-slot="toast"][data-type="error"] [data-slot="toast-action"]').click()
    expect(cards).to_have_count(60)
    cards.last.scroll_into_view_if_needed()
    expect(cards).to_have_count(70)
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_role("status", name="Loading more history")).to_have_count(0)
    assert reads == [("", 0), ("", 30), ("", 30), ("", 60)]
    selected = page.get_by_role("button", name="View last dig for DJ 065", exact=True)
    selected.click()
    panel = page.locator(".dig-history-sheet" if width < 850 else "#inspector")
    expect(panel.get_by_role("link", name="Set 65", exact=True)).to_be_visible()
    panel.get_by_role("button", name="Sets checked", exact=True).click()
    if width < 850:
        page.get_by_role("button", name="Back to history").click()
    page.wait_for_function("history.state?.digHistory?.selected === 65")
    scroll = page.locator("main").evaluate("e => e.scrollTop")
    page.wait_for_function(
        "value => Math.abs(history.state.digHistory.scrollTop - value) < 2", arg=scroll
    )
    page.reload()
    expect(cards).to_have_count(70)
    expect(selected).to_have_attribute("aria-pressed", "true")
    page.wait_for_function(
        "value => Math.abs(document.querySelector('main').scrollTop - value) < 2", arg=scroll
    )
    if width < 850:
        expect(page.locator(".dig-history-sheet")).to_have_count(0)
        selected.click()
    expect(panel.get_by_role("heading", name="DJ 065", exact=True)).to_be_visible()
    expect(panel.get_by_role("button", name="Sets checked", exact=True)).to_have_attribute(
        "aria-expanded", "false"
    )
    if width < 850:
        page.get_by_role("button", name="Back to history").click()
    page.get_by_role("combobox", name="Search history").fill("DJ 06")
    page.get_by_role("option", name="Contains “DJ 06”", exact=True).click()
    expect(cards).to_have_count(10)
    assert all("DJ 06" in name for name in cards.locator("strong").all_text_contents())
    assert reads[-1] == ("DJ 06", 0)
    expect(page.get_by_role("status", name="Loading more history")).to_have_count(0)
    page.wait_for_function(
        "JSON.parse(history.state?.digHistory?.search || '[]')[0]?.value === 'DJ 06'"
    )
    page.reload()
    expect(page.get_by_role("combobox", name="Search history")).to_have_value("")
    expect(cards).to_have_count(10)


@pytest.mark.parametrize("reduced", [False, True])
def test_history_sidebar_selection_uses_shared_motion_and_reopens_collapsed_panel(
    browser_page, reduced
):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 1000})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    open_app(page, queue={"items": []})
    PreparedDigDouble(page)
    photo = "https://resources.tidal.com/images/history/320x320.jpg"
    page.route(
        "https://resources.tidal.com/**",
        lambda r: r.fulfill(
            content_type="image/svg+xml",
            body='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="320"><rect width="320" height="320" fill="purple"/></svg>',
        ),
    )
    rows = [
        {
            "person_id": i,
            "name": name,
            "checked_at": "2026-10-26",
            "artwork": [{"provider": "tidal", "url": photo}],
            "sets": [{"title": f"{name} set", "url": f"https://example.test/{i}"}],
            "recommendations": [],
        }
        for i, name in [(1, "First DJ"), (2, "Second DJ")]
    ]
    page.route("**/api/people/history?*", lambda r: r.fulfill(json={"items": rows, "total": 2}))
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.get_by_role("tab", name="History", exact=True).click()
    page.get_by_role("button", name="Collapse dig sidebar").click()
    expect(page.locator("#inspector")).to_have_class("collapsed")
    buttons = page.locator(".dig-history-select")
    buttons.first.click()
    expect(page.locator("#inspector")).not_to_have_class("collapsed")
    expect(page.locator("#inspector .hero-cover img")).to_have_attribute("src", photo)
    expect(page.locator("#inspector h2")).to_have_text("First DJ")
    height = page.locator(".dig-history-person").first.bounding_box()["height"]
    page.evaluate("""() => {
        document.documentElement.style.setProperty('--motion-content', '600ms');
        document.documentElement.style.setProperty('--ease-standard', 'linear');
    }""")
    buttons.nth(1).evaluate("e => e.click()")
    if reduced:
        assert not page.evaluate("document.getAnimations().some(a => a.id === 'track-crossfade')")
    else:
        page.wait_for_function("document.getAnimations().some(a => a.id === 'track-crossfade')")
        duration = page.evaluate("""() => {
            const a = document.getAnimations().find(a => a.id === 'track-crossfade');
            a.pause(); a.currentTime = 300;
            return a.effect.getTiming().duration;
        }""")
        assert duration == 600
        expect(page.locator(".track-transition-snapshot")).to_have_attribute("inert", "")
    buttons.first.evaluate("e => e.click()")
    expect(page.locator(".dig-history-select[aria-pressed=true]")).to_contain_text("First DJ")
    assert page.locator(".dig-history-person").first.bounding_box()["height"] == height
    page.get_by_role("tab", name="On Deck", exact=True).click()
    expect(page.locator(".track-transition-snapshot")).to_have_count(0)
    expect(page.locator("#inspector .dig-run-panel")).to_be_visible()
    expect(page.locator("#inspector .dig-history-detail")).to_have_count(0)


@pytest.mark.parametrize("width", [1440, 390])
def test_only_next_batch_cards_show_immediately_and_fill_in_place(browser_page, width):
    page = browser_page
    page.clock.install()
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page)
    draft = PreparedDigDouble(
        page,
        [
            {
                "person_id": 1,
                "name": "First selector",
                "status": "preparing",
                "sets": [],
                "in_batch": True,
            },
            {
                "person_id": 2,
                "name": "Second selector",
                "status": "queued",
                "sets": [],
                "in_batch": True,
            },
            {
                "person_id": 3,
                "name": "Third selector",
                "status": "queued",
                "sets": [],
                "in_batch": False,
            },
            {
                "person_id": 4,
                "name": "Reserve selector",
                "status": "queued",
                "sets": [],
                "in_batch": False,
            },
        ],
    )
    page.get_by_role("button", name="New Dig", exact=True).click()
    cards = page.locator(".dig-selector")
    expect(cards).to_have_count(2)
    expect(cards.locator(".dig-set-spinner")).to_have_count(2)
    assert cards.locator(".dig-person-name").all_text_contents() == [
        "First selector",
        "Second selector",
    ]
    cards.evaluate_all(
        "cards => cards.forEach(card => card.dataset.identity = card.dataset.personId)"
    )
    expect(page.get_by_role("combobox", name="Add an artist or DJ")).to_be_enabled()
    expect(page.get_by_role("button", name="Remove Second selector", exact=True)).to_be_enabled()
    start = page.get_by_role("button", name="Start dig", exact=True)
    expect(start).to_be_disabled()

    draft.rows[0].update(
        status="ready",
        sets=[
            {
                "title": "First selector @ Warehouse",
                "url": "https://example.test/first",
                "tracks": 12,
            }
        ],
    )
    draft.rows[1].update(status="preparing")
    page.clock.fast_forward(1300)
    expect(cards).to_have_count(2)
    expect(page.get_by_role("link", name="First selector @ Warehouse")).to_be_visible()
    expect(cards.locator(".dig-set-spinner")).to_have_count(1)
    expect(start).to_be_enabled()

    draft.rows[1].update(status="empty", in_batch=False)
    draft.rows[2].update(status="preparing", in_batch=True)
    page.clock.fast_forward(1300)
    expect(cards).to_have_count(2)
    expect(page.locator('.dig-selector[data-person-id="2"]')).to_have_count(0)
    expect(page.locator('.dig-selector[data-person-id="3"] .dig-set-spinner')).to_have_count(1)
    expect(page.locator('.dig-selector[data-person-id="1"]')).to_have_attribute(
        "data-identity", "1"
    )
    draft.rows[2].update(
        status="ready",
        sets=[
            {"title": "Third selector @ Club", "url": "https://example.test/third", "tracks": 15}
        ],
    )
    page.clock.fast_forward(1300)
    expect(page.get_by_role("link", name="Third selector @ Club")).to_be_visible()
    expect(cards).to_have_count(2)
    expect(cards.locator(".dig-set-spinner")).to_have_count(0)
    expect(page.locator('.dig-selector[data-person-id="1"]')).to_have_attribute(
        "data-identity", "1"
    )
    assert cards.locator(".dig-person-name").all_text_contents() == [
        "First selector",
        "Third selector",
    ]
    page.reload()
    expect(cards).to_have_count(2)
    expect(page.get_by_role("link", name="Third selector @ Club")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [1440, 390])
def test_manual_background_card_updates_in_place_and_survives_reload(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    calls = open_app(page)
    draft = PreparedDigDouble(
        page,
        [{"person_id": 1, "name": "Odd Mob"}],
        record=lambda method, path, body: calls.append((method, path)),
    )
    draft.pending_names.add("New Selector")
    page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.get_by_role("link", name="Odd Mob @ Test Venue")).to_be_visible()
    assert page.get_by_role("checkbox").count() == 0
    field = page.get_by_role("combobox", name="Add an artist or DJ")
    field.fill("New Selector")
    page.get_by_role("option", name="Add “New Selector”").click()
    card = page.locator('.dig-selector[data-person-id="2"]')
    expect(card.locator(".dig-set-spinner")).to_be_visible()
    expect(card).not_to_contain_text("Finding sets…")
    card.evaluate("e => e.dataset.identity = 'same-card'")
    expect(page.get_by_role("button", name="Start dig", exact=True)).to_be_enabled()
    expect(field).to_be_enabled()
    expect(page.get_by_role("button", name="Remove Odd Mob", exact=True)).to_be_enabled()
    draft.rows[-1].update(
        status="ready",
        sets=[
            {
                "title": "New Selector @ Warehouse",
                "url": "https://example.test/new",
                "recorded_at": "2026-10-20",
                "tracks": 12,
            }
        ],
    )
    expect(card.get_by_role("link", name="New Selector @ Warehouse")).to_be_visible()
    expect(card).to_have_attribute("data-identity", "same-card")
    expect(card.locator(".dig-set-spinner")).to_have_count(0)
    expect(page.locator(".dig-footer > [role=status]")).to_have_count(0)
    expect(page.get_by_role("button", name="Start dig", exact=True)).to_be_enabled()
    page.get_by_role("tab", name="History", exact=True).click()
    if width > 850:
        expect(page.locator("#inspector")).to_contain_text("Select an artist")
        expect(page.get_by_role("button", name="Start dig", exact=True)).to_have_count(0)
    else:
        expect(page.get_by_role("button", name="Start dig", exact=True)).to_be_visible()
    page.reload()
    expect(page.get_by_role("tab", name="History", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    page.get_by_role("tab", name="On Deck", exact=True).click()
    expect(page.locator(".dig-selector")).to_have_count(2)
    expect(card.get_by_role("link", name="New Selector @ Warehouse")).to_be_visible()
    assert calls.count(("POST", "/api/digs/selectors")) == 1
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    button = page.get_by_role("button", name="Start dig", exact=True).bounding_box()
    footer = page.locator(".dig-panel-controls" if width > 850 else ".dig-footer").bounding_box()
    if width > 850:
        assert abs(button["x"] - footer["x"] - footer["width"] / 4) < 1
        assert abs(button["width"] - footer["width"] / 2) < 1
    else:
        assert button["x"] + button["width"] >= footer["x"] + footer["width"] - 1


def test_remove_uses_negative_feedback_and_reconciles_lost_response(browser_page):
    page = browser_page
    open_app(page)
    draft = PreparedDigDouble(page, [{"person_id": 1, "name": "Odd Mob"}])
    draft.fail_feedback = True
    page.get_by_role("button", name="New Dig", exact=True).click()
    actions = page.locator(".dig-selector .review-actions")
    expect(actions.get_by_role("button")).to_have_count(1)
    assert actions.get_by_role("button").evaluate_all(
        "nodes => nodes.map(n => n.getAttribute('aria-label'))"
    ) == ["Remove Odd Mob"]
    expect(page.get_by_role("button", name="Dislike Odd Mob", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Remove Odd Mob", exact=True).click()
    expect(page.locator(".dig-selector")).to_have_count(0)
    assert draft.rows[0]["verdict"] == "down"
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_have_count(0)
    expect(page.get_by_role("button", name="Undo", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="Like Odd Mob", exact=True)).to_have_count(0)


@pytest.mark.parametrize("width", [1262, 390])
def test_long_dig_keeps_footer_at_viewport_edge_without_hiding_the_last_set(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 745})
    open_app(page)
    PreparedDigDouble(page, [{"person_id": i + 1, "name": f"Selector {i + 1}"} for i in range(12)])
    page.get_by_role("button", name="New Dig", exact=True).click()
    controls = page.locator(".dig-panel-controls" if width > 850 else ".dig-footer")
    expect(page.get_by_role("button", name="Start dig", exact=True)).to_be_in_viewport()
    if width <= 850:
        bounds, main = controls.bounding_box(), page.locator("main").bounding_box()
        assert abs(bounds["y"] + bounds["height"] - main["y"] - main["height"]) < 2
    page.locator("main").evaluate("e => e.scrollTop = e.scrollHeight")
    last = page.get_by_role("link", name="Selector 12 @ Test Venue")
    expect(last).to_be_in_viewport()
    if width <= 850:
        assert (
            last.bounding_box()["y"] + last.bounding_box()["height"] <= controls.bounding_box()["y"]
        )
    else:
        expect(controls).to_be_in_viewport()


@pytest.mark.parametrize("width", [1262, 390])
def test_history_filters_rows_and_only_shows_available_details(browser_page, width):
    page = browser_page
    page.clock.set_fixed_time("2026-10-28T00:00:00Z")
    page.set_viewport_size({"width": width, "height": 745})
    open_app(page)
    PreparedDigDouble(page, [{"person_id": 1, "name": "Odd Mob"}])
    rows = [
        {
            "person_id": i + 2,
            "name": name,
            "checked_at": "2026-10-22",
            "waiting_until": "2026-10-29",
            "set_count": len(sets),
            "sets": sets,
            "recommendations": None,
        }
        for i, (name, sets) in enumerate(
            [
                (
                    "VNSSA",
                    [{"title": "VNSSA @ Warehouse", "url": "https://example.test/warehouse"}],
                ),
                ("Anti Up", []),
                ("A.M.C", [{"title": "A.M.C @ Let It Roll", "url": "https://example.test/roll"}]),
            ]
        )
    ]
    rows[0]["profile_url"] = "https://example.test/vnssa"
    rows[0]["recommendations"] = []

    def history(route):
        search = parse_qs(urlsplit(route.request.url).query).get("contains", [""])[0]
        matches = [row for row in rows if search.casefold() in row["name"].casefold()]
        route.fulfill(json={"items": matches, "total": len(matches)})

    page.route("**/api/people/history?*", history)
    page.get_by_role("button", name="New Dig", exact=True).click()
    start = page.get_by_role("button", name="Start dig", exact=True)
    expect(start).to_be_in_viewport()
    link = page.get_by_role("link", name="Odd Mob @ Test Venue")
    expect(link).to_have_attribute("href", "https://example.test/1")
    assert "underline" in link.evaluate("e => getComputedStyle(e).textDecorationLine")
    if width > 700:
        assert start.bounding_box()["y"] < 500
    page.get_by_role("tab", name="History", exact=True).click()
    expect(page.get_by_role("combobox", name="Add an artist or DJ")).to_have_count(0)
    expect(page.locator(".dig-history-person")).to_have_count(3)
    expect(
        page.locator(".dig-history").get_by_role("button", name="Add", exact=False)
    ).to_have_count(3)
    expect(page.get_by_role("link", name="Open VNSSA profile")).to_have_count(0)
    expect(page.locator(".dig-history-metadata dt")).to_have_text(
        ["Last dig:", "Sets checked:", "Recommended:", "Cooldown until:"] * 3
    )
    for key in page.locator(".dig-history-metadata dt").all() if width > 700 else []:
        assert key.evaluate(
            "e => e.getBoundingClientRect().height <= parseFloat(getComputedStyle(e).lineHeight) + 1"
        )
    image = page.locator(".dig-history-person .person-card-image").first
    assert "linear-gradient" in image.evaluate("e => getComputedStyle(e).maskImage")
    assert image.evaluate("e => getComputedStyle(e).borderRadius") == "0px"
    if width > 700:
        assert (
            max(
                page.locator(".dig-history-heading").nth(i).bounding_box()["height"]
                for i in range(3)
            )
            <= 80
        )
    summary = page.locator(".dig-history-summary").first
    trigger = summary.get_by_role("button", name="View last dig for VNSSA", exact=True)
    original_height = summary.bounding_box()["height"]
    if width <= 700:
        heading = summary.locator(".dig-history-heading").bounding_box()
        toggle = summary.locator(".dig-history-add").bounding_box()
        assert abs(toggle["y"] - summary.bounding_box()["y"] - 16) < 1
        assert abs(heading["y"] + heading["height"] / 2 - toggle["y"] - toggle["height"] / 2) < 1
        facts = summary.locator(".dig-history-metadata > div").all()
        assert abs(facts[0].bounding_box()["y"] - facts[1].bounding_box()["y"]) < 1
        assert facts[1].bounding_box()["x"] > facts[0].bounding_box()["x"]
        assert (
            abs(
                facts[0].locator("dd").bounding_box()["x"]
                - facts[2].locator("dd").bounding_box()["x"]
            )
            < 1
        )
    summary.click(position={"x": 12, "y": 12})
    panel = page.locator(".dig-history-sheet" if width < 850 else "#inspector")
    expect(panel.get_by_role("heading", name="VNSSA", exact=True)).to_be_visible()
    expect(panel.get_by_role("link", name="VNSSA @ Warehouse")).to_be_visible()
    expect(panel.get_by_text("No recommendations from this dig.")).to_be_visible()
    expect(page.locator(".dig-history-person .dig-history-content")).to_have_count(0)
    assert summary.bounding_box()["height"] == original_height
    if width < 850:
        page.get_by_role("button", name="Back to history").click()
    expect(trigger).to_have_attribute("aria-pressed", "true")
    trigger.focus()
    trigger.press("Enter")
    if width < 850:
        page.get_by_role("button", name="Back to history").click()
    page.get_by_role("button", name="View last dig for A.M.C", exact=True).click()
    expect(panel.get_by_role("link", name="A.M.C @ Let It Roll")).to_be_visible()
    expect(
        panel.get_by_text("Recommendations weren't recorded for this older dig.")
    ).to_be_visible()
    expect(page.get_by_role("link", name="VNSSA @ Warehouse")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=f"/tmp/crate-dig-history-{width}.png", full_page=True)
    if width < 850:
        page.get_by_role("button", name="Back to history").click()
    page.clock.set_fixed_time("2026-10-30T00:00:00Z")
    field = page.get_by_role("combobox", name="Search history")
    field.fill("anti")
    page.get_by_role("option", name="Contains “anti”", exact=True).click()
    expect(page.locator(".dig-history-person")).to_have_count(1)
    expect(page.locator(".dig-history-person strong")).to_have_text("Anti Up")
    expect(page.locator(".dig-history-metadata dt")).to_have_text(
        ["Last dig:", "Sets checked:", "Recommended:"]
    )
    if width > 850:
        expect(page.locator("#inspector h2")).to_have_text("Anti Up")
    else:
        expect(page.locator(".dig-history-detail")).to_have_count(0)
    page.get_by_role("button", name="Remove Contains: anti filter", exact=True).click()
    field.fill("missing")
    page.get_by_role("option", name="Contains “missing”", exact=True).click()
    expect(page.get_by_text("Your completed digs will appear here.")).to_be_visible()
    page.get_by_role("button", name="Reset", exact=True).click()
    expect(page.locator(".dig-history-person")).to_have_count(3)


def test_empty_automatic_results_are_hidden_and_manual_errors_remain_actionable(browser_page):
    page = browser_page
    open_app(page)
    draft = PreparedDigDouble(page, [{"person_id": 1, "name": "Empty automatic"}])
    draft.rows[0].update(status="empty", sets=[])
    draft.add(
        {"person_id": 2, "name": "Manual empty", "manual": True, "status": "empty", "sets": []}
    )
    draft.add(
        {
            "person_id": 3,
            "name": "Manual failed",
            "manual": True,
            "status": "failed",
            "error": "Source unavailable",
            "sets": [],
        }
    )
    page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.locator(".dig-selector-heading strong")).to_have_text(
        ["Manual empty", "Manual failed"]
    )
    remove = page.get_by_role("button", name="Remove Manual empty", exact=True)
    expect(remove).to_be_visible()
    expect(page.get_by_role("button", name="Retry", exact=True)).to_be_visible()
    expect(page.get_by_text("Couldn’t check sets. Please try again.")).to_be_visible()
    expect(page.get_by_role("button", name="Start dig", exact=True)).to_be_disabled()
    remove.click()
    expect(page.locator(".dig-selector-heading strong")).to_have_text(["Manual failed"])
    assert draft.rows[1]["removed"]
    assert draft.rows[1]["verdict"] is None
    expect(page.get_by_role("button", name="Undo", exact=True)).to_have_count(0)


@pytest.mark.parametrize("preference", [None, "favourite"])
def test_real_api_empty_removal_preserves_preference_after_lost_response(
    browser_page, prepared, preference
):
    services, source = prepared
    source.results["Manual empty"] = []
    services.digs_add("Manual empty")
    services.digs_prepare(queued_only=True)
    if preference:
        services.prefs_set("Manual empty", "dj", preference)
    before = services.prefs_list("dj")
    page = browser_page
    with TestClient(create_app(services, token="fixture"), base_url="http://crate.test") as client:

        def route(route):
            url = urlsplit(route.request.url)
            response = client.request(
                route.request.method,
                url.path + (f"?{url.query}" if url.query else ""),
                content=route.request.post_data,
                headers=route.request.headers,
            )
            fulfil_web_response(
                route,
                response,
                status=500 if route.request.method == "DELETE" else response.status_code,
            )

        page.route("**/*", route)
        page.goto("http://crate.test/?view=dig")
        expect(page.get_by_text("No new sets", exact=True)).to_be_visible()
        page.get_by_role("button", name="Remove Manual empty", exact=True).click()
        expect(page.locator(".dig-selector")).to_have_count(0)
        expect(page.get_by_role("button", name="Undo", exact=True)).to_have_count(0)
        assert services.prefs_list("dj") == before
        state = services.digs_show()["selectors"][0]
        assert state["removed"] and not state["included"] and state["verdict"] is None
        with services.db.read() as conn:
            assert not conn.execute("SELECT 1 FROM selector_cooldowns").fetchone()
        assert source.calls == ["Manual empty"]
        page.reload()
        expect(page.locator(".dig-selector")).to_have_count(0)
        assert services.prefs_list("dj") == before


@pytest.mark.parametrize("status", ["blocked", "failed", "ready", "empty"])
def test_reopening_partial_dig_tops_up_without_retrying_saved_selector(browser_page, status):
    page = browser_page
    calls = open_app(page)
    draft = PreparedDigDouble(
        page,
        [{"person_id": 1, "name": "Saved selector", "manual": True}],
        record=lambda method, path, body: calls.append((method, path)),
    )
    draft.rows[0].update(status=status, checked_at="2000-01-01", error="Previous error")
    if status != "ready":
        draft.rows[0]["sets"] = []
    original = draft.rows[0].copy()

    def prepare(route):
        calls.append((route.request.method, "/api/digs/prepare"))
        assert route.request.post_data_json == {"source": "test", "refresh": False}
        draft.add({"person_id": 2, "name": "Next selector"})
        route.fulfill(status=202, json=draft.snapshot())

    page.route("**/api/digs/prepare", prepare)
    for _ in range(2):
        page.get_by_role("button", name="New Dig", exact=True).click()
        expect(page.locator(".dig-person-name")).to_have_text(["Saved selector", "Next selector"])
        page.get_by_role("button", name="Listen", exact=True).click()
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.reload()
    expect(page.locator(".dig-person-name")).to_have_text(["Saved selector", "Next selector"])
    assert draft.rows[0] == original
    assert calls.count(("POST", "/api/digs/prepare")) == 1
    assert ("POST", "/api/digs/selectors") not in calls


def test_on_deck_landing_and_reload_fill_only_vacant_automatic_slots(browser_page):
    page = browser_page
    open_app(page)
    draft = PreparedDigDouble(
        page, [{"person_id": i, "name": f"Selector {i}"} for i in range(1, 14)]
    )
    draft.target_count = 14
    calls = []

    def prepare(route):
        calls.append(route.request.post_data_json)
        active = sum(r["included"] and not r["removed"] for r in draft.rows)
        for _ in range(draft.target_count - active):
            pid = len(draft.rows) + 1
            draft.add({"person_id": pid, "name": f"Selector {pid}"})
        route.fulfill(status=202, json=draft.snapshot())

    page.route("**/api/digs/prepare", prepare)
    page.goto("http://crate.test/?view=dig&tab=history")
    expect(page.get_by_role("combobox", name="Search history")).to_be_visible()
    assert calls == []
    page.get_by_role("tab", name="On Deck", exact=True).click()
    expect(page.locator(".dig-selector")).to_have_count(14)
    assert len(calls) == 1
    draft.rows[0].update(included=False, removed=True)
    draft.rows[1].update(included=False, removed=True)
    page.reload()
    expect(page.locator(".dig-person-name")).to_have_text([f"Selector {i}" for i in range(3, 17)])
    assert len(calls) == 2
    page.reload()
    expect(page.locator(".dig-selector")).to_have_count(14)
    assert len(calls) == 2


def test_opening_new_dig_still_prepares_a_draft_once(browser_page):
    page = browser_page
    calls = open_app(page)
    draft = PreparedDigDouble(
        page,
        record=lambda method, path, body: calls.append((method, path)),
    )
    draft.exists = False

    def prepare(route):
        calls.append((route.request.method, "/api/digs/prepare"))
        draft.exists = True
        route.fulfill(status=202, json=draft.snapshot())

    page.route("**/api/digs/prepare", prepare)
    page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.locator(".dig-person-name")).to_have_text("Selector")
    page.get_by_role("button", name="Listen", exact=True).click()
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.reload()
    expect(page.locator(".dig-person-name")).to_have_text("Selector")
    assert calls.count(("POST", "/api/digs/prepare")) == 1


@pytest.mark.parametrize(
    "error,message",
    [
        ("Source challenge", "The source requires verification. Restore access, then retry."),
        (
            "Source limited due to overuse",
            "The source has limited this connection due to overuse. Restore access before retrying.",
        ),
    ],
)
@pytest.mark.parametrize("width", [1440, 390])
def test_blocked_search_can_retry_without_a_timed_pause(browser_page, error, message, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    calls = open_app(page)
    draft = PreparedDigDouble(
        page,
        [
            {
                "person_id": 1,
                "name": "Blocked selector",
                "status": "blocked",
                "sets": [],
                "error": error,
            }
        ],
        record=lambda method, path, body: calls.append((method, path)),
    )
    snapshot = draft.snapshot
    draft.snapshot = lambda: (
        snapshot()
        | {
            "blocked_until": "2099-10-23T00:00:00+00:00",
            "verification_url": "https://example.test/unblock",
        }
    )
    page.get_by_role("button", name="New Dig", exact=True).click()
    status = page.locator(".dig-selector-error [data-slot=alert-description]")
    expect(status.locator("p")).to_have_text(message)
    expect(page.get_by_role("link", name="Restore access")).to_have_attribute(
        "href", "https://example.test/unblock"
    )
    expect(page.get_by_text("Complete it on the server", exact=False)).to_have_count(0)
    expect(status).not_to_have_attribute("title")
    status.locator("p").hover()
    expect(page.get_by_role("tooltip")).to_have_text(error)
    page.keyboard.press("Escape")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    expect(page.get_by_text("Searching is paused", exact=False)).to_have_count(0)
    retry = page.get_by_role("button", name="Retry", exact=True)
    expect(retry).to_be_enabled()
    retry.click()
    assert ("POST", "/api/digs/selectors") in calls
    expect(page.get_by_role("button", name="Refresh sets", exact=True)).to_have_count(0)


def test_real_api_removal_lowers_selector_preference(browser_page, prepared):
    services, source = prepared
    own(services.db, "Known - Owned")
    page = browser_page
    with TestClient(create_app(services, token="fixture"), base_url="http://crate.test") as client:

        def route(route):
            url = urlsplit(route.request.url)
            assert url.netloc == "crate.test"
            response = client.request(
                route.request.method,
                url.path + (f"?{url.query}" if url.query else ""),
                content=route.request.post_data,
                headers=route.request.headers,
            )
            fulfil_web_response(route, response)

        page.route("**/*", route)
        page.goto("http://crate.test/?view=dig")
        expect(page.get_by_role("link", name="Known @ Test Venue 2026-10-01")).to_be_visible()
        source.hold = True
        page.get_by_role("combobox", name="Add an artist or DJ").fill("Manual")
        page.get_by_role("option", name="Add “Manual”").click()
        expect(
            page.locator(".dig-selector").filter(has_text="Manual").locator(".dig-set-spinner")
        ).to_be_visible()
        page.get_by_role("button", name="Remove Known", exact=True).click()
        expect(page.get_by_role("button", name="Remove Known", exact=True)).to_have_count(0)
        assert [(p["name"], p["preference"]) for p in services.prefs_list("dj")] == [
            ("Known", "less")
        ]
        expect(page.get_by_role("button", name="Undo", exact=True)).to_have_count(0)
        source.release.set()
        expect(page.get_by_role("link", name="Manual @ Test Venue 2026-10-01")).to_be_visible()
        expect(page.get_by_role("button", name="Start dig", exact=True)).to_be_enabled()
        page.get_by_role("button", name="Start dig", exact=True).click()
        expect(page.get_by_role("button", name="Next Dig", exact=True)).to_be_visible()
        expect(page.locator("#heading")).to_have_text("On Deck")
        assert source.calls == ["Known", "Manual"]
        with services.db.read() as conn:
            assert [r[0] for r in conn.execute("SELECT title FROM tracklists")] == [
                "Manual @ Test Venue 2026-10-01"
            ]
        page.context.close()


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("reduced", [False, True])
def test_removing_cards_collapses_the_gap_and_preserves_feedback(browser_page, width, reduced):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    open_app(page)
    draft = PreparedDigDouble(page, [{"person_id": i, "name": f"Selector {i}"} for i in (1, 2, 3)])
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.evaluate("""() => {
        document.documentElement.style.setProperty('--motion-panel', '600ms');
        document.documentElement.style.setProperty('--ease-standard', 'linear');
    }""")
    cards = page.locator(".dig-selector")
    expect(cards).to_have_count(3)
    first = cards.first.bounding_box()
    next_y = cards.nth(1).bounding_box()["y"]
    toggle = page.get_by_role("button", name="Remove Selector 1", exact=True)
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(toggle).to_have_class(re.compile("dig-membership-toggle"))
    expect(toggle.locator("svg")).to_have_class(re.compile("lucide-pickaxe"))
    toggle.evaluate("e => e.click()")
    if not reduced:
        page.wait_for_function("document.getAnimations().some(a => a.id === 'dig-card-remove')")
        state = page.evaluate("""() => {
            const animation = document.getAnimations().find(a => a.id === 'dig-card-remove');
            animation.pause();
            animation.currentTime = 300;
            const cards = document.querySelectorAll('.dig-selector');
            return {
                duration: animation.effect.getTiming().duration,
                height: cards[0].getBoundingClientRect().height,
                opacity: Number(getComputedStyle(cards[0]).opacity),
                nextY: cards[1].getBoundingClientRect().y,
            };
        }""")
        expect(toggle).to_have_attribute("aria-pressed", "false")
        assert state["duration"] == 600
        assert 0 < state["height"] < first["height"]
        assert 0 < state["opacity"] < 1
        assert first["y"] < state["nextY"] < next_y
        expect(page.get_by_role("button", name="Start dig", exact=True)).to_be_disabled()
        page.evaluate("document.getAnimations().find(a => a.id === 'dig-card-remove').play()")
    else:
        assert not page.evaluate("document.getAnimations().some(a => a.id === 'dig-card-remove')")
    expect(cards).to_have_count(2)
    assert abs(cards.first.bounding_box()["y"] - first["y"]) < 1
    assert draft.rows[0]["verdict"] == "down"
    assert not draft.rows[0]["removed"]
    expect(page.get_by_role("button", name="Undo", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Remove Selector 2", exact=True).click()
    expect(cards).to_have_count(1)
    assert draft.rows[1]["verdict"] == "down"


def test_navigating_during_card_exit_still_saves_the_removal(browser_page):
    page = browser_page
    page.emulate_media(reduced_motion="no-preference")
    open_app(page)
    draft = PreparedDigDouble(page, [{"person_id": 1, "name": "Odd Mob"}])
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.evaluate("document.documentElement.style.setProperty('--motion-panel', '5s')")
    page.get_by_role("button", name="Remove Odd Mob", exact=True).evaluate("e => e.click()")
    page.wait_for_function("document.getAnimations().some(a => a.id === 'dig-card-remove')")
    page.get_by_role("button", name="Listen", exact=True).click()
    page.wait_for_function("!document.querySelector('.dig-editor')")
    page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.locator(".dig-selector")).to_have_count(0)
    assert draft.rows[0]["verdict"] == "down"
    assert not page.evaluate("document.getAnimations().some(a => a.id === 'dig-card-remove')")


@pytest.mark.parametrize("width", [2135, 1440, 390])
def test_dig_panel_hosts_controls_progress_and_results(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    page.clock.install()
    open_app(page)
    PreparedDigDouble(page, [{"person_id": i, "name": f"Selector {i}"} for i in range(1, 7)])
    page.get_by_role("button", name="New Dig", exact=True).click()
    cards = page.locator(".dig-selector")
    expect(cards).to_have_count(6)
    page.wait_for_function("!document.activeViewTransition")
    first, second = cards.nth(0).bounding_box(), cards.nth(1).bounding_box()
    if width > 2000:
        assert abs(first["y"] - second["y"]) < 1
        assert second["x"] > first["x"] + first["width"]
    else:
        assert second["y"] > first["y"]
    panel = page.locator("#inspector .dig-run-panel" if width > 850 else ".dig-footer")
    start = panel.get_by_role("button", name="Start dig", exact=True)
    expect(start).to_be_visible()
    expect(start).to_have_attribute("data-variant", "outline")
    controls = page.locator(".dig-panel-controls" if width > 850 else ".dig-footer")
    if width > 850:
        button, bounds = start.bounding_box(), controls.bounding_box()
        assert abs(button["width"] - bounds["width"] / 2) < 1
        assert abs(button["x"] - bounds["x"] - bounds["width"] / 4) < 1
        expect(panel.get_by_role("heading", name="New Dig", exact=True)).to_be_visible()
        expect(panel.locator(".dig-run-counts dt")).to_have_text(["Artists", "Sets"])
        counts = panel.locator(".dig-run-counts > div")
        assert abs(counts.nth(0).bounding_box()["y"] - counts.nth(1).bounding_box()["y"]) < 1
        assert (
            abs(counts.nth(0).bounding_box()["width"] - counts.nth(1).bounding_box()["width"]) < 1
        )
        expect(page.locator("main .dig-footer")).to_have_count(0)
    else:
        assert start.bounding_box()["width"] < controls.bounding_box()["width"] / 2
    panel.get_by_role("button", name="Start dig", exact=True).click()
    expect(panel.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
    expect(page.locator("main > .screen-content > #run")).to_have_count(0)
    page.clock.fast_forward(1300)
    expect(page.locator("#heading")).to_have_text("On Deck")
    result = page.locator("main #run")
    expect(page.locator("#inspector #run")).to_have_count(0)
    expect(result).to_have_count(0)
    page.clock.fast_forward(8100)
    expect(result).to_have_count(0)


@pytest.mark.parametrize("reduced", [False, True])
def test_two_column_removal_moves_cards_across_columns(browser_page, reduced):
    page = browser_page
    page.set_viewport_size({"width": 2135, "height": 1000})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    open_app(page)
    PreparedDigDouble(page, [{"person_id": i, "name": f"Selector {i}"} for i in range(1, 5)])
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.wait_for_function("!document.activeViewTransition")
    page.evaluate("document.documentElement.style.setProperty('--motion-panel', '600ms')")
    cards = page.locator(".dig-selector")
    expect(cards).to_have_count(4)
    old_first = cards.first.bounding_box()
    old_second = cards.nth(1).bounding_box()
    page.get_by_role("button", name="Remove Selector 1", exact=True).click()
    expect(cards).to_have_count(3)
    if not reduced:
        page.wait_for_function("document.getAnimations().some(a => a.id === 'dig-card-move')")
        for animation in page.evaluate(
            "document.getAnimations().filter(a => a.id === 'dig-card-move').map(a => a.effect.getTiming().duration)"
        ):
            assert animation == 600
        page.wait_for_function("!document.getAnimations().some(a => a.id === 'dig-card-move')")
    else:
        assert not page.evaluate("document.getAnimations().some(a => a.id === 'dig-card-move')")
    new_first = cards.first.bounding_box()
    assert abs(new_first["x"] - old_first["x"]) < 1
    assert abs(new_first["y"] - old_first["y"]) < 1
    assert new_first["x"] < old_second["x"]


@pytest.mark.parametrize("width", [2135, 390])
def test_active_dig_restores_progress_after_navigation_and_reload(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    page.clock.install()
    calls = open_app(page, run_status="running")
    draft = PreparedDigDouble(
        page,
        [{"person_id": 1, "name": "Odd Mob"}],
        record=lambda method, path, body: calls.append((method, path)),
    )
    state = {"started": False, "status": "running", "submissions": 0}
    snapshot = draft.snapshot
    draft.snapshot = lambda: (
        snapshot()
        | {
            "locked": state["started"] and state["status"] == "running",
            "busy": state["started"] and state["status"] == "running",
            "imported": state["started"] and state["status"] == "done",
        }
    )

    def runs(route):
        if route.request.method == "POST":
            if route.request.post_data_json["kind"] == "digs-start":
                state["started"] = True
                state["submissions"] += 1
            route.fallback()
        else:
            route.fulfill(
                json=[{"id": 1, "kind": "digs-start", "status": state["status"]}]
                if state["started"]
                else []
            )

    def progress(route):
        route.fulfill(
            json={
                "id": 1,
                "kind": "digs-start",
                "status": state["status"],
                "events": [{"event": "ranking", "line": "Assessing new tracks"}],
                "result": {"queue": {"items": [], "total": 0}} if state["status"] == "done" else {},
            }
        )

    page.route("**/api/runs", runs)
    page.route("**/api/runs/1", progress)
    page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.get_by_role("button", name="Start dig", exact=True)).to_be_enabled()
    preparations = calls.count(("POST", "/api/digs/prepare"))
    toggle = page.locator(".dig-selector .dig-membership-toggle")
    expect(toggle.locator(".lucide-pickaxe")).to_be_visible()
    page.get_by_role("button", name="Start dig", exact=True).click()
    expect(page.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
    expect(toggle).to_have_accessible_name("Digging for Odd Mob")
    expect(toggle).to_have_attribute("aria-busy", "true")
    expect(toggle.locator(".lucide-loader-circle")).to_be_visible()
    expect(toggle.locator(".lucide-pickaxe")).to_have_count(0)
    page.clock.fast_forward(1300)
    expect(page.locator("#run")).to_contain_text("Assessing new tracks")
    for _ in range(2):
        page.get_by_role("button", name="Listen", exact=True).click()
        toast = page.locator('[data-slot="toast"]')
        expect(toast).to_have_attribute("data-type", "loading")
        expect(toast).to_contain_text("Assessing new tracks")
        expect(toast.get_by_role("button", name="View dig", exact=True)).to_have_count(0)
        page.get_by_role("button", name="New Dig", exact=True).click()
        expect(page.locator("#run")).to_be_visible()
        expect(page.locator("#run")).to_contain_text("Assessing new tracks")
        expect(page.get_by_text("Another task is running.", exact=False)).to_have_count(0)
        expect(page.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
    expect(page.get_by_role("button", name="View activity", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Activity", exact=True).click()
    page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.locator("#run")).to_be_visible()
    expect(page.locator("#run")).to_contain_text("Assessing new tracks")
    assert calls.count(("POST", "/api/digs/prepare")) == preparations
    assert state["submissions"] == 1
    page.reload()
    expect(page.locator("#run")).to_be_visible()
    expect(page.locator("#run")).to_contain_text("Assessing new tracks")
    expect(page.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
    expect(toggle.locator(".lucide-loader-circle")).to_be_visible()
    assert calls.count(("POST", "/api/digs/prepare")) == preparations
    assert state["submissions"] == 1
    page.get_by_role("button", name="Listen", exact=True).click()
    expect(page.locator('[data-slot="toast"]')).to_have_attribute("data-type", "loading")
    state["status"] = "done"
    page.clock.fast_forward(1300)
    toast = page.locator('[data-slot="toast"]')
    expect(toast).to_contain_text("Dig complete.")
    page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.locator("#heading")).to_have_text("On Deck")
    expect(toggle.locator(".lucide-pickaxe")).to_be_visible()
    expect(toggle).to_have_attribute("aria-busy", "false")
    result = page.locator("main #run")
    expect(page.locator("#inspector #run")).to_have_count(0)
    expect(result).to_have_count(0)


def test_completed_dig_moves_artists_to_history_without_assessment_nag_after_reload(
    browser_page, prepared, monkeypatch
):
    services, source = prepared
    services.digs_add("Manual")
    services.digs_prepare(queued_only=True)
    online_calls = []
    model_calls = []
    monkeypatch.setattr(services, "model_train", lambda **kwargs: model_calls.append(True) or {})

    def queue(*args, offline=False, **kwargs):
        if not offline:
            online_calls.append(True)
        missing = len(online_calls) < 2
        return {
            "items": [],
            "total": 0,
            "notes": [],
            "assessment": {
                "ready": 2 if missing else 3,
                "withheld": 1 if missing else 0,
                "judge_enabled": True,
                "status": "partial" if missing else "ready",
            },
        }

    monkeypatch.setattr(services, "queue_list", queue)
    page = browser_page
    with TestClient(create_app(services, token="fixture"), base_url="http://crate.test") as client:

        def route(route):
            url = urlsplit(route.request.url)
            response = client.request(
                route.request.method,
                url.path + (f"?{url.query}" if url.query else ""),
                content=route.request.post_data,
                headers=route.request.headers,
            )
            fulfil_web_response(route, response)

        page.route("**/*", route)
        page.goto("http://crate.test/?view=dig")
        page.get_by_role("button", name="Start dig", exact=True).click()
        expect(page.get_by_role("button", name="Next Dig", exact=True)).to_be_visible()
        expect(page.locator("#heading")).to_have_text("On Deck")
        expect(page.get_by_role("button", name="Retry missing assessments")).to_have_count(0)
        page.get_by_role("button", name="Next Dig", exact=True).click()
        expect(page.locator(".dig-selector")).to_have_count(0)
        page.get_by_role("tab", name="History", exact=True).click()
        expect(page.locator(".dig-history").get_by_text("Manual", exact=True)).to_be_visible()
        page.reload()
        retry = page.get_by_role("button", name="Retry missing assessments")
        expect(retry).to_have_count(0)
        page.get_by_role("button", name="Artists", exact=True).click()
        expect(retry).to_have_count(0)
        page.get_by_role("button", name="New Dig", exact=True).click()
        expect(retry).to_have_count(0)
        assert len(online_calls) == 0  # The final queue read is cache-only.
        assert len(model_calls) == 0  # Ordinary digs reuse fitted coefficients.
        assert source.calls == ["Manual"]
        page.context.close()


def test_automatic_selector_being_prepared_is_visible_with_set_spinner(browser_page):
    page = browser_page
    open_app(page)
    PreparedDigDouble(
        page, [{"person_id": 1, "name": "Next selector", "status": "preparing", "sets": []}]
    )
    page.get_by_role("button", name="New Dig", exact=True).click()
    card = page.locator(".dig-selector")
    expect(card).to_have_count(1)
    expect(card.locator("strong")).to_have_text("Next selector")
    expect(card.locator(".dig-set-spinner")).to_be_visible()
    expect(page.get_by_text("No sets available", exact=False)).to_have_count(0)


def test_missing_assessments_do_not_show_a_retry_prompt(browser_page):
    page = browser_page
    open_app(page, queue={"assessment": {"ready": 1, "withheld": 1, "judge_enabled": True}})
    expect(page.get_by_role("button", name="Retry missing assessments")).to_have_count(0)
    expect(page.get_by_text("awaiting assessment", exact=False)).to_have_count(0)
