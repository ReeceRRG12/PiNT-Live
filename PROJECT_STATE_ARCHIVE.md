# PiNT Live: archived checkpoints

Oldest entries moved word for word from `PROJECT_STATE.md`, newest first.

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

## Active checkpoint, v0.9.3 release, 24 December 2026

- Reece asked Claude on 23 December 2026 to merge the SSH fixes into `main` and release v0.9.3. The website update was not named, so Reece approved it separately on 24 December.
- A maintenance release of the SSH fixes below. Version, workflow default, build usage text, README and release notes agree on 0.9.3.
- Checked before the merge, from a clean export of `90128a7`: all 227 tests pass on macOS ARM64 and on Windows 11 (x64 Python 3.14 under emulation), including logins to a server limited to older algorithms. Packaged builds made on both start and report 0.9.3 with Paramiko 3.5.1. On Windows, eight real connection failures each gave the right message.
- The first packaged start on Windows ran past its 90-second limit while the Mac was heavily loaded. Timed straight afterwards, v0.9.3 took 39 and 41 seconds and the published v0.9.2 took 64, so the load was the cause.
- `main` was fast-forwarded to `90128a7` and pushed together with annotated tag `v0.9.3`. The branch `fix/older-ssh-switches` is local only and holds nothing that is not on `main`.
- [Native run 51471618014](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/51471618014) passed first time on Windows x64, Apple Silicon and Intel Mac. These are the first builds to use the exact library versions. Each passed 227 tests and started the packaged app with Paramiko 3.5.1 and the correct update target.
- Published at 00:26 UTC on 24 December 2026 as the Latest stable release. All six downloads match their sizes, SHA-256 files and GitHub digests. The EXE is x64. Both disk images pass integrity checks and hold version 0.9.3 for the right processor.
- The published Apple Silicon app was also opened on screen. A laptop crash cut short the same check of the published Windows EXE, so only its build job has started that file. The Windows package built here from the same commit did start, as above.
- The updater, unchanged since v0.8.0, offers v0.9.3 to v0.8.0, v0.8.1, v0.9.0, v0.9.1 and v0.9.2 for all three packages. It downloaded and verified the Apple Silicon DMG.
- Evidence is in the ignored `dist/release/v0.9.3/`.
- [PiNetworkTools.com](https://pinetworktools.com/live) went live with v0.9.3 at 01:02 UTC, from website commit `d7b3e2b`. It has its own 24 December card. No screenshot changed. The commit matches the checked draft exactly, and every GitHub link on the Live page responds.
- GitHub warns that the workflow's actions target Node.js 20 and now run on Node.js 24. They worked, so newer versions can wait for the next workflow change.
- Not tested: live switches. The published Windows EXE and Intel DMG were started only by their build jobs.
- **Next action:** none for this release. A login to a real older switch would confirm the main fix. For findings 24 to 30, see the checkpoint above.

## Checkpoint, SSH fixes, 23 December 2026

- Reece asked Claude to fix findings 22 and 23 from the review below, then to commit the work. No merge, push or release was part of either request.
- **22, older switches:** `pyproject.toml` now needs `paramiko>=3.5.1,<4`. Packaged builds install the exact versions in `scripts/build-constraints.txt`, which are those v0.9.2 was built with apart from Paramiko. The packaged smoke test reports the bundled Paramiko version and fails if the older algorithms are missing.
- **Decision:** Paramiko 3.5.1, not 4.0.0 as the review suggested, because 4.0.0 removed DSA host keys. The FastIron 08.0.60 guide says a plain `crypto key generate` creates a DSA key. Both versions have the low-severity advisory CVE-2026-44405, which is about the SHA-1 support these switches need. Modern algorithms are still preferred.
- **23, error messages:** `core/session.py` now reports the error behind Netmiko's timeout: timed out, refused, name not found, closed before login, SSH setup not finished, or the library's own reason, such as no acceptable kex algorithm. Telnet uses the same wording.
- Verified on macOS ARM64 with the exact versions: 227 tests pass, 3 of them new. OpenSSH limited to six older algorithm sets, including 2960-X and ProCurve style ones, reaches the password check every time, and so does a DSA-only server. Paramiko 5.1.0 fails all six. Twelve real failures on this Mac give the right message, and a poll of a fake Ruckus switch is unchanged. The exact versions are available for all three release targets on Python 3.12. A packaged Apple Silicon build from this code passed the smoke test with Paramiko 3.5.1, and the same check rejects 5.1.0.
- The project `.venv` now has the same versions.
- Not tested: live switches.
- Committed on `fix/older-ssh-switches` at `4f6f2a0`, with the review entry below, and released in v0.9.3. See the checkpoint above.
- Still worth doing: a login to a real older switch.

## Active checkpoint, v0.9.2 release, 23 December 2026

- Reece approved releasing v0.9.2 on 22 December 2026, after Claude set out what that covers: committing the LAG fix, merging it and the table widths into `main`, new Windows and Mac builds on GitHub, and the website update.
- A maintenance release of the changes in the next two checkpoints. Version, workflow default, build usage text, README and release notes agree on 0.9.2.
- Checked before the merge, from a clean export of `cc4f33d`: all 224 tests pass on macOS ARM64 and on Windows 11 (x64 Python 3.14 under emulation). Packaged builds made on both start, report 0.9.2, contain the new code and open fully on screen.
- The app itself on Windows 11, with made-up polls: LAG rows from files saved by v0.9.1 and v0.9.2, searching for a LAG's MAC, the Down filter, the Excel export and comparing.
- `main` was fast-forwarded to `cc4f33d` and pushed together with annotated tag `v0.9.2`. The branch `fix/results-table-widths` is local only and holds nothing that is not on `main`.
- [Native run 51202940631](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/51202940631) passed first time on Windows x64, Apple Silicon and Intel Mac. Each build passed 224 tests and started the packaged app with the correct update target.
- Published at 00:03 UTC on 23 December 2026 as the Latest stable release. All six downloads match their sizes, SHA-256 files and GitHub digests. The EXE is x64. Both disk images pass integrity checks and hold version 0.9.2 for the right processor.
- The published Apple Silicon app and Windows EXE were also opened on screen, both at the right size.
- The updater in v0.8.0, v0.8.1, v0.9.0 and v0.9.1 offers v0.9.2 for all three packages. v0.9.1 downloaded and verified the Apple Silicon DMG.
- Evidence is in the ignored `dist/release/v0.9.2/`.
- [PiNetworkTools.com](https://pinetworktools.com/live) went live with v0.9.2 at 00:04 UTC, from website commit `b8e1d6f`. It has its own 23 December card. No screenshot changed.
- Not tested: live switches, and Windows scaling other than 125%. The Intel DMG was started only by its build job.
- **Next action:** none for this release. The next action from v0.9.0 below still stands.

## Checkpoint, MACs learned on Ruckus LAGs, 22 December 2026

- Reece asked Claude to fix the missing LAG MACs (finding 8) before releasing the table widths. A commit, push, version change or release was not part of this request.
- **Cause:** FastIron lists these MACs against the LAG's own interface, `lgN`. `show interfaces brief` has a line for each one beside the ports, but the parser skipped it, so the MACs had no row to appear on.
- **Fix:** `_parse_lag_interfaces()` reads those lines into `LagEntry`, which gains `link`, `state`, `duplex` and `speed`. `ParsedSwitchData.ports_and_lags` lists the ports, then a row for each LAG. The results table and the main Excel sheet use it.
- LAGs stay out of `interfaces`, so port totals, links up and comparisons don't change. Their MACs are not copied onto the member ports, because the switch doesn't say which member it learned them on.
- It also works when `show lag` returns nothing, which one real switch did. Older FastIron has no `lgN` interfaces and lists these MACs against a port, so it gets no LAG rows.
- **Saved polls:** the format version is unchanged, and v0.9.1 opens files saved by the new code. Files saved by v0.9.0 or v0.9.1 show the LAG rows too. Their link comes from the member ports, and speed and duplex stay blank.
- Checked:
  - 224 tests pass on macOS ARM64. They fail for each of 19 faults added on purpose.
  - On four real Ruckus polls collected earlier, every MAC line in the raw output now appears on the right row, in the results table and in the export. v0.9.1 left out 10% to 13% of them. Port totals are the same.
  - Comparing those polls gives exactly the results v0.9.1 gave, including with a baseline saved by v0.9.1.
  - The app itself on Tk 9.0.3 and 8.6.16, with made-up polls: opening old and new files, searching for a LAG's MAC, the Down filter and comparing.
  - A LAG with 5,000 MACs exports in full, over three rows.
- Not tested: live switches.
- Still open: ports reporting `Disable` or `ERR-DIS` (finding 8). HP trunks have the same MAC fault with made-up output, and need real output first (finding 1).
- Committed on `fix/results-table-widths` at `2e361d5`, and released in v0.9.2. See the checkpoint above.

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
- Not tested: live switches, and Windows scaling other than 125%.
- Committed on `fix/results-table-widths` at `7ee440f`, and released in v0.9.2. See the v0.9.2 checkpoint above.
- The v0.9.1 and v0.9.0 release checkpoints, and the one for comparison columns and opening size, are now in `PROJECT_STATE_ARCHIVE.md`. Still open from them:
  - The v0.9.0 next action: compare two live polls around the next real cutover, then agree with Reece which open findings to take on.
  - Suggested but not agreed: export a comparison to Excel, open older Excel exports as polls, show where a MAC moved to, and search within a comparison.
  - HP and Cisco comparisons have not been tried with real output, and Windows scaling other than 125% is covered by unit tests only.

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
- The save and compare polls checkpoint is now in `PROJECT_STATE_ARCHIVE.md`. Still open from it, suggested but not agreed: export a comparison to Excel, open older Excel exports as polls, show where a MAC moved to, and search within a comparison. HP and Cisco comparisons have not been tried with real output.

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

## Checkpoint, stable release, 25 October 2026

- User explicitly requested commit/push, a release with Windows EXE and Mac DMGs, and latest stable status. Recommendation to validate a real Windows export before stable promotion was stated once; proceed under the user's explicit instruction.
- DHCP feature commit is `1fdd2bc`; local main and freshly read GitHub main are `296609cbcee594056f475a67b1cd3ba7f6e427e4`. Target is `v0.7.0` / package version `0.7.0`; no matching existing release found.
- GitHub currently marks beta 5 non-prerelease and Latest, differing from its historical release checkpoint. Preserve existing metadata and supersede it only by marking v0.7.0 Latest.
- All 110 local tests and `pip check` passed in preflight. Independent packaging review found no DHCP import packaging blocker. Existing native workflow gates publication on tests, architecture/frozen startup and all three binaries/checksums.
- Explicit stable flags `--prerelease=false --latest=true` are being added to both publish paths; beta paths retain their existing prerelease/latest flags. Release workflow default and source version/docs updated for v0.7.0.
- GitHub connector has no release publication tool; use the authenticated GitHub CLI for release management and git for source/tag pushes.
- Native weekly allowance starts at 56% remaining; no second active window exposed. No model change or reset consumed.
- Source/package/tag versions agree at `0.7.0`; publication shell syntax, stable flags and three-platform gates checked. macOS ARM64 source startup passed with version 0.7.0 and no callback errors.
- Fast-forwarded main and atomically pushed main plus annotated `v0.7.0` at `f8f332e3f1c39e8b5be02cf5cb8e70b254895d42`. Stable flags and release notes are in that commit.
- Created the prepared draft release titled PiNT Live v0.7.0 Stable: DHCP Imports and IP Assignment. [Native run 40188984679](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/40188984679) is in progress on all three targets; publication remains gated on their success.
- Visible weekly allowance at native-build boundary is 50% remaining.
- [Native run 40188984679](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/40188984679) succeeded on the first attempt. Windows x64, Apple Silicon and Intel macOS each passed all 110 tests, native packaging, architecture and frozen-app startup checks. Independent log review confirmed version 0.7.0 and no callback errors for each target.
- Published [PiNT Live v0.7.0 Stable: DHCP Imports and IP Assignment](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.7.0) with three native binaries and three checksum files. GitHub API confirms draft=false, prerelease=false and latest tag v0.7.0. Previous release classifications and stable branches were preserved.
- All downloaded binaries match their checksum contents, GitHub SHA-256 digest and byte size. Windows is x64 PE; both Mac DMGs passed local hdiutil verification. All downloaded frozen-startup reports confirm correct architecture, version 0.7.0, ok=true and empty errors. Downloads, API snapshots, reports and verification.json are in ignored dist/release/v0.7.0/.
- Verified PiNT-Live-v0.7.0-Windows-x64.exe SHA-256: `fa7d73b02c128b8261303e231b7d042889b6579c30c7019c96c9613cb43d9e21`.
- Verified PiNT-Live-v0.7.0-macOS-Apple-Silicon.dmg SHA-256: `bc9cd98709a2c2a3e1bdf626b9cb9cbc7de1a9ed351aa0d69a6024e5dea46a91`.
- Verified PiNT-Live-v0.7.0-macOS-Intel.dmg SHA-256: `277da0309d0946503818e6100765eb78667b3557922b965ee80545fa8811c240`.
- Release notes now record the verified outcome. Source package/app versions are 0.7.0. No live switches or real DHCP servers were contacted; real Windows exports, interactive Windows/high-DPI checks and visual inspection remain outstanding. Builds remain unsigned/not notarised.
- Final visible weekly allowance is 43% remaining. No model change or reset consumed.
- **Current stage: requested latest stable release complete. Next action:** use the published binaries; collect a real Windows Address Leases/Reservations Export List file for compatibility validation when available. No release work remains.

## Checkpoint: DHCP imports, 25 October 2026

- Started from clean local `main`; work is on `codex/dhcp-imports`. No remote fetch, push or release is part of this request.
- Shared address lookup retains the existing later-imported-IP/last-nonblank-hostname rule. Known assignment survives an unclassified refresh of the same MAC/IP; DHCP reserved takes precedence over DHCP lease for the same binding. Changing IP drops old assignment evidence.
- DHCP imports accept tabular TXT/CSV/TSV and active-sheet XLSX, Windows UTF-16/UTF-8/cp1252, GUI Unique ID and PowerShell ClientId columns, and reservation flags/states. Source selector defaults to Leases and can be set to Reservations for files without classification fields.
- Excel always includes IP assignment; no imports or no assignment evidence produces Unknown for each MAC. Imported IP/hostname/assignment fields use neutral headings and positional alignment. Results search includes assignment. Export uses the data already loaded in the UI.
- Explicit inactive/offered/expired/declined ordinary rows are skipped; inactive reservations are retained. Regional expiry timestamps are not parsed. Only one IP per MAC is retained, so use contemporary exports from the same site.
- [Microsoft DHCP client information](https://learn.microsoft.com/en-us/windows/win32/api/dhcpsapi/ns-dhcpsapi-dhcp_client_info_vq) separates protocol and reservation flags; Type=DHCP/BOOTP does not classify reservation status. MMC fixtures remain synthetic pending a real user export.
- Historical temporary Python environment expired and repository `.venv` imports stalled on cloud-backed files. Verification uses `/private/tmp/pint-dhcp-20261025/bin/python` with matching project dependency versions; repository dependencies are unchanged.
- Native weekly allowance was 82% remaining at start and 68% at the verification boundary; no second active window exposed. No model change or reset consumed.
- Independent review reproduced two edge cases, both fixed: explicit uncertainty now survives a merge instead of reviving an old label, and an import default cannot contradict agreeing explicit lease fields. Regression tests cover both and later resolution of uncertainty.
- Verification: **110 tests passed** (81 existing plus 29 new), `compileall`, `pip check` and `git diff --check` passed. macOS ARM64 source startup reported no callback errors. An offline real-Tk 980×620 workflow imported synthetic UTF-16 Windows TXT, verified display and saved workbook assignments, checked Poll/Export bounds, selected Reservations and cleared imports successfully.
- QA script, synthetic fixture, sample workbook and JSON reports are under ignored `build/qa-dhcp/`. Screenshot capture failed at the macOS screen API, so no visual inspection is claimed. No live switches or DHCP servers contacted; real export compatibility and interactive Windows checks remain outstanding.
- Delivery is local on `codex/dhcp-imports`, with no version change, GitHub push, release or native package rebuild. Final visible weekly allowance is 59% remaining.
- **Current stage: requested source feature complete. Resume action:** start the source app with `PYTHONPATH=. /private/tmp/pint-dhcp-20261025/bin/python -m pint_live.ui.app`, import a real Windows Address Leases/Reservations Export List file, and compare known bindings/classifications with the Excel export. Recreate the temporary environment from the existing dependency versions if it has expired.

## Checkpoint: beta 5 release, 13 October 2026

- User tested the source, said it looks good and explicitly requested pushing to GitHub and publishing a new beta with Windows EXE and Mac DMGs.
- Clean feature commit `732f577` is based on current `origin/main` (`4f9c81fd615f556ac11260cd35d706134f567140`). Fresh fetch confirmed no newer main or beta 5 tag. Release target is `v0.7.0-beta.5` / `0.7.0b5`.
- All **81 local tests passed** again. Independent preflight found no packaging blocker; the existing workflow builds all three native targets and gates publication on their tests, frozen startup, architecture and checksum checks.
- Current GitHub metadata differs from the historical beta 4 checkpoint: beta 4 is now non-prerelease and Latest. Preserve that metadata; beta 5 must explicitly remain prerelease with `latest=false`.
- Native usage preflight: visible weekly window has 98% remaining, no second active window exposed. No model change or reset consumed.
- Release candidate versions agree at `0.7.0b5`; macOS ARM64 source startup passed with no callback errors.
- Fast-forwarded `main` and pushed it atomically with annotated tag `v0.7.0-beta.5` at `43a85bfe6f77e9e57b17ce8a338b605b4c53fb9e`.
- [Native release run 38366264755](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/38366264755) is building the three packages from the tagged commit.
- Initial native run: Windows and Intel macOS passed. Apple Silicon passed tests, architecture and frozen startup (`0.7.0b5`) but DMG verification reported `Resource temporarily unavailable` immediately after image creation. Publication was correctly skipped. Reran failed jobs with `gh run rerun 38366264755 --failed`; full verification remains required and the tag is unchanged.
- [Native release run 38366264755](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/38366264755) completed successfully on attempt 2. Apple Silicon rerun passed, followed by the publication job; the already successful Windows/Intel jobs were retained. All three platforms passed the 81 tests, native packaging, architecture and frozen-startup checks.
- Published [PiNT Live v0.7.0 Beta 5: Bulk Polling and Retries](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.7.0-beta.5) as a prerelease with three native downloads and three checksum files. Existing beta 4 remains Latest; no older release classification was changed.
- Download verification: each binary matches its published SHA-256 file, GitHub asset digest and size; Windows is x64 PE, both DMGs passed local `hdiutil verify`, and all three downloaded startup reports confirm `ok: true`, correct architecture and version `0.7.0b5` with no callback errors. Evidence and downloads are saved under ignored `dist/release/v0.7.0-beta.5/`.
- Verified Windows-x64 SHA-256: `88b1183a3b0e695959d396dd02a275dac10d0c594a0987e91d7f1b0fa760414f`.
- Verified macOS-Apple-Silicon SHA-256: `cf0e06fa6a3ea9d45f5dca8d5b64c227bbeb83eb3129ce0cab48ec84595c9260`.
- Verified macOS-Intel SHA-256: `f5496d3aba95705e8f65814191dabd5a397ba6ab9469a78ea08ba345e2742773`.
- User's source-app approval is recorded above; Codex did not contact live switches. Live-switch validation and interactive Windows/high-DPI checks remain outstanding. Builds remain unsigned/not notarised.
- Final visible weekly allowance: 92% remaining; no model change or reset consumed.
- **Current stage: requested beta release complete.** Next action: supported-switch and interactive Windows validation before considering stable promotion.

## Checkpoint: bulk polling and retries, 12 October 2026

- User requested pulling the latest GitHub code, reviewing it and implementing bulk address paste, 1 to 20 simultaneous polls and failed-only retries after correcting credentials.
- Clean `main` pulled with `git pull --ff-only`: already current at `4f9c81fd615f556ac11260cd35d706134f567140`. Work is on `codex/bulk-poll-retry`.
- Baseline: all 53 tests passed using the existing temporary Python environment documented below.
- Design: default concurrency remains 1; each switch row has a stable identity so retries also handle duplicate hosts safely. Retry reads current IP/vendor/protocol/credentials and preserves earlier successes and original result order. Cancelled/unstarted switches are not labelled failures.
- Implemented bulk paste with duplicate filtering and preserved settings; a session-level 1 to 20 concurrency selector; visible failed rows and a persistent Retry failed control. The default remains 1. Settings are read afresh for each retry and sessions use independent daemon workers with cooperative Stop.
- Independent final review found and fixed stale failure identity when a paste reused a cleared row. New pasted targets receive new identities, preventing previous failures from making them retry candidates.
- Verification: **81 tests passed** (53 existing plus 28 new), covering concurrency 1/2/20, ordered results, cleanup, Stop/timeout behaviour, corrected credentials, duplicate hosts, removed/reused rows, retained results and export data. `compileall`, `pip check` and `git diff --check` passed.
- macOS ARM64 source startup passed with no callback errors. Offline desktop workflow passed at 980×620: pasted/deduplicated addresses, simulated an authentication failure, corrected its credentials, retried only that switch and exported all three switches in original order. Run/export controls were verified in the window bounds. Screenshot inspection was unavailable because the computer-use app lookup timed out.
- Reproducible desktop check script and JSON reports are saved under ignored `build/qa-bulk-polling/`. The existing temporary interpreter remains `/var/folders/_4/3qdmz6ps78v9hs0l7qf6jy180000gn/T/pint-review-20261010-3e3zoic8/venv/bin/python`; set `PYTHONPATH=.` when running scripts outside the package root.
- Delivery is local on `codex/bulk-poll-retry`; no GitHub push, release or native binary rebuild performed. Source documentation marks these features unreleased. No live hardware contacted; Windows interactive validation remains outstanding.
- Native usage at completion: visible weekly window has 92% remaining; no second active window was exposed. No model change or reset consumed.
- **Current stage: requested source changes complete.** Next action is live-switch validation of the source, or a separately requested beta release using the existing native build workflow.

## Checkpoint — bug-fix release, 10 October 2026

- User explicitly authorized fixing the review findings, pushing to `main` as a new version, and publishing the release. The fixes are already implemented; release target is `v0.7.0-beta.4`, package/app version `0.7.0b4`.
- Remote recheck confirmed `origin/main` at `0f82fb6` and no beta 4 tag/release. Preserve beta classification and existing stable branches; live-switch validation remains outstanding.
- Local verification complete: all 53 tests pass, tag/package/app versions agree at `0.7.0b4`, and ARM64 source-GUI startup reports `ok: true` with no callback errors.
- Committed fixes/version/docs at `44f8883ee0e50e1f6341d42d02b88b154ebe8328`, fast-forwarded main, and successfully pushed main and annotated tag `v0.7.0-beta.4` atomically.
- Published [PiNT Live v0.7.0 Beta 4 — Polling and Data Accuracy](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.7.0-beta.4). GitHub confirms published prerelease with three native downloads and three checksum files; v0.6.1 remains stable.
- [Native release run 38066502696](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/38066502696) succeeded on the tagged commit. All three platforms passed automated tests, native packaging, frozen-app startup and architecture checks; publication/checksum job succeeded.
- Download verification: all three binaries match both published SHA-256 files and GitHub asset digests and sizes. Both DMGs passed local `hdiutil verify`. Downloads and CI startup reports are saved under `dist/release/v0.7.0-beta.4/` (ignored by Git).
- Final SHA-256: Windows `de3e8a14e186892cc9d920bb3aeb521bc514bb63fa23ebb301c94b6a17e80185`; Apple Silicon `34e53a7824dd89ab84a1af4bb83c902131cb3f150d7075e048b03c83872256ee`; Intel `672d3a2f911666e5dca46476327144e865e953eb3fb7bab9d778c34584131416`.
- **Current stage: requested bug-fix release complete.** Release notes updated from pending to verified. No live switches contacted; interactive Windows/high-DPI testing and live-switch validation remain outstanding. Builds remain unsigned/not notarized as documented.
- User explicitly authorized continuing through the usage reserve on 10 October and has a reset token ready; this overrode the reserve for completing this release. No model change and no reset token consumed by this task. Normal reserve policy applies to future work.

## Checkpoint — bug review, 10 October 2026

- User requested pulling the latest code and ensuring it is free from bugs. Scope interpreted as review, reproducible fixes, and proportionate verification; no claim that all possible bugs have been eliminated.
- Clean `main`; `git pull --ff-only` successfully reached GitHub and returned **Already up to date** at `0f82fb6`. Local fixes are on `codex/bug-review-2026-10-10`; no push or release performed.
- Fixed Cisco VLAN reporting: observed trunk mode selects native VLAN rather than stale access settings; access VLANs come from the interface status even if omitted from configuration; inactive trunk allowed lists are ignored on access/routed ports. Semantics verified against [Cisco's command reference](https://www.cisco.com/c/en/us/td/docs/switches/connectedgrid/cgs2520/software/release/12_2_53_ex/command/reference/cr2520/cli3.pdf), PDF page 94. Default trunk VLAN omission behavior is unchanged.
- Fixed ARP display/export alignment: missing hostname slots now remain aligned with the corresponding MAC/IP slots in both the results table and saved Excel workbook.
- Fixed polling Stop handling: a final read timeout after Stop no longer creates a false failure; Stop during retry cleanup prevents reconnection; late Stop preserves completed results and reports Stopped. This resolves the prior backlog item.
- Verification: **53 tests passed**, including nine new regression tests; `compileall`, `pip check`, and `git diff --check` passed. Workbook alignment includes a save/reload check. Polling regressions reproduced four failing assertions before the fix and passed afterward. Independent reviews covered polling/session/collectors, data paths, sidebar credentials, and packaging helpers.
- macOS ARM64 source-GUI startup check passed with `ok: true`, version `0.7.0b3`, and no callback errors. No binaries rebuilt, no Windows interactive test, and no live switches contacted.
- Environment: the existing `.venv` had cloud-offloaded (`dataless`) dependency files that stalled imports. Verification used a temporary environment with the exact installed dependency versions (no project dependency upgrades). Interpreter: `/var/folders/_4/3qdmz6ps78v9hs0l7qf6jy180000gn/T/pint-review-20261010-3e3zoic8/venv/bin/python`; source smoke report alongside it at `desktop-smoke.json`. The temporary environment can expire; recreate from project dependencies if necessary.
- **Current stage: local review and fixes complete.** Next action remains supported-switch and interactive Windows/high-DPI validation; publication or stable promotion requires a separate delivery decision.
- Native usage checkpoint: 70% used / 30% remaining in the visible weekly window; secondary window unavailable. No model change or active routing exception.

## Checkpoint — desktop release, 3 October 2026

- User requested pulling latest code, making the GUI nicer/easier, Windows EXE and macOS DMG distribution, and a new release. This explicitly expands the prior scope to UI redesign and Mac packaging.
- `git pull --ff-only` confirmed clean `main` at `20d67dc` is current. Baseline: all 33 automated tests pass.
- Implemented on `codex/desktop-v0.7.0`, then fast-forwarded into `main`. Released `v0.7.0-beta.3` / package version `0.7.0b3` at commit `17bbbedf3fb417986fc9b1bee610958e9ae5aa61`; beta classification retained because hardware validation is outstanding.
- Implemented: slate/teal workspace, summary cards, numbered setup, persistent poll/stop/status controls, credential readiness, keyboard search/export, searchable link-filtered results, Retina asset loading, native DPI sizing and matching table scaling. Search filters do not change export data.
- Packaging: Windows x64 portable EXE and native Apple Silicon/Intel Mac apps in DMGs with Applications shortcuts. Three native CI jobs run tests and actual frozen-GUI startup checks; publication depends on all three and verifies checksums. Builds are not publisher-signed or Apple-notarized.
- Local verification: all **44 tests** pass; compileall, pip check, and git diff --check pass. Mac desktop checks covered empty and populated views, 980×620 resizing, keyboard search (1 of 16 ports while metrics retain full totals), and bulk credentials dialog. No Tk callback errors. Fixed export-footer clipping discovered visually; independent review also caught and resolved a debounce cancellation issue.
- Native attempt `v0.7.0-beta.1` / `21de4e3` built Windows and Apple Silicon binaries but frozen startup detected missing ntc-templates distribution metadata. Publication was blocked; no beta.1 release exists. Its tag is retained for traceability. Corrected packaging keeps a new versioned tag for each candidate, without rewriting an existing tag.
- Beta 2 / `2c80121`: Windows x64 and Apple Silicon native builds, 44 tests, frozen GUI startup, and package checks passed. Downloaded Apple Silicon DMG additionally passed local SHA-256 and hdiutil verification. Intel frozen startup failed because source-built cryptography linked newer Homebrew OpenSSL while PyInstaller selected Python's older same-name library. Publication remained blocked.
- Intel fix: fresh cryptography source build with OPENSSL_STATIC=1 and Homebrew OPENSSL_DIR; no crypto downgrade and no reused dynamic wheel cache. A native linkage check now rejects colliding OpenSSL dylibs before bundling, following [official cryptography guidance](https://cryptography.io/en/latest/installation/#building-cryptography-on-macos).
- **Current stage: requested desktop release complete.** [Native build 37156531859](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/37156531859) succeeded on the tagged commit: all 44 tests, frozen GUI startup, architecture verification, and packaging passed on Windows x64, macOS Apple Silicon, and macOS Intel. Mac builds were checked on macOS 15.
- Published [PiNT Live v0.7.0 Beta 3](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.7.0-beta.3) with three native downloads and three checksums. GitHub confirms published prerelease; `v0.6.1` remains Latest/stable.
- Download verification: all three local SHA-256 hashes match published checksum contents and GitHub binary asset digests. Windows file is an x86-64 GUI PE executable. Both final DMGs passed local `hdiutil verify`. Verified downloads are saved under `dist/release/` (ignored by Git).
- Windows checksum text was normalized to LF after publication so macOS `shasum -c` also accepts it; the executable and its hash did not change. The release helper now emits LF on every OS. This metadata-only packaging fix and final checkpoint follow the tagged application commit on main.
- Final binary hashes: Windows `b8c080ad104dca5e2d47bf8938f108759c85f9a24cf8ccc8871dd7f8e3657dad`; Apple Silicon `f7ce4cd6aff692c8b4ebc44c1598773b21973bb3098e2b71e4fe1daa363ada57`; Intel `69a46461de8d303c7340210d077682539a1c670be37818eadad21395acca0aeb`.
- User confirmed new release/main and requested a stable release branch for the old code. `main` contains the new desktop release; `stable-v0.6.2` preserves the exact pre-update main commit `20d67dc71a12b3a0f923036590bd8f136a2e46ca`. Existing `stable` remains at v0.6.1 (`0c8c301`). The branch name does not change the older beta release classification.
- Next action: interactive Windows/high-DPI and live switch validation before considering stable promotion. Signing/notarization remains absent and documented; no live hardware was contacted.
- Documentation references: [CustomTkinter native scaling](https://customtkinter.tomschimansky.com/documentation/scaling/), [GitHub native runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners), [PyInstaller native builds](https://www.pyinstaller.org/en/stable/usage.html), and [Apple first-launch guidance](https://support.apple.com/en-gb/102445).
- Remaining validation: live switch hardware and interactive Windows/high-DPI testing. No switches contacted during this work.
- Native usage check: 60% used / 40% remaining in the visible weekly window; secondary window unavailable. No model change or active routing exception.

## Checkpoint — 3 October 2026

- User authorized reviewing the current app, pulling the repository, and implementing improvements.
- `git pull --ff-only` confirmed `main` at `0c8c301` was current. Checkout was clean; work continues on `codex/reliability-review`.
- Baseline: all 12 tests passed with `.venv/bin/python -m unittest discover -s tests -v`.
- Implemented: correct SSH/Telnet default ports; safe and unique Excel sheet names with working Summary links; literal device/ARP strings and removal of unsupported control characters; interface sheet filters; unique ARP records with hostname retention and isolated import failures; per-snapshot MAC display for duplicate hosts; Cisco model and ordered allowed-VLAN parsing; platform-appropriate icon loading.
- Verification: all **33 tests** pass (`.venv/bin/python -m unittest discover -s tests -v`), including workbook save/reload checks and offline Netmiko driver checks across all supported vendors/protocols. `compileall`, `pip check`, and `git diff --check` pass. ARP changes received independent review; final combined source and tests were inspected.
- Desktop check: macOS startup initially exposed an existing ICO callback error; after the icon fix it completed with no Tk callback errors. The sandbox could not start Tk, so this check ran with approved desktop access.
- Cisco VLAN command semantics were checked against [Cisco's command reference](https://www.cisco.com/c/en/us/td/docs/switches/connectedgrid/cgs2520/software/release/12_2_53_ex/command/reference/cr2520/cli3.pdf), pages 93–94. Fixtures are synthetic; no live switches were contacted.
- User subsequently authorized pushing a beta branch and publishing a beta release with a Windows EXE (explicitly clarified from “EXT”).
- Current stage: beta delivery and requested branch organization complete. The beta was pushed as `codex/beta-v0.6.2`, then renamed to `main` at the user's request. Tag `v0.6.2-beta.1` still points to release code `6ad8303d2653d57f4f3b1f9b01725d8736f6eab5`, package/app version `0.6.2b1`.
- Branch organization: the former `main` is now `stable`, preserving v0.6.1 commit `0c8c30154bc4c08004aa985684857d8eb374dbff`. The former beta branch is now `main` and is GitHub's default branch. Local names and upstream tracking match. This is a branch rename, not stable-release promotion; existing tags and release status are unchanged.
- Published [PiNT Live v0.6.2 Beta 1](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.6.2-beta.1). GitHub confirms it is a published prerelease, with an EXE and checksum attached; `v0.6.1` remains Latest/stable.
- [Windows build 37151346773](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/37151346773) succeeded on the tagged commit: all 33 tests passed and PyInstaller built the executable successfully.
- Download verification: `PiNT-Live-v0.6.2-beta.1-Windows.exe` is a Windows x64 PE file, 32,413,580 bytes. Its SHA-256 matches both the published checksum file and GitHub asset digest: `e287e75364359e69903263e3f66226569fa80d7858705d366ff194d908c4523e`.
- Next action: test the beta EXE interactively on Windows and supported switch hardware, especially Cisco VLAN modifiers and Telnet. Stable promotion remains outside the authorized beta scope.
- Model setting unchanged; no active routing exception.
