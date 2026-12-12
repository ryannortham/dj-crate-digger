# Releasing the server and native hosts

[CI](../.github/workflows/ci.yaml) and [Pull request checks](../.github/workflows/pull-request.yaml)
run [application tests](../.github/workflows/tests.yaml) and
[Mac installers](../.github/workflows/installers.yaml) in parallel at the same commit.
Both must pass before Docker builds. Pull requests run the image smoke checks with
read-only permissions. They never publish or receive publication secrets.
For a manual branch build with container smoke tests, use Pull request checks.
Use CI on main for a manual publication.
`main` publishes the tested image and promotes its immutable registry digest to `deploy`.
[Release](../.github/workflows/release.yaml) handles version tags (`v<version>`). It calls CI
at the same commit and publishes the tested native ZIPs and checksums as private GitHub
Release assets only after image publication. For manual version releases, select the tag
in Release. Tags do not promote the deployment branch. Creating/pushing tags, pushing main
and enabling Portainer polling are separate owner-authorised operations.

## Local web update while Actions is unavailable

For a web-only change, compare the deployed revision with the intended commit.
Check the server, dependency locks, native host, entrypoint and Dockerfile. If
the app requires any runtime or installer change, build and test the whole image.
A replacement web layer cannot establish a new native release.

1. Record the running image ID, revision and original stack definition. Give the
   image a local rollback tag. Check that Portainer manages the stack manually
   and no polling or automatic update will replace the local tag.
2. Run the local tests and build Vite from the locked UI dependencies. Compare
   the output byte for byte with the intended commit's tracked static directory.
   Use a clean build context containing just those assets and the Dockerfile
   below. Substitute the local rollback tag and the base image's original user.

   ```dockerfile
   FROM local/crate-digger:rollback
   USER root
   RUN rm -rf /app/crate_digger/interfaces/api/static
   COPY static/ /app/crate_digger/interfaces/api/static/
   USER 1000:1000
   ```

3. Build on the deployment daemon with `--pull=false`, a unique local tag and
   image labels for the target and base revisions. Verify the resulting image
   ID. Run the container smoke with `--require-native-installers` against
   disposable storage. Retain both local images until normal promotion resumes.
4. Confirm there are no active runs or downloads. Back up SQLite with its
   online backup API, check the backup and store it with the original stack
   definition in a private directory. Update only the service image, revision
   label and `pull_policy: never` through Portainer. Preserve environment,
   secrets, bind mounts, stack ownership, restart settings and user.
5. Check container health, mounted state and the HTTPS shell and asset hashes.
   Check anonymous settings and host requests return 401. If verification
   fails, redeploy the saved definition using the rollback tag and local pull
   policy. Verify health again. Resume registry pulls with the next verified
   registry digest. A local tag exists only on the daemon that built it.

## Keeping the Mac and NAS in sync

GitHub `main` is the shared source of truth. The Mac checkout is
`~/Code/dj-crate-digger`; the T3 checkout is `/workspace/dj-crate-digger`.
Before starting work, run `git fetch origin` and `git pull --ff-only` from a clean
main checkout. Use a task branch when either machine has work in progress. Commit
and push completed work before switching machines, then fetch and fast-forward on
the other machine. A dirty checkout must be committed on a recovery/task branch
before integration; never reset it to make a pull succeed. Do not synchronise the
checkout, `.git`, virtual environments or node_modules with a file-sync service.

Deployment follows successful GitHub verification, not the NAS working directory.
Only the generated `deploy` branch controls Portainer. Do not build and deploy a
local checkout over production: unfinished work belongs on a branch. Check the
running image's `org.opencontainers.image.revision` against the successful Actions
commit and its digest against the generated Compose file. A newer unverified main
commit may legitimately be ahead of production while its checks run or fail.

Configuration, SQLite, owner credentials, API keys, provider sessions, native host
identity and downloaded music remain in their existing persistent locations.
Pulling source or replacing the image must never overwrite them. Back up data
before a deployment that changes its schema; rollback needs compatible code and data.

## Gates and artifact contract

Linux builds one web bundle for pytest and Docker. Buildx supplies the
bundle as the named `web` context at the path expected by the Dockerfile. Local
Docker builds still compile the UI from source. Three checks run independently.
`Static checks` runs lockfile validation, lint, type checking, dead code detection and
duplication checks as separate steps. `Scan for vulnerabilities` checks dependencies.
`Run UI tests` runs Vitest. All three must pass before publication.
Two backend jobs and twelve browser jobs depend on the bundle. They divide pytest by feature,
including Chromium, Firefox, real playback and all viewport combinations. A failure in one
job leaves the other jobs running for diagnostics. Each retains its own logs and pytest
jobs also retain JUnit results and the case inventory. See [verification](verification.md)
for the timing baseline and how to reproduce one job.

Each `Mac installers` job checks the lockfile and tests the sources.
Only the unversioned PyInstaller directory is cached. Its key includes the full
`collection_host` Git tree, runner label, architecture and Python version. A miss
runs PyInstaller alongside the source checks. Bump the cache key prefix when build settings outside
that tree change. Every run tests the bundle, creates a fresh versioned ZIP and
exercises installation from the extracted archive.
It verifies the archive checksum, extracts the ZIP and runs the bundled `collection-host --help`. These checks require no live library or pairing
credential. Runner labels are `macos-15` (arm64) and `macos-15-intel` (x86_64), listed in
[GitHub's private-repository runner reference](https://docs.github.com/en/actions/reference/runners/github-hosted-runners#standard-github-hosted-runners-for-private-repositories).
Both use Python 3.12.12 and uv 0.12.13. A tag supplies its version without `v`; other runs use
`0.0.0+<full commit SHA>`.

Mac packaging starts alongside web compilation. After the checks and both Mac
builds pass, one [local action](../.github/actions/build-image/action.yaml) builds
and smoke-tests the complete server. Main pushes import the previous commit’s
registry cache when available. Missing layers are built locally. Each installer
comes from this run. The build context uses the root `installers/` directory with these release payload names:

```text
installers/collection-host-macos-arm64.zip
installers/collection-host-macos-arm64.zip.sha256
installers/collection-host-macos-x86_64.zip
installers/collection-host-macos-x86_64.zip.sha256
```

Each checksum is a standard SHA-256 record naming the adjacent ZIP basename. Docker copies
these files to `/opt/crate-digger/installers/`. App configuration maps `macos-arm64` and
`macos-x86_64` to those ZIPs; owner-authenticated routes serve ZIPs/checksums.
CI passes `--build-arg REQUIRE_NATIVE_INSTALLERS=1`; missing, corrupt or mismatched archives
fail before publication, both in workflow validation and inside the Docker build.

For explicit **development only**, ordinary `make build` / `docker build .` defaults to
`REQUIRE_NATIVE_INSTALLERS=0`. The tracked empty directory permits building without a Mac;
installer downloads are unavailable until real packages are supplied. This is not a release
fallback. Generated installer payloads are ignored by Git. Do not copy configuration, pairing
files or native service state into this directory.

Container smoke also requires both packages to appear in owner Connections, rejects anonymous
and integration-key downloads, and verifies the downloaded bytes against their checksums.
The image runner exports one OCI layout, frees the BuildKit cache and loads the
layout with Skopeo. It verifies Docker’s configuration digest against the manifest,
then tests startup and replacement. Pull requests use the read-only `Test Docker image`
job. Main and authorised version releases use `Publish Docker image` instead.
Both require `Validate CI results`, which checks prerequisite outcomes and verifies
that both pytest matrices ran every case exactly once.

The publication job has package write permission. After smoke testing it compares
the local manifest against the loaded digest, copies it with ORAS and checks that
each registry tag resolves to that same digest. A newer main push cancels
superseded work. Version tags keep their own release runs. The Release workflow rechecks the tag
and installer checksums before publishing the draft release. A failed upload leaves a draft for inspection/removal;
remove that incomplete draft before rerunning the installer release job. Do not replace assets of
an already published version: issue a new version. Registry and Release publication are not
an atomic cross-service transaction; a Release failure can leave the tested image published,
but cannot promote a tag to the NAS. Deployment promotion retains serialisation, immutable
digests and stale-main checks, and never force-updates the deployment branch.

## Retrieval and installation

For a versioned release in this private repository, authenticate GitHub CLI as an authorised
repository reader, then download the matching architecture (`uname -m` on the Mac):

```sh
gh release download v1.0.0 --repo ryannortham/dj-crate-digger \
  --pattern 'collection-host-macos-arm64.zip*' --dir ./native-release
cd native-release
shasum -a 256 -c collection-host-macos-arm64.zip.sha256
unzip collection-host-macos-arm64.zip
```

Replace the example tag with the intended release and `arm64` with `x86_64` for Intel.
Owners can instead sign in to the deployed app and use its Apple silicon / Intel download,
which matches that server image's commit. Follow the packaged installation instructions and
[collection-host setup](collection-hosts.md). Keep host identity, credentials, configuration
and data outside the replaced application bundle; never enrol a new host merely to update its
executable. Test snapshot access after updating before changing import ownership. Actions
artifacts are short-lived development evidence, not the version archive.

Bundles are not Developer ID signed or Apple notarised. PyInstaller's platform signing is not
a trusted-publisher claim; a checksum establishes integrity, not Apple trust. The homelab path
does not require a paid Apple account. Review the source and macOS security prompt using the
packaged guidance. Developer ID signing/notarisation could later run before archiving using
an ephemeral keychain and restricted release credentials, followed by `codesign --verify`,
`notarytool` and stapling before checksums. It is not enabled or claimed here.

## First deployment and rollback

1. Back up configuration, SQLite, its adjacent managed API-key file and native host identity
   state. Preserve existing mounts. Record the previous server digest and host version.
2. Deploy the gated server digest, configure the exact HTTPS public origin and trusted reverse
   proxy, and keep its backend private. Verify health and persistent volumes before pairing.
3. Issue `crate-digger owner setup-code` at the container terminal, then claim the owner through
   that HTTPS origin. Follow [owner setup and recovery](owner-login.md); never put the setup
   code in Actions logs. Verify login before enabling automated deployment polling.
4. Download the matching host, install/start it on the Mac and pair through the owner session.
   Verify snapshot access, rehearse migration and back up before switching ownership. Fixture
   and bundle checks do not establish physical rekordbox or launchd acceptance.

For server rollback, pause Portainer Git polling first, then deliberately redeploy the recorded
immutable digest with the same mounts. A newer automatic main promotion otherwise supersedes
manual rollback. Do not push a historical commit merely to bypass stale-main guards.
If a migration prevents downgrade, restore the corresponding offline database/config/key backup
as a unit; retain the newer backup separately. Restore the previous native executable/archive
while preserving external identity and configuration, subject to snapshot protocol compatibility.
Never blindly downgrade state or re-enrol to resolve a version mismatch.

## Acceptance still required

All task branches are merged into local `main`. Full `make verify` passed on 15 November 2026:
1,338 backend tests, 221 UI unit tests, all 832 browser cases and 25 host tests, plus static/security
checks. Earlier Linux bundled-lifecycle and disposable container replacement checks passed too;
a separate fixture-image smoke verified both owner-only installer downloads and their checksums.
Those fixture archives were not Mac executables and were removed.

The previous eight Firefox media failures were traced to the restricted runner: its audio decoder
utility process could not enter its sandbox, and it had no usable audio output. Linux tests now
start and clean up a private PulseAudio null sink; CI installs PulseAudio. The restricted local
run used explicit test-only sandbox overrides documented in [verification setup](verification.md#linux-browser-audio-and-restricted-workspaces).
CI keeps normal sandbox defaults and all browser cases remain blocking. No player behaviour,
assertions or test coverage was weakened to obtain the passing run.

Local checks do not establish GitHub Actions acceptance until an authorised push runs it. Native
macOS arm64/Intel packaging, bundled dependencies, unsigned Gatekeeper prompts, launchd installation,
real library access and owner-to-host setup require actual Actions/physical Mac acceptance.
No Mac was connected and no application push, image publication, release or deployment occurred.
The project overview and three owning Vault Plans were updated and published through the guarded
helper; their physical/deployment acceptance stays open. See [integrated acceptance](owner-login.md#integration-seams-and-acceptance-handoff)
and [native evidence](../collection_host/ACCEPTANCE.md) for the exact boundaries.

## Dependency compatibility

Camoufox and fpgen still require the unpatched `orjson` distribution. The root uv
project excludes it and installs `meteorjson[orjson]`, whose compatibility hook
redirects their imports to the patched implementation. Audits remain blocking.
This is a temporary bridge: replace it with updated upstream dependencies before
Meteorjson’s announced maintenance end on 31 May 2027. See the
[security disclosure](https://blog.trailofbits.com/2026/12/10/unpatched-critical-vulnerabilities-in-orjson/).
