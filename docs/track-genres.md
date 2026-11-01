# Personal track genres

Implemented on 29 October 2026. One primary filtering bucket is stored separately from raw
provider and collection metadata. It is metadata for display and filtering: genre assignments do
not enter recommendation prompts, fit hashes, learning, scores or queue order.

## Classification

The resolver applies these rules in order:

1. A deliberate recording override applies across equivalent recordings. Conflicting overrides
   remain unresolved until a deliberate correction; no latest-write winner is invented.
2. Current collection genre labels are trusted owner tags. Sync admits new labels locally and
   assigns their recordings to the matching personal bucket, preserving aliases and groupings.
   Collection configuration order determines precedence; conflicting labels on equivalent
   recordings remain unresolved. A later edit updates the tag; removing it removes that example.
3. A verified trusted-provider category matching an active bucket is preserved locally.
   Parsed category alternatives and parenthetical qualifiers also resolve locally when they
   identify exactly one active bucket. Ambiguous alternatives stay unresolved, and explicit
   source-only terms prevent this fallback; `Dance / Pop` is not an unconditional Dance mapping.
   Beatport declares priority 100 through its plugin; shared code never names the vendor.
   Explicit provider subgenre metadata establishes specificity. List order does not.
4. At least two distinct verified providers may corroborate a single allowed bucket. The union
   of their exact allowed labels must contain only that bucket. Competing allowed labels block
   consensus, including when another label has a majority. Repeated observations do not add votes.
5. Remaining broad, composite, missing or unhelpful labels use bounded contextual inference
   from artist, remix/version credits and trusted collection examples within active buckets.

Names use Unicode, case and whitespace normalisation. Aliases collapse spellings and synonyms;
composites are never split to manufacture agreement. Model evidence additionally supplies parsed
genre arrays: `Dance / Pop` becomes `["Dance", "Pop"]`, while `Drum & Bass` stays one name.
`Melodic House & Techno` splits literally into `Melodic House` and `Techno`; qualifiers are not
copied between alternatives. Parenthetical
qualifiers stay separate, such as `Techno` with `Peak Time` and `Driving`. Raw category names,
provider identities and explicit subgenre provenance remain intact. Parsing does not create
aliases, groupings, vocabulary entries or additional votes. Model arrays apply the owner's
configured aliases and groupings while preserving raw
provider names. A personal grouping such as Pop into Dance is distinct from declaring the two
genres synonymous. Recording-specific genre evidence takes precedence over general artist
associations in inference. There are no song-specific rules or universal
`Dance / Pop → Dance` or `Mainstage → Big Room` defaults. Exact active Mainstage therefore stays
Mainstage; corroborated exact Dance stays Dance without recording inference.

Successful classification always selects an active bucket. Unknown is never an output genre.
A track inference requires more than 9% model confidence; answers at or below 9% leave its
genre blank. Exactly 9% is rejected. This gate applies to cached answers and existing inferred
assignments too; trusted collection/provider assignments and deliberate overrides are unaffected.
Low-confidence answers remain cached, and backfill records them as withheld. They become eligible
for a fresh model answer after 1, 2, 4, 8, 16 and then 30 days (capped at 30 days). Retry timing
persists across restarts; cached reads do not advance it. A failed retry also advances the delay,
while a confident result clears it. New evidence or changed classification context can produce
a new answer sooner. Due withheld items re-enter a resumed enrichment pass, subject to its
ordinary budget and current recommendation gate. Cache-only reads never start a retry. Skip/dislike
reviews, including reviews on equivalent recordings, exclude routine provider and model work;
clearing the review restores ordinary eligibility.
A failed/refused/malformed refresh retains the prior active tag and records the attempt separately.
Without a usable vocabulary or model, first assignment remains operationally pending.

An assignment stores its basis, supporting providers and, for inference, the probability
distribution and separate API confidence. These numbers express model uncertainty, not measured
musical accuracy. Raw `tracks.genre` and `owned_copies.genre` remain unchanged.

## Personal vocabulary and bootstrap

Clean installations start with no active buckets or exclusions. Rekordbox is optional. Collection
sync automatically imports owner genre labels as known-good buckets and examples, without
provider or model calls. Existing exclusions, retired buckets, aliases and deliberate groupings
are preserved; Unknown is not admitted. This owner confirmation bypasses provider admission
thresholds and the automatic-provider-admission switch. Users may also add buckets in Settings →
Genres or let verified incoming provider terms form candidates.

Automatic admission requires, by default:

- Five distinct verified recordings and two production-side artists.
- Provider taxonomy evidence or corroboration across independent providers.
- A confident semantic review identifying a recognised distinct musical style, rather than an
  alias, broad/composite label, promotional phrase or excluded concept.

Equivalent recordings and repeated uploads count once. Inferred assignments never supply
admission evidence. A spelling variant can acquire an evidence-backed alias/grouping instead of
another bucket. Sparse evidence remains a candidate, visible with its recording and artist counts.
Owner groupings, retired buckets and source-only exclusions survive automatic enrichment.
Thresholds and automatic admission are editable. The semantic review currently requires confidence
at least 0.85; this is a conservative gate, not a calibrated accuracy guarantee.

Concepts, aliases, parent relationships and personal bucket memberships are separate. Grouping
French House into House does not declare those genres synonymous. Parent relationships cannot
contain cycles. Combining buckets moves their track overrides and groupings, retires the source
bucket and retains the distinct musical concepts. Removing a grouping permits explicit regrouping.

Ryan's current profile is installation data, not a default taxonomy. It contains 17 buckets:
Bass, Bass House, Big Room, Breakbeat, Dance, Disco, Drum & Bass, Dubstep, House,
Indie Tech, Mainstage, Progressive House, Tech House, Techno, Trance, Trap and UK Garage.
Deep House, French House and Melodic House are personal variants of
House; Hard Dance maps to Trance; Indie Dance, Pop, Electronica and Electronic map to Dance;
Deep Tech and Melodic Techno
map to Techno. The composite Melodic House & Techno also has an explicit personal Techno mapping.
Ambient, Electro and DJ Tools were removed. These decisions preserve raw provider and collection names.
Club, Funky House, Indie, Latin House and Vocal Trance remain source-only.
These are semantic exclusions, not substring bans. Unmapped broad labels are interpreted per
recording using artist and collection evidence.

The historical research profile can be explicitly imported; it predates the current personal
merges and removals:

```sh
crate-digger genres import .local/genre-bucket-policy-2026-10-29/vocabulary-policy.json
```

JSON profiles contain `active_seed_buckets` and `source_only_concepts` lists, with optional
`organisational_buckets` names. Import preserves existing named buckets and settings;
it makes no provider/model calls. Nothing loads this local research file on a clean installation.

## Storage and caching

Migration 35 creates separate `genre_*` tables without seeding vocabulary or making network calls:

| Area | Storage |
| --- | --- |
| Vocabulary | `genre_concepts`, `genre_buckets`, `genre_memberships` |
| Relationships | `genre_aliases`, `genre_parents`, `genre_exclusions` |
| Provider facts and attempts | `genre_observations`, `genre_attempts` |
| Effective tags and deliberate corrections | `genre_assignments`, `genre_overrides` |
| Contextual answers | `genre_answers` |
| Configuration audit | `genre_history`, namespaced `settings` keys |
| Frozen resumable scope | `genre_backfills`, `genre_backfill_items` |

Observed facts retain provider recording IDs and taxonomy IDs. They are usable only against the
current accepted recording link and its target identity; unverified legacy links do not vote.
Disabled provider observations are retained but cannot route classifications. Provider failures
preserve successful observations. Replaced/invalidated links cannot lend old genres to a new ID.

Genre answers have their own exact-input cache, separate from taste judgements. Its key includes
the backend model, question and exact shared context. Shared instructions, stable bucket IDs and names,
and collection reference form an explicit Decisions prompt-cache prefix
with a 30-minute lifetime. Candidate evidence is scoped to independent questions. Categorical
batches contain at most 200 questions; the per-pass question allowance includes concept review.
Only complete, valid answers are saved. Failed answers remain retryable. Cache hits consume no
question allowance. The active backend's existing rate limits, retries and spend reporting apply.
Run model usage keeps aggregate `questions`, `cached` and `failed` counts, with separate `tracks`
and `vocabulary` breakdowns for fresh questions, cached answers and failures.
The saved dig trace includes a genre stage with assigned and low-confidence blank counts.
Expanding it shows local resolutions, reused and fresh track-model answers, and failures when
present. Vocabulary checks and token/spend details remain in the full run result. Stage summaries
survive event pruning and app restarts.

Collection reference excludes the selected recordings and equivalents, deduplicates recordings,
and uses at most 500 trusted examples from current enabled collection copies, mapped through the
personal vocabulary. It never uses inferred tags, conflicting labels or stale merged metadata.
Collection labels are distinct from deliberate track overrides, which take precedence.

## Workflow activation and budgets

- A successful dig enriches its fresh finds, then categorises those recordings after all provider
  passes have completed. The wider top-1,000 missing-listening-link pass does not backfill genres.
- Explicit `links match` refreshes selected provider evidence and categorises the affected scope.
- Collection sync admits new owner labels and refreshes their assignments and known-good examples.
  Edits and removals take effect locally, including successful sources when another collection
  fails. It makes no genre provider or model calls. Standalone tracklist import leaves new records
  pending enrichment.
- Settings changes and `genres recompute` use stored evidence only. Vocabulary changes may need
  explicit enrichment for fresh inference; previously valid active tags remain available.
- Ordinary reads, review/undo, taste training, artwork-only enrichment and next-dig preparation
  never trigger genre requests.

The web app makes one explicit exception: an untagged track actually visible on screen queues
background genre enrichment, including liked, skipped, disliked, owned or otherwise ineligible
recordings. Offscreen and prefetched tracks do not qualify. The app batches at most 50 visible
IDs, waits for the existing runner, rechecks visibility while waiting and deduplicates requests
across lists, cards, the inspector and player. Tagged recordings are never refreshed by this
path. It waits until an active personal vocabulary is available. Provider budgets/cooldowns,
exact-input answer caching, the confidence gate and delayed
low-confidence retries still apply. This path uses the existing vocabulary without growing it.
Completed tags update cached displays without replacing reviews, order or playback. Ordinary
GET requests remain cache-only; the visibility signal is an explicit `genres-enrich` run with
`visible=true` and selected `track_ids`, without `force` or `restart`.

Provider budgets remain independent, using `providers.<name>.lookup_budget` or the existing
`enrichment.lookup_budget` default. Within post-dig/explicit link enrichment, listening matches
consume requests first, genre metadata next, then optional cover/portrait/biography lookups.
Every catalogue request, page and retry counts. Accepted matches may carry inline genre evidence
without another request. Tidal relationships are paginated; missing/incomplete pages never replace
successful observations. Model questions have a separate allowance, default 200 per pass.

## Library backfill and controls

Settings → Genres lists approved genres with their mapped variants, using the same expandable
rows as Artists → Name variants. Create genres, edit names, add/remove variants,
and remove genres in place. Genre and variant removals apply immediately with a ten-second Undo
toast; undo remains available when navigating between screens. Enrichment budgets,
thresholds and manual maintenance actions stay in CLI/MCP, outside the web UI.
Adding an existing approved genre as a variant combines its
mappings, track tags and overrides into the selected genre in one transaction. A mapped variant
cannot also be created or restored as a competing approved term. Retired records remain internal
to prevent automatic re-admission; there is no restore-list workflow. An unmapped removed genre
can be added again through New genre, reusing its existing ID. Parent relationships and
source-only terms remain available through CLI/MCP.
Renaming recognises the new approved term and keeps the previous name as a variant.
Text drafts survive navigation and save one field at a time. The track sidebar shows cached primary
tags. For tracks outside the collection, the badge includes an edit icon and opens a picker of
approved genres; choosing a replacement saves a deliberate recording override locally.
Collection tags remain read-only. List and player tags remain display-only.
Deliberate recording overrides also remain available through CLI/MCP.
The sidebar shows only completed assignments, never provisional provider or set labels.
Missing tags occupy no space and show no placeholder. Cache-only detail refreshes reveal a
completed background classification with the shared motion tokens, respecting reduced motion.
Recommendations can be filtered by an active genre or “No genre yet”. Filtering uses saved
assignments before pagination and preserves global scores and order. The filter survives
navigation, keeps playback intact and makes no provider or model requests. API/MCP `queue_list`
and CLI `queue list --genre-id` use the same optional genre ID; `0` means untagged.
Bucket merges preserve the original assignment basis, model confidence and probabilities,
and record the bucket change separately. Territory-restricted provider genre metadata is
recorded as unavailable with a 30-day cooldown, while explicit source “no links found” responses
are matching misses rather than transport failures.

```sh
crate-digger genres list --json
crate-digger genres set bucket '{"name":"My genre"}'
crate-digger genres set policy '{"minimum_recordings":5,"minimum_artists":2}'
crate-digger genres enrich --limit 200
crate-digger genres enrich --track-id 123 --track-id 456
crate-digger genres recompute
crate-digger tracks genre 123 --bucket-id 7
crate-digger tracks genre 123  # clear override
```

Routine genre enrichment only spends on current recommendations: recordings in the cache-only queue
with a usable assessment and `recommendation_score > 0`, using the app's existing `Scored.recommended`
rule. Unassessed, zero/negative, reviewed, owned and blocked recordings do not trigger genre
provider lookups or model inference. Existing tags/evidence are retained; local recomputation
and genre metadata already included in an otherwise-needed listening match cost no extra requests.
The gate applies to post-dig work, explicit link refresh, ordinary explicit genre IDs and backfill.
Only the visible, untagged web-app request described above bypasses it.

The first recommendation enrichment freezes a deduplicated manifest of the current recommended
recordings in score order. Each invocation processes a bounded portion; repeat to resume.
Progress survives process restart. Each resume rechecks the current gate: pending recordings
that no longer qualify become `below_threshold`, and may become pending again if they qualify
later. Those skipped records do not count as remaining work. Later arrivals require `--restart`
or explicit IDs.
Deferred/failed lookups stay pending. A pending assignment never becomes a fabricated genre.


API: `GET/PATCH/DELETE /api/genres`, `POST /api/genres/import`,
`PATCH /api/tracks/{id}/genre`, and runner kinds `genres-enrich` / `genres-recompute`.
The CLI and MCP expose matching `genres_*` and `tracks_genre` operations. All use the same service
layer and operation lock. API/MCP authentication and existing run redaction apply.

## Validation evidence

Research receipts remain historical, git-ignored evidence; they do not define application defaults:

- [Current personal profile](../.local/genre-bucket-policy-2026-10-29/vocabulary-policy.json).
- [Liked/top-200 provider audit](../.local/liked-top200-genre-audit-2026-10-29.json).
- [Empty-bootstrap concept test](../.local/genre-empty-bootstrap-2026-10-29/report.md).
- [Problematic provider test](../.local/genre-problematic-retest-2026-10-29/report.md).
- [Required-tag fallback validation](../.local/genre-required-tag-2026-10-29/report.md).
- [Provider-agreement nine-liked retest](../.local/genre-provider-agreement-2026-10-29/report.md).

The nine-liked retest resolved Mau P locally to Dance and inferred the other eight, stable over
ordinary, repeated and shuffled passes in that small sample. Owner reference tags for those eight
remain unconfirmed. Coverage, profile compliance and repeatability are not measured musical
accuracy. The application acceptance receipt is in [the local report](../.local/genre-app-implementation/report.md). Its nine tracks all assigned, the repeat made zero genre requests, and protected metadata/assessment tables and cached queue IDs/scores/order stayed unchanged. Three inferred tags differ from the prototype; those remain review cases. Tests in `tests/test_genres.py` and `tests/test_web_genres.py` exercise the application
boundaries independently of those music judgements.
