# Setup, downloads and playback coverage

The 12 December 2026 inventory contained 147 browser cases across these two groups. Pytest now collects 41, including every engine and parameter. Setup and downloads went from 74 to 18. Audio and queue went from 73 to 23. The combined total matches the plan. Four more setup journeys and four fewer playback permutations preserve both popup outcomes, cross-tab security, connection permissions and download behaviour while sharing the media engine checks across features.

| File in `tests/` | Before | After | Browser assertions retained |
| --- | ---: | ---: | --- |
| `test_web_connections.py` | 28 | 4 | Concurrent sign-ins with a real Tidal popup and a blocked SoundCloud popup, real configuration edits and reload, folder permissions and focus, and internal scrolling on phone. |
| `test_web_downloads.py` | 35 | 9 | Queue filtering, a job through progress toast and History, independent saved filters, enablement under the operation lock, audio quality, tab motion and interrupted navigation, reviewed playback, loading and submission of unloaded pages, History pagination, the combined connection check and table resizing. |
| `test_web_owner_auth.py` | 2 | 1 | Phone owner setup, secure cookie attributes, key rotation, logout across two viewport sizes and session-only sign-in. |
| `test_web_onboarding.py` | 3 | 1 | Start on phone without a dig request, open Connections, reload with managed credentials on desktop and check the completed checklist disappears. |
| `test_web_soundcloud_login.py` | 2 | 1 | Approval popup, local runner, saved account, capability check and credential redaction. |
| `test_web_soundcloud_search.py` | 2 | 1 | Match and play from the local API on desktop. Reload the artist on phone and check cached request counts. |
| `test_web_collection_hosts.py` | 2 | 1 | Test and save on desktop, disconnect on phone and check submitted IDs, pending revocation and overflow. |
| `test_web_playback.py` | 38 | 11 | Blocked refresh outside the queue, desktop row selection and title navigation, owned-track shortcuts, volume geometry and persistence, hover and keyboard seeking, native playback across layout changes, keyboard controls, actual track endings, stale responses, preloading and media sessions. |
| `test_web_play_queue.py` | 9 | 2 | Desktop drawer geometry, dismissal, focus and listening history. Phone keyboard shortcuts and review submission. |
| `test_web_hls_cache.py` | 9 | 3 | Native Chromium preloading, playing refresh in Chromium with hls.js and paused refresh in Firefox. |
| `test_web_beatport.py` | 10 | 4 | Artwork and fallback branding across a resize, media error and navigation race, automatic full-to-preview advancement and credential reconciliation. |
| `test_web_soundcloud.py` | 7 | 3 | Cached list and detail artwork before native playback, seeking and switching with one audio element, fatal hls.js fallback and phone retry toast. |

## Replacement assertions

Component paths below are relative to `ui/src/features/`. They mount production components or hooks with local request doubles.

- `connections.test.tsx` checks immediate sign-in enablement, in-flight edits, navigation flush, saving before checking, invalidating the result on edit, masked secret retention and identical retry payloads, clearing the secret and dismissing the notification, legacy API guidance and the judge enable switch. HTTP 200 failure bodies and HTTP 500 errors produce a redacted collection error. Tidal, Beatport and SoundCloud each check reconnect and successful retry messages. Beatport login and reconnect check the run arguments, capability request and failure wording.
- `../lib/browser-login.test.ts` checks cancellation, the server request and omission of a subsequent capability check. `tests/test_login_cancellation.py` verifies that late approval cannot replace a previous SoundCloud session. `runs.test.tsx` checks concurrent sign-ins and independent library work.
- `connections.test.tsx` checks both download probe requests and separate Streamrip and location failures. `tests/test_downloads.py` checks private session access, write failures, probe cleanup, history filters and paging, activity and retry state. The browser still checks the combined success against the application.
- `download-activity.test.tsx` expands all four stages and checks provider, size, codec, sample rate, duration, genre, saved path and final verification. It opens running, failed and successful jobs through Activity and checks request paths, including the absence of generic event subscriptions. `downloads-state.test.tsx` covers independent request keys and reuse after a lost response.
- `playback-library.test.tsx` checks fallback after a 404 for the saved track and ordered advancement through reviewed downloads. `library-review.test.tsx` exercises all three verdicts with lost replies, visible rows and queue exclusion. `playback.test.tsx` checks playable boundaries, unavailable links, a listening sequence of 1 → 3 → 2 → 3 → 1 and pause/resume without a duplicate history entry.
- `playback-hls.test.tsx` and `playback-preload.test.ts` check native selection, disposal, source changes during preparation, bounded speculative reads and relay requests. The retained browser cases exercise real audio, fixture segments and requests.

## Sampling limits

The suite no longer runs each media action on both engines. Firefox retains the paused HLS restore. Chromium covers media sessions, native preloading and blocked autoplay. The desktop title journey covers the current queue. The reviewed title destination, each provider's button geometry, all four table-tab layouts, repeated light and dark artwork checks and a browser cancellation toast are no longer separate browser assertions. Downloads uses the New table for shared column breakpoints, Queue for playback, History for paging and a normal-motion phone tab transition. Reduced motion is exercised elsewhere in the browser suite.

Isolated UI copies failed the relevant tests when an earlier autosave overwrote a newer edit, a retry discarded its original request key, or previous-track navigation stopped unwinding listening history. Removing only the immediate queued write still allowed the debounce timer to save the edit. The ordering check establishes eventual delivery of both edits without specifying a timer duration.
