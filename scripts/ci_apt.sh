#!/usr/bin/env bash
# Only for disposable ubuntu-24.04 Actions runners. Playwright's --with-deps
# launches its own sudo apt-get, so it must see the same settings.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${CI_RUNNER_ENVIRONMENT:-} == github-hosted ]] || {
    echo "This setup requires a GitHub-hosted runner." >&2
    exit 1
}

# Keep Ubuntu's own mirror and signing policy. Unrelated vendor feeds on
# the runner image must not block installing audio, browser or image tools.
sources=/etc/apt/sources.list.d/ubuntu.sources
sudo test -s "$sources"
sudo tee /etc/apt/apt.conf.d/99crate-digger-ci >/dev/null <<CONF
Dir::Etc::sourcelist "$sources";
Dir::Etc::sourceparts "";
Acquire::Retries "3";
APT::Update::Error-Mode "any";
CONF

if [[ ${1:-} == --configure-only ]]; then
    exit 0
fi

sudo apt-get update
sudo apt-get install -y --no-install-recommends "$@"
