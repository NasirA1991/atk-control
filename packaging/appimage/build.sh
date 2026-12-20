#!/usr/bin/env bash
# Build a lean AppImage.  The host provides GTK4/PyGObject.
#   ./packaging/appimage/build.sh VERSION [OUTDIR]
set -euo pipefail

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

# Use a private workspace for the downloaded executables and package tree.
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
appdir="$work/AppDir"
mkdir -p "$appdir"/usr/share/atk-control
cp -r atk_control data "$appdir"/usr/share/atk-control/
find "$appdir"/usr/share/atk-control -name '__pycache__' -type d -prune -exec rm -rf {} +
install -Dm755 packaging/appimage/AppRun "$appdir"/AppRun
install -Dm644 packaging/appimage/launcher.py "$appdir"/usr/share/atk-control/launcher.py
install -Dm644 packaging/appimage/cli.py "$appdir"/usr/share/atk-control/cli.py
install -Dm755 packaging/appimage/atkctl "$appdir"/usr/bin/atkctl
install -Dm644 data/icons/atk-control.png "$appdir"/atk-control.png
install -Dm644 data/icons/atk-control.png "$appdir"/io.github.atkcontrol.AtkControl.png
install -Dm644 data/icons/hicolor/scalable/apps/atk-control.svg "$appdir"/atk-control.svg
install -Dm644 data/icons/hicolor/scalable/apps/atk-control.svg "$appdir"/io.github.atkcontrol.AtkControl.svg
install -Dm644 data/applications/io.github.atkcontrol.AtkControl.desktop \
    "$appdir"/io.github.atkcontrol.AtkControl.desktop
install -Dm644 data/applications/io.github.atkcontrol.AtkControl.desktop \
    "$appdir"/usr/share/applications/io.github.atkcontrol.AtkControl.desktop
install -Dm644 data/metainfo/io.github.atkcontrol.AtkControl.metainfo.xml \
    "$appdir"/usr/share/metainfo/io.github.atkcontrol.AtkControl.appdata.xml
install -Dm644 LICENSE "$appdir"/usr/share/licenses/atk-control/LICENSE
chmod -R a+rX "$appdir"

tool="${APPIMAGETOOL:-$work/appimagetool-1.9.1-x86_64.AppImage}"
if [[ -z "${APPIMAGETOOL:-}" ]]; then
    tool_version="1.9.1"
    sha256="ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0"
    curl -fsSL --retry 2 "https://github.com/AppImage/appimagetool/releases/download/${tool_version}/appimagetool-x86_64.AppImage" -o "$tool"
    printf '%s  %s\n' "$sha256" "$tool" | sha256sum -c -
    chmod +x "$tool"
fi

runtime="${APPIMAGE_RUNTIME_FILE:-$work/appimage-runtime-20251108-x86_64}"
if [[ -z "${APPIMAGE_RUNTIME_FILE:-}" ]]; then
    runtime_sha256="2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d"
    curl -fsSL --retry 2 \
        "https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64" \
        -o "$runtime"
    printf '%s  %s\n' "$runtime_sha256" "$runtime" | sha256sum -c -
fi

ARCH=x86_64 "$tool" --appimage-extract-and-run \
    --runtime-file "$runtime" "$appdir" \
    "$out/atk-control-${version}-x86_64.AppImage"
echo "built $out/atk-control-${version}-x86_64.AppImage"
