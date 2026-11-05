> Historical design and acceptance record. Legacy and artist-only execution were removed on 29 October 2026. The current contract is [song assessment and local feedback](local-feedback.md).

# Artist affinities and collection aggregates

After inspecting the artist-only queue, the owner requested restoration of the working v2
song judgement with immediate local feedback. [Local feedback](local-feedback.md) describes
that implementation. The artist-only contract and activation history below remain preserved.

Implemented on 25 October 2026 as the opt-in database taste mode `artist`. The owner
subsequently authorised local activation and end-to-end testing that day. The local runtime
initially used `artist` and now uses `activity`; new installs still default to `legacy`, and other installations keep their
saved mode. [Activation and acceptance evidence](artist-taste-acceptance.md#local-activation--25-october-2026)
records the verified backup, full current assessment refresh, spend and E2E checks.
Historical activity behaviour remains in [evolving-taste.md](evolving-taste.md).

## Snapshot and fit contract

Successful sync and explicit `model train` freeze `artist_taste_snapshot` alongside the
existing activity snapshot and review examples. Reads, reviews, undo and affinity controls
never refresh evidence or call the judge. Training refreshes evidence even below the learning
minimum; it only buys review answers when needed by the existing promotion gate. The next
explicit assessment refresh assesses every eligible candidate, using the existing 200-song
requests. There is no shortlist or quota. Changing shared input invalidates every candidate's
exact-input answer; reads withhold missing answers until explicit refresh.

The snapshot retains recording IDs and equivalent members, per-role review credits/selectors,
source observations, collection copies (including nullable counts), structured credits and
conflict coverage. Target and equivalent recordings are removed before deriving votes or
aggregates, including after a frozen review is cleared. Source titles/credits come from stored
collection observations and structured collection credits, rather than merged fetched metadata.
Configured preserved duos use the same credit parser as collection ingestion. Old missing
collection observations require a successful collection sync; fetched counts never fill gaps.

The shared backend-neutral `StructuredInput` contains the retained reference instructions
and exactly `{"artists": {...}}`. Each stored canonical person name maps to exactly:

- `producer`: automatic production affinity plus manual adjustment, clamped to [-1,1];
- `selector`: automatic selection affinity plus its independent adjustment, clamped to [-1,1];
- `collection_song_count`: distinct eligible rekordbox recordings per relevant maker;
- `average_plays_per_song`: mean of known source lifetime counts, including zeros, or null.

Collected relevant makers and people with frozen review votes or manual adjustments are included.
Missing people/roles default to zero in the reference instructions. Unknown counts are never
zero-filled. No owned recordings means zero count and null average. Equivalent copies use
one maximum known lifetime count per recording, never a sum. Duplicate collection rows also
retain the maximum known count in `owned_copies.aggregate_play_count`. Migration 29 addresses
a demonstrated storage gap: repeated source rows with counts 9 then 0 previously discarded 9
before snapshot construction. The separate nullable column is seeded from existing source
counts; the next sync reconciles duplicate observations. Existing merged `play_count` keeps
its historical latest-known behaviour in other modes. Collaborators each receive one recording. Owned remixes
support credited version makers, not indirect original credits. Other collection plugins'
raw facts remain stored. Aggregate sources declare the `play_count` capability; rekordbox
is the current such plugin. Shared construction uses that protocol rather than a vendor name.

Only distinct, non-conflicting frozen likes/dislikes vote. Automatic affinity is
`(likes - dislikes) / (likes + dislikes + 2)`, with k=2 fixed. Dismissals, ownership, plays and
predictions are not votes. Relevant maker credits support production; distinct set selectors
support selection once per recording, excluding people credited on that recording. Charts,
playlists and self-plays do not create selector votes. Existing blocks still govern counted
sets and eligibility.

Each predicate names distinct relevant producers and selectors only. Titles, source global
popularity, recency, sessions and individual collection songs are absent. The exact 25 October
reference instructions are retained in `ranking/artist_instructions.py`; musical-direction
text has not been added. Requested intent remains an independent evidence-based question.

## Controls and interfaces

Manual tuning uses `artist_adjustments`, a unique person/role offset from automatic evidence.
Later evidence continues to move the resulting rating; zero adjustment restores automatic.
See [local feedback](local-feedback.md#reviews-and-manual-tuning) for storage, boundary and retry
semantics. Retired fixed overrides and receipts are retained as historical data only.

CLI actions (each supports `--json`) and matching MCP tools:

| CLI | MCP | HTTP |
| --- | --- | --- |
| `affinities show PERSON_ID` | `affinities_show` | `GET /api/affinities/{person_id}` |
| `affinities set PERSON_ID producer|selector ADJUSTMENT` | `affinities_set` | `PUT /api/affinities/{person_id}` |
| `affinities step PERSON_ID producer|selector 1|-- -1` | `affinities_step` | `POST /api/affinities/{person_id}/step` |

Step bodies contain `role`, `direction` (-1 or 1) and optional `operation_id`. The read accepts
`operation_id` to reconcile whether that step applied. CLI puts a negative positional direction
after `--`, for example `affinities step 143 producer -- -1`. PUT bodies contain `role` and `adjustment` in [-2,2]. CLI/MCP JSON retains automatic
values, adjustments, timestamps, vote counts and recording provenance. `tracks show` exposes raw
`model_fit`, local contributions, final recommendation score and final ordering score separately.
`diagnostics show` includes frozen artist coverage and override counts without judging.

In artist mode, Artists rows and profiles show independent Producer/Selector steppers. Minus/plus buttons nudge one role, with a read-only bar and fixed neutral midpoint between them. Positive values fill right in the primary theme colour; negative values fill left in the destructive theme colour. The accessible meter retains the signed rating without visible vote counts or adjustment metadata. Factual collection context remains in the profile. Saves are
optimistic and reconcile authoritative server values. Uncertain saves retain their operation
ID and retry state across navigation, so retry cannot double-apply a saved step. Existing tuning
drafts retain their existing navigation behaviour. The controls make no judge calls.

## Compatibility mapping

| Existing state | Behaviour in artist mode | Preserved outside artist mode |
| --- | --- | --- |
| Producer/remixer/DJ `less`, `more`, `favourite` offsets and custom adjustment maps | Dormant in song scoring; never converted to absolute affinities | Original values and scopes continue to apply |
| Producer `all_credits` scope | Broad block remains effective; non-block offset dormant | Original scope and preference retained |
| Producer/remixer blocks | Existing scope-aware exclusion remains effective | Unchanged |
| DJ blocks | Sets and blocked selector evidence excluded by existing rules | Unchanged |
| Notes, More of, Less of | Preserved but omitted from artist fit; use requires separate validation | Existing modes retain their current interpretation |
| Search-target DJ preferences/adjustments, dig feedback | Existing local search selection and cooldown behaviour | Unchanged; affinity adjustments do not enter search |
| Popularity preference | Existing explicit bounded contribution once, outside fit | Unchanged |
| Other learned code contributions and fit log-odds | Existing transforms and promotion gate; fresh semantics | Historical models/caches remain stored |
| Freshness and requested intent | Ordering contributions, outside recommendation acceptance | Unchanged |

Effective affinities enter the model input once, with no duplicate local person preference
adjustment. Legacy offsets are not equivalent to absolute affinities and are not migrated.
The `artist-aggregates-v1` model semantics prevent reuse of activity/legacy coefficients.
A neutral model applies until the existing review-based promotion gate supports new weights.
A final recommendation still needs a known fit and a positive acceptance score after local
non-ordering contributions. Raw fit is an uncalibrated model estimate.

## Exact caching and billing

String-based backend inputs retain their historical hash material and explicit cache boundary.
Structured input uses a separate stable namespace and hashes the model, exact shared
instructions/data and individual question, independently of batch neighbours or order.
Changing model/instructions/data/question misses the cache. Empty/refused/invalid answers
remain null and are withheld; historical null-cache behaviour is preserved until inputs change.
Request failures remain uncached. Backend unavailability stops subsequent requests in the
operation. An unfrozen artist snapshot is blocked without buying incomplete assessments.

Decisions sends one user `input_text` part and one `input_json` part. It uses the default
shared-input cache boundary, without an explicit breakpoint or per-question cache controls.
See the [official Decisions contract](https://developers.openai.com/api/docs/guides/decisions#reuse-shared-input-with-prompt-caching).

A request-local token receipt separates ordinary input, cache reads, 30-minute writes and
12-hour writes, all within total input. Write subtotals are not added again. Configured rates
(default US$/million 0.10, 0.01, 0.125, 0.25 respectively) and the configured long-context
multiplier produce `spend.usd_exact`; `usd` remains the rounded display estimate. Independent
judges sharing a backend do not charge one another's usage. These are configured estimates;
regional/account-specific premiums require corresponding configuration. See
[official pricing](https://developers.openai.com/api/docs/pricing).

## Activation decision

The owner authorised local activation and E2E testing on 25 October 2026 after being told
about the outstanding quality/feedback gates. Runs 405–407 reconciled the collection, trained
artist-model version 63 and assessed every current eligible candidate. All 2,182 answers are
ready, with 367 recommendations and zero withheld. The 31 requests used 768,012 input tokens
and cost an estimated US$0.069367775. The app was restarted and its live HTTP, CLI, MCP and
desktop/mobile browser paths were verified. These checks do not resolve generalised model
quality or role leakage; musical-direction changes remain untested.

Future activation elsewhere or a changed paid validation scope still needs an owner decision
addressing those limits and an exact-input refresh scope/budget. Before that change: stop concurrent writes,
make a recoverable SQLite backup, verify its integrity and recovery path, reconcile collection
sources on a copy, and establish expected withheld/answer counts. Then explicitly change the
saved mode, refresh frozen evidence and assess every eligible candidate. Preserve previous
snapshots, judgements, reviews, history and runtime files. Rollback restores the previous mode
and compatible model semantics; it does not delete the new cache namespace.
