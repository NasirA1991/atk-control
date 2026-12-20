#!/usr/bin/env bash
# Build a self-contained Flatpak bundle.
#   ./packaging/flatpak/build.sh VERSION [OUTDIR]
# Requires flatpak and flatpak-builder with the GNOME 50 runtime/SDK installed.
set -euo pipefail

# appstreamcli loads libvips from the host. libvips uses VIPSHOME as its
# module prefix; an inherited value from an unrelated build environment can
# hide the host's JPEG-XL module and make the Flatpak finish step fail.
unset VIPSHOME

version="${1:?usage: build.sh <version> [output-dir]}"
version="${version#v}"
out="${2:-dist}"
root="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$root"
declared="$(sed -n 's/^VERSION = "\([^"]*\)"/\1/p' atk_control/config.py)"
if [ "$version" != "$declared" ]; then
    echo "build.sh: version $version does not match atk_control/config.py ($declared)" >&2
    exit 1
fi
mkdir -p "$out"

rm -rf flatpak-build flatpak-repo
flatpak-builder --force-clean --disable-rofiles-fuse \
    --repo=flatpak-repo flatpak-build \
    packaging/flatpak/io.github.atkcontrol.AtkControl.yml

flatpak build-bundle flatpak-repo \
    "$out/atk-control-${version}-x86_64.flatpak" \
    io.github.atkcontrol.AtkControl
echo "built $out/atk-control-${version}-x86_64.flatpak"
