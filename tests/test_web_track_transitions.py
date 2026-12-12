"""A real sidebar fade can be interrupted without moving the cover or player."""

from playwright.sync_api import expect
from test_web_browser import open_app


def test_interrupted_sidebar_fade_preserves_blend_and_fixed_artwork(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 1000})
    page.emulate_media(reduced_motion="no-preference")
    tracks = [
        {"track_id": index, "title": f"Song {index}", "artist": "Producer", "facts": {}}
        for index in range(1, 4)
    ]
    tracks[1]["title"] = "Song 2 — a much longer extended remix title " * 3
    open_app(page, queue={"items": tracks})
    expect(page.locator(".detail-ready")).to_be_visible()
    artwork = page.locator("#detail-heading .hero-cover").bounding_box()
    panel_height = page.locator("#inspector").bounding_box()["height"]
    page.locator("#detail").evaluate(
        "async el => await Promise.allSettled(el.getAnimations({subtree:true}).map(a=>a.finished))"
    )
    pending = {}
    for index in [2, 3]:
        page.route(
            f"**/api/tracks/{index}",
            lambda route: pending.__setitem__(int(route.request.url.rsplit("/", 1)[-1]), route),
        )
    page.evaluate("""() => {
        document.documentElement.style.setProperty('--motion-content', '600ms');
        document.documentElement.style.setProperty('--ease-standard', 'linear');
    }""")
    page.locator('[data-track-id="2"]').click()
    pending[2].fulfill(
        json={
            **tracks[1],
            "appearances": [{"title": f"Long set {i}", "kind": "set"} for i in range(20)],
        }
    )
    expect(page.locator("#detail-heading h2")).to_have_text(tracks[1]["title"])
    before = page.locator("#detail").evaluate("""el => {
        const animations = el.getAnimations({subtree:true});
        for (const animation of animations) {
            if (animation.id === 'track-crossfade') {
                animation.pause();
                animation.currentTime = 120;
            }
        }
        const content = el.querySelector(':scope > .track-transition > .track-transition-content');
        return {
            opacity: getComputedStyle(content).opacity,
            height: el.querySelector('.track-transition').getBoundingClientRect().height,
            artworkHeight: el.querySelector('#detail-heading .hero-cover').getBoundingClientRect().height,
        };
    }""")
    assert 0 < float(before["opacity"]) < 1
    page.locator('[data-track-id="3"]').click()
    pending[3].fulfill(json={**tracks[2], "appearances": []})
    expect(page.locator("#detail-heading h2")).to_have_text("Song 3")
    after = page.locator("#detail").evaluate("""el => {
        const snapshot = el.closest('[data-slot=scroll-area]').querySelector(':scope > .track-transition-snapshot');
        const animations = el.getAnimations({subtree:true});
        return {
            opacity: snapshot.lastElementChild.style.opacity,
            retained: !!snapshot.querySelector('.track-transition-snapshot'),
            changesHeight: animations.some(a => a.effect.getKeyframes().some(frame => 'height' in frame)),
            artworkHeight: el.querySelector('#detail-heading .hero-cover').getBoundingClientRect().height,
        };
    }""")
    assert after["opacity"] == before["opacity"]
    assert after["retained"]
    assert not after["changesHeight"]
    assert abs(after["artworkHeight"] - before["artworkHeight"]) < 1
    assert abs(after["artworkHeight"] - artwork["height"]) < 1
    assert page.locator("#inspector").bounding_box()["height"] == panel_height
    page.locator("#detail").evaluate(
        "async el => await Promise.allSettled(el.getAnimations({subtree:true}).map(a=>a.finished))"
    )
    expect(page.locator(".inspector-scroll > .track-transition-snapshot")).to_have_count(0)


def test_sidebar_fade_snapshot_keeps_the_outgoing_layout(engine_page):
    width = 2560
    page = engine_page
    page.set_viewport_size({"width": width, "height": 1200})
    page.emulate_media(reduced_motion="no-preference")
    tracks = [
        {"track_id": i, "title": f"Song {i}", "artist": "Producer", "facts": {}} for i in [1, 2]
    ]
    open_app(page, queue={"items": tracks})

    def detail(route):
        i = int(route.request.url.rsplit("/", 1)[-1])
        route.fulfill(
            json={
                **tracks[i - 1],
                "appearances": [
                    {
                        "title": f"Related set {j}",
                        "kind": "set",
                        "url": "https://example.com/set",
                    }
                    for j in range(i)
                ],
                "facts": {
                    "credits": [
                        {"person_id": j, "name": f"Producer {j}", "role": "artist"}
                        for j in range(1, i + 2)
                    ]
                },
            }
        )

    page.route("**/api/tracks/1", detail)
    page.route("**/api/tracks/2", detail)
    page.reload()
    expect(page.locator("#detail .track-credits")).to_be_visible()
    page.locator("#detail").evaluate(
        """async el => {
            await document.fonts.ready;
            // Radix measures its opening content after the first layout.
            await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
            await Promise.allSettled(el.getAnimations({subtree:true}).map(a=>a.finished));
            await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        }"""
    )
    geometry = """root => Object.fromEntries([
        '.detail-heading', '.detail-identity', '.fact-section', '.appearance-event',
        '.track-credits', '.credit-line'
    ].map(selector => {
        const r = root.querySelector(selector).getBoundingClientRect();
        return [selector, [r.x, r.y, r.width, r.height]];
    }))"""
    before = page.locator("#detail").evaluate(geometry)
    page.evaluate("document.documentElement.style.setProperty('--motion-content', '1000ms')")
    page.locator('[data-track-id="2"]').click()
    expect(page.locator("#detail-heading h2")).to_have_text("Song 2")
    snapshot = page.locator(".inspector-scroll > .track-transition-snapshot")
    expect(snapshot).to_have_count(1)
    during = snapshot.evaluate(geometry)
    for selector in before:
        assert all(
            abs(a - b) < 0.1 for a, b in zip(before[selector], during[selector], strict=True)
        ), (selector, before[selector], during[selector])
