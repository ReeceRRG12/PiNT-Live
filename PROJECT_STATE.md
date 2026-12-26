# PiNT Live — project brief and checkpoint

## Brief

- **Purpose:** turn live, mixed-vendor switch data into accurate, shareable network documentation.
- **Current deliverable** is the v1.1.0 release and website update. Document IGMP and QoS across selected mixed-vendor AV switches. Show suspected DSCP and multicast issues, observations and gaps in Results and two Excel sheets.
- **Local verification** requires synthetic three-vendor polls, workbook and saved poll round trips, Qt checks and the full suite. Verify the trial packages, GitHub downloads and website. Live switch testing and switch changes remain out of scope.
- **Constraints** include manual installation, OS download protections, no execution of downloaded updates and no changes to previous releases or stable branches. Keep macOS 12 and Windows 10 version 1809 as minimums.
- **Released.** GitHub and PiNetworkTools.com show v1.0.2. macOS 11 users stay on v0.9.4.

## 26 December 2026, Codex, v1.1.0 release approved

- Reece asked to push the AV update and update the website. The release includes the package trials, stable GitHub publication and PiNetworkTools.com. No live switch testing.
- Confirmed origin/main at da35243 and the site at 5f0fc3b. No v1.1.0 tag or release. All 432 tests passed again. Updated the download instructions and stable release notes. Kept an earlier local handover separate.
- Next, build the three packages from codex/live-1.1.0, verify and launch the trials, then publish, check the downloads and update the existing 26 December card. Firmware-specific checks remain open.

## 26 December 2026, Codex, local v1.1.0 AV checks

- Reece requested a local offline implementation for Ruckus, Cisco IOS/IOS-XE and HP/Aruba ProCurve with AV VLAN selection. Fetched origin. Main, origin/main and v1.0.2 matched at da35243. GitHub showed v1.0.2 as a draft and v1.0.1 as latest. Preserved the pre-existing v1.0.2 checkpoint below. Moved only the completed v1.0.0 release entry verbatim to the archive.
- Started codex/live-1.1.0 with the version bump. Uncommitted changes so far include build versions, release notes, poll and workspace code, models, port matching, saved polls, AV drivers and analysis, Excel, synthetic fixtures and vendor tests.
- Offline stage verified with python -m scripts.av_example, with and without --healthy. Reopened both polls and workbooks. The synthetic fault case found one bundled DSCP reset and three multicast risks. The healthy case had no suspected faults. Unsupported MLS reads remained unknown in both. Field checks and publication are pending separate approval.
- Qt stage verified in both themes at 1000 by 560. The 41 AV tests include mocked selected-only poll and retry, cancellation, search and export from a reopened poll. Checked inherited settings, inactive members, VLAN exclusions, similar names, failure privacy, unsupported commands, sheet collisions and both ends of the aggregate. The baseline plus 23 vendor tests passed with the existing loopback SSH simulation. Additional local edits include the Switches, Results and app modules, UI forms and integration tests.
- Final offline checks on 26 December by Codex passed all 432 tests, including 44 new AV tests, the existing exports and the loopback SSH simulation. Verified both saved polls against all finding and inventory cells in both regenerated workbooks (5 IGMP and 9 QoS inventory rows apiece). Checked workbook previews, long rows, internal links and absence of raw data markers, formulae and error cells in the examples. Reopened the faulty example in offscreen Qt and captured the findings. No native Excel or packaged app test for v1.1.0.
- The example now applies the Cisco ingress policy to each active C9300 member. A missing trust line is never evidence of a reset. See [the guide](docs/av.md) for the limited default inference, VLAN and neighbour matching, unsupported commands and the separate configured and observed evidence.
- The earlier v1.0.2 release became latest on GitHub during this local work. A second fetch confirmed origin/main and the tag still at da35243. No publication action here. The earlier checkpoint is preserved below.
- All local v1.1.0 work remains uncommitted on codex/live-1.1.0. This includes version and build files, workflow, README, release notes, checkpoints, docs/av.md, pint_live/av, core polling and workspace, models, port rows, saved polls, Excel, UI, scripts/av_example.py and tests/test_av_*.py. Generated examples are ignored under build/outputs.
- Next, compare the parsed evidence with approved sanitised output for each target firmware. Verify DSCP on individual members, policy and queue counters, snooping, querier election and shared-port leave behaviour before treating findings as confirmed. No switch access, switch changes, push, release or website work for v1.1.0. Live testing and publication need separate approval.

## 26 December 2026, Codex, v1.0.2 verified locally, release authorised

- Reece requested fixes and regression tests for #2, #5, #9, #12, #13, #15 and #18. Started `codex/live-1.0.2` at `02c965b` after checking main, origin/main and v1.0.1. No other tracked changes. The two existing Finder files remain on disk and are now ignored.
- **HP/Aruba #2 and #12** separate the firmware and adjacent fields, read the model or configuration header product number when available, and use interface names for physical ports and trunks. Compare ignores the base MAC in older firmware values and missing pre-1.0.2 HP names.
- **Ruckus #5 and #9** retain the Stackable ICX model and each port or LAG's reported PVID. Configured untagged membership wins. Exclusions and a collision with a tagged VLAN prevent fallback. No PVID is inferred from MACs or members. Compare skips previously unrecorded values and counts LAG changes separately. The HP and Ruckus range readers now bound expansion.
- **Cisco and Excel #13** keep a known empty voice setting distinct from an unknown setting. Only completed access blocks supply it. Results, search, saved polls, Compare and Excel use it. The new MAC VLAN and Voice VLAN columns follow Description, preserving the previous column positions. Repeated MACs, missing VLANs and split rows remain aligned.
- **Build and maintenance #15 and #18** retry only busy disk image creation and verification, twice at most. Other errors fail immediately. Removed the unused collector error fields, imports and vendor flags. Corrected the HP MAC docstring and added the Finder ignore rule.
- **Verified** on Apple Silicon, Python 3.14.4, Qt 6.11.3 offscreen. All 388 tests passed, up from 355. Ran 35 new or renamed cases against an isolated export of v1.0.1. Thirty-two failed or lacked new fields, covering all seven findings. Three control cases passed. A synthetic three-vendor poll opened in both directions across versions without false changes in v1.0.2. Reopened its Excel workbook and verified the new values. Dependency, version, syntax, shell and diff checks passed.
- A temporary one-file DMG passed native creation and verification. Busy failures were simulated. macOS 27.3 warned about deprecated `hdiutil create` syntax. Keep the working command for this patch and review compatibility before a future build tool change. No app packages built or live switches contacted.
- **Uncommitted files** include `PROJECT_STATE.md`, its archive, README and release notes, app and build versions, workflow, ignore rules, three collectors and parsers, common parser checks, models, registry, comparison, port search, Results and Compare pages, Excel and related tests. New files are `tests/test_build_release.py` and `tests/test_vendors.py`. Moved only the completed v0.9.4 fixes entry verbatim to the archive. No commit, push, tag, publication or site change.
- **Reece approved** the commit, push, all three trials, stable release and PiNetworkTools.com update on 26 December. The release candidate now includes the v1.0.2 download links. Next, run all three trial builds and check the Windows and Apple Silicon packages before tagging. Live switch checks, enable secrets (#11), structural work (#17) and real DHCP exports (#21) are outside this patch.

## 26 December 2026, Codex, Windows scaling warning closed

- Reece asked whether the v1.0.1 Windows warning needed a fix. **No fix or patch release is needed.** Keep Qt’s default Per-Monitor V2 scaling. The warning only appeared in the non-interactive session in our tests.
- The published x64 EXE reproduced `SetProcessDpiAwarenessContext() failed: Access is denied` in session 0 of a Windows 11 ARM VM. In the signed-in desktop session on the same VM, Windows reported Per-Monitor V2 for both the process and the window at 96 DPI (100%). Both Windows x64 CI runs were also warning-free.
- On the signed-in desktop, all four pages rendered in both themes at 100% and with Qt simulating 125% and 150%. All three checks exited cleanly without Qt warnings. Windows display settings were unchanged.
- On `main` at `4713c42`, only `PROJECT_STATE.md` and `PROJECT_STATE_ARCHIVE.md` changed. The two pre-existing Finder files remain untracked. All 355 local tests passed. No app changes. Revisit only if the warning or a scaling problem appears on a signed-in desktop. Moving the window between physical monitors with different scale settings remains untested.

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

The [v1.0.0 release checkpoint](PROJECT_STATE_ARCHIVE.md#active-checkpoint-v100-with-a-new-interface-24-december-2026) is in the archive.

The [v0.9.4 release checkpoint](PROJECT_STATE_ARCHIVE.md#active-checkpoint-v094-release-24-december-2026) is in the archive.

The [v0.9.4 fixes and verification](PROJECT_STATE_ARCHIVE.md#checkpoint-remaining-review-findings-24-december-2026) are in the archive.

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

Claude recorded the original findings below after the v0.8.1 review. See the dated checkpoints above for the evidence and decisions.

**As of 26 December**, v1.0.1 has resolved #6, #7, the rest of #8, #10 and #14. The local v1.0.2 changes cover #2, #5, #9, #12, #13, #15 and #18. Release is pending. #11, #17 and #21 remain open.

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
- The v1.0.1 Windows DPI warning is closed. See the 26 December scaling checkpoint for desktop and simulated checks. Physical mixed-DPI monitors remain untested.
