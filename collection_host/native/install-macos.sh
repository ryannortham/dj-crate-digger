#!/bin/bash
set -euo pipefail
# Run as the DJ user, never sudo. Input is the unpacked PyInstaller directory.
[[ $(id -u) != 0 ]] || { echo 'Run as the DJ user'; exit 1; }
source_bundle=${1:?Supply collection-host bundle directory}
base="$HOME/Library/Application Support/CollectionHost"
agent="$HOME/Library/LaunchAgents/com.collection-host.agent.plist"
mkdir -p "$base" "$HOME/Library/LaunchAgents"
chmod 700 "$base"
launchctl bootout "gui/$(id -u)" "$agent" 2>/dev/null || true
rm -rf "$base/runtime.next"
mkdir "$base/runtime.next"
cp -R "$source_bundle/." "$base/runtime.next/"
rm -rf "$base/runtime.previous"
if [[ -d "$base/runtime" ]]; then mv "$base/runtime" "$base/runtime.previous"; fi
mv "$base/runtime.next" "$base/runtime"
"$base/runtime/collection-host" init
# plutil avoids interpolating user paths into XML.
rm -f "$agent"
/usr/bin/plutil -create xml1 "$agent"
/usr/bin/plutil -insert Label -string com.collection-host.agent "$agent"
/usr/bin/plutil -insert ProgramArguments -array "$agent"
/usr/bin/plutil -insert ProgramArguments.0 -string "$base/runtime/collection-host" "$agent"
/usr/bin/plutil -insert ProgramArguments.1 -string serve "$agent"
/usr/bin/plutil -insert RunAtLoad -bool true "$agent"
/usr/bin/plutil -insert KeepAlive -bool true "$agent"
chmod 600 "$agent"
if [[ -n ${2:-} ]]; then "$base/runtime/collection-host" pair --pairing-file "$2"; fi
launchctl bootstrap "gui/$(id -u)" "$agent"
echo 'Installed per-user LaunchAgent; state and TLS identity preserved.'
