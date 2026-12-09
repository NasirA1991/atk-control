# Releasing ATK Control

The GitHub release body is generated from the matching `## X.Y.Z — date`
section in `CHANGELOG.md` by `scripts/release_notes.py`. That text appears above
the download assets, so write it for people choosing a build, not as a commit
log. The release workflow also appends links to the full changelog and the
installation section.

## Before tagging

1. Add a new section at the top of `CHANGELOG.md`:

   ```markdown
   ## X.Y.Z — YYYY-MM-DD

   One or two sentences on the reason for the release.

   - user-facing change
   - another user-facing change
   ```

   Keep the summary to one or two sentences and the list to three to six
   bullets. Put protocol detail in [PROTOCOL.md](PROTOCOL.md) and link the
   relevant issue or pull request instead of repeating it here.
2. Add the matching `<release version="X.Y.Z" date="...">` entry at the top of
   the `<releases>` block in
   `data/metainfo/io.github.atkcontrol.AtkControl.metainfo.xml`, then bump the
   other version sources. `scripts/bump-version.sh X.Y.Z` updates the first
   metainfo entry, so add the new entry before running it.
3. Preview the release body:

   ```bash
   python3 scripts/release_notes.py X.Y.Z
   ```
4. Run the checks from [CONTRIBUTING.md](../CONTRIBUTING.md#code-changes):
   tests, Ruff, mypy, `scripts/check_docs.py` and `scripts/check_versions.py`.
5. Commit, tag `vX.Y.Z`, and push the tag. The release workflow builds the
   source tarball, AppImage and Flatpak, creates the GitHub release from the
   changelog section, and publishes the AUR package.
6. Check the published release: the summary should be visible above the
   assets, with the changelog and install links below it. If it needs a
   correction, edit the release body with `gh release edit`.

The renderer fails if the tag has no matching changelog section, so a release
cannot be published without a user-facing summary.
