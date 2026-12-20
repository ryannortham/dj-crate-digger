# Choosing tests

- Use Vitest in `ui/src/` for UI state, filtering, retries and escaping. Use backend pytest for API contracts and persistence.
- Extend a Playwright journey for native media, layout, focus, history, cookies, popups, live streams or other behaviour that requires a browser.
- Share setup and switch viewport, theme or motion with `set_viewport_size` or `emulate_media`. Keep independent scenarios separate. Collection allows at most two cases per browser function unless explicitly exempted.
- Seed only the data the test exercises. Avoid repeating sign-in, navigation and reloads within a journey unless they are part of the behaviour under test. Keep independent tests isolated.
- Wait for an observable result such as a rendered row or a media event. Use a controlled clock for timers where possible. Avoid fixed sleeps and retries that hide flaky behaviour.
- Time the affected tests before and after extending a journey or changing a shared fixture. Check setup and teardown as well as the test body. Follow the [runtime guide](../docs/verification.md#test-runtime).
- When retiring browser cases, lower `BROWSER_LIMIT` in `scripts/ci_shard.py` and the matching ceiling in `tests/test_ci_shard.py`. Never raise the limit without owner approval.
