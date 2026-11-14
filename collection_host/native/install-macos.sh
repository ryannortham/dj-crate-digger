#!/bin/bash
set -euo pipefail
bundle=${1:?Supply unpacked runtime directory}
shift
if [[ -n ${1:-} ]]; then
  exec "$bundle/collection-host" macos-install --bundle "$bundle" --pairing-file "$1"
fi
exec "$bundle/collection-host" macos-install --bundle "$bundle"
