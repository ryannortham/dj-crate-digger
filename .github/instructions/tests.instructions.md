---
applyTo: "tests/**,ui/**/*.test.*"
---

# Choosing tests

- Use Vitest in `ui/src/` for UI state, filtering, retries and escaping. Use backend pytest for API contracts and persistence.
- Extend a Playwright journey for native media, layout, focus, history, cookies, popups, live streams or other behaviour that requires a browser.
- Share setup and switch viewport, theme or motion with `set_viewport_size` or `emulate_media`. Keep independent scenarios separate. Collection allows at most two cases per browser function unless explicitly exempted.
- Lower `BROWSER_LIMIT` in `scripts/ci_shard.py` as cases are retired. Never raise it without owner approval.
