# Shared UI, Dig and Logs browser coverage

The December 2026 inventory counted 199 browser cases. Pytest now collects 31
across these groups, including each parameter, both sidebar snapshot engines
and the unchanged visual preview. Component and API tests are counted separately.

| File in `tests/` | Before | After | Retained browser evidence |
| --- | ---: | ---: | --- |
| `test_web_prepared_digs.py` | 38 | 6 | Card hit areas and profile transitions. History scroll, retry, focus and reload. Single and double column card removal. Phone footer and progress. Active run restoration. Real API completion and history. |
| `test_web_dig_completion.py` | 4 | 1 | Desktop completion resized to a short phone for Next Dig, plus phone navigation, one preparation, top ten and reduced motion |
| `test_web_dig_mural.py` | 2 | 1 | Tile frames while images load, seed persistence and actual resize |
| `test_web_run_trace.py` | 14 | 3 | Logs pagination, retry, keyboard filters, disclosure focus, navigation, reduced spinner motion and reload |
| `test_web_artwork_loading.py` | 12 | 2 | Portrait reuse through directory navigation and a phone review during artwork loading and pagination |
| **Dig and Logs** | **70** | **13** | |
| `test_web_motion.py` | 34 | 4 | Panel drag and reversal, shell stability, token overrides, interrupted Settings and Dig tabs, audio identity |
| `test_web_control_motion.py` | 6 | 1 | Computed timings, switch position and accessible descriptions with and without motion |
| `test_web_track_transitions.py` | 21 | 3 | Interrupted fade with held responses and outgoing sidebar geometry on Chromium and Firefox |
| `test_web_control_semantics.py` | 6 | 1 | Keyboard focus and tab bounds at 320 pixels |
| `test_web_loading.py` | 18 | 1 | Unplayable phone Reviewed list and playable wide queue. Compare skeleton and final player geometry. |
| `test_web_hover_controls.py` | 4 | 1 | Keyboard tooltip dismissal and theme colour |
| `test_web_artwork.py` | 35 | 3 | Real image errors and fallback requests, sheet and player identity, sidebar resize, theme navigation and scrollbar alignment |
| `test_web_portrait_crops.py` | 4 | 1 | Artist, selector and album image fades on phone |
| `test_web_visual_preview.py` | 1 | 3 | Screenshot command, remembered login and touch rotation |
| **Shared UI** | **129** | **18** | |

## Where the assertions run

- `ui/src/features/dig.test.tsx` mounts the production Dig component. Blocked and failed cards check Start availability and artist actions. Both source blocks check recovery text, restoration URL, absence of a pause and immediate retry. The manual removal cases distinguish empty and failed rows, verify the exact DELETE and refetch after a lost response, and reject an accidental review. The negative review case verifies the down verdict, reconciliation and absence of duplicate actions. Remount cases check the prepare body, saved rows and number of writes.
- The batch test advances the query timer through preparing, ready, empty and replacement states. It checks order, spinner counts, Start availability, links, controls and DOM identity, then remounts with a cleared cache. A separate manual selector outside the automatic batch checks that genre tags stay in the sets area, untagged rows omit the list, controls remain enabled and the same card receives the finished sets.
- `tests/test_prepared_digs.py` checks the server side of these flows. See `test_empty_manual_removal_keeps_selector_preference_and_cooldown`, `test_like_dislike_and_skip_are_independent_of_producer_preferences`, `test_next_batch_excludes_reserves_and_replaces_empty_results`, `test_api_read_is_cache_only_and_add_returns_pending_card` and `test_successful_dig_prepares_next_sets_and_portrait_after_completion`. The phone browser journey checks the last set clears the fixed footer before starting a dig.
- `ui/src/features/artist-selection.test.tsx` covers saved and rejected pickaxe writes. `runs.test.tsx` covers concurrent provider progress and task isolation. `run-trace.test.tsx` checks diagnostic counts, failure and warning text, provider stages and retained disclosure state. `activity.test.tsx` checks expired diagnostics, duration, redacted parameters, result, error, the Connections callback and absence of repeated login requests.
- `ui/src/features/artwork-loader.test.ts` checks partial arrivals, independent misses, batching, cooldowns and failed lookups. `ui/src/components/artwork-loading.test.tsx` checks spinner lifetime through fallback, load and error. The browser verifies the exact rendition URLs and stable bounds after failure. `ui/src/features/inspector.test.tsx` covers related recordings and person navigation. `playback.test.tsx` covers audio reuse, player state and playback history.

An isolated fault check changed the removal verdict from down to clear and bypassed
both batch membership checks. The negative-response and polling tests each failed
on the corresponding assertion.

## Sampling limits

The initial estimate was 27 cases. The suite retains real keyboard filtering,
mural resizing, tooltip focus, portrait fades and login across browser restarts.
Viewport and motion variants share sessions. The visual preview command still
captures both phone and desktop.

The smaller matrix retires several independent visual checks. These include
intermediate pixels over the player, secondary panel and sidebar loading layouts,
scroll offsets during a long-to-short fade, individual truncation breakpoints,
portrait head alignment, pointer-only hover variants and per-tab history
transitions. Component tests exercise state changes but cannot detect those
specific rendering regressions. Real completion and reload still exercise the
API in Chromium. Lost-response behaviour and preference persistence now run
at separate component and service boundaries.
