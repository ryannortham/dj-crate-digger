# People and preferences browser coverage

Pytest collects 22 cases across these six files, down from 186 in the December
2026 inventory. Both history routes share one browser session. Component and
backend tests are separate.

| File in `tests/` | Before | After | Retained browser evidence |
| --- | ---: | ---: | --- |
| `test_web_people_tuning.py` | 117 | 13 | Directory and profile layout, sticky headings, search and filtering, history navigation, playback, restored scroll and system appearance |
| `test_web_artist_names.py` | 26 | 2 | Workspace scrolling, aligned editing controls and real saves and invalid input styling |
| `test_web_genres.py` | 32 | 4 | Visible row classification, drafts and undo, persisted track replacement and truncated labels |
| `test_web_artist_affinities.py` | 5 | 1 | Keyboard boundaries, dragging across neutral, one write on release and reconciliation after a lost response |
| `test_web_display_trust.py` | 2 | 1 | Desktop dial edit followed by phone reload against the real app, unchanged assessment keys and no judge calls |
| `test_web_grouping.py` | 4 | 1 | Keyboard disclosure and persisted drafts, header bounds before and after a delayed response |
| **Total** | **186** | **22** | |

## What Chromium measures

- At 390 pixels, the directory and profile skeletons reserve space for controls, tags and 36-pixel provider icons. Loaded profile columns retain their horizontal position and width within one pixel. The card journey resizes from 2700 × 1000 to 390 × 620 pixels and checks two columns becoming one, the portrait, pickaxe inset, tag overflow tooltip, trust alignment and sticky header hit testing. Reviewed column headings stay below the toolbar after a 450-pixel scroll and a 1440 to 1000 to 1440 resize.
- Phone filters select from 61 artists, check keyboard selection, focus styling, chips and reset alignment. The phone picker overlays the cards without moving the tabs. One phone journey adds, removes and restores a selector with the keyboard and starts a dig.
- History exercises a cold phone dialog with browser Back and a warm desktop card with in-app Back. Both load a second page, scroll over 1000 pixels and restore selection, focus and position within one pixel. A separate phone journey checks independent On Deck and History positions, query text and disclosure state across an artist visit.
- At 2600 pixels the three profile sections page independently. The biography journey checks the cooldown row, portrait, controls, wrapping and literal text after resizing through 2135, 1280 and 390 pixels. Desktop hover checks the centred 32-pixel play overlay, dates and review controls. The phone journeys check lookup, playback and reload of 61 directory cards and 45 profile rows, including scroll restoration within two pixels. Phone checks compare the widths of controls in Discovery and Appearance, switch between light and dark system themes, and verify that the selected accent colour survives a reload.
- Artist settings scroll 40 rules inside the workspace on phone. At 1440 pixels the input and button edges, action sizes and variant row bounds align. The phone trust dials have touch targets of at least 44 pixels. A vertical swipe scrolls the profile. A horizontal drag ignores vertical drift, and cancellation discards its preview. Dragging across the midpoint previews neutral trust and then a negative value before release. Grouping checks draft survival between phone and desktop with different motion preferences, plus exact header bounds across a pending response.
- Reviewed rows request genres only when visible and keep the same audio element. Editing moves from desktop to phone. The phone replacement journey checks saved state and unchanged ranking. The desktop genre pill must truncate below 32 pixels high and reveal its complete text on hover.

## State checks outside Chromium

- `ui/src/features/people.test.tsx` covers directory retry and literal biography text in the shared dialog. `grouping.test.tsx` checks hidden characters and literal artist names. Chromium still measures the biography, dialog scrolling, disclosure geometry and draft survival while data loads.

- `ui/src/features/artist-selection.test.tsx` covers lost add and remove replies with and without a committed write, independent sources, stale suggestions, duplicate names in combined and split results, rejected picker and catalogue selections, retry payloads, and older search and history endpoints. It checks a failed second page retains 12 cards, retries just the failed offset and displays the first 12 and the new thirteenth card. Cached profiles retain three sections with or without genre tags when refresh fails.
- `ui/src/features/grouping.test.tsx` checks drafts, old responses without counts, catalogue portraits and Enter selection, saved and unsaved merge conflicts, rollback, queued undo, duplicate clicks, failed restoration and retry. Genre tests check effective aliases, moving a whole genre and its variants, compact reads, failed adds and renames, and cache invalidation. Track badges stay read-only on collection and owned tracks. A busy response leaves the current badge enabled and unchanged, and retired options stay hidden. `ui/src/lib/genres.test.ts` covers temporary ID remapping and dependent writes. `tests/test_artist_names.py` exercises credit reassignment, conflict rollback and variant removal against SQLite.
- `ui/src/features/discovery.test.tsx` checks no writes on visits, exact single-field patches, retained custom values, retry after remount and a newer edit during an in-flight save. `tests/test_web_roundtrip.py` retains real preference persistence. `ui/src/lib/affinities.test.ts` covers effective trust, offset calculation, uncertain writes and rapid edits during saves. `ui/src/lib/visible-genres.test.tsx` checks visibility, batching, pending state and cache updates.
- Shared coverage is described in [Dig and Logs](browser-shared.md). It includes the selector lifecycle, artwork loading, Logs, keyboard controls and transitions. The [playback checks](browser-playback.md) cover player state and audio reuse.

Temporary in-memory faults made the relevant component tests fail when a saved
On Deck add was treated as rejected, a duplicate catalogue result was offered,
or an earlier save overwrote a newer preference.

## Sampling limits

The 17-case estimate left out browser checks for trust persistence,
name editing, Reviewed heading alignment, directory filters and the compact
artist picker. These remain in the 22 cases above.

The smaller sample drops independent checks for every header and intermediate
width, every combination of history entry point and Back action, every
biography and metadata layout, repeated light and dark hover styles, per-tab
motion, and every sidebar skeleton and interrupted genre animation. Component
tests can catch incorrect state and requests. They cannot detect pixel drift,
focus changes or animation timing in omitted combinations.
