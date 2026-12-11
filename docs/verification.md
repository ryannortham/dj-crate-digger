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
