# Judged search selection: comparison protocol

The owner authorised implementation on 16 October 2026 and selected cost-effective batched
per-person scores by saying “Proceed” after the recommendation. Track fit, the review-based
learner, repetition policy, sources and extraction remain outside this change. Recommendation
replay is separate. `docs/outcomes.md` owns the factual outcome definitions.

## Corrected baseline

The frozen local baseline is `.local/search-selection-audit/baseline.db`: 1,344 logical
recordings, 373 owned recordings, 950 eligible candidates and 35 selectors, of whom 29 also
have music in the collection. 411 candidates credit a selector. There are 400 eligible search
people. Existing search eligibility, source cooldowns, backoff, explicit DJ blocks and exploration
are controls, not model decisions. Producer preferences do not act as DJ preferences.

The 30-item regular crate has one down and 29 unknown reviews, split into 27 top and three
exploration items. There are no mature adoption windows. This sample cannot establish discovery
quality. Source exposure is not proven by a generated crate, and collection ownership is not a
positive training label.

## Question-shape experiment

The owner explicitly approved sending notes, collection track details (plays, ratings and
addition dates), explicit reviews and stored source evidence to the configured OpenAI Decisions
API for this comparison. An explicit experimental `model-eval` run used the frozen copy. It
changed no production selection, taste or learned weights. Per-person cards separate producer
credits from source-specific selector histories, dates/events, line-ups, reviewed/unknown
recordings and frozen successful-find evidence. Explicit preference values and heuristic
selection scores stay outside the cards.

Both shapes saw the same fixed diagnostic sample: 20 existing deterministic leaders, up to 20
exploration picks, then a seed-hashed remainder, totalling 60 eligible people. This is a diagnostic
sample, not a production shortlist. The full candidate input and hashes are retained locally in
`.local/search-selection-audit/comparison-inputs.json`.

| Shape | Requests | Input tokens | Cost USD | Wall seconds | Repeat requests |
|---|---:|---:|---:|---:|---:|
| Per-person score | 60 | 1,534,064 | 0.1534 | 1.364 | 0 |
| One batch choice | 1 | 43,187 | 0.0043 | 0.214 | 0 |

Six of the top ten people overlapped; five of sixty positions matched. These order observations
include name-based tie breaking, especially for the coarser choice probabilities, and are not
quality results. Scores use ordered rubric levels 0–4 (stored normalised 0–1). Choice returns a
population-relative probability distribution. A single choice supports 2–255 unique options,
so it cannot cover the current 400-person pool; separately chunked probabilities must not be
mixed. [Official API contract](https://developers.openai.com/api/reference/resources/decisions/methods/create).

Selected design: independent scores on the 0–4 rubric, batched up to 50, with existing
DJ adjustments once in those units (less −0.5, more +0.5, favourite +1). Missing, refused,
invalid or unavailable assessments should cause the whole source batch to use the labelled
collection-backed deterministic fallback. No judged value is manufactured. Exact-input caching includes the shared batch text and each person's question. A person/evidence
change invalidates that batch's answers; shared taste changes invalidate all affected batches.
Potential person IDs are grouped in sorted ranges of 50 before cooldown/block filtering, so a
cooldown change affects its own batch rather than shifting every subsequent batch. Only eligible,
non-blocked people appear in the request. New or removed potential people can reflow groups.

### Collection fallback and owner guidance

The fallback adds the existing log collection support to `good_finds / (sets + prior)` and
one DJ adjustment. Reported shrunk yield remains available, but its population-average prior
does not reward untested people. Normal fallback picks need collection support, demonstrated
finds or an explicit positive DJ preference. Source-only unknowns can occupy the existing
exploration slots, which are counted against the requested slot budget even when normal slots
cannot be filled; the plan may be shorter. Blocks, cooldowns and source backoff still apply.
Collection support for a remix/edit belongs to its credited version maker; an incidental
original-artist credit alone supplies no fallback endorsement. Uncredited remixes remain
unknown. All owned credit names remain in the full judge population. Exploration keeps its
existing share and alternating pools, with the existing DJ adjustment respected within the
collection pool as well as normal ordering.

`search_target_notes` is owner-written search guidance, separate from track taste notes. Save
it in Taste & settings, CLI settings, API or MCP; saving spends nothing. It changes only search
assessment inputs, not track-fit cards, reviews, learned weights or repetition. The next
permitted explicit fetch/sync refreshes affected exact-input batches. Reads still show fallback
until current assessments exist in the production database; a successful audit on a copy does
not populate that cache.

Raw evidence now retains each recording's credit roles and version labels, each person's owned
collection relationships, and source genres. The rubric distinguishes direct collection support
and demonstrated selections from an incidental original-artist credit on someone else's remix.
Sparse indirect evidence belongs at Limited; stronger levels require relevant direct collection
or selector evidence in the owner's stated direction. No artist-specific taste is hard-coded.
Old live benchmarks above/below measure the earlier rubric's cost and coverage, not discovery
quality or acceptance of its choices. New rubric/evidence inputs invalidate search scores only.

A live synthetic contrastive check of the revised rubric scored a relevant selector with
demonstrated sets/finds at 0.91 versus 0.2375 for an incidental original-artist credit on an
owned remix. One request, 1,348 input tokens, $0.0001. This checks that particular distinction,
not personalised quality. Results: `.local/search-guidance-audit/synthetic-result.json`.
Automatic approval review rejected sending a new private-evidence validation payload under
the previous experiment's approval; no revised private payload was sent. A fresh owner approval
is needed for that comparison. Production assessments are refreshed only by permitted explicit
fetch/sync; source backoff is retained.

### Batched-score benchmark

The approved same 60 people were scored in two requests (50 and 10 questions), sharing evidence.
Cost was **$0.0083**, 83,354 input tokens, 2.227 seconds, no errors; repeat used zero requests
and 0.022 seconds. This is about 95% cheaper than individual requests for this sample. Five of
the top ten overlapped with individual scoring; the largest normalised score difference was
0.195. Batch context affects answers, so this does not prove equivalent or improved discovery
quality. Results: `.local/search-selection-audit/batched-comparison.json` and its run record.
After the owner approved the full disclosure, live validation of all **400 eligible people**
used nine requests, 402,282 input tokens, **$0.0402** and 1.431 seconds, with no errors or
unknown answers. Stable groups are assigned before cooldown/block filtering, so the live
population spans nine groups despite only 400 being eligible. The cache-only repeat returned
the same plan in 0.156 seconds with zero requests. Taste, reviews and ranking facts on the
frozen copy were unchanged. Results: `.local/search-selection-audit/full-selection.json`
and `full-selection-run.json`. This establishes full-pool cost and coverage; discovery quality
and successful source scraping still need later observations.

Production uses the shared Judge in explicit fetch/sync only, reading cache coverage without
requests in dry-run/API/People. Every eligible person must have a finite 0–1 answer before any
judged normal order is used. Refusals stay null; errors can retry in a later operation. Disabled
judging or any missing/invalid answer falls back for the whole source. A rejected backend stops
further requests in the same run, including later sync phases, while source searches can use
fallback. Source backoff and named-person requests skip fresh assessment. Existing track
judgements and their cache material, review training, and repetition policy are unchanged.

## Bounded discovery comparison

Before changing selection, retain the corrected deterministic order, eligible population,
selected top/exploration slots and exact-input keys for each source. In subsequent explicit
fetches record selected people separately from actual source search checks; stopping after
productive searches means selection does not prove search. Retain fetched logical tracklist IDs,
raw plays observations and distinct eligible logical recordings, including a separate count
of recordings newly seen globally. Do not count aliases, duplicate pages or line-up members
as independent finds. Report productive/empty/error/blocked search counts and source backoff.

Compare the same source, stop-after limit, cooldowns, exploration share and observation window
where practical. Use distinct new eligible recordings per actually searched person as an early
operational description; use explicit up/down/dismiss with reviewed/unknown denominators and
the outcome contract's mature 90-day adoption window for later usefulness. Stratify normal
selection versus exploration and regular versus requested crates. Unknowns, missing follow-up
and blocked source visits are not dislikes or zero-value model answers.

The initial study targets from the outcomes contract are 30 explicit reviews per arm, including
10 ups and 10 downs/dismissals; adoption comparisons need 30 observable mature logical tracks
per arm. Report sample sizes, uncertainty and missing coverage. A few fetches, sparse reviews
or an offline order comparison do not establish lift. A longer study is not a delivery gate and
must not silently change ranking, weights or repetition.

## Headless acceptance attempt

Production `tracklists-fetch` run 14 hit a challenge on Kettama's first result and ended blocked.
It saved the source check and backoff, with no new tracklists/tracks. No headed retry or scraping
bypass was attempted. Stored global plays and new tracklists therefore remain unverified by this
attempt; a future permitted successful fetch can supply that receipt. The blocked result is a
recorded limitation, not evidence that scraping succeeded.


### Activity taste extension

With `taste_model=activity`, search evidence also includes the full collection's activity and
role facts from `ranking/taste.py`. The existing search rubric, raw owner notes, search-only
guidance, stable person batches, exploration, cooldowns and whole-source fallback still apply.
This context contains no track-fit scores, explicit preference adjustments or learned ranking
contributions. See [Evolving taste](evolving-taste.md) for evidence semantics and rollout.
