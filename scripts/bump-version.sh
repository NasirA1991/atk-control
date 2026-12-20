#!/usr/bin/env bash
# Update every versioned file from one version argument.
set -euo pipefail
version="${1:?usage: bump-version.sh X.Y.Z}"
if [[ ! $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "bump-version.sh: expected MAJOR.MINOR.PATCH, got '$version'" >&2
    exit 1
fi
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

metainfo="data/metainfo/io.github.atkcontrol.AtkControl.metainfo.xml"
current="$(sed -n 's/^VERSION = "\([^"]*\)"/\1/p' atk_control/config.py)"
python3 - "$metainfo" "$version" "$current" <<'CHECK'
import sys
import xml.etree.ElementTree as ET

path, target, current = sys.argv[1:]
versions = [item.get("version") for item in ET.parse(path).findall("./releases/release")]
if not versions or versions[0] != target:
    sys.exit(f"bump-version.sh: add the new AppStream release entry for {target} first")
if target in versions[1:]:
    sys.exit(f"bump-version.sh: duplicate AppStream entry for {target}")
if current != target and current not in versions[1:]:
    sys.exit(f"bump-version.sh: preserve the previous AppStream entry for {current}")
CHECK

sed -i -E "s/^VERSION = \"[^\"]+\"/VERSION = \"${version}\"/" atk_control/config.py
sed -i -E "s/^version = \"[^\"]+\"/version = \"${version}\"/" pyproject.toml
sed -i -E "s/^pkgver=.*/pkgver=${version}/" PKGBUILD
sed -i -E "s/^pkgver=.*/pkgver=${version}/" packaging/aur/atk-control-git/PKGBUILD.in
# The documentation names downloads with the atk-control-X.Y.Z placeholder,
# so a release bump does not need to edit it.
echo "Bumped to ${version}. Commit the release changes."
