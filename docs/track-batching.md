# Track scoring batching evaluation

Current implementation update: ordinary activity fit uses one concise recommendation predicate per song,
with complete candidate evidence once and up to 200 questions per shared-context request.
There is no rubric, adequacy question or gate. Offline validation was followed by the authorised
100-track live check and rollout in crate 4. Earlier two-question measurements
below are historical. See [current scoring](evolving-taste.md#current-recommendation-predicate).


## Historical two-question implementation (19 October 2026)

The earlier activity scorer sent up to 100 tracks as 200 independent named questions. The shared
input is a compact columnar taste card covering all 417 logical collection recordings. Each
question contains only its target track’s evidence. This preserves exact-input answer cache
keys when batch membership or order changes. Snapshot members still receive self-excluded
context separately. No eligible candidate shortlist is imposed.

A live test on a database copy compared 25 sampled tracks individually against their answers
in a 100-track request. All scores matched exactly, the top ten matched 10/10, and reversing
all 200 questions changed no score. The 100-track request took 0.512 seconds and 129,381 input
tokens; the 25 individual requests used 998,069 tokens (39,923 per track on average).
The batch therefore used about 96.8% fewer tokens per assessed track in this sample.
No server cache hits were reported; these savings come from sharing input within a request.

Earlier candidate-in-shared-input trials failed the prespecified top-ten overlap gate: both
25-track and five-track groups retained only 5/10, despite small mean score differences.
Those formats were rejected. Individual scores are a stability baseline, not quality labels.

The full copy run assessed all 937 eligible tracks in ten requests, including the reused
100-track validation request: 1,205,520 input tokens, about US$0.1206 at standard rates.
The remaining nine requests and queue computation took 2.56 seconds. There were no API
errors; 819 tracks had sufficient fit evidence and 118 retained unknown fit. Every candidate
was assessed. All 1,874 exact-input answers were transferred without replacing old cached
answers, library records, reviews or existing crates.

The transport pools connections, marks the stable context with an explicit cache breakpoint,
and respects retry delays while stopping immediately on exhausted quota. Web queue reads
are cache-only so they cannot compete with explicit scoring jobs.

Private evidence is in `.local/evolving-taste-audit/batch-validation-independent.json`,
`copy-scoring.json` and `batch-validation.db`. The pre-change live backup is
`.local/backups/crate_digger.before-batching-20261019T005616Z.db`.

This verifies batching stability and usage, not taste quality. Review-based calibration remains
pending because the snapshot has no active labels. The owner authorised enabling batching
and creating a review crate after the sample check.

## Historical legacy-model experiment


Earlier evaluation on 19 October 2026 recommended retaining individual scoring: batching reduced input
cost by 40–43%, but changed scores and the top ten materially. HTTP connection reuse is fixed
independently. No production scores, cache entries, taste, reviews or learned weights changed.

## Method

The owner approved sending the prepared taste and track evidence to OpenAI Decisions for
107 paid requests. A SQLite backup froze the local database; all assessment outputs stayed
under git-ignored `.local/track-batching-audit/`.

From 935 eligible candidates, select 50 evenly spaced positions across the cached ranking,
then order the selected IDs for stable batching. This covers the ranking range; it is not a
random sample or an assessment of recommendation quality. The snapshot has no configured
traits, so the live comparison covers fit only, not traits or requested-crate intent.

Use the existing fit question and five-level rubric. The individual arm uses exactly the
production taste-plus-evidence text. Batched arms share an exact taste card and contain labelled
track cards, with a separate named score question for each track. Each question specifies its
track ID and says not to compare it with other tracks. Group by exact taste text so any
leave-one-out review exclusions remain intact. Batching therefore changes both surrounding
context and the targeting instruction; this experiment measures that complete proposed format.

Run individual, batch-of-10, batch-of-25 and individual-repeat arms in that order, using the
same model (`gpt-6-luna`) and concurrency ceiling (16). Bypass local answer caching for all
four arms. Save every raw response, usage object and input hash. No response reported cached
input tokens. The repeat arm measures repeatability for these inputs, not a general guarantee
of determinism. The single timing measurement per arm is indicative only.

## Results

Costs use returned input tokens at the documented standard rate of US$0.10 per million;
they are estimates rather than reconciled account invoices.

| Arm | Requests | Input tokens | Cost USD | Wall seconds | Mean absolute fit change | Maximum change | Top-ten overlap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Individual | 50 | 30,333 | 0.0030333 | 0.526 | — | — | 10/10 |
| Batch of 10 | 5 | 18,146 | 0.0018146 | 0.216 | 0.06205 | 0.2225 | 8/10 |
| Batch of 25 | 2 | 17,219 | 0.0017219 | 0.242 | 0.06545 | 0.2300 | 6/10 |
| Individual repeat | 50 | 30,333 | 0.0030333 | 0.444 | 0 | 0 | 10/10 |

Total: 107 successful requests, 96,031 input tokens, approximately **US$0.0096031**.
No missing answers or refusals. Changes are on the normalised 0–1 fit scale. Top-ten overlap
uses final scores with the same frozen production weights and factual contributions, within
this 50-track sample; it is not the full production queue's top ten.

Batch-of-10 cost fell 40.18%; batch-of-25 fell 43.23%. Twelve and eleven tracks respectively
changed by more than 0.1. Mean signed changes were -0.00865 and -0.00435, so small average
bias hides sizeable changes for individual tracks. Mean rank movement was 6.00 and 6.92 places;
rank correlations (Spearman, with track-ID tie breaking) were 0.8440 and 0.8194. No exclusion
decisions changed. Individual repeat reproduced every score exactly.

## Historical recommendation

Keep individual fit scoring and its exact-input cache. At this sample's rate, scoring 1,000
similar tracks costs roughly US$0.061 individually versus US$0.036 in batches of 10, before
local cache hits. That extrapolation assumes similar evidence lengths, not a measured full run.
The small absolute saving does not establish a reason to accept changed recommendations.

If future scale makes batching useful, batch-of-10 is the better candidate from this experiment:
nearly all the saving of 25, with closer ranking agreement. It still needs evaluation against
owner labels; agreement with individual scores is not evidence of better or worse taste fit.
Any implementation must preserve self-exclusion, include all eligible tracks, respect the
200-question limit, and version batch cache material rather than reuse individual answers as
though they came from the same input. Changing a shared card can invalidate the entire batch.

## API documentation review

Checked the official [Decisions guide](https://developers.openai.com/api/docs/guides/decisions)
and [request reference](https://developers.openai.com/api/reference/resources/decisions/methods/create).
The implementation uses the supported model and dedicated endpoint, named independent
questions, ordered score levels and nulls for refusals. Dividing the returned weighted level
index by four correctly normalises the five-level score. This score is not a calibrated
probability of the owner liking a track. The guide recommends evaluating thresholds with labels.

The guide recommends putting independent questions about shared input in one request;
the reference permits 1–200 questions. Neither promises unchanged answers when unrelated
track cards are added to that input. Our existing per-track trait questions already share a
request; fit and traits use different inputs deliberately. The separate
[Batch API](https://developers.openai.com/api/reference/resources/batches/methods/create)
does not currently list Decisions as a supported endpoint.

The standard input price matches the configured default. The guide specifies no cache-read,
cache-write or output-token charges, with regional and long-context qualifications. We used
the returned usage, not character estimates, for this comparison. Implicit prompt caching is
the API default; our payload leaves it enabled. Exact local answer caching remains separate.
The current generic fit rubric could be made more observable and discriminating, in line with
the guide, but changing it would be a separate ranking experiment and invalidate cached fit.

## Transport change and validation

`Judge.ask_many()` now holds a backend session around its worker pool. The Decisions backend
shares one HTTPX client, with connection limits matching configured concurrency. Nested and
overlapping sessions retain the client until their final exit; standalone calls still close
their own session. Cleanup also runs on exceptions. Payloads, question text and cache hashes
are unchanged. Existing retries for 429 and transient server errors are retained.

Focused tests verify client reuse across 20 worker requests, closure after worker completion,
standalone cleanup and nested-session exception cleanup. `make format`, `make lint` and
`make test` passed: 349 Python tests passed, 60 skipped; 52 frontend tests passed.

Local evidence: `snapshot.db`, `inputs.json`, `results.json`, `evaluate.py`, and one JSON
response per request under `.local/track-batching-audit/`. These include private evidence
and remain git-ignored. The script resumes saved responses; rerunning it is not a fresh timing
benchmark. Production batching remains disabled.


## Historical review-based quality evaluation

Optimisation was stopped at the owner's request on 19 October 2026. Experimental runners and
harness tests were removed; this section records their design, not an available command or active
work item. Measured results and private audit artifacts are retained. Production scoring and
batching behaviour were left unchanged. See [cleanup decision](evolving-taste.md#optimisation-closed--19-october-2026).

The now-retired batching-evaluation harness prepared an isolated comparison only after the activity snapshot existed
and there were at least ten explicit up and ten down reviews. Dismissals retain their learner
meaning but are excluded from primary quality metrics. The whole held-out recording cohort,
including equivalents, is removed from every taste aggregate in every arm. Individual,
individual-repeat, batch-of-10, batch-of-25, reversed and rotated batch arms share that context.

The retired harness bypassed cached answers and reported request/token cost, latency, unknowns, score
changes, AUC, reviewed precision at ten and paired bootstrap AUC intervals. Its provisional
non-inferiority margin is 0.02 AUC, with no precision loss or missing paired scores. Passing
this check never enables batching: order stability, baseline variability and cost still require
review. It does not write production scores, reviews or settings.

The isolated database audit has zero active up/down reviews. Quality against owner labels
remains unmeasured. The current implementation and live stability comparison above supersede
the earlier decision to leave batching disabled. See [Evolving taste](evolving-taste.md).


## Prompt-cache investigation (19 October 2026)

Follow-up after single-predicate crate 4: a read-only-source SQLite backup was used to execute
normal crate creation twice, including once with a fresh Services instance. The judge remained
in online mode, but its backend ask method and socket connections were blocked with assertions;
optional catalogue artwork enrichment was skipped. All 953 eligible candidates had non-null
exact-input cached answers, with no misses. Both 30-track crates used zero requests, zero tokens
and zero cost. These crates exist only on the copy. All five planned groups had the same shared
taste-prefix hash. Report: `.local/cache-reuse-audit-20261019/report.json`.

The transport reads `usage.input_tokens_details.cached_tokens` and `cache_write_tokens`, matching
the stored raw probe responses below. Its explicit breakpoint and 30-minute TTL follow the
[prompt caching guide](https://developers.openai.com/api/docs/guides/prompt-caching).
That guide says a cache key is not required for routing on GPT-5.6 and later. Concurrent cold
requests may not benefit from one another's writes, but the earlier identical sequential tests
also reported zero writes and reads, so concurrency alone is not an established explanation.
The [diagnostics guide](https://developers.openai.com/api/docs/guides/prompt-caching/diagnostics)
documents diagnostics for Responses, not Decisions. The provider-side cause remains unknown;
no further paid probes or speculative transport changes were made. Local assessment reuse is
independent of server prompt caching and its TTL. Changing exact evidence, question or model
correctly invalidates the affected local answer; unchanged crate creation does not.

Nine sequential synthetic requests to the configured `https://api.openai.com/v1/decisions`
endpoint tested explicit caching, automatic caching, and explicit caching with a stable key.
Each arm sent the identical payload three times, two seconds apart, with 4,365 input tokens
per request. Every response reported both `cached_tokens=0` and `cache_write_tokens=0`.
Payload hashes and provider request IDs are saved in the private `cache-probe.json` report.
This reproduces the behaviour without collection data, changed questions or concurrent calls.
It does not establish whether caching is unavailable for this account/endpoint, disabled by
provider policy, or unreported. The documented API accepts these options; a missing key is
not an established cause. Cache diagnostics are documented for Responses, not Decisions.

Local o200k_base estimates (not model-authoritative billing counts) put the shared context at
39,025 tokens: 26,770 recording rows and 11,885 role aggregates, plus headings/policy. Ten
request prefixes account for about 390k tokens against the measured 1.206M full pass. Questions
repeat target evidence, instructions and rubric text. Perfect reuse of the shared input alone
therefore would not eliminate most of the present input volume. Lossless tab-separated encoding
was worse: 44,389 estimated tokens instead of 39,025.

An isolated 25-track trial moved repeated assessment definitions and full rubric descriptions
into shared input, retaining all collection records and candidate evidence. API usage fell from
61,133 to 55,106 tokens (9.9%), but mean absolute fit difference was 0.1349 and maximum 0.2725
on the normalised 0–1 scale. No adequacy-threshold decisions changed. This failed the earlier
stability bounds and was not deployed. Score differences do not establish which arm better
matches owner taste; that needs reviews. Private evidence: `token-probe.json`.

Learning must continue to change context. Current reviews retrain local ranking weights using
cached answers (subject to minimum labels), while the assessment taste snapshot refreshes only
on sync or explicit model training. Crate creation does not refresh it. A proposed correction
is to refresh context at the start of an explicit recommendation job, preserve it for that job,
and keep review/read operations free of model calls. Separate stable full-collection identity
metadata from dynamic activity/review evidence so future cache reuse does not require stale
taste. Validate candidate ID references and compact per-question wording next; do not remove
the collection tail, conflate adequacy with dislike, or reuse old taste-dependent fit as current.

This investigation changed neither production code nor live scores/data. Total diagnostic
usage was 155,524 input tokens, about US$0.0156 at the documented standard rate.

Sources: [Decisions request reference](https://developers.openai.com/api/reference/python/resources/decisions/methods/create),
[prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching),
[cache diagnostics](https://developers.openai.com/api/docs/guides/prompt-caching/diagnostics).
