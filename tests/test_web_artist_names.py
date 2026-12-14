from playwright.sync_api import expect
from test_web_roundtrip import library_page as library_page
from web_helpers import open_grouping


def test_long_artist_config_scrolls_only_inside_workspace(library_page):
    page, services = library_page
    with services.db.connect() as conn:
        services.db.settings.put(
            conn,
            "artist_name_rules",
            [{"name": f"Artist {i:02}", "variants": [f"Variant {i}"]} for i in range(40)],
        )
    page.set_viewport_size({"width": 390, "height": 900})
    page.emulate_media(reduced_motion="reduce")
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    expect(page.get_by_role("button", name="Other names for Artist 00", exact=True)).to_be_visible()
    main = page.locator("main")
    assert main.evaluate("node => node.scrollHeight > node.clientHeight")
    assert page.evaluate("document.documentElement.scrollHeight <= innerHeight")
    main.evaluate("node => { node.scrollTop = node.scrollHeight; }")
    expect(page.get_by_label("Artist", exact=True)).to_be_in_viewport()
    page.get_by_role("button", name="Other names for Artist 39", exact=True).click()
    main.evaluate("node => { node.scrollTop = node.scrollHeight; }")
    expect(page.get_by_label("Add another name", exact=True)).to_be_in_viewport()
    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    assert page.evaluate("window.scrollY") == 0
    assert page.evaluate("document.documentElement.scrollHeight <= innerHeight")


def test_artist_names_save_directly_and_variants_start_collapsed(library_page):
    page, services = library_page
    page.set_viewport_size({"width": 1440, "height": 1000})
    with services.db.connect() as conn:
        services.db.settings.put(
            conn,
            "artist_name_rules",
            [
                {"name": name, "variants": []}
                for name in [
                    "Walker & Royce",
                    "Chase & Status",
                    "Camo & Krooked",
                    "Amyl & The Sniffers",
                ]
            ],
        )
        tid = services.db.tracks.upsert(conn, "Truth x Lies", "Song")
        services.db.tracks.upsert(conn, "OMNOM pres. HYPERBEAM", "Another")
        services.db.tracks.upsert(conn, "OMNOM (Hyperbeam)", "Third")
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    composite = page.get_by_role("region", name="Groups and duos", exact=True)
    variants = page.get_by_role("region", name="Merge artists", exact=True)
    saved_variants = variants.locator(".editable-list-tree")
    artist_input = page.get_by_label("Artist name", exact=True)
    add_artist = composite.get_by_role("button", name="Add artist", exact=True)
    expect(add_artist.locator("svg")).to_have_count(1)
    expect(composite.get_by_role("group", name="Add artist", exact=True)).to_be_visible()
    expect(composite.locator('[data-slot="input-group"]')).to_have_count(0)
    expect(composite.get_by_role("listitem")).to_have_count(4)
    expect(composite.locator('[data-slot="button-group"].editable-list-row')).to_have_count(4)
    field_bounds = artist_input.bounding_box()
    button_bounds = add_artist.bounding_box()
    assert field_bounds and button_bounds
    assert abs(button_bounds["x"] - field_bounds["x"] - field_bounds["width"]) < 1
    assert abs(button_bounds["y"] - field_bounds["y"]) < 1
    assert abs(button_bounds["height"] - field_bounds["height"]) < 1
    remove_artist = composite.get_by_role("button", name="Remove Amyl & The Sniffers", exact=True)
    remove_bounds = remove_artist.bounding_box()
    assert remove_bounds
    assert remove_bounds["width"] == button_bounds["width"]
    assert remove_bounds["height"] == button_bounds["height"]
    assert remove_bounds["x"] == button_bounds["x"]
    page.get_by_label("Artist name", exact=True).fill("Truth x Lies")
    add_artist.hover()
    hover_colour = add_artist.evaluate(
        "el => { el.getAnimations().forEach(a => a.finish()); return getComputedStyle(el).backgroundColor; }"
    )
    remove_artist.hover()
    expect(remove_artist).to_have_css("background-color", hover_colour)
    page.get_by_role("tab", name="Discovery", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    expect(page.get_by_label("Artist name", exact=True)).to_have_value("Truth x Lies")
    with page.expect_response(lambda r: r.request.method == "PUT") as saved:
        composite.get_by_role("button", name="Add artist", exact=True).click()
    assert saved.value.request.post_data_json["dry_run"] is False
    expect(page.get_by_label("Artist name", exact=True)).to_have_value("")
    expect(composite).to_contain_text("Truth x Lies")
    with services.db.read() as conn:
        assert [row["name"] for row in services.db.tracks.credits(conn, tid)] == ["Truth x Lies"]

    page.get_by_label("Artist", exact=True).fill("Hyperbeam")
    page.get_by_label("Artist", exact=True).press("Enter")
    trigger = page.get_by_role("button", name="Other names for Hyperbeam", exact=True)
    expect(trigger).to_have_attribute("aria-expanded", "true")
    expect(trigger).to_contain_text("Other names: 0")
    expect(trigger).to_contain_text("Tracks: 0")
    cell = trigger.evaluate("""el => {
        const row = el.closest('[data-slot="button-group"]');
        const bounds = el.getBoundingClientRect();
        const outer = row.getBoundingClientRect();
        const action = row.querySelector('.list-action-button').getBoundingClientRect();
        return {left: bounds.left - outer.left, top: bounds.top - outer.top,
            height: bounds.height, rowHeight: outer.height, right: bounds.right,
            actionLeft: action.left, radius: getComputedStyle(el).borderRadius};
    }""")
    assert cell["left"] == cell["top"] == 0
    assert cell["height"] == cell["rowHeight"]
    assert cell["right"] == cell["actionLeft"]
    assert cell["radius"] == "0px"
    trigger.hover()
    assert not any(rule["name"] == "Hyperbeam" for rule in services.names_list()["items"])
    page.get_by_label("Add another name", exact=True).fill("hyper")
    page.get_by_role("tab", name="Discovery", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    expect(page.get_by_label("Add another name", exact=True)).to_have_value("hyper")
    page.get_by_label("Add another name", exact=True).fill("OMNOM pres. HYPERBEAM")
    with page.expect_response(lambda r: r.request.method == "PUT") as saved:
        variants.get_by_role("button", name="Add another name to Hyperbeam", exact=True).click()
    assert saved.value.request.post_data_json["dry_run"] is False
    expect(trigger).to_have_attribute("aria-expanded", "true")
    expect(saved_variants.get_by_text("OMNOM pres. HYPERBEAM", exact=True)).to_be_visible()
    page.get_by_label("Add another name", exact=True).fill("hyper")
    page.get_by_role("option", name="OMNOM (Hyperbeam)", exact=True).click()
    expect(page.get_by_label("Add another name", exact=True)).to_have_value("")
    expect(trigger).to_have_attribute("aria-expanded", "true")
    expect(saved_variants.get_by_text("OMNOM (Hyperbeam)", exact=True)).to_be_visible()
    page.get_by_label("Add another name", exact=True).fill("Hyperbeam alternate")
    page.get_by_label("Add another name", exact=True).press("Enter")
    expect(saved_variants.get_by_text("Hyperbeam alternate", exact=True)).to_be_visible()
    with page.expect_response(lambda response: response.request.method == "DELETE"):
        page.get_by_role("button", name="Remove other name Hyperbeam alternate", exact=True).click()
    expect(saved_variants.get_by_text("Hyperbeam alternate", exact=True)).to_have_count(0)
    assert next(rule for rule in services.names_list()["items"] if rule["name"] == "Hyperbeam")[
        "variants"
    ] == ["OMNOM pres. HYPERBEAM", "OMNOM (Hyperbeam)"]
    expect(trigger).to_contain_text("Other names: 2")
    expect(trigger).to_contain_text("Tracks: 2")
    for label in ("Review", "Cancel", "Save", "Back", "Recovery backup"):
        expect(page.get_by_role("button", name=label, exact=True)).to_have_count(0)
    expect(page.locator('[data-slot="dialog-content"]')).to_have_count(0)
    page.get_by_label("Artist", exact=True).scroll_into_view_if_needed()
    page.reload()
    open_grouping(page, "Groups and duos", "Merge artists")
    expect(trigger).to_have_attribute("aria-expanded", "false")
    expect(trigger).to_contain_text("Other names: 2")
    expect(trigger).to_contain_text("Tracks: 2")
    expect(saved_variants.get_by_text("OMNOM (Hyperbeam)", exact=True)).not_to_be_visible()
    expect(composite).to_contain_text("Truth x Lies")
    assert [
        person["name"] for person in services.people_search("hyper", catalogue=False)["items"]
    ] == ["Hyperbeam"]
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_artist_fields_block_controls_and_render_markup_as_literal_text(library_page):
    page, services = library_page
    page.set_viewport_size({"width": 390, "height": 1000})
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    writes = []
    page.on(
        "request", lambda request: writes.append(request.url) if request.method == "PUT" else None
    )
    field = page.get_by_label("Artist name", exact=True)
    field.fill("Hidden\u202ename")
    add = page.get_by_role("button", name="Add artist", exact=True)
    add.click()
    expect(field).to_have_value("Hidden\u202ename")
    warning = page.locator('[data-slot="toast"][data-type="warning"]')
    expect(warning).to_contain_text(
        "Artist name cannot contain control or hidden formatting characters."
    )
    expect(warning.locator('[data-slot="toast-action"]')).to_have_count(0)
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_have_count(0)
    expect(add).to_have_attribute("aria-invalid", "true")
    assert add.evaluate("el => getComputedStyle(el).boxShadow") != "none"
    assert add.evaluate("el => parseFloat(getComputedStyle(el).borderTopRightRadius)") > 0
    assert add.evaluate("el => parseFloat(getComputedStyle(el).borderBottomRightRadius)") > 0
    expect(warning.locator('[data-slot="toast-icon"] svg')).to_have_css(
        "color", add.evaluate("el => getComputedStyle(el).color")
    )
    page.mouse.move(0, 0)
    assert writes == []
    assert services.names_list()["items"] == []
    field.fill("Chase & Status")
    expect(add).not_to_have_attribute("aria-invalid", "true")
    expect(warning).to_have_count(0)
    primary = page.get_by_label("Artist", exact=True)
    primary.fill("Hidden\u200bname")
    primary.press("Enter")
    expect(primary).to_have_value("Hidden\u200bname")
    expect(page.get_by_role("button", name="Other names for Hidden\u200bname")).to_have_count(0)
    literal = '<img src=x onerror="window.nameExecuted=true">'
    field.fill(literal)
    field.press("Enter")
    expect(field).to_have_value("")
    expect(page.locator(".editable-list-rows")).to_contain_text(literal)
    expect(page.locator(".editable-list-rows img")).to_have_count(0)
    assert page.evaluate("window.nameExecuted === undefined")
