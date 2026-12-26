# PiNT Live — project brief and checkpoint

## Brief

- **Purpose:** turn live, mixed-vendor switch data into accurate, shareable network documentation.
- **Current deliverable** is v1.0.1 with the seven fixes from the 26 December review and regression coverage for each.
- **Local verification** requires the original failures to be reproduced and the full suite to pass. For release, verify the tag, all three native builds, published downloads, checksums and website.
- **Constraints** include manual installation, OS download protections, no execution of downloaded updates and no changes to previous releases or stable branches. Keep macOS 12 and Windows 10 version 1809 as minimums.
- **Released.** GitHub and PiNetworkTools.com show v1.0.1 stable. macOS 11 users stay on v0.9.4.

## Active checkpoint, 26 December 2026, Codex, v1.0.1 stable release

- Reece approved the commit, push, trials, stable release and site update. [Trial run 51926158129](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/51926158129) built `codex/live-1.0.1` at `59e4db5` without publishing. All 355 tests and the packaged GUI check passed on each platform.
- Checked three trial hashes, x64 EXE, both DMGs and Mac architectures. The Apple Silicon trial opened a normal window and rendered all four pages in both themes. The x64 EXE rendered them in a non-interactive Windows 11 ARM VM. Qt reported a DPI warning there. Intel launch was verified in CI only.
- Pushed main and tag `v1.0.1` at `59e4db5`. [Release run 51927419887](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/51927419887) repeated all tests and GUI checks on all three platforms. [Latest stable](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v1.0.1) since 09:30 UTC.
- Six public files matched GitHub sizes and hashes. Verified all checksums, architectures, DMGs, Mac signatures and Apple Silicon launch. All updaters from v0.8.0 to v1.0.0 selected the right files. The v1.0.0 updater verified its Mac download. v1.0.1 reported up to date.
- [Website 2d9f6ba](https://github.com/ReeceRRG12/PiNetworkTools.com/commit/2d9f6ba) deployed at 09:33 UTC. All 26 live files matched. Chrome verified upgrades, downloads, 79 searches, seven filters and 85 links at two widths. All 76 earlier notes are intact.
- Main has only this checkpoint after the tag. Two pre-existing Finder files remain untracked. No release steps remain. Next, check live switches and a real Windows DHCP export when approved. macOS 12 to 14 and a physical Windows desktop remain untested.

## Before publication, 26 December 2026, Codex, v1.0.1 local fixes

- Reece requested all seven fixes and regression tests. Started from matching main and origin/main at `6e3996e`. Branch `codex/live-1.0.1` holds local, uncommitted work. No commit, push, tag, publication or website change.
- Cisco comparisons ignore unfinished trunk blocks, even if a partial number looks valid. Access VLANs and completed blocks are still compared. For a v0.9.4 or v1.0.0 poll with an incomplete configuration warning, the file cannot identify the affected trunk, so Compare skips that switch’s trunk VLANs. No saved files are changed. A refused HP configuration no longer implies missing trunk membership.
- Cisco monitoring and suspended ports remain visible with their own state. The link categories are Up and Down respectively. Ruckus LLDP keeps neighbours separate and uses typed IDs as fallbacks. Excel shares the Results link classification. ARP and DHCP stream the actual XLSX rows and columns. Changed retry failures invalidate a saved poll and prompt on close, including mid-retry or during an earlier export. This covers older findings 6, 7, the remaining part of 8, 10 and 14.
- **Verified** on Apple Silicon with Python 3.14.4 and Qt 6.11.3 offscreen. All 355 tests passed. The 16 additions were also run against an isolated export of tag `v1.0.0`. Fifteen reproduced defects and one confirmed unchanged or unreached retries keep their saved state. Dependency, version, Python syntax, build shell and diff checks passed.
- **Uncommitted files** include the brief and notes (`PROJECT_STATE.md`, `README.md`, `RELEASE_NOTES.md`), app and build versions (`pint_live/__init__.py`, `pyproject.toml`, `build.sh`, `build.bat`, `scripts/build_release.py`, `.github/workflows/desktop-release.yml`), the ARP, DHCP, comparison, workspace, Excel, Cisco, Ruckus and window modules, and tests for Cisco, comparison, DHCP/ARP, Excel, polling, Ruckus and workspace. Two pre-existing untracked Finder files remain untouched.
- **Outstanding** are native v1.0.1 packages and field checks with live switches and real Windows DHCP data. The suggested ICX check of `show fdp neighbors detail` remains unapproved.
- **Release authorised on 26 December.** Reece approved the commit, push, trial builds, stable release and site update. Preflight found no v1.0.1 release or tag and all 355 tests passed again. See the release checkpoint above.

## Active checkpoint, v1.0.0 with a new interface, 24 December 2026

- Reece asked Claude for a 1.0 release with a big interface overhaul, to look like a real professional product. Reece chose to rebuild the interface in Qt (PySide6), and to fix findings 19 and 1 in the same release. Polling, exports and saved polls keep working as they did.
- **Status:** released. Reece approved the commit, the trial builds, publishing and the website update together on 24 December 2026. Version, workflow default, build usage text, README, screenshots and release notes agree on 1.0.0.
- **Where things are now:**
  - `core/workspace.py` holds the switch list, the logins, the results and the jobs for a poll, with no interface code. A headless CLI can use it as it is (finding 16).
  - `port_rows.py` joins each port to its MACs, addresses, LAG and neighbours, and does the searching.
  - `ui/app.py` is the window. Each page has a file: `switches_page.py`, `results_page.py`, `compare_page.py` and `settings_page.py`. They share `widgets.py`, `table.py`, `dialogs.py`, `icons.py`, `theme.py` and `wording.py`.
  - The old Tk files, customtkinter and Pillow are gone. The logo artwork is now `docs/logo.png`.
- **Threads:** poll, export and update threads only send Qt signals. Only the main thread touches widgets or the workspace. Garbage is collected on the main thread only, and closing the window waits for an export to finish.
- **Unsaved results:** `Workspace.at_risk` is true while results are neither saved nor exported. Polling and closing then ask first. Opening a poll asks until the results are saved as a poll, as in v0.9.4. Closing during a poll asks once a switch has been read, and closing during an export waits for it, so that a failure is seen. `closeEvent` has to turn the event down and ask from a timer, because Qt destroys a window that is closed again while its `closeEvent` is still running.
- **Decision, PySide6 6.9.3 for release builds:** it is the newest version whose Mac files all run on macOS 12. From 6.10 some need macOS 13 or 15. The project's own `.venv` has 6.11.3, because Python 3.14 needs it. Release builds stay on Python 3.12.
- **19, Ruckus neighbours:** the collector now asks for `show fdp neighbors detail`, the FastIron command that lists CDP and FDP neighbours. The parser follows the layouts in the FastIron 08.0.30 and 08.0.60 references.
- **1 and 4, HP/Aruba:** trunk members keep their own port names and show the VLANs of their trunk. The trunk has a row with its MACs, and is listed as a LAG. Older saved polls get the same treatment when opened, so comparisons still match. A VLAN column in the MAC table is read.
- **Packages:** `PiNT_Live.spec` leaves out the parts of Qt the app does not use. `scripts/licences.py` gathers every bundled licence for **Settings → Licences**, and stops the build if one is missing. The downloads are 36.4 MB for Windows, 40.7 MB for Apple Silicon and 43.2 MB for Intel. The v0.9.4 ones are 34 to 36 MB.
- **Workflow:** a manual run can now build from a branch, to try the packages before tagging. It cannot publish.
- **Independent review:** a second Claude agent tested the new interface with scripts of its own. It found no crash, hang or leaked credentials, but 12 bugs. All are fixed and gone when its scripts are run again. Each fix has a test that fails on the code it reviewed. The main ones:
  - Results could be lost without a question.
  - Copying a value gave a shortened list.
  - Shift-click after a refresh chose the wrong switches.
  - An old outcome stayed beside a changed address.
  - Undo did not bring back **Retry**.
- **Its second look**, at those fixes and what it had left out, found 12 more. All are fixed in the same way. The main ones:
  - Closing during a poll, or carrying on after closing during an export, could still lose work without a question. Two of these came from the first fixes.
  - The MAC total counted every table entry. On the real polls that was about 18 times the number of different addresses. It now counts each address once, and a port lists each MAC once with its VLANs.
  - A search for “VLAN 20” found nothing. It now finds the ports in exactly that VLAN, including trunks that carry all of them. “LAG 6” works the same way.
- **Its third and last look**, at the second round only, found five smaller faults, all fixed with tests. The main one: after closing during an export, the window could still close while someone chose a file or answered a question. Any of those now keeps it open.
- Verified:
  - 339 tests pass on macOS ARM64, with Python 3.14 and Qt 6.11.3 and with the release versions, Python 3.12 and Qt 6.9.3. They also pass on Windows 11 (x64 Python 3.14 under emulation). The interface tests drive the real widgets. 12 of 12 faults added on purpose were caught.
  - All 102 real Ruckus switch results read exactly as in v0.9.4. They also go through every page of the new interface, saving, comparing and exporting without an error (counts only). Searching them for each VLAN and LAG finds the right ports, 146 of 146.
  - The real window on macOS and on Windows 11 at 125%, in both themes. Every page fits at 1000 x 560, with 226 switches in the list. Stopping, closing and quitting part-way through a poll all end cleanly. With unsaved results, real clicks on the close button ask once on both systems, and cancelling keeps them.
  - A packaged Mac app with a test script inside polled made-up switches over real SSH, then saved, exported with raw output, compared and reopened the results. The packaged apps on both systems pass their start check with no Qt messages. The tests, the real polls, the window on Windows, both packages and the self-driving app were run again on the final code. The other checks here were made before the last fixes.
  - Trial builds from the branch, [run 51615613835](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/51615613835): 339 tests passed on Windows x64, Apple Silicon and Intel, and each package passed its start check. The EXE and the Apple Silicon app were then opened on screen, and closed cleanly. The Intel app was only started by its build job.
- **Not tested:** live switches, real Windows DHCP exports, any Mac older than macOS 15 and Windows 10. A login to a real older switch would still confirm the SSH fixes in v0.9.3.
- Two builds at once on this Mac failed: they share PyInstaller's cache, and `hdiutil verify` found the image still in use. Each passed when run alone.
- Ideas, not agreed:
  - Netmiko waits its three quiet seconds twice for each Ruckus command, so a switch takes about 45 seconds, the same as in v0.9.4. Ending the wait at the prompt would be much quicker, once proven on a real switch.
  - Remember the size and position of the window.
- **Released:**
  - `main` was fast-forwarded to `fa5a6c5` and pushed together with annotated tag `v1.0.0`, at 15:39 UTC. The code is the same as in the trial builds. The branch `feature/qt-interface` is also on GitHub and holds nothing that is not on `main`.
  - [Native run 51616689730](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/51616689730) passed first time on Windows x64, Apple Silicon and Intel Mac. Each build passed 339 tests and started the packaged app with Qt 6.9.3, Paramiko 3.5.1 and the correct update target.
  - Published at 15:46 UTC on 24 December 2026 as the Latest stable release. All six downloads match their sizes, SHA-256 files and GitHub digests. The EXE is x64. Both disk images pass integrity checks and hold version 1.0.0 for the right processor.
  - The published Windows EXE was opened on screen at 125% scaling: 1696 x 883, fully on screen. Its pages opened and it closed cleanly. The published Apple Silicon app was also opened on screen and quit cleanly. The Intel app was started only by its build job.
  - The updater in v0.8.0, v0.8.1 and v0.9.0 to v0.9.4 offers v1.0.0 for all three packages. v0.9.4 downloaded and verified the Apple Silicon DMG.
  - [PiNetworkTools.com](https://pinetworktools.com/live) went live with v1.0.0 at 15:48 UTC, from website commit `1f0b9d3`. All 32 live files match that commit, and the new parts work in Chrome at 1280 and 390 px. The homepage's launch link still leads to PiNT Desktop 2.0.0. That is left for Reece to decide.
- GitHub warns that the workflow's actions target Node.js 20 and now run on Node.js 24. They work. Newer versions can go in with the next workflow change, tried with a branch build first.
- Evidence, the check scripts and the script that checks the published files are in the ignored `dist/release/v1.0.0/`.
- **Next action:** none for this release.

## Active checkpoint, v0.9.4 release, 24 December 2026

- Reece asked Claude to make a new release with the changes made so far. It holds the fixes in the next checkpoint and nothing else. Findings 19 and 1 are not in it.
- Version, workflow default, build usage text, README and release notes agree on 0.9.4.
- Checked from an export of the release files:
  - 257 tests pass on macOS ARM64 with Tk 9.0, and on Python 3.12 with Tk 8.6.16, the versions inside the published Mac app. They also pass on Windows 11 (x64 Python 3.14 under emulation).
  - On Tk 8.6, the setup dialogs fit, and closing or quitting part-way through an export leaves a complete workbook.
  - The build script packaged the Apple Silicon app and passed its start check.
- A poll saved by an earlier version, compared with a new one, shows the details it missed as changes. For example, every Cisco VLAN is listed as added. The release notes say so.
- `main` was fast-forwarded to `a56958e` and pushed together with annotated tag `v0.9.4`, at 01:48 UTC. The branch `fix/remaining-review-findings` is local only and holds nothing that is not on `main`.
- [Native run 51485749742](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/51485749742) passed first time on Windows x64, Apple Silicon and Intel Mac. Each build passed 257 tests and started the packaged app with Paramiko 3.5.1 and the correct update target.
- Published at 01:53 UTC on 24 December 2026 as the Latest stable release. All six downloads match their sizes, SHA-256 files and GitHub digests. The EXE is x64. Both disk images pass integrity checks and hold version 0.9.4 for the right processor.
- The published Windows EXE was opened on screen at 125% scaling: 1666 × 897, fully on screen, and it closed cleanly. The published Apple Silicon app passed its start check here but was not opened by hand. The Intel app was started only by its build job.
- The updater in v0.8.0, v0.8.1 and v0.9.0 to v0.9.3 offers v0.9.4 for all three packages. v0.9.3 downloaded and verified the Apple Silicon DMG.
- Not tested: live switches and a real Windows DHCP server.
- Evidence and the script that checks the published files are in the ignored `dist/release/v0.9.4/`.
- [PiNetworkTools.com](https://pinetworktools.com/live) went live with v0.9.4 at 01:58 UTC, from website commit `75d99c3`, after Reece approved it separately. It also corrects the DHCP advice on the Live page. All 24 live files match that commit, and the new parts work in Chrome at 1280 and 390 px.
- **Next action:** none for this release. Next work, once Reece agrees: findings 19 and 1, described in the next checkpoint.

## Checkpoint, remaining review findings, 24 December 2026

- With v0.9.3 live, Reece asked Claude to work on the other fixes for the next version. That covers findings 24 to 30 from the review below, and older finding 3, which is in the same code as 26. Reece approved the release separately, as described above.
- **24, Cisco MACs:** `parsers/cisco_ios.py` finds the MAC wherever it sits on the line, so all 11 public captures now give the right ports. For every vendor, `parsers/common.py` counts lines that hold a MAC but give no entry. The switch is then marked ⚠, with "had 2 entries that could not be read".
  - **Decision:** multicast and broadcast entries, the switch's own addresses and blocked ones are left out, because none is a device on a port. That includes the shared address of a multicast load-balancing cluster.
- **25, Ruckus output:** the collector reads on until the output ends with the prompt, through pauses of up to 30 seconds. After a longer silence the switch is retried once instead of being kept half read. If the learned prompt never appears, timing alone decides, as before. A Cisco or Ruckus configuration without its closing `end` is marked ⚠.
  - The prompt has to come last. On 50 of the 102 real polls, `show version` starts with prompts left over from logging in.
- **26 and 3, HP ports:** `10GigFD` reads as 10G full duplex, the `*` for a RADIUS override is removed, and empty transceiver slots are listed.
- **27, Cisco VLANs:** `show vlan brief` is a new command. It supplies names the configuration leaves out, and lists such as `vlan 20,30-40` are read. A comparison reports VLAN changes only if both commands worked in both polls.
- **28, Excel export:** an invented 26-switch site with 2,000 raw lines each takes 1.8 seconds of processor time instead of 28.6. The workbooks are identical apart from their timestamp. The export now runs in its own thread, because the same site still takes 8 to 9 seconds on the Windows test machine.
  - **Found while testing:** closing the app during an export left a hidden process running for over 45 seconds and a broken workbook. Python had collected garbage in the export thread, and deleting a Tk font there waits a second once the window has gone. `ui/app.py` now holds garbage collection until the export ends. Keep that if the export changes.
- **29, DHCP advice:** the README, the sidebar and the import error now point to Address Leases, or to PowerShell for a reservation list. The README adds that Reservations lists have been reported without MACs. That is still not checked on a server.
- **30:** a MAC can be searched for in any format. Only one setup dialog opens at a time. The Edit dialog says that blank fields use the shared login. ARP imports accept Cisco, Windows and Linux headings, and both imports read MACs that Excel stored as numbers. The unused `timeout=30` is gone. A saved poll with a damaged LAG ID is refused with the usual message.
- Verified:
  - 257 tests, 30 of them new, pass on macOS ARM64 and Windows 11 (x64 Python 3.14 under emulation). They fail for each of 42 faults added on purpose. The Ruckus Stop test was tightened after the Windows run and rerun on macOS only.
  - A made-up Ruckus switch on this Mac, polled through Netmiko, paused for five and six seconds. The old collector lost all 200 MACs and part of the configuration. The new one lost nothing, and takes the same time when there are no pauses.
  - All 102 real Ruckus polls give the same ports, MACs, VLANs, LAGs and neighbours as before, with no new warnings (counts only). The 6 HP interface captures now give every port.
  - The app on both systems: the dialogs fit, at 125% on Windows too, and the window never paused for more than 0.7 seconds during an export. Closing or quitting part-way ends with a complete workbook, in packaged builds made from this code on both systems as well.
- Not tested: live switches and a real Windows DHCP server.
- **Recommended next, not agreed:**
  - **19**, because all 102 real polls refuse the CDP command. Every one of those switches is marked ⚠, which hides the new warnings from 24 and 25.
  - **1**, because real HP output confirms it. Members of an HP trunk have no VLANs or MACs.
- Idea, not agreed: Ruckus commands still wait for three quiet seconds each, about 21 of the 27 seconds a small switch takes. The prompt could end that wait early, once this is proven on a real switch.
- The work was done on the local branch `fix/remaining-review-findings`, cut from `de2d68a`, and goes out in v0.9.4.
- **Next action:** Reece to agree whether 19 and 1 come next.

## Checkpoint, full code review, 23 December 2026

- Reece asked Claude for another complete code review, reporting errors and bugs only. No fix, commit, push or release was part of the request, and no application code was changed.
- Reviewed v0.9.2 at `5948743`: all application code, the build script, workflow and spec. 224 tests pass on macOS ARM64.
- Checked against four real Ruckus polls collected earlier (102 switch polls, counts only), 42 public captures from ntc-templates (13 HP, 24 Cisco, 5 Ruckus), a local SSH server limited to older algorithms, and fake local switches polled through the app's own code.

**New findings, most serious first.** 22 and 23 are fixed in v0.9.3. 24 to 30 are fixed in v0.9.4.

22. **Fixed in v0.9.3. Packaged builds from v0.7.0-beta.3 to v0.9.2 cannot use SSH with older switches.** `pyproject.toml` has no upper limits, so each build takes the newest Paramiko: 5.0.0 in betas 3 to 5, 5.1.0 from v0.7.0 on. Paramiko 5 removed the SHA-1 key exchanges and `ssh-rsa` (SHA-1) host keys. A local server offering only one of those is refused. Cisco's 2960-X guide for 15.2(6)E shows exactly those algorithms, and forum posts show the same for ProCurve. v0.6.1, the last build tested on hardware, came out while the newest Netmiko (4.7.0) still excluded Paramiko 5. Netmiko 4.8.0 allows it.
23. **Fixed in v0.9.3. SSH connection failures other than a wrong login all read as timeouts.** `core/session.py:43` replaces the cause, so a refused connection, an unknown host name and an algorithm mismatch all read "timed out, is the host reachable?".
24. **Cisco MACs are lost with no warning on 8 of 11 public captures.** `_MAC_RE` in `parsers/cisco_ios.py` knows one table layout. Others put the protocol or a Yes/No column where it expects the port, or list the MAC first. A check that every line holding a MAC was parsed would catch this for all vendors.
25. **Ruckus output can be cut short with no warning.** A pause of more than three seconds ends a timing-based read. On a fake switch it lost VLANs from the configuration and 7 of 12 MACs. None of the 102 real configurations was cut. Checking for the closing `end` would catch the configuration.
26. **HP 10G ports** print `10GigFD`, so speed is wrong and duplex blank. Ports marked `*` (overridden by RADIUS) keep the asterisk, so their VLANs and MACs do not match.
27. **Cisco VLAN names are blank in VTP server or client mode**, because the running configuration leaves VLANs out. Server is the usual default. Lists such as `vlan 20,30-40` are not read either. `show vlan brief` would supply both.
28. **Excel export freezes the window.** It runs on the Tk thread and `ws.max_row` rescans the sheet for every row. A 26-switch site takes about 8 seconds of processor time with raw output, 1 without. One switch with 6,000 raw lines takes about 9.
29. **The DHCP advice looks wrong.** The README and the in-app hint suggest Reservations > Export List, but a forum report says that file has no MAC addresses. Address Leases or `Get-DhcpServerv4Reservation` should work. Not checked on a server.
30. **Smaller:** MAC search only matches the switch's own format. Two quick clicks on Edit open two dialogs. The "Use shared when blank" hint never shows. ARP import rejects a `MAC-Address` header that DHCP import accepts, and skips MACs that Excel stored as numbers without saying so. `timeout=30` in `core/session.py` has no effect. A saved poll with a damaged LAG ID raises an unhandled error.

**What the review adds to the list below**

- **1, 2, 3, 4 and 10** are confirmed on public captures of real switches, **5** and **8** again on the real polls.
- **6:** 31 of 543 real neighbours have a blank name and 39 a blank remote port, although the switch gave an ID.
- **8 is worse than described:** these ports match neither the Down nor the Disabled filter.
- **9 is answered:** the PVID on a tagged Ruckus port is its untagged VLAN. Blank on 71 ports and 8 LAG rows. With the PVID used, all 34,608 MACs sit in a VLAN shown on their port. `tests/test_ruckus_parser.py:61` asserts the opposite.
- **11 is worse than described:** a Ruckus or HP login that lands at `>` fails the whole switch, with a message about passing `secret` to ConnectHandler.
- **14** affects the DHCP import too, and a partly wrong dimension silently drops rows.
- **19, cause found:** FastIron shows CDP neighbours with `show fdp neighbors detail`. The parser cannot read that layout yet, and `compare.py` names the old command.

- Not tested: live switches, Windows, a real Windows DHCP server.
- Reece chose 22 and 23 to fix first.

## Open findings for Codex, 22 December 2026

Left by Claude after the v0.8.1 code review. Reece asked for these to be reviewed by Codex. None is approved for a change yet, so confirm each one, then agree the scope with Reece.

**Needs real, sanitised switch output first.** The parser behaviour is reproduced with synthetic input. What the switch really prints is not confirmed.

1. **Fixed in v1.0.0.** HP LAG members: forum output lists them as `B4-Trk1`. `parsers/hp_aruba.py` keeps that whole text as the port, so it matches neither the `Trk1` VLANs nor the member's MACs.
2. HP `show system`: if two columns share a line, the firmware field also takes `Base MAC Addr`. The model stays blank when there is no `Chassis` line.
3. **Fixed in v0.9.4, with 26.** HP `show interfaces brief`: a port with a blank Type is dropped, for example an empty SFP slot.
4. **Fixed in v1.0.0.** HP `show mac-address`: a VLAN column, if present, is ignored.
5. Ruckus model: community posts show `HW: Stackable ICX7150-...`, but `_parse_version` accepts only `HW: Ruckus` or `HW: ICX`. **Confirmed on real output, 22 December 2026:** the `Stackable` line leaves the model blank.
6. Ruckus LLDP: `Chassis ID (MAC address)` and `Port ID (MAC address)` are not mapped, so a neighbour without a system name has a blank ID. This label format is in the existing test fixture.
7. Ruckus LLDP: two neighbours under one `Local port` heading merge into one entry, and the first is lost.
8. Ruckus ports reporting `Disable` rather than `Disabled` count as Down, and so do `ERR-DIS` ports. **Confirmed on real output, 22 December 2026.** The other half of this finding, MACs learned on `lgN` missing from results and exports, is **fixed in v0.9.2**. See the LAG checkpoint in the archive.
9. Ruckus tagged ports with no configured untagged VLAN stay blank even when a PVID is reported. Check what FastIron means by the PVID on a tagged port.
10. Cisco ports with status `monitoring` or `suspended` are dropped, because `_INTF_RE` does not list those words.
11. Logins that need an enable secret are not supported. v0.8.1 reports the refused command but cannot elevate.

**Confirmed gaps in the code**

12. HP port names are never read, so HP descriptions are always blank. `_PORT_NAME_RE` is unused and does not match the `interface` block format.
13. Each MAC's VLAN is shown in the app from v1.0.0, but not exported. Cisco voice VLANs are not parsed. Neighbours are shown in the app from v1.0.0.
14. ARP import fails on an XLSX whose stored sheet dimension is wrong, reproduced with `A1`. Some non-Excel tools may write these. `ws.reset_dimensions()` is a likely fix. The DHCP XLSX import reads files the same way but was not tested.
15. `hdiutil create` failed once with `Resource busy` on the hosted Apple Silicon runner during this release. A short retry in `scripts/build_release.py` would avoid a manual rerun.

**Tidying and structure**

16. **Done in v1.0.0.** Move job creation from `ui/app.py` `_start_poll` into `core/` before starting the headless CLI or scheduled polling.
17. Share the HP and Ruckus VLAN-to-port code. Consider renaming `ArpTable`, which also holds DHCP data.
18. Unused: `RawSwitchData.error`, `field` in the Ruckus collector and the `supported` key in `vendors.py`. The HP `_normalise_mac` docstring describes the wrong format. `.DS_Store` is not in `.gitignore`.

**Added 22 December 2026, from real Ruckus output**

19. **Fixed in v1.0.0.** Ruckus switches without CDP support refuse `show cdp neighbors detail`, so v0.8.1 marks each of them ⚠ incomplete even when everything else was collected. On a site where no switch supports it, every switch is marked and the warning stops being useful.
20. **Fixed in v0.9.2.** The results table had fixed column widths. See the results table widths checkpoint in the archive.
21. DHCP imports have never been checked against a real Windows export (Address Leases or Reservations, **Export List**). Carried over from the v0.7.0 entry, now in the archive.

The most useful next step is one sanitised capture each from an HP switch with a LAG, a Cisco switch and a Ruckus stack.

**Carried over from entries now in the archive**

- Compare two live polls around the next real cutover. HP and Cisco comparisons have not been tried with real output.
- Suggested but not agreed: export a comparison to Excel, open older Excel exports as polls, show where a MAC moved to, and search within a comparison.
- Windows scaling other than 125% has only been checked in tests.
