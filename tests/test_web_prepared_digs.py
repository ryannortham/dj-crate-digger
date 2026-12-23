"""Prepared dig interactions use durable server-shaped doubles, never live sources."""

from urllib.parse import parse_qs, urlsplit

from auth_helpers import OwnerClient as TestClient
from auth_helpers import create_owner_app as create_app
from playwright.sync_api import expect
from test_prepared_digs import prepared as prepared
from test_web_browser import open_app
from test_web_review_controls import swipe
from web_helpers import PreparedDigDouble, fulfil_web_response, resize_and_settle, settle


def _click_card_body(page, card):
    """Click away from the name, set links and controls, then check the forward slide."""
    page.wait_for_function("!document.activeViewTransition")
    page.evaluate("""() => {
        document.documentElement.style.setProperty('--motion-content', '600ms');
        document.documentElement.style.setProperty('--ease-standard', 'linear');
    }""")
    expect(card).to_have_css("transition-duration", "0.6s")
    box = card.bounding_box()
    # Stay clear of the set links in the middle of the card.
    card.click(position={"x": box["width"] * 0.15, "y": box["height"] * 0.30})
    page.wait_for_function("""() => ['page-in', 'page-out'].every(name =>
        document.getAnimations().some(a => a.animationName === name &&
            a.effect.getTiming().duration === 600 && a.effect.getTiming().easing === 'linear' &&
            new DOMMatrix(a.effect.getKeyframes().find(f => f.opacity === '0').transform).m41 ===
                (name === 'page-in' ? 24 : -24)))""")
    page.wait_for_function("!document.activeViewTransition")


def test_history_paginates_on_scroll_and_keeps_rows_when_the_next_page_fails(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 320, "height": 568})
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
    held = []
    page.route("**/api/people/history?*", lambda route: held.append(route), times=1)
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.get_by_role("tab", name="History", exact=True).click()
    loading = page.get_by_role("status", name="Loading dig history…")
    expect(loading).to_be_visible()
    expect(page.locator(".dig-history-list > *")).to_have_count(0)
    assert loading.bounding_box()["height"] <= 44
    history(held.pop())
    cards = page.locator(".dig-history-person")
    expect(cards).to_have_count(30)
    expect(loading).to_have_count(0)
    resize_and_settle(page, 390, 900)
    expect(page.get_by_role("button", name="Show more", exact=True)).to_have_count(0)
    toggle = cards.first.locator(".dig-history-select")
    expect(toggle).to_have_attribute("aria-pressed", "false")
    page.emulate_media(reduced_motion="no-preference")
    _click_card_body(page, cards.first)
    expect(page.get_by_role("button", name="Sets · 1", exact=True)).to_have_attribute(
        "aria-expanded", "false"
    )
    page.get_by_role("button", name="Sets · 1", exact=True).click()
    expect(page.get_by_role("link", name="Set 1", exact=True)).to_be_visible()
    assert reads == [("", 0)]
    page.get_by_role("button", name="Back to history").click()
    expect(toggle).to_be_focused()
    page.wait_for_function("!document.activeViewTransition")
    page.emulate_media(reduced_motion="reduce")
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
    panel = page.get_by_role("region", name="Last dig")
    panel.get_by_role("button", name="Sets · 1", exact=True).click()
    expect(panel.get_by_role("link", name="Set 65", exact=True)).to_be_visible()
    panel.get_by_role("button", name="Sets · 1", exact=True).click()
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
    expect(page.get_by_role("region", name="Last dig")).to_have_count(0)
    selected.click()
    expect(panel.get_by_role("heading", name="DJ 065", exact=True)).to_be_visible()
    expect(panel.get_by_role("button", name="Sets · 1", exact=True)).to_have_attribute(
        "aria-expanded", "false"
    )
    page.get_by_role("button", name="Back to history").click()
    page.get_by_role("combobox", name="Search history").fill("DJ 06")
    page.get_by_role("combobox", name="Search history").press("Enter")
    expect(cards).to_have_count(10)
    assert all("DJ 06" in name for name in cards.locator("strong").all_text_contents())
    assert reads[-1] == ("DJ 06", 0)
    expect(page.get_by_role("status", name="Loading more history")).to_have_count(0)
    page.wait_for_function(
        "JSON.parse(history.state?.digHistory?.search || '[]')[0]?.value === 'DJ 06'"
    )
    page.reload()
    expect(page.get_by_role("combobox", name="Search history")).to_have_value("DJ 06")
    expect(cards).to_have_count(10)


def _assert_deck_artist_alignment(row, *, truncated):
    # Empty inline blocks sit on the text baseline. The centre of a line box
    # differs from the baseline by a font-dependent amount.
    geometry = row.evaluate("""row => {
        const baseline = label => {
            const marker = document.createElement("span");
            marker.style.cssText = "display:inline-block; width:0; height:0; vertical-align:baseline";
            label.append(marker);
            const y = marker.getBoundingClientRect().top;
            marker.remove();
            return y;
        };
        const bounds = selector => row.querySelector(selector).getBoundingClientRect();
        const name = row.querySelector(".dig-person-name");
        const card = row.getBoundingClientRect();
        const tile = bounds(".deck-choice");
        const track = getComputedStyle(row.querySelector(".deck-choice"), "::before");
        const title = name.getBoundingClientRect();
        const summary = bounds(".portrait-card-summary");
        const dig = bounds('.deck-choice [value="dig"]');
        const pass = bounds('.deck-choice [value="pass"]');
        const pills = Array.from(row.querySelectorAll(
            '[aria-label="Genres"] [data-slot="badge"]'
        ), el => el.getBoundingClientRect());
        return {
            truncated: name.scrollWidth > name.clientWidth,
            overflow: getComputedStyle(name).textOverflow,
            height: card.height,
            left: [summary.left, pills[0].left],
            baselines: [baseline(name), ...Array.from(row.querySelectorAll(
                '[aria-label="Genres"] [data-slot="badge-label"]'
            ), baseline)],
            insets: [
                card.right - summary.right,
                card.bottom - tile.bottom + parseFloat(track.bottom),
                card.right - tile.right + parseFloat(track.right),
                pills[0].left - title.right,
                ...pills.map(pill => card.bottom - pill.bottom),
            ],
            choiceCentres: [dig.top + dig.height / 2, pass.top + pass.height / 2],
            horizontal: pass.right <= dig.left && dig.width === pass.width,
            gaps: [
                summary.left - title.right, tile.top - summary.bottom + parseFloat(track.top),
                pills[0].top - summary.bottom,
                ...pills.flatMap(pill => [card.bottom - pill.bottom, tile.left - pill.right]),
            ],
        };
    }""")
    assert geometry["height"] == 92
    assert geometry["truncated"] == truncated
    assert geometry["overflow"] == "ellipsis"
    assert min(geometry["gaps"]) > 0, geometry
    assert geometry["horizontal"]
    assert geometry["insets"][0] == 8
    for key in ("left", "baselines", "insets", "choiceCentres"):
        values = geometry[key]
        assert max(values) - min(values) < 0.5, (key, values)


def _check_phone_deck_layout(page, genres):
    start = page.get_by_role("button", name="Start dig", exact=True)
    row = page.locator("[data-media-card=portrait]").nth(1)
    tags = row.get_by_role("list", name="Genres").locator("[data-genre-tag]")
    toggle = row.get_by_role("radio", name="Dig for Selector 2")
    expect(toggle).to_have_attribute("aria-checked", "true")
    expect(toggle.locator(".lucide-pickaxe")).to_be_visible()
    group = row.get_by_role("radiogroup", name="Selection for Selector 2")
    expect(group).to_have_attribute("aria-orientation", "horizontal")
    expect(group.get_by_role("radio")).to_have_count(2)
    passed = group.get_by_role("radio", name="Pass on Selector 2")
    expect(passed.locator(".lucide-hand")).to_be_visible()
    expect(passed).not_to_be_checked()
    for width in (390, 320, 430):
        resize_and_settle(page, width, 844)
        expect(start).to_be_in_viewport(ratio=1)
        _assert_labelled_deck_choice(row, icons=width != 320)
        portrait = row.locator(".portrait").bounding_box()
        card = row.bounding_box()
        name = row.locator(".dig-person-name").bounding_box()
        assert portrait["width"] >= 100
        assert name["x"] == portrait["x"]
        assert abs(name["y"] + name["height"] - card["y"] - card["height"]) < 1
        assert 84 <= portrait["height"] == card["height"] <= 115
        expect(tags.first).to_have_text(genres[0])
        labels = tags.all_text_contents()
        hidden = len(genres) - len(labels) + 1
        assert labels == [*genres[:-hidden], f"+{hidden}"]
        boxes = [tag.bounding_box() for tag in tags.all()]
        assert max(box["y"] for box in boxes) - min(box["y"] for box in boxes) < 1
        gaps = [
            right["x"] - left["x"] - left["width"]
            for left, right in zip(boxes, boxes[1:], strict=False)
        ]
        assert min(gaps) > 0 and max(gaps) - min(gaps) < 1
        _assert_deck_artist_alignment(row, truncated=False)
        assert row.locator(".deck-set-link").evaluate_all("""links => {
            const long = links[1].firstElementChild;
            return long.scrollWidth > long.clientWidth && links.every(link => {
                const r = link.getBoundingClientRect();
                const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
                return hit?.closest("a") === link && r.height >= 24 &&
                    getComputedStyle(link.firstElementChild).textOverflow === "ellipsis" &&
                    !link.getAnimations({subtree: true}).length;
            });
        }""")
        failed = page.locator("[data-media-card=portrait]").nth(2)
        _assert_deck_artist_alignment(failed, truncated=True)
        expect(failed.get_by_role("radio")).to_have_count(2)
        expect(failed.get_by_role("button", name="Retry")).to_have_count(0)
        overflow = row.get_by_role("button", name=f"Show {hidden} more genre")
        assert min(overflow.bounding_box()[side] for side in ("width", "height")) >= 44
        overflow.click()
        popover = page.get_by_role("dialog", name="More genres")
        expect(popover).to_be_in_viewport(ratio=1)
        expect(popover.locator("[data-genre-tag]")).to_have_text(genres[-hidden:])
        bounds = popover.bounding_box()
        assert bounds["x"] >= 10 and bounds["x"] + bounds["width"] <= width - 10
        page.keyboard.press("Escape")
        expect(popover).to_be_hidden()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def _assert_labelled_deck_choice(card, *, icons=True):
    choices = card.get_by_role("radio")
    expect(choices).to_have_count(2)
    for choice, label in zip(choices.all(), ("Pass", "Dig"), strict=True):
        expect(choice.get_by_text(label, exact=True)).to_be_visible()
        expect(choice.locator("svg")).to_be_visible(visible=icons)
        expect(choice).to_be_in_viewport(ratio=1)
    passed, dig = [choice.bounding_box() for choice in choices.all()]
    assert min(box[side] for box in (dig, passed) for side in ("width", "height")) >= 44
    assert dig["y"] == passed["y"] and passed["x"] + passed["width"] <= dig["x"]


def test_passing_cards_preserves_position_and_can_be_undone(browser_page):
    width = 390
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page)
    draft = PreparedDigDouble(page, [{"person_id": i, "name": f"Selector {i}"} for i in (1, 2, 3)])
    dated_title = "Selector 2 @ Test Venue 2026-10-18"
    long_event = "Another venue with an exceptionally long festival name"
    draft.rows[1]["sets"][0]["title"] = dated_title
    draft.rows[1]["sets"].append(
        {"title": f"Selector 2 @ {long_event}", "url": "https://example.test/extra"}
    )
    genres = ["Dance", "Tech House", "House", "Bass House"]
    draft.rows[1]["genre_tags"] = genres
    # Exercise truncation even at 430px.
    draft.rows[2].update(
        name="Warehouse Collective DJs",
        status="failed",
        sets=[],
        manual=True,
        genre_tags=genres[:1],
    )
    page.get_by_role("button", name="New Dig", exact=True).click()
    cards = page.locator(".dig-selector")
    expect(cards).to_have_count(3)
    expect(page.get_by_role("button", name="Dislike Selector 1")).to_have_count(0)
    expect(cards.first.get_by_role("link", name="Selector 1", exact=True)).to_be_visible()
    expect(cards.first.get_by_role("link", name="Selector 1 @ Test Venue")).to_be_visible()
    expect(cards.nth(1).get_by_role("link", name=dated_title)).to_have_attribute(
        "href", "https://example.test/2"
    )
    expect(cards.nth(1).get_by_role("link", name=f"Selector 2 @ {long_event}")).to_have_attribute(
        "href", "https://example.test/extra"
    )
    expect(cards.nth(2).locator(".portrait-card-summary")).to_have_text("Couldn’t check sets")
    _check_phone_deck_layout(page, genres)
    for tablet_width in (768, 1024):
        resize_and_settle(page, tablet_width, 900)
        _assert_labelled_deck_choice(cards.first)
    page.emulate_media(reduced_motion="no-preference")
    resize_and_settle(page, width, 900)
    page.wait_for_function("""() => document.getAnimations().some(a => a.id === 'title-scroll')""")
    settle(cards.first)
    assert cards.evaluate_all("""cards => {
        const links = cards.flatMap(card => [...card.querySelectorAll('.deck-set-link')]);
        return links.every(link => {
            const label = link.querySelector(".scrolling-title > span");
            const pan = label.getAnimations().find(a => a.id === 'title-scroll');
            const text = document.createRange();
            text.selectNodeContents(label);
            const width = text.getBoundingClientRect().width;
            const start = link.getBoundingClientRect();
            if (width <= start.width) return !pan && !label.dataset.repeat;
            if (!pan || label.dataset.repeat !== label.textContent) return false;
            const {delay, duration, iterations} = pan.effect.getTiming();
            pan.currentTime = 1999;
            if (delay !== 2000 || label.getBoundingClientRect().left !== start.left) return false;
            // The fade belongs in the gutter before the first letter during the hold.
            const viewport = label.parentElement;
            const fade = parseFloat(getComputedStyle(viewport).paddingLeft);
            if (!fade || viewport.getBoundingClientRect().left + fade !== start.left ||
                getComputedStyle(link).overflowX !== "visible") return false;
            const repeat = getComputedStyle(label, '::after');
            const stride = parseFloat(repeat.left);
            const gap = stride - width;
            if (iterations !== Infinity || gap < 24 || gap > 48 ||
                !repeat.content.includes(label.textContent)) return false;
            const position = fraction => {
                pan.currentTime = delay + fraction * duration;
                return label.getBoundingClientRect().left;
            };
            const nearEnd = position(0.9999) + stride;
            const restart = position(1);
            const secondPass = position(1.5);
            const hit = document.elementFromPoint(start.right - 2, start.y + start.height / 2);
            return Math.abs(nearEnd - restart) < 1 && Math.abs(restart - start.left) < 1 &&
                Math.abs(restart - secondPass - stride / 2) < 1 && hit?.closest("a") === link;
        });
    }""")
    # The title loops are already midway through their second pass.
    page.get_by_role("button", name="New Dig", exact=True).click()
    assert (
        cards.nth(1)
        .locator(".deck-set-link [data-repeat]")
        .evaluate_all("""labels =>
        labels.length === 1 && labels.every(label => {
            const pan = label.getAnimations().find(a => a.id === "title-scroll");
            const {delay, fill} = pan.effect.getTiming();
            return pan.currentTime < delay && fill === "backwards" &&
                new DOMMatrix(getComputedStyle(label).transform).m41 === 0;
        })""")
    )
    before = [card.bounding_box() for card in cards.all()]
    toggle = page.get_by_role("radio", name="Dig for Selector 1", exact=True)
    passed = page.get_by_role("radio", name="Pass on Selector 1", exact=True)
    passed.click()
    expect(passed).to_be_checked()
    expect(toggle).to_have_attribute("aria-checked", "false")
    assert draft.rows[0]["verdict"] == "down"
    assert not draft.rows[0]["removed"]
    counts = page.get_by_role("region", name="Dig summary").locator("dd")
    expect(counts).to_have_text(["1", "2"])
    assert [card.bounding_box() for card in cards.all()] == before
    expect(cards.nth(1).locator(".deck-set-link")).to_have_text(
        ["Test Venue 2026-10-18", long_event]
    )
    # Radix selects on focus while the arrow key is held.
    page.keyboard.down("ArrowRight")
    expect(toggle).to_be_focused()
    page.keyboard.up("ArrowRight")
    expect(toggle).to_be_checked()
    expect(counts).to_have_text(["2", "3"])
    assert draft.rows[0]["verdict"] is None
    # Pulling uses the same spinner as Listen and only requests a top-up.
    pending = []
    page.route("**/api/digs/prepare", lambda route: pending.append(route))
    indicator = page.locator(".queue-refresh")
    swipe(page, (160, 245), (160, 295))
    assert not pending
    swipe(page, (160, 245), (160, 385))
    expect(indicator).to_have_attribute("data-refreshing", "true")
    expect(indicator.locator("svg")).to_have_css("animation-name", "spin")
    assert len(pending) == 1
    assert pending[0].request.post_data_json == {"source": "test", "refresh": False}
    draft.add({"name": "Next artist", "status": "preparing", "sets": []})
    pending.pop().fallback()
    expect(cards.last).to_contain_text("Finding sets…")
    expect(indicator).to_be_hidden()
    expect(toggle).to_be_checked()
    _click_card_body(page, cards.nth(2))
    expect(page.locator("#person-heading")).to_have_text(draft.rows[2]["name"])


def test_dig_panel_hosts_controls_progress_and_results(browser_page):
    width = 390
    page = browser_page
    page.set_viewport_size({"width": width, "height": 745})
    page.clock.install()
    open_app(page)
    PreparedDigDouble(page, [{"person_id": i, "name": f"Selector {i}"} for i in range(1, 13)])
    page.get_by_role("button", name="New Dig", exact=True).click()
    cards = page.locator(".dig-selector")
    expect(cards).to_have_count(12)
    page.wait_for_function("!document.activeViewTransition")
    first, second = cards.nth(0).bounding_box(), cards.nth(1).bounding_box()
    # Allow one 44px search row and its 8px gap above the summary.
    assert first["y"] <= 140 + 44 + 8
    assert 84 <= first["height"] <= 115
    assert second["y"] > first["y"]
    panel = page.locator(".dig-page-header")
    start = panel.get_by_role("button", name="Start dig", exact=True)
    expect(start).to_be_visible()
    expect(start).to_have_attribute("data-variant", "primary")

    expect(start).to_have_accessible_description("12 sets")
    expect(panel.get_by_role("region", name="Dig summary").locator("dd")).to_have_text(["12", "12"])
    assert start.bounding_box()["height"] >= 44
    page.set_viewport_size({"width": 320, "height": 568})
    expect(panel.get_by_role("heading", level=1)).to_have_text("New Dig")
    assert panel.evaluate("""el => [el, ...el.querySelectorAll('h1, button, [role=tablist]')]
        .every(node => node.scrollWidth <= node.clientWidth)""")
    page.set_viewport_size({"width": width, "height": 745})
    expect(start).to_be_in_viewport()
    bounds, main = panel.bounding_box(), page.locator("main").bounding_box()
    assert abs(bounds["y"] + bounds["height"] - main["y"]) < 2
    page.locator("main").evaluate("e => e.scrollTop = e.scrollHeight")
    last = page.get_by_role("radio", name="Dig for Selector 12", exact=True)
    expect(last).to_be_in_viewport()
    expect(start).to_be_in_viewport()
    assert last.bounding_box()["y"] + last.bounding_box()["height"] <= main["y"] + main["height"]
    start.click()
    expect(start).to_have_count(0)
    page.clock.fast_forward(1300)
    expect(page.locator("#heading")).to_have_text("New Dig")
    expect(page.get_by_role("button", name="Next Dig", exact=True)).to_be_in_viewport()
    expect(page.get_by_role("button", name="Recommended tracks")).to_be_in_viewport()
    expect(page.locator("#inspector #run")).to_have_count(0)
    result = page.locator("main #run")
    expect(result).to_be_hidden()
    page.clock.fast_forward(8100)
    expect(result).to_be_hidden()


def test_two_column_pass_keeps_cards_and_set_links_in_place(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 2135, "height": 1000})
    page.emulate_media(reduced_motion="no-preference")
    open_app(page)
    draft = PreparedDigDouble(
        page, [{"person_id": i, "name": f"Selector {i}"} for i in range(1, 5)]
    )
    draft.rows[1]["sets"].extend(
        {"title": f"Festival {i} " + "Long venue name " * 5, "url": f"https://example.test/set/{i}"}
        for i in (2, 3)
    )
    draft.rows[1]["genre_tags"] = ["Dance", "Bass House", "Tech House", "Deep House", "Garage"]
    draft.rows[3].update(status="preparing", sets=[], manual=True)
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.wait_for_function("!document.activeViewTransition")
    cards = page.locator(".dig-selector")
    expect(cards).to_have_count(4)
    settle(cards.nth(1))
    _assert_labelled_deck_choice(cards.first)
    old_first = cards.first.bounding_box()
    old_second = cards.nth(1).bounding_box()
    assert cards.evaluate_all("els => new Set(els.map(e => e.offsetHeight)).size") == 1
    toggle = page.get_by_role("radio", name="Dig for Selector 1", exact=True)
    page.get_by_role("radio", name="Pass on Selector 1", exact=True).click()
    expect(toggle).not_to_be_checked()
    expect(cards).to_have_count(4)
    assert cards.first.bounding_box() == old_first
    assert cards.nth(1).bounding_box() == old_second
    assert draft.rows[0]["verdict"] == "down"
    cards.nth(1).locator(".sets-panel .appearance-event").click(trial=True)
    cards.nth(1).get_by_role("button", name="All 3 sets").click()
    sets = page.get_by_role("dialog", name="All sets")
    expect(sets.get_by_role("link")).to_have_count(3)
    expect(sets.get_by_role("link").last).to_have_attribute("href", "https://example.test/set/3")
    assert cards.nth(1).bounding_box() == old_second
    page.keyboard.press("Escape")
    expect(sets).to_be_hidden()
    _click_card_body(page, cards.nth(1))
    expect(page.locator("#person-heading")).to_have_text("Selector 2")


def test_active_dig_restores_progress_after_navigation_and_reload(browser_page):
    width = 390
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
    toggle = page.get_by_role("radio", name="Dig for Odd Mob")
    expect(toggle).to_be_enabled()
    page.get_by_role("button", name="Start dig", exact=True).click()
    expect(page.get_by_text("Digging…", exact=True)).to_be_visible()
    expect(toggle).to_have_count(0)
    expect(page.get_by_role("link", name="Odd Mob @ Test Venue")).to_have_attribute(
        "href", draft.rows[0]["sets"][0]["url"]
    )
    expect(page.locator(".dig-selector .lucide-loader-circle")).to_have_count(0)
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
        expect(page.get_by_text("Digging…", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="View logs", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("button", name="Logs", exact=True).click()
    page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.locator("#run")).to_be_visible()
    expect(page.locator("#run")).to_contain_text("Assessing new tracks")
    assert calls.count(("POST", "/api/digs/prepare")) == preparations
    assert state["submissions"] == 1
    page.reload()
    expect(page.locator("#run")).to_be_visible()
    expect(page.locator("#run")).to_contain_text("Assessing new tracks")
    expect(page.get_by_text("Digging…", exact=True)).to_be_visible()
    expect(toggle).to_have_count(0)
    assert calls.count(("POST", "/api/digs/prepare")) == preparations
    assert state["submissions"] == 1
    page.get_by_role("button", name="Listen", exact=True).click()
    expect(page.locator('[data-slot="toast"]')).to_have_attribute("data-type", "loading")
    state["status"] = "done"
    page.clock.fast_forward(1300)
    toast = page.locator('[data-slot="toast"]')
    expect(toast).to_contain_text("Dig complete.")
    page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.locator("#heading")).to_have_text("New Dig")
    expect(page.get_by_text("Digging…", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="Start dig", exact=True)).to_be_enabled()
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
