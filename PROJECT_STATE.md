# PiNT Live — project brief and checkpoint

## Brief

- **Purpose:** turn live, mixed-vendor switch data into accurate, shareable network documentation.
- **Current deliverable** is the stable v0.9.1 maintenance release on GitHub: a better opening size and a comparison table that fills the window.
- **Success** means the tested source is on main, the version tag identifies the release commit, all three native jobs pass, and the published downloads and checksums are verified.
- **Constraints** include manual installation, OS download protections, no execution of downloaded files and no changes to previous releases or stable branches.
- **Release complete.** Users on v0.8.0 or later can update from About. Users on v0.7.0 or earlier install v0.9.1 manually. Open findings for Codex are listed below.

## Open findings for Codex, 22 December 2026

Left by Claude after the v0.8.1 code review. Reece asked for these to be reviewed by Codex. None is approved for a change yet, so confirm each one, then agree the scope with Reece.

**Needs real, sanitised switch output first.** The parser behaviour is reproduced with synthetic input. What the switch really prints is not confirmed.

1. HP LAG members: forum output lists them as `B4-Trk1`. `parsers/hp_aruba.py` keeps that whole text as the port, so it matches neither the `Trk1` VLANs nor the member's MACs.
2. HP `show system`: if two columns share a line, the firmware field also takes `Base MAC Addr`. The model stays blank when there is no `Chassis` line.
3. HP `show interfaces brief`: a port with a blank Type is dropped, for example an empty SFP slot.
4. HP `show mac-address`: a VLAN column, if present, is ignored.
5. Ruckus model: community posts show `HW: Stackable ICX7150-...`, but `_parse_version` accepts only `HW: Ruckus` or `HW: ICX`. **Confirmed on real output, 22 December 2026:** the `Stackable` line leaves the model blank.
6. Ruckus LLDP: `Chassis ID (MAC address)` and `Port ID (MAC address)` are not mapped, so a neighbour without a system name has a blank ID. This label format is in the existing test fixture.
7. Ruckus LLDP: two neighbours under one `Local port` heading merge into one entry, and the first is lost.
8. Ruckus ports reporting `Disable` rather than `Disabled` count as Down. MACs learned on `lgN` match no port row. **Both confirmed on real output, 22 December 2026.** `ERR-DIS` ports count as Down too. Over a tenth of the MAC entries were on `lgN`, and results and exports leave them out.
9. Ruckus tagged ports with no configured untagged VLAN stay blank even when a PVID is reported. Check what FastIron means by the PVID on a tagged port.
10. Cisco ports with status `monitoring` or `suspended` are dropped, because `_INTF_RE` does not list those words.
11. Logins that need an enable secret are not supported. v0.8.1 reports the refused command but cannot elevate.

**Confirmed gaps in the code**

12. HP port names are never read, so HP descriptions are always blank. `_PORT_NAME_RE` is unused and does not match the `interface` block format.
13. Each MAC's VLAN is parsed for Cisco and Ruckus but not shown or exported. Cisco voice VLANs are not parsed. LLDP/CDP neighbours are exported but not shown in the app.
14. ARP import fails on an XLSX whose stored sheet dimension is wrong, reproduced with `A1`. Some non-Excel tools may write these. `ws.reset_dimensions()` is a likely fix. The DHCP XLSX import reads files the same way but was not tested.
15. `hdiutil create` failed once with `Resource busy` on the hosted Apple Silicon runner during this release. A short retry in `scripts/build_release.py` would avoid a manual rerun.

**Tidying and structure**

16. Move job creation from `ui/app.py` `_start_poll` into `core/` before starting the headless CLI or scheduled polling.
17. Move the three dialogs out of `ui/sidebar.py` (1,038 lines). Share the HP and Ruckus VLAN-to-port code. Consider renaming `ArpTable`, which also holds DHCP data.
18. Unused: `theme.font_small`, `theme.font_symbol`, `assets.load_image` (tests only), `RawSwitchData.error`, `field` in the Ruckus collector and the `supported` key in `vendors.py`. The HP `_normalise_mac` docstring describes the wrong format. `.DS_Store` is not in `.gitignore`.

**Added 22 December 2026, from real Ruckus output**

19. Ruckus switches without CDP support refuse `show cdp neighbors detail`, so v0.8.1 marks each of them ⚠ incomplete even when everything else was collected. On a site where no switch supports it, every switch is marked and the warning stops being useful.
20. **Fixed 22 December 2026, not released.** The results table had fixed column widths. See the results table widths checkpoint below.
21. DHCP imports have never been checked against a real Windows export (Address Leases or Reservations, **Export List**). Carried over from the v0.7.0 entry, now in the archive.

The most useful next step is one sanitised capture each from an HP switch with a LAG, a Cisco switch and a Ruckus stack.

## Checkpoint, results table widths, 22 December 2026

- Reece asked Claude to make the main results table fill wide windows too, then to commit it. A push, version change or release was not part of these requests.
- **Shared code**, in `ui/tree_table.py`: `_fill_width()` moved there from `CompareTable`, so both tables use it. Each table now lists its columns as `Column(label, narrowest, share, usual)`.
- **What gets spare width first** in the results table: names with their addresses, then Tagged VLANs and Description up to their v0.9.1 widths, then the switch model. The rest is shared. MACs get the most, because a trunk's VLAN list rarely fits at any width.
- The narrowest widths add up to 980 pixels instead of 1175. Names from every switch count, so the columns stay still while a search hides some.
- A column dragged by hand now stops the automatic widths in either table until the columns change: another comparison list, ARP or DHCP files, or different display scaling. The comparison table used to reset it when the window was resized.
- Each name is measured once per text size. Without that, 500 switches took about 106 ms on Windows for every step of a resize.
- Checked:
  - 215 tests pass on macOS ARM64 and on Windows 11 (125% scaling). They fail for each of 16 faults added on purpose.
  - The comparison table's widths match v0.9.1 at four window sizes on Tk 9.0.3 and two on Tk 8.6.16.
  - The app itself on both Tk versions and on Windows: searching, filtering, dragging a column with the mouse, ARP data, scaling up to 200% and sideways scrolling.
  - On four real Ruckus polls collected earlier, v0.9.1 cut off every switch heading at every width. At the opening size and wider, all of them now fit and no space is left empty. A 1512-pixel window cuts off one in each poll, a 1448-pixel window 7 to 10, and at 1376 or less all are still cut off.
- Trade-off: with names that long, the opening size shows about 126 pixels of Tagged VLANs instead of 200, 125 of MAC(s) instead of 160 and 140 of Description instead of 180.
- On a 1728-pixel Windows screen at 125%, the opening window still scrolls a little and cuts off long names. Maximised, they fit.
- Not tested: live switches, a packaged build, and Windows scaling other than 125%.
- Committed on the local branch `fix/results-table-widths`, from `b6ef71a`. Not pushed, merged or released, and the version is unchanged.
- **Next action:** Reece to decide whether to release this. The next action from v0.9.0 below still stands.

## Active checkpoint, v0.9.1 release, 22 December 2026

- Reece approved releasing v0.9.1 after Claude set out what that covers: merging `fix/wide-windows` into `main`, the tag, new Windows and Mac builds, and the website update.
- A maintenance release of the changes in the next checkpoint. Version, workflow default, build usage text, README and release notes agree on 0.9.1.
- Checked before the merge, from a clean export of `4e3ecad`: all 211 tests pass on macOS ARM64 and on Windows 11 (x64 Python 3.14 under emulation). Packaged builds made on both start, report 0.9.1 and open fully on screen.
- `main` was fast-forwarded to `4e3ecad` and pushed together with annotated tag `v0.9.1`. The branch `fix/wide-windows` is local only and holds nothing that is not on `main`.
- [Native run 51189488376](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/51189488376) passed first time on Windows x64, Apple Silicon and Intel Mac. Each build passed 211 tests and started the packaged app with the correct update target.
- Published at 22:51 UTC on 22 December 2026 as the Latest stable release. All six downloads match their sizes, SHA-256 files and GitHub digests. The EXE is x64. Both disk images pass integrity checks and hold version 0.9.1 for the right processor.
- The published files were opened on screen, not only started by their build jobs:
  - Apple Silicon app, which bundles Tk 8.6: 1570 × 820 on a 1728 × 1117 screen, with every results column showing.
  - Windows EXE at 125% scaling: 1318 × 680, fully on screen, twice in a row. v0.9.0 opened at 1041 × 525 there.
- The updater in v0.8.0, v0.8.1 and v0.9.0 offers v0.9.1 for all three packages. v0.9.0 downloaded and verified the Apple Silicon DMG.
- Evidence is in the ignored `dist/release/v0.9.1/`.
- [PiNetworkTools.com](https://pinetworktools.com/live) went live with v0.9.1 at 22:52 UTC, from website commit `325c061`. The Compare screenshot was retaken, with the same invented sample data, because the old one showed the empty strip this release removes.
- Not tested: live switches, and Windows scaling other than 125%. The Intel DMG was started only by its build job.
- **Next action:** none for this release. The next action from v0.9.0 below still stands.

## Checkpoint, comparison columns and opening size, 22 December 2026

- Reece asked Claude to fix the comparison table columns in wide windows, then to open the app wider so long switch names fit. Reece then asked for a commit. A push, version change or release was not part of these requests.
- **Columns**, in `ui/compare_view.py`: `CompareTable` works out its column widths again whenever the window, the display scaling or the list changes.
  - Switch names get the width they need first. The rest is shared between Before and After, MACs gone and New MACs, or Details. Description gets a smaller share, because the real ones fitted but only just.
  - Without spare width, the columns and sideways scrolling are as before. The results table is unchanged.
  - Tk's own `stretch` option was tested and not used. It cannot put names first, and by itself it squeezed Before and After to about 66 pixels in the smallest window instead of scrolling.
  - A column dragged by hand goes back to its set width when the window is resized. It already did when changing lists.
- **Opening size**, in `ui/scale_manager.py`: the app opens at 1570 × 820 where the screen has room, instead of 1240 × 820. Every results column then shows without scrolling, unless ARP or DHCP files add more.
  - **Bug found and fixed:** with Windows display scaling, the screen size was scaled twice, because Tk measures the screen before customtkinter makes the app DPI aware. The published v0.9.0 EXE opened at 1041 × 525 on a 125% screen with room for 1240 × 681. The app now asks Windows for the usable area.
  - Windows starts each new window further from the corner, so a wide one could open partly off the screen. The app now centres it in the usable area. macOS still chooses the position.
- Checked:
  - 211 tests pass on macOS ARM64 and on Windows 11 (x64 Python 3.14.8 under emulation, 125% scaling).
  - Comparison table, with invented polls: no empty space at 1240, 1512 and 1900 pixels wide on macOS, or maximised on Windows. v0.9.0 left 663 pixels empty at 1900. At 980 × 620 it still scrolls.
  - Opening size: four launches in a row on Windows were fully on screen at 1318 × 680, the most that screen allows. On macOS it opened at 1570 × 820, fully on a 1728 × 1117 screen.
  - The macOS checks used Tk 9.0.3 and Tk 8.6.16, taken from the published Mac app.
  - On real Ruckus polls collected earlier, v0.9.0 cut off most switch names at every width. All of them fit at the new opening size. A screen 1512 pixels wide opens the app at 1448, which cut off one name. A screen 1440 wide opens it at 1376, which cut off up to three. Very long VLAN and MAC lists are still clipped, and selecting a row shows them in full.
- Started from a background shell, Tk can place the Mac window mostly below the screen. The published app opened normally does not, so check positions that way.
- Not tested: Windows scaling other than 125%, which is covered by unit tests only.
- Committed on `fix/wide-windows` at `fdb7d5c`, and released in v0.9.1. See the checkpoint above.

## Active checkpoint, v0.9.0 release, 22 December 2026

- Reece asked Claude to push the feature branch, make Windows and macOS builds and update the website. Asked which version, Reece chose v0.9.0 stable, which covers the merge into `main`, the tag, the GitHub release and the website update.
- `feature/compare-polls` was pushed at `50b5942`. Version, workflow default, build usage text, README and release notes agree on 0.9.0.
- Checked on Windows 11 before the merge, using x64 Python 3.14.8 under emulation on the local ARM64 guest at 125% scaling:
  - All 209 tests pass, and they pass on macOS ARM64 too.
  - The app was driven through save, reopen and compare at 1240 × 820 and 980 × 620 with no callback errors.
  - The real Windows file dialogs opened and saved a poll. They added the `.json` extension and handled a path containing `£`.
  - The packaged x64 EXE built, passed its startup check and contains the new modules.
- A capture taller than the guest's screen showed a white strip. It was only the part off the screen, and it painted normally once moved into view.
- `main` was fast-forwarded to the branch. `main`, the branch and annotated tag `v0.9.0` were pushed together at `40475ae`.
- [Native run 51178062098](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/51178062098) passed first time on Windows x64, Apple Silicon and Intel Mac. Each build passed 209 tests and started the packaged app with the correct update target.
- Published at 21:53 UTC on 22 December 2026 as the Latest stable release. All six downloads match their sizes, SHA-256 files and GitHub digests. The EXE is x64. Both disk images pass integrity checks and hold version 0.9.0 for the right processor. The published Apple Silicon app passed its startup check on this Mac.
- The updater in v0.8.0 and v0.8.1 offers v0.9.0 for all three packages. v0.8.1 downloaded and verified the Apple Silicon DMG.
- Evidence is in the ignored `dist/release/v0.9.0/`.
- [PiNetworkTools.com](https://pinetworktools.com/live) went live with v0.9.0 at 21:55 UTC, from website commit `dc4298d`. It adds a Compare polls section and a screenshot made from invented sample data.
- Not tested: live switches. The published Windows EXE and Intel DMG were started only by their build jobs.
- **Next action:** compare two live polls around the next real cutover. Then agree with Reece which open findings to take on.

## Checkpoint, save and compare polls, 22 December 2026

- Reece asked Claude to add saving a poll, reopening it and showing what changed after a cutover. MAC-only differences go in a separate list, and a switch that failed to poll must show as unknown, not removed. A commit, push, version change or release was not part of the request.
- Built on `feature/compare-polls`, from `525c85d`, and released in v0.9.0. See the checkpoint above.
- New files: `saved_poll.py` (the file format), `compare.py` (matching and differences, without Tk), `ui/compare_view.py`, and `ui/tree_table.py`, which holds the table styling moved out of `ui/results_table.py`. Changed: `models.py` gains `Poll` and `UnpolledSwitch`, and `ui/app.py` gains the footer actions and remembers which switches were not polled.
- Decisions:
  - A saved poll is a versioned JSON file. It leaves out raw CLI output and never holds credentials. It records every switch that failed or was not reached, with the reason, and the app version that collected it.
  - Switches match by address and name together, then by a name unique in both polls, then by address. A cutover can change a management address, so address alone is not enough.
  - VLANs compare by ID. Speed and port state count only while the link stayed up. A blank detail counts only if the switch answered the command that supplies it.
  - A switch with no port names in common between the polls is Unknown, not a list of removed ports.
- Verified:
  - All 209 tests pass on macOS ARM64 with Python 3.14 (162 existing plus 47 new). On Python 3.12, 202 pass, including all the new ones. The other 7 need a Pillow build for 3.12, which was not installed.
  - Breaking 38 rules one at a time in private copies made the tests fail every time.
  - Private October 2026 exports with raw sheets were parsed again with the current parsers, saved, reopened and compared as three pairs. An independent count agreed on every pair, and the saved files held none of the configuration secrets. No client data is in this repository.
  - Exports made before v0.8.1 undercount VLAN changes on LAG members, because they left those VLANs blank.
  - The app was driven with anonymised copies at 1240 × 820 and 980 × 620 with no callback errors. The offline source startup check passed.
- Not tested: live switches, and HP or Cisco comparisons with real output.
- Suggested later, not agreed: export a comparison to Excel, open older Excel exports as polls, show where a MAC moved to, and search within a comparison.

## Active checkpoint, v0.8.1 release, 22 December 2026

- Reece asked Claude to push the fixes, publish v0.8.1, update the README and release notes, build a new EXE and DMGs, and leave remaining findings for Codex. Normal stable workflow.
- Local and GitHub main matched at `31e224c`, with no v0.8.1 tag or release. The release contains both parser and code review checkpoints below.
- Fixes and release preparation are separate commits. Version, workflow default, build usage text, README and release notes agree on 0.8.1.
- All 162 tests, dependency checks and source startup passed on a clean export. Pushed main and annotated tag `v0.8.1` together at `4e2f2d6`.
- [Native run 51028460045](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/51028460045) needed two attempts. On the first, Windows and Intel Mac passed, but `hdiutil create` returned `Resource busy` on the Apple Silicon runner after its tests, packaging and startup check had passed. Publication was skipped. Rerunning only that job from the same tag succeeded.
- All three native jobs passed 162 tests, packaging, architecture and frozen startup checks, reporting version 0.8.1, the correct update target and no errors.
- GitHub published [v0.8.1](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.8.1) as Latest on 22 December 2026, neither draft nor prerelease, with six assets.
- Downloaded every package. Sizes, SHA-256 files and GitHub digests match. The Windows file is an x64 PE and both DMGs passed `hdiutil verify`. The published Apple Silicon app passed signature and startup checks locally. The updater offered and downloaded v0.8.1 for a simulated v0.8.0 install on all three targets, and offered nothing for v0.8.1. Evidence is in ignored `dist/release/v0.8.1/`.
- `PiNT-Live-v0.8.1-Windows-x64.exe` SHA-256 `35c766607354731d0b419027bf0ff7a7741529d25abeb46383d83810e69edbaa`
- `PiNT-Live-v0.8.1-macOS-Apple-Silicon.dmg` SHA-256 `d060467cd158f8b018279a8928311ae7155ee4831fbf0f540d2842b9d8e63507`
- `PiNT-Live-v0.8.1-macOS-Intel.dmg` SHA-256 `f7500531e493619a04c14975e269d4e49170a177e4e539a947115744f71692a4`
- Not tested: live switches, interactive use on Windows, and the published Windows and Intel Mac apps outside the native runners. Builds remain unsigned by a publisher and not notarised.
- Website published with Reece's approval in site commit [`d6ba20c`](https://github.com/ReeceRRG12/PiNetworkTools.com/commit/d6ba20cc59d06ba4d62829e0987c30479bb2d9ec). All 25 live files matched the commit, and the Live filter, search, release links and download buttons worked on the live site.
- **Next action:** Codex reviews the open findings above. No release work remains.

## Checkpoint, code review fixes, 22 December 2026

- Reece asked Claude for a full code review, then to fix the confirmed bugs. Work was on local branch `fix/parser-data-loss`, on top of `e1cfafd`, and is included in v0.8.1.
- Fixed: refused commands reported as success, missing Ruckus PVIDs, Cisco port-channel and 2.5G/5G trunk VLANs, truncated Cisco descriptions, blank default Cisco trunks, HP 2.5G speed, the Excel polled time, MAC lists cut at the Excel cell limit, no retry for timeouts while connecting, misaligned columns after an import during a retry, and the message queue stopping after a handler error. Details are under Unreleased in `RELEASE_NOTES.md`.
- Decisions: a refused command keeps the switch's other data and adds a warning, because some FastIron releases lack the CDP command. The Ruckus PVID is used only for untagged ports with no configured VLAN. Cisco trunk defaults are assumed only when that interface's configuration was collected and readable.
- One existing Ruckus test expected a blank VLAN for an unlisted port with PVID 1. It now expects VLAN 1.
- All 162 tests passed (146 existing plus 16 new) on macOS ARM64 with Python 3.14. The new tests failed against `e1cfafd`, except the check that a tagged Ruckus PVID is ignored, which guards the new behaviour. The offline source startup check passed with no callback errors. Fixtures are synthetic and no live switches were contacted.
- The 3 October 2026 log entries moved word for word to `PROJECT_STATE_ARCHIVE.md` to keep this log under 30 KB.
- Not changed, needs real output: HP LAG members listed as `23-Trk1`, HP `show system` two-column firmware line, HP ports with a blank type, Ruckus `HW: Stackable` model line, Ruckus neighbours without a system name or sharing one port heading, and Cisco `monitoring` or `suspended` ports.
- Suggested later, not agreed: move job creation from `ui/app.py` into `core/` before the headless CLI, move the sidebar dialogs into their own file, and share the HP and Ruckus VLAN enrichment.

## Checkpoint, parser data-loss fixes, 22 December 2026

- Reece asked for four parser bugs found during a repository review to be fixed. Work is on local branch `fix/parser-data-loss`, from `31e224c`. No version change, push or release.
- Fixed HP/Aruba stacked port ranges, Cisco ports with full-width names, Ruckus quoted VLAN names and Ruckus LAG VLANs missing from member ports. Details are under Unreleased in `RELEASE_NOTES.md`.
- The Cisco name match is greedy so a port name containing a status word cannot be mistaken for the status. Ruckus VLAN entries still record only what the configuration lists; LAG members are resolved when interfaces are enriched.
- All 146 tests passed (137 existing plus 9 new) on macOS ARM64 with Python 3.14. The new tests failed before the fixes. A simulated three-vendor poll and export and the offline source startup check also passed.
- Fixtures are synthetic and no live switches were contacted. Real HP stack, Cisco and Ruckus LAG output remains to be checked.
- Handover: this work was done by Claude in `~/PiNT_Live`, not the checkout under Documents. Reece approved a local commit on `fix/parser-data-loss`. It has not been pushed or merged into `main`.
- **Next action:** check the fixes against real switch output, then ask Reece about merging, pushing and a release.

## Active checkpoint, v0.8.0 release, 18 December 2026

- Reece authorised committing, pushing, updating the notes and publishing v0.8.0 after the local implementation. Use the normal stable workflow for the agreed version.
- Local and GitHub main matched at `3eed0aa` before the release commit. GitHub showed v0.7.0 as Latest, with no v0.8.0 tag or release. The weekly allowance was 78% remaining at preflight.
- The release job requires all three native builds, frozen startup checks and a complete set of SHA-256 files. Keep automatic checks off by default. Existing v0.7.0 installations need one manual upgrade.
- All 137 tests and dependency checks passed on a clean export of the staged code. The application, package and workflow agree on 0.8.0. Release job dependencies and shell syntax passed preflight.
- The cloud-backed checkout interrupted the first local fast-forward. Checked the five partial files against the branch, restored those paths, retried successfully and verified all 63 tracked files in the worktree and commit archive against the staged source and final documentation edits.
- Pushed main and annotated tag `v0.8.0` together at `98ec39fde46e3ac2a1de6cc9564c4cb156da8fb6`. GitHub confirmed the draft title and stable classification. [Native run 50305317175](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/50305317175) started on all three targets. Weekly allowance at that point was 76% remaining.
- All three native jobs passed 137 tests each, packaging, architecture verification and frozen startup. Each startup report confirmed version 0.8.0, the correct updater target and no callback errors. The publication job verified all six assets and succeeded.
- GitHub published [v0.8.0](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.8.0) as Latest on 18 December 2026. The release is neither a draft nor a prerelease. Its title, notes and tagged commit match the prepared release.
- The updater found v0.8.0 when given an installed version of 0.7.0 and correctly returned no update for 0.8.0. Downloaded the three actual release packages through the updater without executing them. Each matched the published size, SHA-256 file and GitHub digest. Verified Windows x64 PE headers and both DMGs with `hdiutil verify`. Checksums, downloads, API responses and native job evidence are in ignored `dist/release/v0.8.0/`.
- `PiNT-Live-v0.8.0-Windows-x64.exe` SHA-256 `521a6e9104d327c416715f6e42b46d3a02021bcade6754f5b00ac7c51af529e5`
- `PiNT-Live-v0.8.0-macOS-Apple-Silicon.dmg` SHA-256 `00d898091078c9516cf41dd4fd4636b07382872bd2fb3da910da405320a836c8`
- `PiNT-Live-v0.8.0-macOS-Intel.dmg` SHA-256 `37be4cf53a5e064307297ae2c8e3ef32ac4c563cac2296fd7ac8af33ccf9ba1c`
- Builds remain unsigned by a publisher and are not Apple-notarised. The weekly allowance was 74% remaining after verification. No changes to previous releases or stable branches.

## Checkpoint, local application updates, 18 December 2026

- Local branch `codex/application-updates` starts at `3eed0aa`. Keep previous release evidence and the untracked Finder file intact.
- The public GitHub API confirms v0.7.0, three uploaded binaries and matching checksum files. Beta 4 and 5 both have `prerelease=false`, so require stable tags as well as both flags. PyInstaller builds native Windows x64 and separate Apple Silicon and Intel Mac packages.
- Apple Silicon verification uses an isolated Python 3.14 environment in `/private/tmp/pint-live-updates-20261218`. The repository environments have cloud-backed files. Weekly allowance started at 89% remaining.
- Reece confirmed v0.8.0 for the local app and package. Publication was deferred until separate approval.
- This iCloud-backed workspace adds Finder metadata to .app folders, so use byte-checked source copies under `/private/tmp/pint-live-build-20261218` for macOS builds. The local Windows 11 guest is ARM64 and runs the x64 Python interpreter under emulation.
- v0.8.0 passed 137 tests on both desktops. Mac and Windows Tk checks covered About at 980 × 620, progress at 480 × 400, opt-in persistence, silent offline checks, dismissal, cancellation, failed verification, retry and completion. On the Mac the updater downloaded all three real v0.7.0 assets for a simulated older install, verified the published sizes, digests and checksums, then discarded them without execution.
- The first Windows frozen test wrote a successful report but timed out on exit. A repeat reported ARM64 for the same x64 binary. Both the packager and updater now check the Windows interpreter ABI with `sysconfig.get_platform()` so an existing x64 process consistently uses x64 while native ARM64 remains unsupported. The corrected guest reported `ARM64`, `win-amd64` and `Windows-x64.exe` together. All 53 build inputs matched between the two build folders and the working tree.
- The Intel Mac toolchain was unavailable locally. The 19 updater tests requiring only the standard library passed with Intel Python 3.12 under Rosetta, which selected the Apple Silicon package. A full Intel package needs x86_64 static OpenSSL and Rust for cryptography. Keep the existing cryptography version and normal Intel release job.
- The final Apple Silicon frozen app passed startup and About, version and platform checks, deep ad hoc signature verification and DMG verification. Local SHA-256 is `343c4804622cd398ee8013145049498a4c9fcdfaebd0d6c057b9a388502c4d6c`. The existing release gates remain in place. The final Windows x64 build passed the PE check, frozen startup, About controls and normal exit within the original 90-second limit. SHA-256 is `57289fb4f3801110e5845a7b0db754b875b57c6c4f6a6fe552150a1ec07ba6e5`. Both copied packages passed checksum verification and a simulated v0.7.0 to v0.8.0 download using the actual new package bytes and checksum files.
- Test packages are separate from published downloads in ignored `dist/local-updates/v0.8.0/`. Reports and Mac view snapshots are under ignored `build/qa-updates/`. Weekly allowance was 80% remaining at the final verification stage. No version tag, push, release or dependency change.
