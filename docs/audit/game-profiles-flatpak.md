# Game Profiles Flatpak check

**Environment:** `flatpak-builder 1.4.12`, Flatpak 1.18.6, GNOME Platform/SDK 50,
an isolated user installation under `/tmp/atk-fp/home`, and the branch manifest
`packaging/flatpak/io.github.atkcontrol.AtkControl.yml` unchanged from 0.10.0.
No physical device was available or wanted; the runs used `--nodevice=all` and
`--demo`. The packaged source was the feature worktree at `b910c0c`.

## Build note

Both modules built successfully. The normal finish step then failed in the
local SDK's `appstreamcli compose` media worker:

```text
asc-mediaworker: The libvips library was built without JPEG-XL (libjxl) support.
E: filters-but-no-output
E: media-worker-error
```

This reproduces with the existing metadata screenshots removed, so it is an
environment/packaging-tool problem rather than a Game Profiles change. The
source manifest was not altered. To exercise the packaged runtime, the built
`build-dir` was finalised with `flatpak build-finish` using exactly the
manifest's finish arguments, exported to a temporary local repository and
installed as branch `game-profiles` in the isolated user installation. That
test commit has no AppStream metadata. It is not a production release build.
The existing `master` 0.10.0 installation was left untouched.

Installed test permissions (`permissions.txt`):

```text
[Context]
shared=ipc;
sockets=fallback-x11;wayland;
devices=all;

[Session Bus Policy]
org.kde.StatusNotifierWatcher=talk
io.github.atkcontrol.AtkControl.StatusNotifierItem.*=own
io.github.atkcontrol.AtkControl.StatusNotifierItem=own
org.freedesktop.Notifications=talk
```

There is **no** `org.freedesktop.portal.Desktop` talk-name, no added filesystem
permission and no extra device. The GameMode observer works through the
sandbox's existing portal access.

The build failure is recorded in
[build-appstream-failure.log](game-profiles-flatpak/build-appstream-failure.log).

## Results

- **Portal access and observer** — running the packaged `GameModeObserver`
  with `--nodevice=all` reported `connecting` and then `inactive` with portal
  version 4. `observer.txt`.
- **Full app startup, library and store** — the packaged `AtkApplication`
  created its profile service and session manager; `scan_installed_games()`
  returned `available=False` with the Flatpak manual-entry message; enabling
  automatic switching produced `observer inactive version 4 phase waiting`;
  adding a manual game and linking it saved successfully; the local store was
  writable. `app-session.txt`.
- **UI smoke** — `scripts/ui_smoke.py` imported the packaged code and passed
  its local names, manual-entry, link, manual-session, recovery-card and
  session smoke checks inside the sandbox. The test used a temporary mount for
  the smoke script only; no manifest permission was added. `ui-smoke.txt`.
- **Quit guard** — a manual demo session was started, `_quit()` opened the
  owned-session dialog, and the `restore` response restored and exited without
  a reported error. `quit-guard.txt`.

## Not covered

- No physical HID device and no real profile write. The profile switch paths
  used `DemoWorker` and its simulated state.
- The appstream media check is not valid in this container while libvips lacks
  JPEG-XL. It should be rerun on a release build host.
- The observer was verified read-only against the host's shared GameMode
  instance (inactive). No source-loss or active-session transition was induced
  inside this Flatpak installation; those are covered by the private-bus fake
  portal tests and the session manager tests.
- The test install intentionally lacks appstream data; it is not evidence of
  store appearance or release metadata.
