#!/usr/bin/env bash
# Update every versioned file from one version argument.
set -euo pipefail
version="${1:?usage: bump-version.sh X.Y.Z}"
if ! printf '%s\n' "$version" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'; then
    echo "bump-version.sh: expected MAJOR.MINOR.PATCH, got '$version'" >&2
    exit 1
fi
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

metainfo="data/metainfo/io.github.atkcontrol.AtkControl.metainfo.xml"
first="$(sed -n 's/.*<release version="\([^"]*\)".*/\1/p' "$metainfo" | head -n 1)"
if [ "$first" != "$version" ]; then
    echo "bump-version.sh: add the new AppStream release entry for $version first; the first entry is ${first:-missing}." >&2
    exit 1
fi

sed -i -E "s/^VERSION = \"[^\"]+\"/VERSION = \"${version}\"/" atk_control/config.py
sed -i -E "s/^version = \"[^\"]+\"/version = \"${version}\"/" pyproject.toml
sed -i -E "s/^pkgver=.*/pkgver=${version}/" PKGBUILD
sed -i -E "0,/pkgver=0\.[0-9]+\.[0-9]+/s//pkgver=${version}/" packaging/aur/atk-control-git/PKGBUILD.in
sed -i -E "0,/<release version=\"[^\"]+\"/s//<release version=\"${version}\"/" \
    "$metainfo"
# The documentation names downloads with the atk-control-X.Y.Z placeholder,
# so a release bump does not need to edit it.
echo "Bumped to ${version}. Commit the release changes."
