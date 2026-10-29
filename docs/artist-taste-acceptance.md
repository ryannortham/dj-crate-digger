> Historical design and acceptance record. Legacy and artist-only execution were removed on 29 October 2026. The current contract is [song assessment and local feedback](local-feedback.md).

# Artist-mode implementation acceptance — 25 October 2026

At implementation delivery, artist mode was opt-in and inactive. The initial sections below
record mechanical implementation and offline reproduction without live changes or new paid
assessments. The owner subsequently authorised local activation and end-to-end testing;
the final section records that separate rollout. This was not a new paid quality experiment.

## Isolated source and exact-input reproduction

A read-only SQLite backup supplied an isolated app database. A separate copy of the already
copied rekordbox `master.db`, with another dedicated copy directory, supplied collection sync.
No live collection source was opened for writing. Migrations and refresh ran only on the
isolated app database. Configured preserved duos were retained.

After reconciliation, the complete shared input matched the retained base request exactly:
373 owned logical recordings, 19 frozen reviewed recordings, and 366 artist records. Every
artist had exactly the producer, selector, collection count and nullable average fields.
Collection counts/means matched the retained aggregate data; source-only and merged fetched
metadata were not substituted for missing source counts.

Offline replay verified 53 files against the retained evidence manifest and reproduced all
26 saved request/answer pairs: 19 single-song holdouts and seven diagnostic/control requests.
For each holdout, production snapshot exclusion reproduced the exact shared input. The
control inputs were reproduced using isolated explicit role interventions; these did not
create reviews or live settings. All individual production questions and reference instructions
matched the saved request payloads exactly. Exact-key cache reads returned the saved values
without network calls. Each raw fit was separately scored through production acceptance and
ordering contributions; the replay report keeps raw fits and final results as separate fields.

The mock transport also replayed each saved usage receipt through production accounting.
Ordinary input, cache reads and TTL-specific writes reconciled to 397,766 total input tokens.
The configured estimate reproduced US$0.043499075, the historical experiment's cost. New paid
spend and network requests were both zero. This verifies accounting, not future cache-hit rates.

On this same 61-song panel, production scoring with matched non-person contributions yielded
51 positive final recommendation scores at baseline, 43 after the producer-dislike
intervention and 50 after the selector-like intervention. Both manual-step conditions yielded
50; warm-repeat and reverse-order each yielded 51. All 61 fits were known in each condition.
These final acceptance counts are distinct from raw fit changes and are not a full-queue result.

The retained evidence lives in the Vault under
`Assets/DJ Crate Digger/Decisions API 20261025/manifest.json`. The local validation database,
source copies and per-song replay are scratch evidence under the implementation chat's
`work/artist-affinities/`; no hypothetical reviews were imported into runtime state.

## Retained behavioural findings

These are the earlier paid results, reproduced from retained answers:

| Paired 19-song holdouts (12 likes, 7 dislikes) | Current | Artist aggregates |
| --- | ---: | ---: |
| Log loss | 0.524980 | 0.435095 |
| Brier | 0.169811 | 0.133195 |
| AUC | 0.761905 | 1.000000 |

The log-loss gain's descriptive paired bootstrap interval was [-0.082677, 0.284569]. It
crosses zero. The sample is small and artist-clustered; correlated leave-one-out examples
cannot establish generalised recommendation quality. The declared quality gate remains unmet.
The 61-song base panel used 23,163 input tokens versus 58,236 for the current input.
Token reduction and deterministic joins are not evidence of better recommendations.

| Intervention | Intended direction | Intended signed mean | Opposite-role mean absolute / maximum | Unaffected-control mean absolute / maximum |
| --- | --- | ---: | --- | --- |
| One producer dislike | 8/8 down; 0 wrong; 0 unchanged | -0.16625 | 0.070 / 0.080 (n=2) | 0.02925 / 0.110 (n=40) |
| One selector like | 9/12 up; 1 wrong; 2 unchanged | +0.03333 | 0.0125 / 0.020 (n=4) | 0.02705 / 0.090 (n=44) |

The producer-dislike change still moves selector-only songs substantially. Selector feedback
misses the declared 90% intended-direction requirement. Control movement also exceeds the
0.02 mean-absolute margin. The declared feedback gate remains unmet. Manual producer -0.1
moved 8/8 intended songs down (mean -0.0925); manual selector +0.1 moved 9/12 up and 3/12 down
(mean +0.02417). Role separation in data does not guarantee role separation in model answers.

Coverage remains 19 holdouts plus the 61-song diagnostic panel and saved repeat/order controls.
Full-queue recommendation quality, future listening outcomes and added musical-direction text
are untested. Mechanical fixtures cover sparse and abundant populations, equivalent copies,
conflicting reviews, self-selection, collaborators and multiple selectors.

## Mechanical verification and remaining decision

`make format`, `make lint` and `make test` passed. The full run contained 871 Python/browser
tests and 67 frontend tests. After adding the dormant-direction explanation and its browser
regression, all 23 affected artist-mode tests passed against rebuilt assets, and lint passed
again. The mobile rendering was also visually inspected. Existing Beatport/playback work in
the worktree was preserved.

Regression checks cover migration preservation/idempotence, nullable source observations,
maximum lifetime counts without changing historical collection merging, target/equivalent
exclusion before derivation, exact hash stability/invalidation, 200-song batching without
shortlists, refused/missing/invalid/unavailable answers, mode/model compatibility, zero
and independent overrides, decimal boundaries, concurrent updates, idempotent HTTP retries,
and CLI/API/MCP adapter behaviour. Browser checks cover both phone and desktop, pointer and
keyboard controls, response failure after save, boundary buttons, in-flight navigation and
horizontal layout. Existing settings-draft and review/undo checks remain in the full suite.

[The compatibility mapping and activation procedure](artist-taste.md) are the implementation
contract. At implementation delivery, activation awaited a subsequent owner decision,
a recoverable backup and an exact-input refresh plan. The rollout below records that later
authorisation and preserves the unresolved quality/leakage limits.


## Local activation — 25 October 2026

The owner explicitly requested activation and E2E testing after being told why the mode was
inactive, including the outstanding quality/feedback gates. The compatibility mapping in
`artist-taste.md` was retained: legacy offsets and musical-direction settings stay recoverable
but dormant in artist fit; blocks, explicit popularity and local search selection remain.

The existing API server was stopped with no active runs or pending digs. A SQLite backup at
`.local/backups/pre-artist-20261025-110822.db` preserved schema 26. Its SHA-256 is
`298e4ec01244cd2802c9c8c6eb3684f7aeb93656931263f66c1254ab819a2773`.
Integrity and foreign-key checks passed, and a separate restored copy passed integrity checks.
Migrations 27–29 and collection reconciliation were exercised on a preflight copy before live
migration. The live and preflight shared artist inputs matched exactly.

Refresh scope was the current collection, 28 active reviews and every current eligible
candidate, with no source searches or preference conversion. The preflight forecast was
US$0.0628 before cache discounts; the activation script enforced a US$0.50 ceiling and disabled
transport retries for this operation. This ceiling was a conservative execution bound, not a
standing experiment budget. Current infrastructure configuration was retained.

| Live run | Result |
| --- | --- |
| 405, collection-sync | 375 source rows, 373 logical owned recordings, 372 matched history entries |
| 406, model-train | Artist model 63, using 12 likes, 7 dislikes and 9 skips |
| 407, assessments-retry | Every one of 2,182 eligible candidates assessed; 367 recommended, 1,815 not recommended, zero withheld |

There were 31 requests and 768,012 input tokens: 388,896 ordinary, 147,055 cached reads and
232,061 30-minute cache writes, with no 12-hour writes. The configured estimate was
US$0.069367775. All 21,099 historical judgement rows were preserved and 2,210 exact artist
answers were added (2,182 candidates plus 28 training targets). The 28 live reviews, all 65
review-history entries and every scoped preference were preserved exactly. Prior taste/model
settings and a full backup remain available in the private activation directory.

The existing weight-promotion gate accepted the new coefficients: held-out log loss improved
from 0.430414 to 0.370054, with AUC unchanged at 0.988095. This is conditional validation of
local learned weights with frozen judge answers, not evidence that the earlier end-to-end
quality/feedback gates have passed. Generalised model quality and role leakage remain unresolved.

After restarting the API, actual live HTTP, CLI and MCP reads confirmed artist mode, the new
tools, the 367-track queue and complete readiness. Unauthenticated API access returned 401.
Real browser sessions at 1440px and 390px exercised the current queue, factual track details
and both People bars without JavaScript errors or horizontal overflow. Screenshots were
visually inspected. The local app remains available at `http://127.0.0.1:8000/`.

Mutating E2E checks ran through a separate HTTP server on a copy of the activated database,
with providers disabled and judge transport blocked. Browser clicks/keyboard steps persisted
and reconciled independent roles across reloads. Both boundaries, explicit zero overrides,
idempotent repeated HTTP steps and settings-draft navigation passed. Changed shared inputs
withheld all 2,182 stale fits; restoring the copy's preferences recovered the original exact
cached answers. Browser review/undo persisted through real HTTP and cached retraining. These
paths made zero judge calls, left frozen evidence unchanged and did not add judgement rows.
No test reviews or overrides entered the live database. The temporary copy server was stopped.
Formatting, lint and all 23 focused artist-mode Python/browser regressions passed again after
activation, against rebuilt tracked frontend assets.

Evidence, usage receipts, exact requests, snapshots, E2E checks and recovery metadata are in
`.local/artist-activation-20261025-110822/`. No push or remote deployment occurred. A recovery
restores the verified backup with every database writer stopped, removes stale WAL/SHM files,
and starts the current code through its normal migrating CLI before serving; the restored
saved mode is `activity`. Keep the current database separately before any recovery so newer
reviews and the artist cache remain recoverable.
