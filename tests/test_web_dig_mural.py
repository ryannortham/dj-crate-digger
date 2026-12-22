"""The seeded mural shares the history inspector's geometry and cached portraits."""

from playwright.sync_api import expect
from test_web_browser import open_app
from web_helpers import PreparedDigDouble


def test_dig_mural_matches_history_and_survives_edits_navigation_and_resize(browser_page):
    page = browser_page
    page.emulate_media(reduced_motion="no-preference")
    page.set_viewport_size({"width": 1440, "height": 1000})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    calls = open_app(page)
    page.evaluate("""() => {
      window.muralFrames = [];
      const capture = () => {
        const mural = document.querySelector('#inspector .dig-mural');
        if (mural) {
          const bounds = mural.getBoundingClientRect();
          const tiles = [...mural.querySelectorAll('.dig-mural-grid > div')].map(tile => {
            const rect = tile.getBoundingClientRect();
            return {
              id: tile.dataset.personId,
              x: (rect.x - bounds.x) / bounds.width,
              y: (rect.y - bounds.y) / bounds.height,
              width: rect.width / bounds.width,
              height: rect.height / bounds.height,
            };
          });
          window.muralFrames.push(tiles);
        }
        requestAnimationFrame(capture);
      };
      requestAnimationFrame(capture);
    }""")
    people = [
        {
            "person_id": index,
            "name": f"Artist {index}",
            "artwork": [{"url": f"https://resources.tidal.com/images/{index}/320x320.jpg"}],
        }
        for index in range(1, 15)
    ]
    draft = PreparedDigDouble(page, people)
    snapshot = draft.snapshot
    stamp = {"value": "2026-10-28T04:00:00+00:00"}
    draft.snapshot = lambda: {**snapshot(), "created_at": stamp["value"]}
    held_images = []
    hold_images = {"value": False}

    def fulfil_portrait(route):
        route.fulfill(
            content_type="image/svg+xml",
            body='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="320">'
            '<rect width="320" height="320" fill="#6485a0"/></svg>',
        )

    page.route(
        "https://resources.tidal.com/**",
        lambda route: held_images.append(route) if hold_images["value"] else fulfil_portrait(route),
    )
    page.route(
        "**/api/people/history?*",
        lambda route: route.fulfill(json={"items": [people[0]], "total": 1}),
    )
    page.get_by_role("button", name="New Dig", exact=True).click()
    mural = page.locator("#inspector .dig-mural")
    tiles = mural.locator(".dig-mural-grid > div")
    expect(tiles).to_have_count(14)
    expect(mural.locator('[data-artwork="ready"]')).to_have_count(14)
    expect(mural.locator(".dig-mural-portrait").first).to_have_css("mask-image", "none")
    seed = mural.get_attribute("data-seed")

    def geometry():
        page.evaluate(
            "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
        )
        page.wait_for_function(
            """() => document.getAnimations()
              .filter(animation => animation.effect?.getTiming().iterations !== Infinity)
              .every(animation => animation.playState !== 'running')"""
        )
        heading = page.locator("#inspector .detail-heading")
        image = heading.locator(".hero-cover").bounding_box()
        # History adds a date below the title. Compare the left and bottom
        # anchors of the text, allowing for the extra line.
        title = heading.locator("h2").bounding_box()
        last = heading.locator(".detail-identity > :last-child").bounding_box()
        return image, {"x": title["x"], "bottom": last["y"] + last["height"]}

    for width in (1440, 1150):
        page.set_viewport_size({"width": width, "height": 1000})
        expect(mural).to_be_visible()
        page.wait_for_function(
            """() => [...document.querySelectorAll('.dig-mural-grid > div')].every(tile => {
              const r = tile.getBoundingClientRect();
              return r.width > 0 && r.height > 0 && r.width / r.height >= .48 && r.width / r.height <= 2.1;
            })"""
        )
        image, title = geometry()
        assert abs(image["width"] - image["height"]) < 1
        page.get_by_role("tab", name="History", exact=True).click()
        page.locator(".dig-history-select").click()
        history_image, history_title = geometry()
        for key in ("x", "y", "width", "height"):
            assert abs(history_image[key] - image[key]) < 1
        for key in ("x", "bottom"):
            assert abs(history_title[key] - title[key]) < 1
        hold_images["value"] = True
        page.evaluate("window.muralFrames = []")
        page.get_by_role("tab", name="On Deck", exact=True).click()
        expect(mural).to_have_attribute("data-seed", seed)
        page.wait_for_function("window.muralFrames.length >= 4")
        hold_images["value"] = False
        for request in held_images:
            fulfil_portrait(request)
        held_images.clear()
        expect(mural.locator('[data-artwork="ready"]')).to_have_count(14)
        geometry()
        page.wait_for_function("window.muralFrames.length >= 8")
        frames = page.evaluate("window.muralFrames")
        assert frames
        for frame in frames:
            assert len(frame) == 14
            for actual, final in zip(frame, frames[-1], strict=True):
                assert actual["id"] == final["id"]
                for key in ("x", "y", "width", "height"):
                    assert abs(actual[key] - final[key]) < 0.005, (key, actual, final)

    page.get_by_role("radio", name="Pass on Artist 1", exact=True).click()
    expect(tiles).to_have_count(13)
    expect(tiles.locator('[data-person-id="1"]')).to_have_count(0)
    expect(mural).to_have_attribute("data-seed", seed)
    expect(page.locator(".dig-selector")).to_have_count(14)
    page.reload()
    expect(tiles).to_have_count(13)
    expect(page.locator(".dig-selector")).to_have_count(13)
    expect(page.get_by_role("radio", name="Pass on Artist 1", exact=True)).to_have_count(0)
    expect(mural).to_have_attribute("data-seed", seed)
    stamp["value"] = "2026-10-28T05:00:00+00:00"
    page.reload()
    expect(mural).not_to_have_attribute("data-seed", seed)
    page.set_viewport_size({"width": 360, "height": 844})
    summary = page.get_by_role("region", name="Dig summary")
    expect(summary.get_by_role("button", name="Start dig", exact=True)).to_be_enabled()
    expect(summary.locator(".dig-mural")).to_be_in_viewport(ratio=1)
    expect(summary.locator(".dig-mural [data-artwork=ready]")).to_have_count(4)
    expect(summary.locator(".dig-mural-portrait").first).to_have_css("mask-image", "none")
    expect(summary.locator("dd")).to_have_text(["13", "13"])
    heading = page.get_by_role("heading", name="New Dig", exact=True)
    expect(heading).to_be_visible()
    assert heading.evaluate("el => el.scrollWidth <= el.clientWidth")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.set_viewport_size({"width": 568, "height": 320})
    expect(summary.locator(".dig-mural")).to_be_in_viewport(ratio=1)
    expect(page.locator(".dig-selector").nth(1)).to_be_in_viewport(ratio=1)
    search = page.locator(".dig-search .search-field").bounding_box()
    assert search["width"] >= 200
    assert search["y"] + search["height"] <= summary.bounding_box()["y"]
    assert not [path for method, path in calls if method == "POST" and path != "/api/runs"]
    assert errors == []
