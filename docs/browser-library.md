# Library and review coverage

The 78 browser cases at the December baseline now use 31 cases. Pytest counts
each parameter separately. The original estimate of 17 omitted several layout
and recovery checks, including the empty screens used by the screenshot command.

| Module under `tests/` | Cases | Evidence retained |
| --- | ---: | --- |
| `test_web_browser.py` | 10 | Related audio on phone, saved review after HTTP error, focus during progress, set-column geometry, portrait links and paged profile, scroll retry, short pages, two reload paths and branded crash recovery |
| `test_web_empty_states.py` | 7 | Empty and failed library, dig, download, directory and Activity views, both profile themes, retry and compact watermarks |
| `test_web_roundtrip.py` | 4 | Untrusted progress text, single-field discovery updates, clear and history receipts, pagination after a review, search in both tabs |
| `test_web_track_filters.py` | 1 | Filters remain editable during refresh, long chip truncation and removal, role matches and stored choices across reload |
| `test_web_review_controls.py` | 6 | Date and hover alignment, keyboard reviews, phone gestures and modal focus, external link, history and expired session |
| `test_web_row_selection.py` | 1 | A tap on row padding opens details and restores focus on close |
| `test_web_local_feedback.py` | 1 | Phone reviews, clearing and changing a verdict, persisted affinity nudges and a forbidden judge |
| `test_web_outcomes.py` | 1 | Visible-row receipts and reload deduplication |

## Where state checks moved

- `ui/src/features/listening.test.tsx` renders the real row. It distinguishes
  plain cells from nested profile links, Ctrl-click and review buttons. It checks
  empty assessments with judging enabled and disabled, the legacy set field,
  multiple sets, empty facts and the overflow count. The browser measures mixed
  rows together and checks partial assessments during a lost review response.
- `ui/src/features/library-review.test.tsx` exercises a rejected write and all
  three saved verdicts after an HTTP failure. It checks the exact write count,
  reconciliation read, toast, retained rows and next playable recording.
  `tests/test_selector_independence.py` checks an affinity adjustment against
  the actual search plan and saved producer and DJ preferences.
- `ui/src/features/runs.test.tsx`, `dig-progress-toast.test.tsx` and
  `activity.test.tsx` cover submission errors, polling, background jobs, failure
  notifications and retained details. `ui/src/components/error-boundary.test.tsx`
  checks the recovery controls. A real browser still checks bounded diagnostics
  and the branded fallback when the app crashes.

## Sampling limits

The browser checks one paged DJ profile rather than repeating pagination for
each role. It measures row controls at 1440 pixels, samples related audio and
profile return on a phone and uses the same loaded surface through breakpoint
changes. Separate lazy-chunk failure, every terminal status across navigation
and every desktop review permutation are no longer end-to-end assertions.
Component coverage cannot establish pixel equivalence for omitted widths.

Two temporary Vite transforms exercised the replacement tests. Treating every
reconciled review as unsaved failed the up, down and dismiss cases. Removing
the row's anchor guard failed the nested link test. The unmodified suite
passed all four.
