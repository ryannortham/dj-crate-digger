# Judged search selection: comparison protocol

The owner authorised implementation on 16 October 2026. Production shape and preference
scale are awaiting the owner's decision after the comparison below. Track fit, the review-based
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

Recommendation pending owner selection: independent scores on the 0–4 rubric, with existing
DJ adjustments once in those units (less −0.5, more +0.5, favourite +1). Missing, refused,
invalid or unavailable assessments should cause the whole source batch to use the labelled
existing deterministic fallback. No judged value is manufactured. Exact-input cache reuse
should remain independent for each person; evidence changes invalidate that person's answer,
and shared taste changes invalidate all affected answers.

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
