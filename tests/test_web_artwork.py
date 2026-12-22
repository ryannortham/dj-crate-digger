"""Artwork bounds and the single player across responsive layouts, without live media."""

from playwright.sync_api import expect
from test_web_browser import open_app
from test_web_playback import check_phone_transport, local_audio, use_css_player_backdrop


def test_artwork_bounds_player_selection_and_mobile_sheet(browser_page):
    page = browser_page
    link = {
        "provider": "tidal",
        "label": "Tidal",
        "url": "https://tidal.com/track/7",
        "artwork_url": "https://resources.tidal.com/images/missing/320x320.jpg",
        "embed_url": "https://embed.tidal.com/tracks/7",
    }
    item = {"track_id": 1, "artist": "Producer", "title": "Discovery", "facts": {}, "links": [link]}
    url = link["artwork_url"]

    page.set_viewport_size({"width": 390, "height": 900})
    open_app(page, queue={"items": [item]})
    expect(page.locator(".mini-identity")).to_have_count(0)
    local_audio(page)
    sets = [
        {
            "kind": "set",
            "title": f"Selector @ Tour, {city}, France 2026-10-{day}",
            "recorded_at": f"2026-10-{day}",
            "url": f"https://example.com/{city.lower()}",
        }
        for city, day in [("Paris", 20), ("Lyon", 18), ("Nice", 16), ("Marseille", 14)]
    ]
    signal = {"source": "1001tracklists", "name": "plays", "label": "Plays", "value": 49}
    detail = {
        **item,
        "appearances": sets,
        "facts": {
            "signals": [signal],
            "credits": [{"name": "Producer", "role": "artist", "person_id": 1}],
            "charts": ["Chart" * 20],
        },
        "related_tracks": [{"track_id": 2, "title": "Second", "artist": "Producer"}],
        "primary_genre": {"id": 1, "label": "House", "basis": "collection"},
    }
    page.route("**/api/tracks/1", lambda route: route.fulfill(json=detail))
    page.evaluate("""() => sessionStorage.setItem(
        "crate-digger-playback",
        JSON.stringify({trackId: 1, time: 0, playing: false})
    )""")

    # Exercise the real colour extraction through the CSS fallback, even on
    # workers with WebGL. The visible player cover retries a smaller size.
    use_css_player_backdrop(page)
    for width, theme in [(390, "dark"), (1440, "light")]:
        page.set_viewport_size({"width": width, "height": 900})
        page.emulate_media(color_scheme=theme)
        page.evaluate("theme => localStorage.setItem('crate-digger-theme', theme)", theme)
        if width == 1440:
            # pagehide persists the phone session, so clear it on the new document.
            page.add_init_script("sessionStorage.removeItem('crate-digger-playback')")
        _check_artwork_bounds(page, width, url, sets)


def _check_narrow_inspector(page):
    sections = page.locator(".detail-ready > [data-slot=accordion-item]")
    expect(sections).to_have_count(4)
    expect(page.get_by_role("button", name="Credits · 1")).to_be_visible()
    expect(page.get_by_role("button", name="Charts and playlists · 1")).to_be_visible()
    # A desktop sidebar can be narrower than a phone. Only its width changes here.
    sections.evaluate_all("items => items.forEach(item => item.style.width = '221px')")
    assert sections.evaluate_all("""items => {
        const styles = items.map(item => {
            const trigger = getComputedStyle(item.querySelector('[data-slot=accordion-trigger]'));
            const card = getComputedStyle(item);
            return [trigger.font, trigger.minHeight, card.backgroundColor, card.paddingLeft].join();
        });
        return new Set(styles).size === 1;
    }""")
    chart = page.get_by_text("Chart" * 20, exact=True)
    expect(chart).to_be_visible()
    assert chart.evaluate("el => el.scrollWidth <= el.clientWidth && el.clientHeight > 44")
    trigger = page.get_by_role("button", name="Related tracks · 1", exact=True)
    help_button = page.get_by_role("button", name="About related tracks").bounding_box()
    chevron = trigger.locator("svg").bounding_box()
    assert help_button["width"] >= 44
    assert help_button["x"] + help_button["width"] <= chevron["x"]
    sections.evaluate_all("items => items.forEach(item => item.style.removeProperty('width'))")


def _check_sheet_palette(page, *, grey):
    page.wait_for_function(
        r"""grey => {
        const style = document.querySelector('.player-backdrop')?.style.backgroundImage;
        const controls = document.querySelectorAll(
          '#sheet-embed :is([data-playback-toggle], [data-slot=slider-range], [data-slot=slider-thumb])'
        );
        const colours = [...controls].map(el => getComputedStyle(el).backgroundColor);
        if (colours.length !== 3 || new Set(colours).size !== 1) return false;
        for (const scope of ['.workspace-header', '.now-playing-sheet']) {
            const brand = document.querySelector(`${scope} .brand-logo`);
            if (!brand || getComputedStyle(brand).color !== colours[0]) return false;
        }
        const stops = (style || '').match(/rgb\([^)]+\)/g);
        if (stops?.length !== 4) return false;
        const channels = colour => colour.match(/[\d.]+/g).map(Number);
        if (grey) {
            return colours[0] === 'rgb(81, 48, 170)' &&
                stops.map(channels).every(([r, g, b]) => r === g && g === b);
        }
        // Preserve the pink accent exactly on the dark controls, without a white tint.
        const [accent, ...base] = stops;
        const [r, , b] = channels(accent);
        return colours[0] === accent && r > b && base.map(channels).every(([r, g, b]) => b > g && g > r);
    }""",
        arg=grey,
    )


def _check_artwork_bounds(page, width, url, sets):
    requests = []

    def image_route(route):
        requests.append(route.request.url)
        if route.request.url.split("?")[0].endswith("320x320.jpg"):
            route.abort()
        else:
            colour = "#808182" if width == 1440 else "#1360ed"
            detail = 4 if width == 1440 else 60
            # Playwright supplies a matching origin if omitted. Force a mismatch
            # to simulate a cached display-only response on the phone.
            readable = width == 1440 or route.request.url.endswith("?palette=1")
            route.fulfill(
                headers={"Access-Control-Allow-Origin": "*" if readable else "null"},
                body=(
                    '<svg xmlns="http://www.w3.org/2000/svg" width="160" height="160">'
                    f'<rect width="160" height="160" fill="{colour}"/>'
                    f'<rect width="{detail}" height="{detail}" fill="hotpink"/></svg>'
                ),
                content_type="image/svg+xml",
            )

    page.route("https://resources.tidal.com/**", image_route)
    page.goto("http://crate.test/?view=queue")
    expect(page.locator(".track-row .row-cover")).to_have_attribute("data-artwork", "ready")
    expect(page.locator(".row-cover img")).to_have_attribute(
        "src", url.replace("320x320", "160x160")
    )
    small = url.replace("320x320", "160x160")
    assert {url, small} <= set(requests)
    expect(page.locator("#playing strong")).to_have_text("Discovery")
    bar = page.locator(".mobile-mini" if width <= 850 else ".player")
    if width <= 850:
        mini_mesh = bar.locator(".player-backdrop")
        expect(mini_mesh).to_have_css("pointer-events", "none")
        expect(mini_mesh).to_be_visible()
    else:
        expect(bar).to_have_css("background-color", "rgb(181, 187, 194)")
        assert bar.evaluate(
            "el => getComputedStyle(el).backgroundImage.startsWith('linear-gradient')"
        )
    expect(bar.locator(".player-cover img")).to_be_visible()
    if width == 1440:
        for image in (bar.locator(".player-cover img"), page.locator(".row-cover img")):
            expect(image).to_have_attribute("crossorigin", "anonymous")
        expect(page.locator(".player-backdrop")).to_have_count(0)
    # The monochrome desktop cover leaves the light theme's violet accent in place.
    page.wait_for_function("""() => {
        const root = getComputedStyle(document.documentElement);
        const accent = root.getPropertyValue('--cover-dark');
        const primary = root.getPropertyValue('--primary');
        return document.documentElement.classList.contains('dark')
            ? accent && primary === accent
            : !accent && !root.getPropertyValue('--cover-light') && primary === '#5130aa';
    }""")
    assert set(requests) <= {url, small, url + "?palette=1", small + "?palette=1"}
    row = page.locator(".track-row .row-cover")
    expected_width = 56 if width <= 850 else 48
    artwork = row.bounding_box()
    assert artwork["width"] == artwork["height"] == expected_width
    expect(row.locator("img")).to_be_visible()
    if width <= 850:
        track = page.locator('.track-row[data-media-card="cover"]')
        expect(track).to_be_in_viewport(ratio=1)
        card = track.bounding_box()
        assert artwork["x"] - card["x"] == artwork["y"] - card["y"] == 8
        assert card["height"] == expected_width + 16
        play = track.get_by_role("button", name="Play Discovery", exact=True)
        play.click(trial=True)
        assert play.bounding_box()["width"] > artwork["width"]
        assert row.evaluate("""el => {
            const rect = el.getBoundingClientRect();
            return document.elementFromPoint(rect.x+10,rect.y+10).closest('button')
                .matches('.track-select')
        }""")
        details = track.get_by_role("button", name="Track details: Discovery", exact=True)
        details.click(trial=True)
        assert details.bounding_box()["height"] >= 44
        mini_gradient = mini_mesh.evaluate("el => el.style.backgroundImage")
        page.locator(".mini-identity").click()
        tag = page.locator("#playing [data-genre-tag]")
        expect(tag).to_have_text("House")
        expect(page.locator("#playing .genre-action")).to_have_count(0)
        assert tag.evaluate("""tag => {
            const player = tag.closest('#playing');
            const rect = selector => player.querySelector(selector).getBoundingClientRect();
            const badge = tag.getBoundingClientRect();
            return badge.left >= Math.max(rect('h2').right, rect('p').right) &&
                badge.top >= rect('h2').top && badge.bottom <= rect('p').bottom &&
                badge.bottom <= rect('.detail-providers').top;
        }""")
        cover = page.locator("#sheet-detail .hero-cover")
        expect(cover).to_have_attribute("data-artwork", "ready")
        backdrop = page.locator(".now-playing-sheet .player-backdrop")
        _check_sheet_palette(page, grey=False)
        # A fixed accent replaces the pink controls but keeps the cover colours.
        gradient = backdrop.evaluate("el => el.style.backgroundImage")
        assert gradient == mini_gradient
        page.evaluate("document.documentElement.dataset.highlight = 'violet'")
        expect(page.locator(".now-playing-sheet .brand-logo")).to_have_css(
            "color", "rgb(163, 138, 239)"
        )
        for selector in (
            "[data-playback-toggle]",
            "[data-slot=slider-range]",
            "[data-slot=slider-thumb]",
        ):
            expect(page.locator(f"#sheet-embed {selector}")).to_have_css(
                "background-color", "rgb(163, 138, 239)"
            )
        assert backdrop.evaluate("el => el.style.backgroundImage") == gradient
        page.evaluate("document.documentElement.dataset.highlight = 'dynamic'")
        _check_sheet_palette(page, grey=False)
        expect(cover.locator("img")).to_have_attribute(
            "src", url.replace("320x320", "160x160") + "?palette=1"
        )
        expect(backdrop).to_have_attribute("aria-hidden", "true")
        expect(backdrop).to_have_css("pointer-events", "none")
        mark = page.locator(".playing-art-mark")
        expect(mark).to_be_hidden()
        bounds = cover.bounding_box()
        assert 200 <= bounds["width"] <= 360
        assert abs(bounds["width"] - bounds["height"]) < 1
        page.set_viewport_size({"width": 375, "height": 667})
        toggle = page.get_by_role("button", name="Track details", exact=True)
        expect(page.get_by_role("button", name="Play queue", exact=True)).to_be_in_viewport(ratio=1)
        expect(page.locator("#detail-actions")).to_be_in_viewport(ratio=1)
        check_phone_transport(page)
        page.wait_for_function("""() => {
            const layer = document.querySelector('.player-backdrop');
            const title = document.querySelector('#playing');
            const fade = parseFloat(getComputedStyle(layer, '::before').top);
            const gap = title.getBoundingClientRect().top - layer.getBoundingClientRect().top - fade;
            return gap > 0 && gap < 40;
        }""")
        toggle.press("Enter")
        dock = page.locator(".dock-row .player-backdrop")
        expect(dock).to_be_visible()
        assert dock.evaluate("el => el.style.backgroundImage") == gradient
        expect(page.get_by_role("main", name="Track details", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Play queue", exact=True)).to_have_count(0)
        expect(page.locator("#sheet-embed .transport")).to_be_visible()
        expect(page.locator(".mobile-mini")).to_have_count(0)
        expect(page.locator("#detail-content")).to_be_in_viewport()
        expect(page.locator("#detail-heading")).to_have_attribute("data-docked", "true")
        genre = page.locator(".detail-summary [data-genre-tag]")
        expect(genre).to_have_text("House")
        expect(genre).to_have_attribute("data-variant", "secondary")
        summary = page.locator(".detail-summary")
        provider = summary.get_by_role("link").bounding_box()
        assert abs(provider["x"] - summary.bounding_box()["x"]) < 1
        assert provider["x"] + provider["width"] <= genre.bounding_box()["x"]
        assert cover.bounding_box()["width"] < bounds["width"]
        related = page.get_by_role("button", name="Sets · 4")
        expect(related).to_contain_text("Sets · 4")
        expect(related).to_contain_text("49 plays on 1001Tracklists")
        rows = page.locator(".fact-section .set-list li")
        expect(rows).to_have_count(3)
        page.get_by_role("button", name="Show all 4").click()
        expect(rows).to_have_count(4)
        for entry in sets:
            entry_link = page.get_by_role("link", name=entry["title"], exact=True)
            expect(entry_link).to_have_attribute("href", entry["url"])
            expect(entry_link).to_contain_text(entry["title"].rsplit(" ", 1)[0])
            expect(entry_link.locator("time")).to_have_text(f"{entry['recorded_at'][-2:]} Oct 2026")
            assert entry_link.bounding_box()["height"] >= 44
            assert entry_link.evaluate("node => node.scrollWidth <= node.clientWidth")
        page.locator("#close-detail").click()
        expect(toggle).to_be_focused()
        expect(page.get_by_role("dialog", name="Now playing", exact=True)).to_be_visible()
        expect(cover).to_be_in_viewport(ratio=1)
        page.set_viewport_size({"width": width, "height": 900})
        page.go_back()
    else:
        # Check the light, monochrome palette only where the artwork drives a background.
        page.set_viewport_size({"width": 390, "height": 900})
        page.get_by_role("button", name="Play Discovery", exact=True).click()
        _check_sheet_palette(page, grey=True)
        page.go_back()
        page.set_viewport_size({"width": width, "height": 900})
    page.unroute("https://resources.tidal.com/**", image_route)
    page.reload()
    expect(page.locator("#playing strong")).to_have_text("Discovery")
    expect(row.locator("img")).to_have_count(0)
    expect(page.locator(".brand-logo").first).to_have_css(
        "color", "rgb(163, 138, 239)" if width <= 850 else "rgb(81, 48, 170)"
    )
    assert row.bounding_box()["width"] == expected_width
    if width <= 850:
        page.locator(".mini-identity").click()
        expect(cover).to_be_hidden()
        expect(mark).to_be_visible()
        page.get_by_role("button", name="Track details", exact=True).press("Enter")
        expect(page.locator("#sheet-detail .hero-cover")).to_have_count(1)
        page.go_back()
        expect(page.get_by_role("dialog", name="Now playing", exact=True)).to_be_visible()
    else:
        # A failed cover should stay neutral in both the list and the inspector.
        for artwork in (row, page.locator("#detail-heading .hero-cover")):
            expect(artwork.locator(".artwork-fallback-mark")).to_have_css(
                "color", "rgb(55, 68, 86)"
            )
            expect(artwork).to_have_css(
                "background-image",
                "linear-gradient(155deg, rgb(197, 203, 211), rgb(212, 218, 225))",
            )
        _check_narrow_inspector(page)
        panel = page.locator(".fact-section")
        expect(panel.get_by_role("button", name="Sets · 4")).to_contain_text(
            "49 plays on 1001Tracklists"
        )
        expect(panel.locator(".set-list li")).to_have_count(3)
        # Only the panel changes width. The viewport stays desktop throughout.
        panel.evaluate("node => node.style.width = '500px'")
        expect(panel.locator(".set-list li")).to_have_count(4)
        expect(panel.get_by_role("button", name="Show all 4")).to_have_count(0)
        panel.evaluate("node => node.style.removeProperty('width')")
        panel.get_by_role("button", name="Show all 4").click()
        expect(panel.locator(".appearance-event span")).to_have_text(
            [entry["title"].rsplit(" ", 1)[0] for entry in sets]
        )
        expect(panel.locator(".appearance-event time")).to_have_count(4)
        assert panel.locator(".appearance-event").evaluate_all(
            "links => links.every(link => link.scrollWidth <= link.clientWidth)"
        )
        expect(page.locator("#detail-content")).not_to_have_attribute("aria-busy", "true")
        page.evaluate("""() => {
            window.savedRow = document.querySelector('.track-select');
            window.savedCover = document.querySelector('.hero-cover');
            window.savedPlayer = document.querySelector('.audio-player');
        }""")
        page.locator(".track-select").click()
        assert page.evaluate("""() => window.savedRow === document.querySelector('.track-select') &&
            window.savedCover === document.querySelector('.hero-cover') &&
            window.savedPlayer === document.querySelector('.audio-player')""")
        expect(page.locator("#detail-content")).not_to_contain_text("Loading track details")
    frame = page.locator(".audio-player")
    expect(frame).to_have_count(1)
    expect(frame).to_be_visible()
    expect(page.locator("#detail-heading h2")).to_be_visible()
    expect(page.locator("#detail-heading p")).to_be_visible()
    expect(frame.get_by_role("button", name="Play", exact=True)).to_be_visible()
    if width <= 850:
        assert page.locator("audio").evaluate("audio => audio.paused")
    else:
        assert page.locator("audio").get_attribute("src") is None
    assert page.locator("audio").evaluate("audio => audio.volume") == 1
    if width > 850:
        expect(page.get_by_role("button", name="Mute", exact=True)).to_be_visible()
        expect(page.get_by_role("slider", name="Volume", exact=True)).to_have_attribute(
            "aria-valuenow", "1"
        )
    else:
        expect(page.get_by_role("slider", name="Volume", exact=True)).to_have_count(0)
        check_phone_transport(page)
    tidal = page.get_by_role("link", name="Open in Tidal", exact=True)
    expect(tidal).to_be_visible()
    expect(tidal).to_have_attribute("href", "https://tidal.com/track/7")
    if width > 850:
        expect(tidal.locator("svg")).to_have_attribute("viewBox", "0 2.4 16 10.667")
    title = page.locator("#detail-heading h2" if width <= 850 else "#playing").bounding_box()
    icon = tidal.bounding_box()
    if width > 850:
        assert icon["x"] + icon["width"] <= title["x"]
    expect(page.locator("iframe")).to_have_count(0)
    if width > 850:
        expect(page.locator(".player-content .player-cover")).to_be_visible()
        artwork = page.locator(".hero-cover").bounding_box()
        assert 200 <= artwork["width"] <= 360
        assert abs(artwork["width"] - artwork["height"]) < 1
        inspector = page.locator("#inspector").bounding_box()
        assert artwork["x"] == inspector["x"]
        assert artwork["y"] == inspector["y"]
        # Overlay scrollbars never narrow or crop the artwork.
        assert artwork["width"] == inspector["width"]
        assert artwork["width"] == page.locator(".inspector-body").evaluate(
            "node => node.clientWidth"
        )
        for selector in ["#detail-heading h2", "#detail-heading p"]:
            label = page.locator(selector).bounding_box()
            assert artwork["y"] < label["y"]
            assert label["y"] + label["height"] <= artwork["y"] + artwork["height"]
        main = page.locator("main").bounding_box()
        player = page.locator(".player").bounding_box()
        assert player["x"] == main["x"]
        assert player["x"] + player["width"] == inspector["x"] + inspector["width"]
        assert player["y"] == main["y"] + main["height"]
        # The title and controls share the shell colour under the tint.
        expect(page.locator(".player .track-transition-content")).to_have_css(
            "background-color", "rgba(0, 0, 0, 0)"
        )
        assert page.locator(".player").evaluate(
            "node => getComputedStyle(node).backgroundColor === "
            "getComputedStyle(document.querySelector('.app-shell')).backgroundColor"
        )
        expect(page.locator("main")).to_have_css("overflow-y", "auto")
        for selector in [".sidebar", ".main-panel", "aside#inspector"]:
            expect(page.locator(selector)).to_have_css("border-radius", "8px")
        assert (
            page.locator(".sidebar").bounding_box()["y"]
            == page.locator(".main-panel").bounding_box()["y"]
        )
        header = page.locator(".workspace-header").bounding_box()
        assert main["y"] == header["y"] + header["height"]
        assert inspector["y"] + inspector["height"] == player["y"]
        controls = page.locator("#compact-playback").bounding_box()
        assert controls["x"] >= player["x"]
        assert controls["x"] + controls["width"] <= player["x"] + player["width"]
    else:
        expect(page.locator("#sheet-detail .hero-cover")).to_be_hidden()
        assert page.locator("#detail-actions").bounding_box()["y"] >= 0
    expect(page.locator("#detail-actions .review-actions")).to_be_visible()
    page.wait_for_function(
        "document.querySelector('#detail-actions').getBoundingClientRect().bottom <= innerHeight"
    )
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.locator(".track-row").bounding_box()["height"] <= 80
    if width == 390:
        expect(page.locator("#sheet-embed .audio-player")).to_have_count(1)
        expect(page.locator(".player")).to_be_hidden()
        actions = page.locator("#detail-actions").bounding_box()
        sheet = page.locator("#inspector").bounding_box()
        assert actions["y"] + actions["height"] <= sheet["y"] + sheet["height"]
        page.go_back()
        expect(page.locator(".mobile-mini .audio-player")).to_have_count(1)
        page.locator(".mini-identity").click()
        expect(page.locator("#sheet-embed .audio-player")).to_have_count(1)
        page.set_viewport_size({"width": 1440, "height": 900})
        expect(page.locator("#compact-playback .audio-player")).to_have_count(1)
    else:
        expect(page.locator("#compact-playback .audio-player")).to_have_count(1)
    expect(page.locator(".player-backdrop")).to_have_count(0)
    # Re-selecting a track retains one player.
    page.locator(".track-select").click()
    expect(page.locator(".audio-player")).to_have_count(1)

    selected_style = """node => {
        const style = getComputedStyle(node);
        return [style.backgroundColor, style.color, style.boxShadow, style.fontWeight];
    }"""
    expected = page.locator('.sidebar [data-view="queue"]').evaluate(selected_style)
    page.get_by_role("button", name="Settings", exact=True).click()
    settings = page.locator('.sidebar [data-view="security"]')
    page.route(
        "**/api/names",
        lambda route: route.fulfill(json={"items": [], "people": [], "track_counts": {}}),
    )
    for tab in ["Account", "Appearance", "Connections", "Discovery", "Grouping", "Logs"]:
        page.get_by_role("tab", name=tab, exact=True).click()
        expect(settings).to_have_attribute("aria-current", "page")
        expect(page.locator(".sidebar [aria-current=page]")).to_have_count(1)
        expect(settings).to_have_css("background-color", expected[0])
        assert settings.evaluate(selected_style)[1:] == expected[1:]
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.mouse.move(0, 0)
    expect(page.locator('.sidebar [data-view="dig"]')).to_have_attribute("aria-current", "page")
    expect(page.locator('.sidebar [data-view="dig"]')).to_have_css("background-color", expected[0])


def test_panels_resize_collapse_and_restore_without_reloading_player(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    item = {
        "track_id": 1,
        "title": "Discovery",
        "artist": "Producer",
        "facts": {},
        "links": [{"provider": "tidal", "embed_url": "https://embed.tidal.com/tracks/7"}],
    }
    open_app(page, queue={"items": [item]})
    page.locator(".audio-player").evaluate("node => window.savedPlayer = node")
    handle = page.get_by_role("separator", name="Player width")
    initial = page.locator("#inspector").bounding_box()["width"]
    handle.focus()
    page.keyboard.press("ArrowLeft", delay=100)
    page.wait_for_function(
        "document.querySelector('#inspector').getBoundingClientRect().width > " + str(initial)
    )
    box = page.get_by_role("separator", name="Library width").bounding_box()
    expected_nav_width = page.locator(".sidebar").bounding_box()["width"] + 40
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 60)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] / 2 + 40, box["y"] + 60, steps=10)
    page.mouse.up()
    nav_width = page.locator(".sidebar").bounding_box()["width"]
    page.wait_for_function(
        "Math.abs(document.querySelector('.sidebar').getBoundingClientRect().width - "
        + str(expected_nav_width)
        + ") < 1"
    )
    nav_width = page.locator(".sidebar").bounding_box()["width"]
    for name, selector in [("nav", ".sidebar"), ("detail", "#inspector")]:
        toggle = page.locator(f"#toggle-{name}")
        assert toggle.locator("svg").count() == 1
        assert toggle.locator("xpath=ancestor::aside").count() == 1
        toggle.click()
        expect(toggle).to_have_attribute("aria-expanded", "false")
        expect(toggle).to_be_visible()
        assert page.locator(selector).bounding_box()["width"] <= 64
        if name == "nav":
            expect(page.get_by_role("button", name="Listen", exact=True)).to_be_visible()
            expect(page.locator(".sidebar .nav-label").first).to_be_hidden()
        else:
            expect(page.locator("#detail")).to_be_hidden()
        toggle.click()
        expect(page.locator(selector)).to_be_visible()
    assert page.locator(".audio-player").evaluate("node => node === window.savedPlayer")
    page.reload()
    expect(page.locator("#playing strong")).to_have_text("Discovery")
    assert abs(page.locator(".sidebar").bounding_box()["width"] - nav_width) < 1
    page.wait_for_function(
        "document.querySelector('#inspector').getBoundingClientRect().width > " + str(initial)
    )
    page.set_viewport_size({"width": 900, "height": 900})
    for name in ["Library width", "Player width"]:
        page.get_by_role("separator", name=name).focus()
        page.keyboard.press("End")
    assert page.locator("main").bounding_box()["width"] >= 300
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("#toggle-nav").click()
    page.locator("#toggle-detail").click()
    page.set_viewport_size({"width": 390, "height": 900})
    expect(page.locator(".sidebar")).to_be_visible()
    page.locator(".row-details").click()
    expect(page.locator("#inspector")).to_be_visible()


def test_player_review_layout_stays_anchored_when_list_width_changes(browser_page):
    width = 1900
    scrollbar_width = 17
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    items = [
        {
            "track_id": i,
            "title": f"Track {i}",
            "artist": "Producer",
            "facts": {},
            "links": [{"provider": "tidal", "url": "https://tidal.com/track/7"}],
        }
        for i in range(1, 51)
    ]
    page.add_init_script(
        f"""document.addEventListener("readystatechange", () => {{
            const style = document.createElement("style");
            style.textContent = "main::-webkit-scrollbar, .player::-webkit-scrollbar {{width: {scrollbar_width}px}}";
            document.head.append(style);
        }}, {{once: true}})"""
    )
    open_app(page, queue={"items": items})
    expect(page.locator(".track-row")).to_have_count(50)
    main = page.locator("main")
    assert main.evaluate("element => element.scrollHeight > element.clientHeight")
    expect(main).to_have_css("overflow-y", "auto")
    main.hover()
    page.mouse.wheel(0, 500)
    page.wait_for_function("document.querySelector('main').scrollTop > 0")
    expect(page.locator(".track-row").first).to_have_css("border-radius", "10px")
    expect(page.locator(".track-row").first).to_have_css("border-bottom-width", "0px")
    assert main.evaluate("element => element.offsetWidth - element.clientWidth") == scrollbar_width
    assert (
        page.locator(".player").evaluate("element => element.offsetWidth - element.clientWidth")
        == 0
    )
    actions = page.locator(".player .review-actions")
    original = actions.bounding_box()
    assert (
        original["width"]
        == page.locator(".track-row .review-actions").first.bounding_box()["width"]
    )
    main.evaluate("element => element.scrollTop = 600")
    assert actions.bounding_box() == original
    page.locator("#toggle-detail").click()
    expect(page.locator("#toggle-detail")).to_have_attribute("aria-expanded", "false")
    assert actions.bounding_box() == original
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
