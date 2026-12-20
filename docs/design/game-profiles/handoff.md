# DeepSeek review and implementation brief

Finish and publish the performance audit separately first. Fetch origin and
inspect main, the completed audit and feature/game-profiles-design. Record
the exact revisions. Start a separate feature/game-profiles implementation
branch from the latest reviewed application code. Keep unmerged audit changes
isolated and preserve unrelated work. Do not merge or release.

1. Independently review the [prototype](README.md), [plan](implementation.md),
   [detection](detection.md), [launcher research](library.md) and [experiments](lab.md)
   against current code and upstream evidence. Run the demo and design tests.
   Report prioritized findings with file references and correct mistakes.
   Recheck assumptions including four slots, device identity, scope of settings,
   title versus launcher lifetime and what Flatpak can actually observe.
   Treat mock data and screenshots as design examples only.
2. Implement local profile names first. Follow the named slot contract in
   the plan. Retain all existing controls and numeric hardware identifiers.
   Prove that editing names cannot switch profiles, write hardware or break
   game links. Ship this independently of detection.
3. Add the dedicated Game Profiles page with one Beta badge. Reuse the
   existing capability resolver and settings editors. Build local many-to-one
   game assignments, search, icons with initials fallback, manual addition,
   unlinking, preview and a clear manual end action. Keep unverified fields
   out of predicted changes. No bulk settings replay.
4. Implement opt-in event-driven detection in simulation first. No launch
   options, required GameMode, broad Flatpak permissions, process polling
   or network artwork. Cover native and Proton Steam first. Evaluate the
   other launchers and emulators in the guide individually. Distinguish
   library discovery from live title and exit evidence. Keep weak matches
   manual. Document tested combinations and limitations.
5. Implement and test the guarded switch and restore lifecycle with fakes.
   Reuse worker serialization, identity guards and readback. Exercise
   overlapping games, manual override, reconnects, stale events, crashes and
   failed restoration. Default off. Keep unverified automation disabled.
   Ask Nasir before any physical mouse change, including switching profiles.
6. Commit in reviewable stages and push the implementation branch. Run full
   regression, GTK, tray, docs and applicable Flatpak checks. Compare idle
   CPU, memory, wakeups and HID traffic with the audit baseline, especially
   when disabled. Publish screenshots, test commands/results, limitations,
   remaining approval gates and a concise manual test plan. Never claim
   hardware or launcher support on simulation evidence alone.
