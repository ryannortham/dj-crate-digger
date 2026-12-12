# Focused verification

Use the files changed by the current task to choose checks:

```sh
rtk make check-change FILES="crate_digger/genres/parsing.py" CHECK_ARGS="--plan"
rtk make check-change FILES="crate_digger/genres/parsing.py" CHECK_ARGS="--format"
rtk make check-change FILES="ui/src/features/genres.tsx" CHECK_ARGS="--test tests/test_web_roundtrip.py"
```

`--plan` prints reasons and commands without running checks or writing logs. Review the plan,
then run it. `--format` formats selected existing Python/UI files before checking. Other files
and broad fallback checks are non-mutating, except for the required frontend asset build.
Paths are repository-relative; quote paths containing spaces when using the script directly.
Additional pytest files or node IDs can be supplied with repeated `--test` options.

Supply explicit files in shared checkouts: another task's edits must not silently widen your
scope. To deliberately include every staged, unstaged, deleted and untracked file, use
`make check-change CHECK_ARGS="--changed --plan"`, then remove `--plan` to execute.
Git rename origins are included as deletions. Explicit deleted paths are accepted when Git
records their removal. A misspelt path fails rather than passing with no checks.

## Selection rules

`scripts/check_change.py` is the maintained mapping. Update it when adding a functional area.

| Selected files | Checks |
| --- | --- |
| Markdown/docs | Review prose, examples and links; no executable checks |
| Python tests | Selected files, Ruff lint and formatting; deleted tests widen to remaining Python tests |
| Container workflow, installer validator or deployment promotion script | Isolated release tests for archive/checksum integrity and deployment tests for digest pinning, preserved mounts, promotion failures and branch races; validate Compose with Docker separately |
| Collection, discovery, genres, providers, ranking or judging | Functional Python group plus service/API/CLI contracts; changed-file Ruff and full production type checking |
| Vendor integration | Vendor tests and adapter contracts; unfamiliar vendors widen to all non-browser Python tests |
| Shared Python, database, app services or adapters | All Python and browser tests |
| UI feature with a mapped browser group | Related Vitest tests, mapped browser tests, changed-file lint/format checks and one build including full TypeScript checking |
| Shared/unmapped UI or generated assets | All browser tests and one build; related unit tests for supplied TypeScript files, otherwise all UI unit tests |
| Configuration, dependencies, shared test helpers or unknown executable paths | Full verification |

Vitest related selection follows static imports; it does not prove browser/API coverage or
discover every dynamic dependency. Python selection uses broad functional groups, not runtime
coverage tracking. Review affected callers and add tests beyond the default groups when needed.
If Vitest finds no related unit tests, it reports that result and continues to browser coverage.
UI test-only changes run type checking without rebuilding assets. Deleted UI modules run all
UI unit tests; also include affected importing files and their browser tests.
Shared UI controls, CSS and motion changes receive the full browser suite, including viewport,
interrupted-navigation and reduced-motion regressions.

Tests require installed browsers and fail if they are unavailable. Reads and tests retain the
existing isolated databases and API doubles; the selector never uses the local application database.

## CI timing and coverage

[Run 18](https://github.com/ryannortham/dj-crate-digger/actions/runs/48937826908)
on 12 December 2026 took **45m09s** from push to promotion. These are measurements of
the previous workflow. Some steps overlapped.

| Work | Elapsed | What consumed the time |
| --- | ---: | --- |
| Linux setup | 1m51s | Runner steps and dependency installation |
| Static checks and units | 4m39s | 1,350 pytest cases in 191s, 224 Vitest cases in 45s, about 43s elsewhere |
| Browser suite | 27m22s | 833 cases in 1,630s plus the frontend build |
| Native packages, concurrent | 3m00s Intel, 44s ARM | 27 tests took 15s Intel and 6s ARM. Intel packaging and smoke took 108s |
| Image | 6m26s | Build 131s, smoke 35s, Docker save and gzip 196s |
| Publication | 4m09s | Archive validation and load 75s, registry push 146s |
| Promotion | 10s | Update the deployment branch for Portainer polling |

The browser suite spent 507s in People and tuning, 134s in genres, 109s in prepared
digs and 90s in downloads. History navigation alone consumed 94s across 24 cases.
The longest individual browser case took 11s. Distributing whole files would leave a
single job above the five-minute budget. Replaying the original cases across 12 browser and two backend jobs gives
129–143s of browser work per runner and 84–103s of backend work before consolidation.
These estimates exclude setup, queueing, uploads and contention. More concurrent jobs
can increase billed runner minutes. The five-minute limit and two-minute goal apply to
the complete workflow, including publication and promotion. Measure those from the run
timestamps, including cold caches. The previous Intel job alone exceeded two minutes.

[The first parallel run](https://github.com/ryannortham/dj-crate-digger/actions/runs/48962626973)
finished all test jobs 4m55s after the push, including 52s queued. JUnit contained 804
unique browser cases and 1,326 unique backend cases. The longest browser test step took
2m31s. Aggregate browser case time remained 25m48s. Image construction took 110s,
Docker archive export 98s and Actions cache export 268s. Reloading the archive filled
the runner disk. The revised pipeline builds the runtime during native packaging,
omits font groups the bundled manifest excludes from Linux, and frees builder storage
before smoke. Measure the full release separately from the test jobs.

In a local two-worker comparison the 41 Vitest files took 219.89s with the default pool
and 58.79s with `vmThreads` and the two stream suites in Node. All 224 cases passed
in both configurations. The streams use Node's Web Streams API. DOM tests still use
jsdom with file isolation. These are single local samples under variable load, so use
the next Actions run to assess the hosted gain.

The cleanup removes screenshot writes that no test compared, preserves actual pixel
comparisons and keeps both desktop and mobile checks. Media tests use fresh browser
contexts and wait for relay activity. Transport pooling tests avoid real pacing delays
while the separate rate-limit tests exercise pacing with a controlled clock.

Five browser groups used 218s across 100 cases in run 18. They now use 52 cases.
Headers and profiles still check every layout width, with intermediate widths checked
on resize. History covers both entry points, both Back controls and cold and warm
returns on phone and desktop. The two desktop sizes share combinations. Provider
checks retry after dismissing a failure on each device. These cases do more work per
page. Local JUnit totals for three of the five groups are below. Each pair ran
sequentially in one pytest process under variable load. These are single samples.
The combined benchmark stopped before writing results for headers and paged history.

| Browser group | Before | After |
| --- | ---: | ---: |
| Provider checks | 83.17s | 49.85s |
| Artist links and Back | 82.18s | 30.28s |
| Profile biographies | 126.48s | 57.25s |

Name validation sends the same 30 invalid writes and checks both saved resources
after each write. Reusing one database per invalid value reduced setup from 30
fixtures to six. A single local comparison under variable load took 85.75s before
and 31.12s after, summed from JUnit. The 200 correlated samples took 12.5s on GitHub
but exercise numerical convergence near rounding limits. Keep them alongside the
sparse holdouts and the 50 constrained samples with independent gradient checks.

Local `make verify` runs every case without sharding. To reproduce one CI job after
`make init`, use its zero-based index and the size of its matrix. Rebuild the web bundle
first if UI sources changed.

```sh
PYTHONHASHSEED=0 SHARD_INDEX=0 SHARD_COUNT=12 make test-browser-ci
PYTHONHASHSEED=0 SHARD_INDEX=0 SHARD_COUNT=2 make test-backend-ci
```

The matrix supplies both values through GitHub's strategy context. Every job collects
the same cases. The pytest plugin assigns cases that depend on `web_playwright` or
`engine_page` to the browser suite, including indirect fixtures. Mark any direct launch
outside those fixtures with `@pytest.mark.browser`. Each job takes every Nth item of its
suite starting at its index. The optional `--inventory` output records the complete mapping
and the selected node IDs. To inspect both suites locally without launching browsers, run

```sh
uv run --frozen --with playwright==1.63.0 python -m pytest -p scripts.ci_shard --collect-only -q --inventory=.local/inventory.json
```

The release timing helper requires a workflow with the `Record completed promotion` step.
Once that step is enabled, use `python3 scripts/release_timing.py RUN_ID` with an authenticated GitHub CLI to
report runner minutes and elapsed time from workflow creation through promotion.
Only a successful first main push attempt with a recorded deployment update within
300 seconds returns success. A PR run cannot establish publication or promotion.

Keep collection deterministic across machines. Compare the union of the JUnit case
names against the unsharded collection and check for duplicates when changing selection.

## Linux browser audio and restricted workspaces

On Linux, install `ffmpeg` and Playwright's system dependencies. `make init` and
the Make-driven browser and audio tests run `make browser-audio`. They use a
system `pulseaudio` when available. On Debian and Ubuntu hosts without one, setup
downloads packages from the host's configured APT repositories and extracts a private
runtime under `.local/browser-audio`. Initial setup needs repository access.
Subsequent tests reuse the runtime offline, including direct pytest invocations
from a different working directory. On other Linux distributions install PulseAudio
using the system package manager. CI installs it in the runner image.
The session fixture starts one private PulseAudio server with a clocked null sink, a Unix
socket in a mode-0700 temporary directory and isolated runtime/state. It restores `PULSE_SERVER`,
stops the daemon and removes its files on completion or failure. It neither connects to the
owner's audio server nor changes system audio configuration. macOS/Windows use native audio.
A missing runtime produces a setup error with the standalone setup command. HLS, decoded
playback, seeking, preloading and native ended events still run in real browsers.

Some hosted Linux workspaces prohibit the namespace/chroot operations Firefox uses for its
content, RDD and utility processes. The utility process hosts audio decoders: its crash can
leave media at `HAVE_METADATA` with no advancing playback, appearing as several unrelated
player timeouts. Decoder logs show `Sandbox: chroot: EPERM` and
`NS_ERROR_DOM_MEDIA_REMOTE_CRASHED_UTILITY_ERR` in that environment.

Only for disposable fixture tests in such a restricted workspace, invoke:

```sh
MOZ_DISABLE_CONTENT_SANDBOX=1 MOZ_DISABLE_RDD_SANDBOX=1 \
MOZ_DISABLE_UTILITY_SANDBOX=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 make verify
```

All three Firefox overrides are test-process environment settings. They are not applied
automatically by fixtures, included in CI, or added to the application/container. Ordinary
hosts and GitHub runners retain browser sandbox defaults. Do not use these overrides for
production scraping, public browsing or deployment. There are no media mocks or test exclusions
in this restricted-workspace invocation.

## Full verification and output

Run `rtk make verify` at integration checkpoints, for widespread changes or when requested.
It also checks the standalone collection host lockfile and runs its independent lint/format/tests.
It runs lockfile checks, full lint/type/dead-code/duplication/security checks, all Python and
frontend unit tests, one web build and the full browser suite. Audits need network access.
`make check`, `make test`, and individual check targets remain available.
`make format` only formats; use `make web` when a standalone asset rebuild is needed.

Focused checks print each command, pass/fail and its complete log path under `.local/checks/`.
On failure, they show the last 60 lines and stop. Inspect the log for details, fix the problem,
and rerun the affected check. Successful output stays in the log instead of filling the chat.
Report the scope run and any material omissions. Repeat or broaden checks only after new
changes, failures or unresolved concerns justify it.
