#!/bin/bash
set -euo pipefail
agent="$HOME/Library/LaunchAgents/com.collection-host.agent.plist"
launchctl bootout "gui/$(id -u)" "$agent" 2>/dev/null || true
rm -f "$agent"
rm -rf "$HOME/Library/Application Support/CollectionHost/runtime" "$HOME/Library/Application Support/CollectionHost/runtime.previous"
echo 'Stopped and removed runtime. Protected state, credentials and identities retained. Delete CollectionHost/state explicitly to reset and require re-pairing. Source libraries untouched.'
