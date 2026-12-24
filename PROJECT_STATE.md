# PiNT Live — project brief and checkpoint

## Brief

- **Purpose:** turn live, mixed-vendor switch data into accurate, shareable network documentation.
- **Current deliverable** is the stable v0.9.4 maintenance release on GitHub: more complete switch data, a warning when it is incomplete, and faster exports.
- **Success** means the tested source is on main, the version tag identifies the release commit, all three native jobs pass, and the published downloads and checksums are verified.
- **Constraints** include manual installation, OS download protections, no execution of downloaded files and no changes to previous releases or stable branches.
- **Release complete.** Users on v0.8.0 or later can update from About. Users on v0.7.0 or earlier install v0.9.4 manually. The website still shows v0.9.3. Its update is drafted and needs Reece's approval.
- **Next, not agreed:** findings 19 and 1, as described under the remaining review findings. Open findings for Codex are listed below.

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
- **Website, drafted and not published:** `site_update.py` in that folder updates the homepage card, the Live page and the 24 December card, and corrects the DHCP advice. It was applied to a copy of website commit `11612b9`, where all four page checks passed.
- **Next action:** Reece to approve the website push. Then run the script on `~/PiNetworkTools.com`, repeat the page checks, publish, verify the live pages and record it here.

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

1. HP LAG members: forum output lists them as `B4-Trk1`. `parsers/hp_aruba.py` keeps that whole text as the port, so it matches neither the `Trk1` VLANs nor the member's MACs.
2. HP `show system`: if two columns share a line, the firmware field also takes `Base MAC Addr`. The model stays blank when there is no `Chassis` line.
3. **Fixed in v0.9.4, with 26.** HP `show interfaces brief`: a port with a blank Type is dropped, for example an empty SFP slot.
4. HP `show mac-address`: a VLAN column, if present, is ignored.
5. Ruckus model: community posts show `HW: Stackable ICX7150-...`, but `_parse_version` accepts only `HW: Ruckus` or `HW: ICX`. **Confirmed on real output, 22 December 2026:** the `Stackable` line leaves the model blank.
6. Ruckus LLDP: `Chassis ID (MAC address)` and `Port ID (MAC address)` are not mapped, so a neighbour without a system name has a blank ID. This label format is in the existing test fixture.
7. Ruckus LLDP: two neighbours under one `Local port` heading merge into one entry, and the first is lost.
8. Ruckus ports reporting `Disable` rather than `Disabled` count as Down, and so do `ERR-DIS` ports. **Confirmed on real output, 22 December 2026.** The other half of this finding, MACs learned on `lgN` missing from results and exports, is **fixed in v0.9.2**. See the LAG checkpoint below.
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
20. **Fixed in v0.9.2.** The results table had fixed column widths. See the results table widths checkpoint below.
21. DHCP imports have never been checked against a real Windows export (Address Leases or Reservations, **Export List**). Carried over from the v0.7.0 entry, now in the archive.

The most useful next step is one sanitised capture each from an HP switch with a LAG, a Cisco switch and a Ruckus stack.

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
