#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
exec ./runtime/collection-host macos-uninstall
