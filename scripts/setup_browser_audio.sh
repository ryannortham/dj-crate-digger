#!/usr/bin/env bash
# Prepare the test-only PulseAudio runtime on Debian-family Linux without sudo.
set -euo pipefail

if [[ $(uname -s) != Linux ]] || command -v pulseaudio >/dev/null; then
    exit 0
fi
local_dir="$(cd "$(dirname "$0")/.." && pwd)/.local"
runtime="$local_dir/browser-audio"
mkdir -p "$local_dir"
exec 9>"$local_dir/browser-audio.lock"
flock 9
if [[ -x "$runtime/bin/pulseaudio" ]]; then
    exit 0
fi
for tool in apt-get dpkg-deb; do
    if ! command -v "$tool" >/dev/null; then
        echo "Install pulseaudio with this Linux distribution's package manager." >&2
        exit 1
    fi
done
stage=$(mktemp -d "$local_dir/browser-audio.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
mkdir -p "$stage"/{archives/partial,lists/partial,root/bin}
cat > "$stage/apt.conf" <<'APTCONF'
#clear APT::Update::Post-Invoke;
#clear APT::Update::Post-Invoke-Success;
APTCONF
apt_options=(-c "$stage/apt.conf" -o Debug::NoLocking=1 -o "Dir::State::lists=$stage/lists" -o "Dir::Cache=$stage" -o "Dir::Cache::archives=$stage/archives")
# Read the host's configured repositories, signing keys and installed-package status.
apt-get "${apt_options[@]}" -o APT::Update::Error-Mode=any update
apt-get "${apt_options[@]}" --download-only --no-install-recommends -y install pulseaudio
for package in "$stage"/archives/*.deb; do
    dpkg-deb -x "$package" "$stage/root"
done
cat > "$stage/root/bin/pulseaudio" <<'WRAPPER'
#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
modules=("$root"/usr/lib/pulse-*/modules)
core=("$root"/usr/lib/*/pulseaudio/libpulsecore-*.so)
lib="$(dirname "$(dirname "${core[0]}")")"
export LD_LIBRARY_PATH="$lib:$lib/pulseaudio:$root/lib/${lib##*/}:${modules[0]}${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "$root/usr/bin/pulseaudio" --dl-search-path="${modules[0]}" "$@"
WRAPPER
chmod +x "$stage/root/bin/pulseaudio"
"$stage/root/bin/pulseaudio" --version
mv -T "$stage/root" "$runtime"
