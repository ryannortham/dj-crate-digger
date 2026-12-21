# Song assessments and immediate local feedback

The owner requested restoration of the working v2 song-level judgement on 25 October 2026,
with cheaper reuse and immediate likes/dislikes that make no paid API calls. The `activity`
engine retains its frozen collection, listening context, musical directions and individual
liked/disliked examples. Each candidate retains title/version, credits, selectors,
events and co-played owned tracks. Song assessment is the only supported engine. Migration 34 removes the mode selector,
incompatible receipts and retired fixed overrides. Current song assessment inputs, fitted
coefficients, review history and retained feedback baselines remain intact. The old summary-only
and artist-only assessment paths, structured artist transport and inactive queue/fit/popularity
settings are removed. Person affinity aggregates remain in use for local feedback and controls.
Set genre is omitted from assessment evidence because the source does not supply it. This does
not remove recording genre metadata from the owner's collection context.

## Reviews and manual tuning

`ranking/feedback.py` derives current producer/selector affinities from resolved explicit reviews
using `(likes - dislikes) / (likes + dislikes + 2)`. Dismissals never create role votes.
Relevant remix/edit makers receive production credit; indirect original credits do not. Each
recording counts once per person/role, selectors exclude self-plays, and conflicts are unknown.
Frozen baseline affinities are derived from the individual review examples already supplied in
the activity snapshot.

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
next ranking already includes local feedback. The dials refresh from current reviews.

Producer/Selector controls also appear in activity mode. A manual edit stores the difference
from the automatic value at the time of editing, rather than a fixed replacement rating.
For example, tuning 0.3 to 0.5 saves +0.2; if later evidence calculates -0.1, the rating becomes
+0.1. Displayed ratings remain bounded to [-1,1]. Zero adjustment restores the automatic value.
When a review changes a role’s votes, the review transaction trims its saved offset to
keep the combined value within the limits. It first removes any excess left by older
versions using the previous votes, then removes any new excess using the updated votes.
Only affected roles with a manual adjustment need this check.

For example, with an automatic rating of 0 and a manual adjustment of +1, a first like
raises the automatic rating to 1/3. The adjustment falls to 2/3, keeping trust at +1.
A dislike on another recording then brings automatic trust to 0 and effective trust to
2/3. The lower limit works symmetrically. Clearing or replacing a review follows the
same rule. Discarded excess stays discarded. Reads never rewrite the adjustment.

Edits stay out of paid assessment input and rerank locally without invalidating cached answers.
Manual tuning replaces the same person's legacy producer/remixer or DJ score offset; blocks
remain effective. Other scopes and offsets retain their existing behaviour. Search selection
remains independent.

Migration 30 adds `artist_adjustments` and idempotent step receipts. Migration 34 deletes retired `artist_overrides` and their step receipts. The live installation had
zero fixed overrides before this correction, so no saved manual settings require conversion.
Adjustment values allow [-2,2], the full difference between automatic and desired values in
[-1,1]. The separate step operation still moves one role by 0.1 and records an idempotent
receipt for callers that request it.

### Artist trust dials

The Artists directory on desktop and profiles on all screens show independent Producer
and Selector dials. The pointer and arc show the effective `roles[role].value`
relative to zero at 12 o’clock. The number above each dial shows the value to two
decimal places. Screen readers announce the signed value with up to two decimal
places. This is the artist-level input to local feedback.
A track’s actual contribution also depends on its frozen baseline, exclusions and caps.

Dragging previews the target locally. Release, double-tap to zero or use the keyboard to save
`target - roles[role].automatic` via `PUT /api/affinities/{person_id}`. Use the full
automatic value for the subtraction. Setting the dial to zero offsets the current
evidence. Setting the adjustment to zero restores the automatic rating. The editor
serialises writes and keeps the latest pending adjustment per role across navigation.
After an uncertain save it reads back the adjustment and retries the same value on request.

The API also supplies a separate collection, listening and review summary in
`display_roles`. Artist search uses this summary for selector ordering. The dials
and local feedback use `roles` independently of that ordering.

Each distinct owned recording contributes 0.25 support. Listening uses the existing session
recency, established-share and shrinkage policy, once per person per session. Known undated
plays add at most 0.25 support per owned recording, using `plays / (plays + 2)`. With combined
behavioural support `s`, the automatic display is `(s + likes - dislikes) / (s + likes + dislikes + 2)`.
The existing manual offset is added and the result is clamped to [-1,1]. These constants are a
provisional display scale, not learned musical weights. Collection and listening gaps do not
create negative evidence. Production/remix credits and independent selection retain the same
recording identity, counted-set and self-selection boundaries as existing local feedback.

Successful digs and explicit `model train` incorporate current review examples into the frozen
context. Ordinary digs preserve fitted coefficients; explicit training evaluates weights using the
existing conservative promotion gate. Refreshed fits absorb their supplied review examples, while
retained fits continue using their original review baseline. Manual adjustments persist across assessment refreshes.
Changed exact inputs are refreshed within the policy below. Unchanged inputs reuse their answers. Reviews never
start an implicit sync, training run, assessment refresh or provider lookup.

This intentionally changes the old activity-mode automatic retraining contract: stable global
coefficients prevent a review's bounded local effect being reversed by simultaneous weight
refitting. Weight semantics include `local-review-deltas-v1`; historical models are preserved.
Historical assessment inputs and hashes remain intact; durable receipts keep older song fits
usable while selected tracks are refreshed with the current request format.

## Incremental refresh and evidence budgets

The owner's 26 October policy supersedes exhaustive refresh on every context change:

- Capture the previous local score order before collection sync/import. Assess every newly eligible
  discovered recording plus the first 500 still-eligible previous recordings, skipping ownership,
  reviews, blocks and equivalent duplicates. Without history, every discovery is new. An existing
  unassessed backlog uses collection support and co-occurrence as a deterministic fallback order.
- New tracks that fail remain pending and are included in the next dig. Successful 200-question
  batches checkpoint independently. On first activation, previously discovered recordings without
  a usable assessment join this pending pool instead of being stranded behind assessed tracks.
  Explicit `assessments retry` targets failures from the latest
  refresh, without importing sets, advancing taste or revisiting all existing candidates.
- Refresh limits affect paid work, never queue size. Earlier valid fits remain eligible under the
  same model; never-assessed tracks stay withheld. Budget-deferred tracks are
  distinguished from failed selected tracks. Failed selected assessments make the dig partial.
- Migration 32 adds durable assessment receipts and shared context baselines. Before changing facts,
  adopt existing exact cached fits with their original judgement timestamp. Receipts retain the
  input hash and context ID. Failed refreshes cannot replace a successful fit. Local feedback uses
  the retained fit's original frozen reviews, so later snapshots do not absorb its deltas twice.
- Keep complete facts locally. Send at most 500 owned recording examples, mixing most played,
  recent additions, ratings and artist diversity; at most 200 review examples, interleaving latest
  likes/dislikes and filling unused capacity from the other verdict; and 100 latest listening
  sessions restricted to selected recordings. An owned recording's review is included only when
  it belongs to the review sample. Exclude targets and equivalents before sampling/aggregation.
- Apply a 128,000-byte UTF-8 ceiling to shared input, shrinking example counts further as needed.
  This is a byte budget, not an exact token budget. Coverage and bounded genre totals state when
  sampling occurs. Small contexts keep their old exact input. Explicit review training is bounded
  to 200 balanced recording examples too. Local ownership/eligibility and review history remain full.

These defaults are provisional efficiency choices; listening quality and diminishing returns need
evaluation against the owner's future reviews rather than being assumed from API batching.

### Local activation — 26 October 2026

Migration 32 was first applied to an isolated copy with a separate collection copy directory and
paid transport forbidden. The full suite passed 984 Python/browser tests and 83 frontend tests;
format, build and lint passed. Focused feedback/checkpoint tests also passed after the final
profile-cache optimisation.

The idle backend was restarted after saving
`.local/backups/pre-assessment-refresh-20261026-140240.db` (SHA-256
`0542cbe5e812bf4bdefac873751e489e5460212dd1d98716c177d15dc6973a08`). All 1,184 recommendation
IDs, order and scores were preserved. Adoption registered 1,870 existing usable fits with their
original timestamps; all 27,342 judgement rows and existing saved settings were preserved.
The 1,001 recordings with no usable assessment entered the pending first-assessment pool. The
next dig will include them, its new discoveries and 500 previously ranked eligible recordings.
The current shared context is 85,087 UTF-8 bytes. No paid assessment call was made during validation
or activation. Live HTTP and browser checks loaded Artists and all 1,184 recommendations without
JavaScript errors. Evidence is in `.local/assessment-refresh-20261026-135055/`.

### Live dig verification — 26 October 2026

Run 619 imported 21 selected sets with 475 track entries. Assessment selection matched the saved
pre-dig order exactly: 330 newly discovered eligible recordings, 1,001 pending first assessments
and 500 previous candidates, totalling 1,831. All 1,370 eligible older receipts outside that
selection were unchanged, and fitted model coefficients were preserved.

The shared context contained 373 owned recording examples, 19 reviews and 20 listening sessions,
totalling 85,155 UTF-8 bytes. The backend completed 10 assessment requests in about 13.5 seconds
with zero request errors or rate-wait events. Usage was 882,408 input tokens, including 345,618
cached and 38,402 cache-write tokens; estimated cost US$0.05809523. No live 429 occurred, so live
cooldown recovery was not exercised; deterministic tests separately verify shared cooldowns,
remaining/reset headers, Retry-After, bounded retry windows and quota failure handling.

Of the selected recordings, 1,829 received usable fits. Two remained unanswered: Odd Mob, OMNOM,
Hyperbeam — Coming Up (It's Dare) (Extended Mix), and Audrey Hobert — Phoebe. Targeted retry run
627 sent exactly those two questions in one request (estimated US$0.00038522), again without an
API error; neither produced a usable answer. They stay pending and withheld. Current readiness
is 3,199 of 3,201 eligible recordings, with 1,789 positive recommendations and 1,370 retained fits.
The dig is recorded as partial/failed because those assessments remain incomplete. Beatport's
separate artwork failures still name missing application credentials.

The live check also exposed filtering of structured refresh counts from persisted progress.
Runner and event storage now admit only the named non-negative integer counters, preserving
redaction and payload bounds. An end-to-end Runner/SSE regression covers the fix. The idle
backend was restarted with it. The before/after backups, SSE capture, exact selected IDs,
usage and verification results are in `.local/live-dig-verification-20261026-145328/`.
After the counter fix, the full suite passed 985 Python/browser tests and 83 frontend tests,
with formatting, build and lint passing. Total live assessment spend, including the targeted
retry, was estimated at US$0.05848045 across 11 requests, with zero request errors.

### Uniform candidate input — 26 October 2026

Raw responses for the two pending recordings were HTTP 200 with named `refusal` answers and
no explanation. A controlled request preserving the complete taste context and moving candidate
facts into `input` returned probabilities for both. Every song batch now uses that layout;
there is no secondary payload or refusal fallback. This resolves the observed refusals without
assuming the API disclosed why it refused the earlier layout.

After an isolated validation, the idle backend was restarted with no schema change. Live retry
639 assessed exactly the two pending tracks in one request: 0.78 for Coming Up (It's Dare) and
0.30 for Phoebe. All 3,201 eligible recordings now have usable assessments, with zero withheld,
1,790 recommendations and 1,411 assessed below the recommendation threshold. The other 3,199
receipts and all existing recommendation scores, reviews, preferences and model coefficients
were unchanged. Pending and retry lists are empty.

For the same two targets with a warm taste cache, the earlier refused request reported 38,414
input tokens (38,402 cached, 12 ordinary), costing an estimated US$0.00038522. The uniform
request reported 38,982 (38,402 cached, 580 ordinary), costing US$0.00044202. That is 568 more
input tokens (+1.48%) and US$0.00005680 more (+14.74%); 98.51% of the new request was cached.
These compare a refused and a successful two-question request, not matched full 200-track digs.
No general per-dig cost increase or saving has been established. Diagnostic responses, backup,
live run and preservation checks are in `.local/decisions-unanswered-20261026-150930/`.
The completed full suite passed 995 Python/browser tests and 85 frontend tests; formatting,
production build and lint passed.

## Decisions API contract and efficiency

### Candidate payload optimisation evaluation — 26 October 2026

The same frozen 200-track batch was evaluated twice per format in symmetric order, keeping the
85,155-byte taste prefix, predicate wording and target order identical. The baseline reproduced
the earlier uniform-layout probabilities exactly. All comparisons below use the same current
scoring rules; refused refreshes retain their earlier successful fits.

| Format | Input tokens | Estimated USD, warm batch | Cost reduction | Usable answers | Recommended |
| --- | ---: | ---: | ---: | ---: | ---: |
| Uniform baseline | 95,116 | 0.00605542 | — | 200 | 35 |
| Remove set genre | 94,116 | 0.00595542 | 1.65% | 200 | 29 |
| Also state coverage once | 90,534 | 0.00559722 | 7.57% | 200 | 55 |
| Compact candidate table | 84,741 | 0.00501792 | 17.13% | 197 | 32 |

Every format produced identical probabilities across its two repetitions. Genre removal changed
five tracks into recommendations and eleven out of recommendations versus the baseline; mean
absolute fit change was 0.0553. The coverage-once format changed thirty in and four out relative
to genre removal, with mean absolute fit change 0.1002. The compact table refused recordings
634, 1156 and 1932 on both requests. Recommendation counts alone do not establish listening quality.

Only set-genre removal is implemented. Coverage deduplication and compact tables remain evaluation
variants because they materially change judgement, and the table reintroduces unanswered targets.
Original successful assessments remain usable under incremental refresh. All live judgement,
receipt/context, review, preference and settings tables were unchanged by the evaluation.
Nine successful requests (including the primer) cost an estimated US$0.04565278. One coverage
request recovered from two HTTP 503 inference errors through the existing bounded retry path;
there were no HTTP 429 responses. The failed responses supplied no token usage. Raw requests,
responses, exact selection and score comparisons are in `.local/payload-optimisation-20261026/`.
The genre-free production request exactly matches its evaluated variant. After a backup, the
idle backend was restarted; all 1,790 recommendation IDs, order and scores were preserved, with
3,201 usable retained assessments and zero withheld. The full suite passed 1,004 Python/browser
tests and 85 frontend tests; formatting, production build and lint passed.

### Documented API contract

Verified against the official [Decisions guide](https://developers.openai.com/api/docs/guides/decisions)
and [create endpoint reference](https://developers.openai.com/api/reference/resources/decisions/methods/create)
on 25 October 2026:

- `POST /v1/decisions`, `gpt-6-luna`, independent named predicate questions. The API permits
  1–400 questions; application batches remain 200 and cover every selected refresh target.
- All song batches use one input layout: bounded taste context followed by the full evidence for
  up to 200 candidates. Each short question names its recording ID and asks for an independent
  assessment. Candidate facts belong in `input`, with no alternate retry layout.
- Activity requests retain the explicit breakpoint on shared taste text and 30-minute cache
  retention. Candidate evidence follows that breakpoint; questions contain no breakpoints.
  Retired structured artist requests are no longer supported. No incompatible cache keys are reinterpreted.
- Each receipt retains the hash of its actual full wire input. Separate fingerprints of the taste
  context, target's facts and question identify reusable answers when unrelated batch members
  change. Changed target evidence or taste marks that answer retained until its paid refresh;
  original frozen reviews still determine local feedback. Historical fits remain usable.
- The first batch completes before remaining batches run concurrently, allowing the shared
  prefix to warm before later requests. Local answers are checked first; repeated reads spend
  nothing. Prompt-cache savings depend on actual usage, not simply on using JSON or batching.
- Cached reads and TTL-specific writes are disjoint portions of total input tokens, charged
  once. Existing cache-aware usage/cost reporting is retained. Invalid, non-finite, refused or
  out-of-range predicate/score answers remain unknown.
- Rate admission is shared across workers using the same endpoint/key/model. Four workers and
  0.25-second initial spacing replace the previous default of 16 workers. Remaining/reset headers
  reserve estimated input capacity; exhausted request/project budgets pause all workers. A 429
  shares its cooldown and increases spacing. Honour numeric or HTTP-date `Retry-After` plus jitter,
  otherwise exponential backoff; stop within the configured 120-second retry window. Quota/auth
  failures stop the current operation immediately, while a later operation can recover. Error
  details retain HTTP status, error code and request ID. Waiting events appear in the dig Trace.

## Acceptance

Fixtures check signed review changes, flip/undo, independent manual roles, bounded multiple
selectors, same-person legacy-offset replacement, blocks, target exclusion, frozen-example
absorption, unchanged refresh reuse and complete song evidence in actual mocked HTTP requests.
The HTTP no-spend regression covers present/missing caches and enough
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

### Sole song engine — 29 October 2026

Migration 34 removes the legacy and artist-only engines, their mode selector, incompatible
assessment receipts, fixed overrides and inactive settings. The collection snapshot used by
person details moves to `affinity_collection_snapshot`. Song input hashes, model semantics,
manual offsets and per-assessment feedback baselines retain their existing meaning.

The live database was backed up after graceful server shutdown, migrated and integrity-checked,
then the app was restarted. All 710 recommendations at activation retained their exact IDs,
order, scores and contributions; all 4,268 song receipts survived. Factual tables were hash-checked
as unchanged. Verification made zero paid requests. The recoverable backup is
`.local/backups/pre-single-taste-engine-20261029-154436.db`; comparison and activation evidence
is in `.local/taste-engine-cleanup-20261029/`.

All 1,527 Python/browser cases passed across the full run and updated-fixture reruns; 104 frontend
tests passed. Formatting, production build, lint, type checks and the dead-code check passed.

### Fixed discovery policy — 30 October 2026

Song assessments now carry one `assessment_policy`, defined by `ASSESSMENT_POLICY` in
`judging/questions.py`. The editable `notes`, `more_of` and `less_of` settings, their UI and
the MCP notes setter are retired. Historical stored text remains untouched but is omitted
from settings and assessment inputs. Existing assessments retain their original provenance
and remain usable under the normal bounded refresh policy.

The comparison used 52 explicit reviews in four stratified held-out groups, two request
orders and 40 unreviewed candidates. Averaged AUC was 0.687 for the previous fields and
0.683 for the fixed policy; Brier error was 0.197 and 0.194 respectively. Both selected nine
likes in their top twelve reviewed tracks; unreviewed top tens shared eight recordings.
The sample did not establish statistical non-inferiority, and per-order results varied.
The owner accepted the trade-off. Production context matches the evaluated fixed-policy
payload byte-for-byte in all five groups. Private evidence is in
`.local/discovery-policy-comparison-20261030/`; the comparison cost US$0.057.
