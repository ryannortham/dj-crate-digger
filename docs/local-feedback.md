# Song assessments and immediate local feedback

The owner requested restoration of the working v2 song-level judgement on 25 October 2026,
with cheaper reuse and immediate likes/dislikes that make no paid API calls. The `activity`
mode retains its full frozen collection, listening context, musical directions and individual
liked/disliked examples. Each candidate retains title/version, credits, set genres, selectors,
events and co-played owned tracks. Artist-only mode and its historical answers remain available.

## Reviews and manual tuning

`ranking/feedback.py` derives current producer/selector affinities from resolved explicit reviews
using `(likes - dislikes) / (likes + dislikes + 2)`. Dismissals never create role votes.
Relevant remix/edit makers receive production credit; indirect original credits do not. Each
recording counts once per person/role, selectors exclude self-plays, and conflicts are unknown.
Frozen baseline affinities are derived from the individual review examples already supplied in
the activity snapshot. This also works for installations without an artist snapshot.

For each person and role, effective affinity = clamp(automatic affinity + manual adjustment, -1, 1).
Local delta = effective affinity minus the frozen automatic value. Manual tuning never replaces
the automatic evidence: later likes, dislikes and undo continue to change the rating.
The producer adjustment is 0.5 times the mean maker delta, clamped to ±0.5. The selector
adjustment is 0.25 times the sum of selector deltas, clamped to ±0.25. The limits are explicit
provisional policy choices, not fitted musical truths. More selectors cannot exceed the cap.
Target and equivalent recordings are excluded before deriving both current and frozen votes.
Details expose `producer_feedback`, `selector_feedback` and per-person current/frozen/delta
provenance; all contributions still sum to the score.

Likes, dislikes, dismiss and undo save history and affect eligibility immediately. In activity
mode they preserve paid assessments, frozen examples and fitted coefficients. Only local deltas
change. HTTP queue/detail reads, review writes and affinity controls never call the judge, including
when answers are missing. Missing assessments stay withheld; feedback cannot supply a missing fit.
The UI retains the current listening row/order until the next list load, as before; the server's
next ranking already includes local feedback. Bars refresh from current reviews.

Producer/Selector controls also appear in activity mode. A manual edit stores the difference
from the automatic value at the time of editing, rather than a fixed replacement rating.
For example, tuning 0.3 to 0.5 saves +0.2; if later evidence calculates -0.1, the rating becomes
+0.1. Displayed ratings remain bounded to [-1,1]. Zero adjustment restores the automatic value.
A rating already at a boundary can remain there until the combined value moves inside the range.
Edits stay out of paid assessment input and rerank locally without invalidating cached answers.
Manual tuning replaces the same person's legacy producer/remixer or DJ score offset; blocks
remain effective. Other scopes and offsets retain their existing behaviour. Search selection
remains independent. Artist-only mode combines adjustments with its frozen votes in shared input.

Migration 30 adds `artist_adjustments` and idempotent step receipts. Retired `artist_overrides`
and receipts remain as historical data and are no longer applied. The live installation had
zero fixed overrides before this correction, so no saved manual settings require conversion.
Adjustment values allow [-2,2], the full difference between automatic and desired values in
[-1,1]. Plus/minus reads the latest evidence in one transaction, moves the effective rating by
0.1, then stores the corresponding adjustment. Boundary clicks store no hidden excess.

The Artists response preloads listed values using its existing corpus. Review invalidation and
uncertain saves fetch authoritative state.

In activity mode, the frontend's bars use a separate, display-only summary of the same factual
sources: current collection ownership, listening and explicit reviews. The API supplies this
as `display_roles`; existing `roles` and CLI/MCP affinity semantics remain unchanged. This is
a UX summary, not an inferred model coefficient or a new assessment input.

Each distinct owned recording contributes 0.25 support. Listening uses the existing session
recency, established-share and shrinkage policy, once per person per session. Known undated
plays add at most 0.25 support per owned recording, using `plays / (plays + 2)`. With combined
behavioural support `s`, the automatic display is `(s + likes - dislikes) / (s + likes + dislikes + 2)`.
The existing manual offset is added and the result is clamped to [-1,1]. These constants are a
provisional display scale, not learned musical weights. Collection and listening gaps do not
create negative evidence. Production/remix credits and independent selection retain the same
recording identity, counted-set and self-selection boundaries as existing local feedback.

Web nudges move this displayed value by 0.1 and save the corresponding offset through the
existing atomic, idempotent adjustment path. Future evidence still moves the display. Assessment
prompts, payloads, hashes, frozen snapshots, coefficients and scoring calculations are unchanged;
reads make no paid calls and no reassessment or data migration is required.

The existing shadcn minus/plus buttons are the only editing controls. Each click nudges
one role by 0.1; keyboard users activate the native buttons with Enter or Space. The current
rating appears between them as a read-only bar with a fixed neutral midpoint. Positive values
fill right in the primary theme colour; negative values fill left in the destructive theme colour.
The accessible meter retains the signed value. Buttons have tooltips, hover and focus states,
and 44px touch targets. Wider Artists cards place the controls beside the identity, with the
controls below it on narrow screens. Step operation IDs remain stable across retries and navigation so a lost response
cannot apply a nudge twice. Direct CLI/MCP/API adjustment writes remain available and
idempotent; the web editor has no arbitrary-value setting path.

Successful sync and explicit `model train` incorporate current individual review examples into
the frozen context and evaluate global weights using the existing conservative promotion gate.
Automatic local deltas then return to zero because those reviews have been absorbed into the
paid assessment context. Manual adjustments persist, and combine with the updated evidence relative to the new baseline.
Changed exact inputs need new assessments. Unchanged inputs reuse their answers. Reviews never
start an implicit sync, training run, assessment refresh or provider lookup.

This intentionally changes the old activity-mode automatic retraining contract: stable global
coefficients prevent a review's bounded local effect being reversed by simultaneous weight
refitting. Weight semantics include `local-review-deltas-v1`; historical models are preserved.
Assessment inputs and hashes are unchanged, allowing existing v2 song fits to be reused.

## Decisions API contract and efficiency

Verified against the official [Decisions guide](https://developers.openai.com/api/docs/guides/decisions)
and [create endpoint reference](https://developers.openai.com/api/reference/resources/decisions/methods/create)
on 25 October 2026:

- `POST /v1/decisions`, `gpt-6-luna`, independent named predicate questions. The API permits
  1–400 questions; existing application batches remain 200 and cover every eligible candidate.
- Stable full taste context is shared `input`; each question contains that candidate's evidence
  once. Questions are outside the reusable prompt prefix and contain no cache breakpoints.
- Activity requests retain the explicit breakpoint on shared taste text and 30-minute cache
  retention. Structured artist requests retain user `input_text` plus `input_json`, with the
  documented default breakpoint. No incompatible cache keys are reinterpreted.
- The first batch completes before remaining batches run concurrently, allowing the shared
  prefix to warm before later requests. Local answers are checked first; repeated reads spend
  nothing. Prompt-cache savings depend on actual usage, not simply on using JSON or batching.
- Cached reads and TTL-specific writes are disjoint portions of total input tokens, charged
  once. Existing cache-aware usage/cost reporting is retained. Invalid, non-finite, refused or
  out-of-range predicate/score answers remain unknown.

## Acceptance

Fixtures check signed review changes, flip/undo, independent manual roles, bounded multiple
selectors, same-person legacy-offset replacement, blocks, target exclusion, frozen-example
absorption, unchanged refresh reuse and complete song evidence in actual mocked HTTP requests.
The HTTP no-spend regression covers all taste modes with present/missing caches and enough
labels for global training. Real-data activation evidence is recorded below after validation.

These mechanical checks and baseline preservation do not establish future listening satisfaction.
Current reviews are few and clustered by artist; broader musical generalisation remains uncertain.

### Local activation — 25 October 2026

After 889 Python/browser and 67 frontend tests, formatting and lint passed, the idle local
server was stopped and a SQLite backup was restored independently and integrity-checked.
Backup: `.local/backups/pre-song-feedback-20261025-134621.db`, SHA-256
`04a72a29b8b56607f9cf491d30a19e081efb80db5655aa04f8839bedcc190b4b`.

The local runtime now uses `activity`. Model 64 retained neutral v2 coefficients: proposed
learned weights failed the existing held-out promotion gate. All 1,308 recommendations retained
the working v2 baseline's order and scores before new feedback. Of 2,182 eligible candidates,
2,181 have exact cached song fits. Yes Boone — All I Really Want (2347) retains its existing
unanswered cache entry and stays withheld. No paid requests or new judgement rows were needed.

On a full-data copy, a new like raised producer feedback for all 16 other related Odd Mob
candidates by 0.0167–0.05, a dislike lowered it by 0.05–0.15, and clearing restored the full
queue. Producer feedback for 2,165 other candidates stayed unchanged. Both intended selector
relationships also remain independently inspectable. No synthetic review or override entered
the live database. Reviews, history, person preferences, overrides, judgements, owned copies,
collection credits, listening entries and all settings except mode/model were hash-checked
as preserved during activation.

After restart, live HTTP, CLI and MCP reads confirmed song mode, cached readiness and zero
paid calls. Live desktop (1440 px) and phone (390 px) browser checks verified the restored queue
and bars without overflow or JavaScript errors. Isolated browser tests exercised like, dislike,
undo, bar edits and persistence through the real HTTP API with paid transport forbidden.
Evidence, full baseline/proposed rankings and screenshots are in
`.local/song-feedback-20261025-134202/`.

The final live inspection also exposed repeated per-person affinity reads. Artists now supplies
those values together; fresh desktop/phone checks loaded all controls in 0.393/0.241 seconds
with zero per-person affinity GETs. Those are local observations, not a general latency guarantee.
After this final change, the complete suite passed again: 890 Python/browser and 67 frontend
tests, with formatting and lint passing. The added browser check also enforces zero per-person
affinity GETs on initial Artists loads.

### Manual tuning correction — 25 October 2026

The fixed-override controls were replaced with adjustments relative to current evidence.
Migration 30 was verified on a restored backup before local activation. Existing taste,
reviews, history, preferences, cached answers and all 1,308 recommendation scores/order were
preserved. No manual test edit entered the live database. Browser captures create the existing
artwork-enrichment run bookkeeping; paid judge calls remain zero.

On the real-data copy, an Odd Mob producer nudge changed 0.5 to 0.6. A new like then changed
the rating to 0.7, a dislike to 0.3, and undo restored 0.6, with the same cached song fit.
The full suite passed 895 Python/browser and 70 frontend tests. After the final visual changes,
12 focused browser checks passed, including native playback-slider behaviour, signed geometry,
solid positive/negative thumbs, mobile controls and real HTTP reviews after manual tuning.
Formatting and lint passed. Evidence and the recoverable backup are in
`.local/affinity-adjustments-20261025/`.

The subsequent UI correction removes the slider and the read-only bar entirely. Producer and
Selector now use native shadcn minus/plus buttons with a signed numeric `output` between them.
The shared playback slider is back to its standard implementation; the web affinity editor
only sends atomic nudge operations. The full suite passed 895 Python/browser and 67 frontend
tests before this final rendering change; all 12 affected browser checks passed again after it,
including signed values, absent slider/meter/track elements, 44px button targets, keyboard use,
retries, persistence, and future review changes through the real HTTP API. Format/build/lint
passed. New live desktop/phone captures were taken without changing any saved ratings.
