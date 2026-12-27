# Release checklist

This guide is for maintainers publishing ATK Control. For an existing build, see [Installation](INSTALLATION.md).

## Before tagging

1. Choose the version `X.Y.Z` and replace that placeholder throughout the commands below.
2. Add a section at the top of [CHANGELOG.md](../CHANGELOG.md), directly below the title. The [release renderer](../scripts/release_notes.py) uses that section as the GitHub release body and fails if it is missing.
3. Add the new dated `<release>` entry **first** in the [AppStream release list](../data/metainfo/io.github.atkcontrol.AtkControl.metainfo.xml). Keep the previous version in the history. The bump script validates the XML and leaves it unchanged.
4. Run the bump and preview the release. Check that older entries still have their original versions.

The bump script refuses to run until that first AppStream entry already carries
the new version, so a missing entry cannot silently overwrite the previous
release's history.

```bash
scripts/bump-version.sh X.Y.Z
python3 scripts/check_versions.py --tag vX.Y.Z
python3 scripts/release_notes.py X.Y.Z
git diff
```

Use one bullet per change, state the model's support level and link detailed evidence in the [protocol reference](PROTOCOL.md). A release section looks like this.

```markdown
## X.Y.Z — YYYY-MM-DD

- Added experimental support for a new mouse variant.
- Fixed a receiver detection problem after wake.
```

## Check the candidate

- Run the [contributor checks](../CONTRIBUTING.md#code-changes), including GTK smoke tests for interface changes.
- Run `python3 scripts/device_list.py --check` and review the generated device list.
- Refresh the documentation screenshots with `python3 scripts/generate_screenshots.py` and `python3 scripts/generate_game_profile_dialogs.py` after any UI or version change and review both generated galleries. Both scripts capture the dark theme using isolated configuration and require an X11/Wayland display; Pillow is needed for the tray-style gallery.
- After refreshing the gallery, run `oxipng -o 6 docs/screenshots/*.png` to reduce download sizes losslessly. For a smaller result, follow with `oxipng -o 2 -z --zi 8 docs/screenshots/*.png`.
- Build the Flatpak bundle with `./packaging/flatpak/build.sh X.Y.Z dist`, or trigger the [Flatpak validation workflow](../.github/workflows/flatpak.yml) by dispatching it or adding the `flatpak` label to a pull request. The build script clears any inherited `VIPSHOME` so AppStream's libvips modules come from the host prefix; if the media worker still reports missing JPEG-XL support, use the CI validation path.
- Review model changes against [promotion criteria](TESTING.md#promotion-criteria) and check the [device list](devices.csv).
- Review the rendered release notes, including the installation and full changelog links.
- Commit the release changes and confirm the intended commit and passing CI before tagging.

## Publish and verify

Tag the reviewed commit as `vX.Y.Z` and push that tag when ready to publish. The [release workflow](../.github/workflows/release.yml) builds the source archive, AppImage and Flatpak, generates checksums, creates the GitHub release and runs the AUR publishing job.

Check the [published release](https://github.com/NasirA1991/atk-control/releases/latest) for the correct tag, notes, three assets and `SHA256SUMS`. Confirm the AUR job succeeded. If only the published text needs correction, use `gh release edit` and keep the changelog consistent.

[All guides](README.md) · [Installation](INSTALLATION.md)
