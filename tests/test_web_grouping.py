"""Grouping settings keep their explanations visible and drafts intact."""

from playwright.sync_api import expect
from test_web_roundtrip import library_page as library_page
from web_helpers import open_grouping, resize_and_settle, settle


def test_grouping_sections_start_collapsed_survive_pending_data_and_preserve_drafts(library_page):
    page, _ = library_page
    page.set_viewport_size({"width": 390, "height": 1000})
    page.emulate_media(reduced_motion="no-preference")
    pending = []
    page.route("**/api/names", lambda route: pending.append(route))
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("button", name="Grouping", exact=True).click()
    expect(page.locator("#heading")).to_have_text("Grouping")
    expect(page.get_by_role("tab", name="Artists", exact=True)).to_have_count(0)
    expect(page.get_by_role("tab", name="Genres", exact=True)).to_have_count(0)
    titles = ["Groups and duos", "Merge artists", "Merge genres"]
    for title in titles:
        section = page.get_by_role("region", name=title, exact=True)
        trigger = section.get_by_role("button", name=title, exact=True)
        expect(trigger).to_have_attribute("aria-expanded", "false")
        expect(section.locator("header .grouping-section-help")).to_be_visible()
        expect(section.locator(".editable-list")).to_have_count(0)
        assert section.evaluate("el => getComputedStyle(el).borderTopWidth") == "0px"

    panels = page.locator('.grouping-settings [data-mobile-panel="list"]')
    expect(panels).to_have_count(len(titles))
    assert panels.evaluate_all("""rows => {
        const gap = 8;
        const boxes = rows.map(row => row.getBoundingClientRect());
        return boxes.slice(1).every((box, i) =>
            Math.abs(box.top - boxes[i].bottom - gap) < 1 &&
            box.left === boxes[i].left && box.right === boxes[i].right);
    }""")

    merge_artists = page.get_by_role("region", name="Merge artists", exact=True)
    merge_artists.get_by_role("button", name="Merge artists", exact=True).click()
    loading = merge_artists.get_by_role("status", name="Loading artists…", exact=True)
    expect(loading).to_be_visible()
    before = merge_artists.locator("header").bounding_box()
    pending[0].fulfill(json={"items": [], "people": []})
    page.unroute("**/api/names")
    expect(loading).to_have_count(0)
    expect(page.get_by_label("Artist", exact=True)).to_be_visible()
    expect(merge_artists.get_by_role("button", name="Merge artists", exact=True)).to_have_attribute(
        "aria-expanded", "true"
    )
    assert merge_artists.locator("header").bounding_box() == before

    group = page.get_by_role("button", name="Groups and duos", exact=True)
    group.focus()
    group.press("Enter")
    expect(group).to_have_attribute("aria-expanded", "true")
    page.get_by_label("Artist name", exact=True).fill("Chase & Status")
    group.click()
    expect(page.get_by_label("Artist name", exact=True)).to_have_count(0)
    group.press("Space")
    expect(page.get_by_label("Artist name", exact=True)).to_have_value("Chase & Status")

    open_grouping(page, "Merge genres")
    page.get_by_label("Artist", exact=True).fill("Display name draft")
    page.get_by_label("New genre", exact=True).fill("Genre draft")
    for title, label, value in [
        ("Merge artists", "Artist", "Display name draft"),
        ("Merge genres", "New genre", "Genre draft"),
    ]:
        trigger = page.get_by_role("button", name=title, exact=True)
        trigger.click()
        expect(page.get_by_label(label, exact=True)).to_have_count(0)
        expect(
            page.get_by_role("region", name=title, exact=True).locator(
                "header .grouping-section-help"
            )
        ).to_be_visible()
        trigger.click()
        expect(page.get_by_label(label, exact=True)).to_have_value(value)
    settle(panels.last)
    for width in (320, 430, 390):
        resize_and_settle(page, width, 1000)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert panels.evaluate_all("""panels => panels.every(panel => {
            const trigger = panel.querySelector('header button');
            return trigger.clientHeight >= 44 && trigger.scrollWidth <= trigger.clientWidth
                && panel.scrollWidth <= panel.clientWidth;
        })""")
        expect(page.get_by_label("New genre", exact=True)).to_have_value("Genre draft")
    page.set_viewport_size({"width": 1440, "height": 1000})
    page.emulate_media(reduced_motion="reduce")
    page.get_by_role("tab", name="Discovery", exact=True).click()
    open_grouping(page, *titles)
    expect(page.get_by_label("Artist name", exact=True)).to_have_value("Chase & Status")
    expect(page.get_by_label("Artist", exact=True)).to_have_value("Display name draft")
    expect(page.get_by_label("New genre", exact=True)).to_have_value("Genre draft")
