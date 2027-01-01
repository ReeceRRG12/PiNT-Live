# PiNT Live — Release Notes

---

## v2.2.3 (Stable) · Signed Mac downloads

[Download v2.2.3](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v2.2.3) for Apple Silicon, Intel Mac or Windows x64.

Both Mac disk images and the apps inside them are signed with Developer ID and notarised by Apple. Earlier versions of PiNT Live may still describe every update as unsigned. The Windows portable EXE remains unsigned. Each download has its own SHA-256 checksum.

Save your work and quit PiNT Live. On macOS 12 or later, open the DMG and drag PiNT Live into Applications. On Windows 10 version 1809 or later, run the portable EXE. On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).

---

## v2.2.2 (Stable) · Faults found on real switches

31 December 2026. [Download v2.2.2](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v2.2.2) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 checksum. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

These fixes come from testing v2.2.1 on a real HP switch and a real Ruckus switch. They were checked with made-up replies in the same layouts, and have not yet been repeated on the real switches. See the [validation sheet](docs/validation.md).

### AV poll

- **AV poll** covers every switch in the list unless you highlight some first. The button shows how many it will poll.

### HP/Aruba

- Neighbours are named when the switch shortens its LLDP table. Live reads the full report for those ports with `show lldp info remote-device PORT`. The Map can then join both ends of the link, and a VLAN trace can cross it.
- PoE ports are read on firmware that adds a **Pre-std Detect** column.
- `DSCP-based Prioritization : Disabled` is recognised.
- A VLAN shows snooping as off when the switch says **IGMP is not enabled**.

### Ruckus

- Port names are shown in full instead of being cut to 15 characters. Comparing with an older poll does not report the longer name as a change.
- A VLAN shows no multicast groups, instead of unknown, when the switch counts none.

### Map and Compare

- A neighbour report that names nobody no longer marks the port as shared with conflicting reports. The link stays unconfirmed.
- Compare no longer reports a neighbour change when only its IP address appears or goes missing. An unreadable report is not counted as a change either.
- Before and After start with the part of a neighbour that differs, so a long name cannot hide it.

### Window

- A long neighbour platform no longer pushes the VLAN beside each MAC out of view.
- The page buttons respond to accessibility tools, not only to a click or the keyboard.

### What we tested

All 1,082 offline tests passed on an Apple Silicon Mac with Python 3.14 and again with Python 3.12, using simulated switches.

The [package trial](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52982355611) passed on Windows Server 2022 x64 and on macOS 15 with Apple Silicon and Intel. Both Macs passed all 1,082 tests. Windows passed 1,080 and skipped two. One needs permission to create links and the other checks Mac file permissions. Some simulated SSH checks logged connection resets on Windows.

All three packaged apps passed the startup checks. The Windows EXE also opened in a Windows 11 ARM virtual machine, and the Apple Silicon app opened from its disk image with a macOS sandbox warning. We verified the checksums, the Windows executable type, both Mac signatures and the declared macOS minimum. Apart from Live's own code, the modules in each package match v2.2.1.

This version has not been used with a real switch. Cisco switches, optics, split Ruckus ports, restricted logins, live traffic, manual installation, file pickers, physical Windows PCs, power loss and macOS 12 to 14 remain untested.

---

## v2.2.1 (Stable) · Ruckus links, encrypted saves and review fixes

31 December 2026. [Download v2.2.1](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v2.2.1) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 checksum. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

These fixes come from a full review of the code added between v1.6.0 and v2.2.0.

### Map, Trace a VLAN and AV checks

- Links between Ruckus switches appear again in the Map, traces, Fibre health and AV peers. FastIron sends a MAC address as its port ID, so Live uses the port description if the polled neighbour has a port of that name.
- The AV check recognises Ruckus uplinks again and reports DSCP reset and fast leave faults on them. It uses the LLDP capabilities a device has enabled, not those it merely supports.
- Two reports that name the same switch no longer count as a conflict.
- A trace can verify uplinks that carry only tagged VLANs, hops on Cisco and HP/Aruba switches, and older FastIron LAGs that have no row of their own. Cisco and HP/Aruba polls read no spanning tree state, so those hops say that forwarding was not read.
- A trace reports a port in a different VLAN as **Excluded**. Phones no longer hide the reason a trace stopped.
- If a poll includes a Ruckus switch, two Cisco switches that see each other only over CDP are drawn with a dashed line, and a trace does not verify that hop. Ruckus switches pass CDP on by default, so one could sit between them. With LLDP on both Ciscos, Live can verify the link.
- A trace can verify a Cisco port-channel whose members do not repeat its native VLAN. If a VLAN is missing from a trunk and the native VLANs also differ, the trace names both.
- A trace left open while a retry finishes keeps the ports you chose. Links in polls saved before v1.0.0 carry the same port warning as those saved before v1.6.0.
- A Cisco port that drops out of its port-channel stays listed with it and shows its state, such as Down, Suspended or Standalone. Before, the bundle looked complete without it. A Cisco trunk that is down is no longer shown as an access port.
- AV findings list different active queriers on one VLAN as a suspected fault. ProCurve replies such as **This switch is Querier** and **No Querier detected yet** are read.
- Ruckus multicast groups are read when tracking is on. HP/Aruba IGMP tables with a high priority column no longer show snooping as disabled.

### Encrypted workspaces

- Polls with any collection note, or with an unusual typed address, can be saved. The documented 16 MiB limit now applies, and Live says when a poll is over it. If the switch list holds an entry that cannot be saved, Live names it before you type a passphrase.
- A new copy of an open workspace starts with its switch list selected. Live says so when the list is left out.
- Suggested filenames include the date and time, so a second save no longer clashes with the first.
- A good copy still opens if an interrupted save left its temporary file behind.
- v2.2.0 can refuse copies saved by v2.2.1. Open them in v2.2.1 or later.

### Polling and port readings

- Ruckus switches with no enable password can be polled when the login lands at `>`.
- If a switch closes the session after login, Live says so and no longer blames the address.
- More refusal messages are recognised. A running configuration reply with no configuration in it is noted, so Compare does not report its VLANs as removed.
- FastIron PoE and optic reads wait up to 30 seconds for a slow reply. Optics are skipped only if the PoE read timed out or failed.
- Cisco port names with four numbers, such as Te1/1/0/1, show their optics and PoE.
- An empty FDP reply no longer marks a Ruckus switch incomplete. Neighbour names, ports and platforms are shown as the device sent them, including long text that wraps over several lines.
- Ruckus ports split by a breakout cable, such as 1/2/4:1, are read with their VLANs, MACs, neighbours, optics and counters. Cisco 50G and 400G ports are matched to their configuration and neighbours.
- Counter checks on Ruckus switches no longer fail when the prompt arrives late. Cisco ports that the switch has shut down can be read.
- A Cisco PoE port over its police limit keeps its measured draw. A Ruckus optic with no light keeps its alarm, and a message between two optics no longer hides the rows after it.
- If a poll retries after you approve new SSH keys, the result covers both parts. A dialog that is open at the time keeps the keyboard.

### Find a device, Compare and Excel

- **Find a device** suggests likely access ports on HP/Aruba switches. Two spellings of a device's name no longer count as an address conflict.
- Compare treats different spellings of a neighbour's port as the same port. With polls saved before v1.6.0 it compares only the device and address. A nameless LLDP device no longer hides a moved Cisco uplink.
- AV comparison lists a removed DSCP trust, QoS policy or querier setting as a change if both configurations were read in full.
- The Excel Summary lists switches that failed to poll and names unfinished PoE and optic reads.
- Cisco port-channels are counted as LAGs, not ports, in Results, Map, Compare and the Excel Summary.
- Long lists on the IGMP and QoS sheets break between ports and never inside a number. A tagged VLAN list too long for one cell continues on the next row.
- On a Mac, new exports and saved polls get normal file permissions, so colleagues can open them in a shared folder. A file you replace keeps the permissions it had. Live still refuses to save over a link to another file, and now says so.
- **Find a device** fits the window when you resize it. The Map zooms smoothly with a trackpad.
- Closing the window while **Address data** is open from **Find a device** now quits the app.

### What we tested

All 1,062 offline tests passed on an Apple Silicon Mac with Python 3.14 and again with Python 3.12. Each fix has its own test. We also compared 125 public switch captures with v2.2.0, and checked links and VLAN traces in saved polls from real Ruckus switches.

The [package trial](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52950394744) passed on Windows Server 2022 x64 and on macOS 15 with Apple Silicon and Intel. Both Macs passed all 1,062 tests. Windows passed 1,060 and skipped two. One needs permission to create links and the other checks Mac file permissions. Some simulated SSH checks logged connection resets on Windows.

All three packaged apps passed the startup checks. The Windows EXE also opened in a Windows 11 ARM virtual machine, and the Apple Silicon app opened from its disk image with a macOS sandbox warning. We verified the checksums, the Windows executable type, both Mac signatures and the declared macOS minimum. Apart from Live's own code, the modules in each package match v2.2.0.

Physical switches, restricted logins, live traffic, manual installation, file pickers, physical Windows PCs and power loss remain untested. The exact wording of some replies, such as FDP switched off or PoE not supported, has not been confirmed on a switch. Neither has the layout of split Ruckus ports.

Polls saved by v2.2.0 or earlier do not record Cisco ports that had dropped out of a port-channel. Poll again to see them.

---

## v2.2.0 (Stable) · Encrypted workspaces

30 December 2026. [Download v2.2.0](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v2.2.0) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 checksum. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

### Encrypted workspaces

- Save a historical poll, a separately reviewed switch list or both in a new passphrase-protected `.pintlive` file. Each copy is checked before it appears under its final name.
- Open a fresh session with blank logins. Review targets before use and lock the workspace when you finish. Unlocking does not poll switches.
- Convert compatible poll JSON without changing the original. Keep using ordinary poll and Excel formats. The encrypted session warns before plaintext exports or copying and protects workspace files from accidental replacement.
- Keep the passphrase separately. There is no reset or recovery key. Files you previously saved or exported stay as they were.

See [Encrypted workspaces](docs/encrypted-workspaces.md) for what is included, storage limits and recovery guidance.

### What we tested

All 977 eligible offline checks passed, including 54 workspace checks. Five SSH loopback tests were excluded locally.

The [separate synthetic interoperability trial](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52856539510) exchanged poll-only, switch-list-only and combined files between Windows x64, Apple Silicon and Intel Mac. All 18 cross-platform reads and nine same-platform reads passed. All 54 attempts using a wrong passphrase or an altered file were rejected. The trial used an automated test entry point that is excluded from the release builds.

The [production package trial](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52860634320) passed on Windows Server 2022 x64 and macOS 15 on Apple Silicon and Intel. Both Mac runners passed all 982 tests. Windows passed 981 and skipped the filesystem link and pipe test because creating symlinks can require extra privileges. The hosted runs included five simulated SSH tests.

All three packaged apps passed the standard startup checks. We verified their checksums, the Windows executable type, both Mac signatures and the declared macOS minimum. Inspection confirmed the workspace and encryption modules were present and the trial module and option were absent. The Apple Silicon app also passed from the mounted DMG. macOS printed a sandbox extension warning during that check. Some simulated SSH checks logged connection resets and GitHub warned about the JavaScript runtime used by build actions. These checks passed.

Physical switches, customer files, manual file-picker interactions and power loss remain untested.

---

## v2.1.3 (Stable) · Limit saved failure details

30 December 2026. [Download v2.1.3](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v2.1.3) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 checksum. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

### Diagnostic privacy

- When a switch cannot be read, Live reports a recognised reason or a general failure message. It keeps driver error text out of saved failure reasons and uses fixed warnings when it cannot confirm enable mode. A read timeout after login is distinct from a connection timeout.
- Opening an older poll replaces unrecognised failure reasons in memory. Saving a copy leaves those details out of the new file. Opening the original leaves it untouched.
- The Excel controls now explain that exports include all collected switches and ports, even rows hidden by filters. Matching IP addresses and hostnames from ARP or DHCP imports are included. Both saved polls and workbooks are unencrypted and can contain network details. Review them before sharing.

### What we tested

All 923 eligible offline tests passed, including nine new privacy checks. Synthetic driver details stayed out of tested failures, saved polls and workbooks. Both themes passed the raw export warning and cancellation checks. Five SSH loopback checks were excluded locally.

In the [three package trials](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52795424738), Windows x64, Apple Silicon and Intel Mac each passed 928 hosted tests, including five SSH loopback checks. The SSH test server logged two connection resets on Windows and one on each Mac. All three packages opened in both themes and passed the simulated counter check. The Windows EXE also passed in a Windows 11 ARM virtual machine. The Apple Silicon app passed locally with no Qt errors, although macOS logged a sandbox warning on launch.

Physical switches, real customer data and live traffic remain untested.

---

## v2.1.2 (Stable) · Verify release files before publication

30 December 2026. [Download v2.1.2](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v2.1.2) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 checksum. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

### Release verification

- The publisher checks that the workflow request, tested commit, checkout and release tag agree. A rerun cannot reuse an earlier publication request. Package trials remain separate.
- Before publishing, Live checks the draft title and notes against the tested source and verifies all three packages and their checksum files by name, upload state, size and SHA-256. A discrepancy stops publication and leaves the draft for review.

### What we tested

All 914 eligible offline tests passed, including 23 checks of the publisher and workflow. Mocked GitHub responses covered moved tags, stale requests, changed notes, missing files and replaced uploads. Five SSH loopback tests were excluded locally.

In the [three package trials](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52787249655), Windows x64, Apple Silicon and Intel Mac each passed 919 hosted tests, including five SSH loopback checks. The Windows test server logged a connection reset during the SSH checks. All three packages opened in both themes and passed the simulated counter check. The Windows EXE also passed in a Windows 11 ARM virtual machine. The Apple Silicon app passed locally with no Qt errors, although macOS logged a sandbox warning on launch.

Physical switches, real customer data and live traffic remain untested.

---

## v2.1.1 (Stable) · Keep address imports with the right site

30 December 2026. [Download v2.1.1](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v2.1.1) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 checksum. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

### Changing sites

- When opening a saved poll or replacing a poll, review loaded ARP and DHCP files first. **Clear imports** is the default. It removes old address matches from Results, Find a device and Excel without deleting the original files.
- Choose **Reuse imports** for the same site and collection period, or **Cancel** to keep the current session. A cancelled or unreadable Open leaves the previous poll and imports intact.
- Retry keeps imports for the same targets and asks again for a changed switch address. If you move to another site using the same addresses, start a new poll or use **Address data → Clear all**. Comparing polls leaves the imports alone.
- Saved polls still exclude address imports. Workbook columns and file formats are unchanged. See [DHCP and ARP imports](https://github.com/ReeceRRG12/PiNT-Live/blob/v2.1.1/README.md#dhcp-and-arp-imports).

### What we tested

All 895 eligible offline tests passed, including 10 new privacy tests. Five SSH loopback tests were excluded locally. We used two simulated sites with matching MAC addresses and checked all three choices in both themes. With the default choice, the first site’s imported IP addresses and hostnames stayed out of the second site’s Results, Find a device and Excel workbook.

In the [three package trials](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52778668136), Windows x64, Apple Silicon and Intel Mac each passed 900 hosted tests, including five SSH loopback checks. The Windows and Intel Mac test servers logged connection resets during the SSH checks. All three trial packages opened in both themes and passed the simulated counter check. The Windows EXE also passed in a Windows 11 ARM virtual machine. The Apple Silicon app passed locally with no Qt errors, although macOS logged a sandbox warning on launch.

Physical switches, real customer data and live traffic remain untested.

---

## v2.1.0 (Stable) · Neighbour evidence

30 December 2026. [Download v2.1.0](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v2.1.0) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 checksum. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

### Reading neighbour reports

- Read combined and split FastIron detail with the existing read-only commands. Keep the mixed CDP/FDP source, outgoing port ID and uncertainty visible. Blank fields, VLAN suffixes and version text no longer supply spurious port matches.
- Keep indirect sightings, unsupported protocols and endpoint advertisements out of physical confirmation. Group supporting reports by exact port pair and preserve competing evidence in Map. Carry these limits through AV, VLAN traces and optical comparisons.
- Search and inspect LLDP-MED device type, advertised voice policy and power in Results and Map for supported FastIron and Cisco detail. Keep optional fields in saved polls. Leave configured VLANs, measured power and Excel columns unchanged.
- Correct the healthy synthetic replay to distinguish an explicitly empty FDP table from missing output. Add [source notes and coverage limits](docs/discovery.md) plus synthetic parsing, compatibility and UI checks. EDP, SONMP/TDP and ProCurve MED detail remain unsupported.

### What we tested

All 885 eligible offline tests passed, including 34 new discovery checks. The local run excluded five SSH loopback tests. We opened saved polls and checked Map and Results in both themes. All 26 earlier synthetic polls reopened. The maps, cell values and links across 178 Excel sheets matched v2.0.0.

In the [three package trials](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52767816564), Windows x64, Apple Silicon and Intel Mac each passed 890 hosted tests, including five SSH loopback checks. All three packages opened in both themes and passed the simulated counter check. The Windows EXE also passed in a Windows 11 ARM virtual machine. The Apple Silicon app passed locally with no Qt errors, although macOS logged a sandbox warning on launch.

Physical switches, restricted logins and live traffic remain untested.

---

## v2.0.0 (Stable) · AV comparison

30 December 2026. [Download v2.0.0](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v2.0.0) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 checksum. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

### Using AV comparison

- Open **Compare → AV comparison** when either poll has AV evidence. Review configuration, observations and transient group membership separately. Inspect each side’s VLAN selection, version and sample time, then select a row for the readings and next check.
- Compare IGMP snooping, queriers, query intervals, router ports and fast leave. Inspect QoS trust, policies, mappings, scheduling and inferred DSCP handling at global, bundle and interface scopes. Keep parent policies visible.
- **Coverage** explains missing reads, different scopes, ambiguous ports and ordinary polls. Only comparable readings count as changes. Group membership cannot prove stream delivery.
- Added [two synthetic poll pairs](scripts/av_compare_example.py) and a [walkthrough](docs/av.md#compare-two-av-polls). Ordinary inventory comparison, switch commands, saved polls and Excel layouts are unchanged.

### What we tested

All 851 eligible offline tests passed, including 101 focused checks. The local run excluded five SSH loopback tests. We checked Open, Compare, the four AV categories and keyboard navigation in both themes. All 26 synthetic polls round-tripped. Cell values and hyperlinks matched v1.9.0 across 186 Excel sheets.

In the [three package trials](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52759148036), Windows x64, Apple Silicon and Intel Mac each passed 856 hosted tests, including five SSH loopback checks. The Windows test server logged a connection reset during the host key approval test. All three packages opened in both themes and ran the simulated counter check. The Windows EXE also passed in a Windows 11 ARM virtual machine. The Apple Silicon app passed locally with no Qt errors, although macOS logged a sandbox warning on launch.

Physical switches, restricted logins and live traffic remain untested.

---

## v1.9.0 (Stable) · Multicast groups

30 December 2026. [Download v1.9.0](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v1.9.0) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 checksum. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

### Using Multicast groups

- Open **Map → Multicast groups** with a fresh or reopened AV poll. Search by VLAN, group or source. Inspect reported member ports, router ports, active querier, snooping and switch poll times. Return to a unique port or inspect the reporting switch when the port is unknown or ambiguous.
- Keep shared uplinks, bundles and individual member ports distinct. Combine repeated port sightings within a switch, VLAN and group. Show explicit sources, wildcard and exclusion evidence separately. Membership does not establish successful stream delivery.
- Recognise wrapped group rows in selected Cisco IOS, FastIron and HP/Aruba ProCurve formats. Keep empty results, gaps, unsupported reads and unclassified legacy evidence visible. Limit expansion of port ranges and flag an incomplete index. Ordinary polls remain usable without inferred membership.
- Results now separates unknown link states from Down in the filter, totals and port colours. Missing bundle readings stay unknown when member evidence is insufficient. Excel flags unknown links separately and records the number of physical ports with unknown states in Summary → Collection notes without moving any columns.
- Added [three synthetic examples](scripts/multicast_example.py) and [instructions](https://github.com/ReeceRRG12/PiNT-Live/blob/v1.9.0/README.md#multicast-groups). Existing read-only commands, saved poll format and Excel layout are unchanged.

### What we tested

All 817 eligible offline checks passed locally. The five SSH loopback tests were excluded. We checked Map, Results and Excel using synthetic polls and both themes. We compared 154 worksheets from 22 reopened polls against v1.8.0. Only nine cell values changed, all for the unknown link correction. All 364 hyperlinks matched.

In the [three package trials](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52752557376), Windows x64, Apple Silicon and Intel Mac each passed 822 hosted tests, including five SSH loopback checks. All three packages opened both themes and ran the simulated counter check. The Windows EXE also passed in a Windows 11 ARM virtual machine. The Apple Silicon app passed locally with no Qt errors, although macOS logged a sandbox warning on launch.

Physical switches, restricted logins and live traffic remain untested.

---

## v1.8.0 (Stable) · Trace a VLAN

30 December 2026. [Download v1.8.0](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v1.8.0) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 checksum. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

### Using Trace a VLAN

- Open **Map → Trace a VLAN** to choose two known ports and one VLAN. Search the loaded or reopened poll without contacting switches. Review bounded routes and loops, one-sided reports, unreadable switches and alternatives.
- Inspect each hop’s outgoing and incoming ports, tag and native VLAN evidence, raw PVID, link and forwarding state. Parent bundle readings and individual member states stay distinct.
- The trace selects the first supported issue or gap and identifies the last consecutively verified hop. Jump to either end on the map. Matching configuration alone cannot prove delivery.
- Try the [six offline examples](https://github.com/ReeceRRG12/PiNT-Live/blob/v1.8.0/README.md#trace-a-vlan) using the [synthetic poll generator](scripts/vlan_example.py). The poll format, collectors and workbook layout are unchanged.

Use **Previous** and **Next** to compare routes. Live checks up to 12 routes, 16 links per route, 1,024 visits and 4,096 link inspections. It flags loops and limits. One-sided reports leave a gap. A switch that did not answer cannot connect two paths. An active link does not establish forwarding.

### What we tested

All 786 eligible local offline checks passed. The five SSH loopback tests were excluded. All 17 synthetic polls reopened in both versions and all 120 exported worksheets matched v1.7.0 for cell values and links. We checked both themes and navigation to the ports on the map.

The [three package trials](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52744842417) each passed 791 tests, including the five hosted loopback SSH checks. The Windows x64, Apple Silicon and Intel Mac packages each opened both themes and exercised the simulated counter worker. The Windows EXE also passed in a Windows 11 ARM virtual machine. The Apple Silicon app passed locally with no Qt errors, although macOS logged a sandbox warning on launch.

Physical switches, restricted logins and live traffic remain untested.

---

## v1.7.0 (Stable) · Find a device

30 December 2026. [Download v1.7.0](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v1.7.0) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 checksum. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

### Using Find a device

- In **Results**, choose **Find a device** or **Find** in a narrow window. Search a loaded poll by complete MAC, IP address or hostname without contacting any device.
- See each switch, port, VLAN, MAC, switch poll time and available address evidence. Import ARP or DHCP data from the search and return to your query. Earlier matches remain visible when imports disagree. Saved polls keep their existing format and exclude imported addresses.
- Inspect the evidence for a likely access port alongside bundles, uplinks and shared segments. Conflicting locations, duplicate names, incomplete data and old readings can prevent a suggestion. Saved polls are historical and failed switches are identified.
- Select **Show port** or **Show on map** to inspect a resolved sighting. Try both examples in the [offline walkthrough](https://github.com/ReeceRRG12/PiNT-Live/blob/v1.7.0/README.md#find-a-device).

A likely access port needs an active link with one dynamically learnt MAC. Live treats a switch sampled more than five minutes before the newest response as stale. Check the site and date of each import. Clear old imports before changing sites. Missing evidence cannot prove a device is absent.

### What we tested

All 763 eligible local offline tests passed, including synthetic ARP and DHCP data, multiple MAC formats, duplicate names, stale evidence, conflicting sites, failed switches, saved polls, Excel output and navigation in both themes.

The [three package trials](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52695536230) passed all 768 tests on each of Windows x64, Apple Silicon and Intel Mac, including five loopback SSH tests. Each package opened both themes and exercised the offline counter worker. We also launched the Windows x64 EXE in a Windows 11 ARM virtual machine and the Apple Silicon app locally. Both passed. macOS logged a sandbox warning when opening the app from the read-only disk image.

We opened the same 11 synthetic polls in v1.6.0 and v1.7.0, including both Find a device examples. Cell values and links matched across all 86 worksheet comparisons.

No physical switches, live DHCP servers or customer data were used for these checks.

---

## v1.6.0 (Stable) · Fibre health

30 December 2026. [Download v1.6.0](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v1.6.0) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 checksum. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

### Using Fibre health

Turn on **Fibre** before an ordinary or AV poll. Live can request digital optical monitoring on supported Ruckus FastIron, Cisco IOS and IOS XE, and HP/Aruba ProCurve switches. It uses the existing session and sends at most two read-only commands per switch. The option resets on a new poll. Retry keeps the selection for the same target and vendor.

- Open **Results → Fibre health**. Search by switch, port or model and filter by state. Select a row for the sample time, command, module type or product ID when available, signed Tx and Rx in dBm, temperature, laser bias and voltage. Numbered lanes stay separate.
- Inspect the module flags and reported high and low warning and alarm limits. An ungraded reading remains visible. Live separates absent modules, non-optical media, unsupported diagnostics, stale readings, denied commands and incomplete evidence. A low signal alone cannot establish the cause.
- Compare each measured direction on unambiguous, reciprocal physical links in Map. Live avoids guessing bundle members or lane alignment. It withholds stale comparisons and readings more than five minutes apart. Jump to either port in Results. The compact layout keeps all four tools available beside port details.
- Save and reopen the evidence or follow the **Fibre health** link from Excel Summary. The new sheet includes numeric values, units, limits, times, sources, comparison directions and gaps. Polls without optical data omit the new sheet. Optical command replies and inventory serials are excluded.
- A clearly unsupported PoE command allows the separately selected optical read to proceed. A refused or interrupted PoE read stops it. Timeouts leave the ordinary inventory available.

### Diagnostic corrections

- Map checks qualified names, explicit port identifiers, descriptions and incomplete neighbour reports. Conflicting claims and duplicate inventory rows no longer select an arbitrary connection or Results row. Older FastIron reports without reliable port attribution remain visible with a warning.
- Power planning withholds unreliable FastIron subtotals. ProCurve checks stack membership and keeps compatible brief free-power readings. Cisco joins case variants and shows port state changes alongside earlier denials.
- Suspect ports recognises Cisco Ethernet aliases and rejects ambiguous ProCurve speed modes. A changed effective login requires a fresh poll. A refusal ends a counter check even alongside valid data. Device descriptions containing refusal words no longer invalidate a power table. Counter clears and possible resets across gaps suppress unreliable changes and rates.
- Fibre health retains explicit alarms from truncated rows and unnumbered module alerts. Incomplete lane evidence prevents ambiguous comparisons. Saved readings and model sources are checked against their command outcomes and times. Stop preserves completed inventory when optional checks are interrupted.
- The release workflow pins all three builds to one commit and checks the tag, new draft and asset list before publication. Existing releases and drafts stop the workflow.

See the [offline example and vendor support](docs/fibre.md). This release includes the optical collector, saved evidence, workbook and Qt views, a [synthetic example](scripts/fibre_example.py), regression tests and updated desktop builds.

### What we tested

All 751 eligible local offline checks passed. The [native package trials](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52645206597) passed all 756 tests on each of Windows x64, Apple Silicon and Intel Mac, including five loopback SSH tests. Each package opened both themes and exercised the offline counter worker. We also ran the Apple Silicon app locally and the Windows EXE in a Windows 11 ARM virtual machine. Both new examples opened in v1.5.0. Of 55 older workbook sheets, 53 retained their values. IGMP and QoS now withhold ambiguous links between switches with repeated names. With unique names all 12 sheets in that workbook matched v1.5.0.

Physical optics, restricted switch accounts, live AV networks and hardware-specific output remain untested.

---

## v1.5.0 (Stable) · Suspect ports

29 December 2026. [Download v1.5.0](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v1.5.0) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 checksum. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

### Using Suspect ports

- Open **Results → Suspect ports** after polling or opening a saved file. Search by switch, port or description and filter by finding. Select a row to see the reported mode, baseline, evidence and next check. The Results controls also fit beside the details panel in a narrow window.
- Choose a known-good poll or set an expectation for a physical port. A port expectation takes priority. A drop from 1 Gb/s to 100 Mb/s merits a check. An expected 100 Mb/s device is normal. Half duplex alone does not establish a mismatch at the other end. Disabled, down, unknown and unmeasured remain distinct. Incomplete or ambiguous comparisons cannot establish a match.
- After a fresh SSH poll, select up to four physical ports on one supported switch. **Read once** requests totals. **Watch 30 s** takes up to three samples per port, at least ten seconds between requests. The limit includes login. **Stop**, closing the view or changing site ends the reader. SSH host checks stay in force. A refusal stops collection without a retry. Saved files cannot start a connection.
- Compare CRC or FCS counts, errors and discards where reported. Only comparable intervals get changes and rates. A reset or wrap suppresses the calculation. A quiet last interval cannot hide an earlier rise in that watch. The documented layouts do not supply reliable link transition totals. Ambiguous Cisco output drop units stay unknown.
- Save the poll to keep expectations and up to 12 checks per switch, including times, units, gaps and command names. Raw replies and credentials stay out. Choose the known-good file again after reopening. Earlier builds ignore the additions and drop them when resaving.
- Excel links to **Suspect ports** and **Port counters** when applicable. The comparison uses the selected reference at export time. Each count has its own status, total, change and rate. Unknown readings stay blank. Long integers are stored as text to preserve precision.
- Added the [platform guide](docs/counters.md), [synthetic example](scripts/suspect_example.py), automated checks, desktop reader startup support and app and build version updates.

### What we tested

All 656 tests passed locally and on Windows x64, Apple Silicon and Intel Mac. The 49 new checks cover link assessments, counter parsing, refusal, reset, cancellation, saved polls and Excel. The Qt test fixture now follows the desktop app’s main-thread memory handling during export. Five repeated runs of the seven new interface tests passed.

Each trial package opened both themes, read a synthetic counter and stopped its worker during a blocked second read. We also opened the Apple Silicon trial on a Mac and the Windows EXE in a Windows 11 ARM virtual machine. A timed source run took three synthetic readings about ten seconds apart. Stop left no active watch.

The v1.4.0 reader opened new ordinary and combined samples. All 39 sheets from five older workbooks retained their values.

Physical switches, restricted accounts, firmware variations, real optical and copper links, live AV traffic and customer DHCP data were not tested. Physical Windows PCs, macOS 12 to 14 and manual installation remain unverified.

---

## v1.4.0 (Stable) · PoE headroom

29 December 2026. [Download v1.4.0](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v1.4.0) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 checksum. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

### Using PoE headroom

- Turn on **Include PoE** for the next normal or AV poll. Live can read Ruckus FastIron, Cisco IOS and IOS XE, and HP/Aruba ProCurve power tables on the existing session. Each switch gets at most two optional show commands. Power refusals and timeouts leave the ordinary inventory available. A retry only keeps the option for the same failed row, address and vendor.
- Open **Results → PoE headroom** to see individual pools, budget, draw, allocation, reported free power, observed denials, command times and evidence gaps. Select a physical port in Results or expand it on Map. Ambiguous matches stay unknown.
- Try a device count and watts each offline. Live subtracts existing reservations once, or starts with the switch's reported free watts if the allocation calculation is unavailable. A shortfall is shown explicitly. A single-supply failure estimate requires a known allocation and a reported failover budget for the same pool. Check port limits and available sockets separately.
- Saved polls preserve units, timestamps and missing readings. Invalid optional readings now show the damaged-file message on Python 3.12. Excel adds a linked PoE summary and power columns after the existing per-port columns. Older polls remain usable. Older builds ignore power readings and drop them when resaving.
- Added a [synthetic example](https://github.com/ReeceRRG12/PiNT-Live/blob/v1.4.0/scripts/poe_example.py), [support guide](https://github.com/ReeceRRG12/PiNT-Live/blob/v1.4.0/docs/poe.md), automated checks and local app and build version updates. Adjusted the switch entry hint and compact Results controls for smaller windows.

### What we tested

The synthetic 370 W pool had 280 W allocated and 210 W drawn. Six new 15 W reservations used the remaining 90 W exactly. A seventh left a 15 W shortfall. We checked separate stack members, mixed units, denied ports, refusal, interrupted reads, older polls and both Qt themes. The v1.3.0 reader opened the new ordinary and AV samples. All 22 existing Excel sheets kept their values after a round trip.

GitHub ran 607 tests, including 41 PoE checks, on Windows x64, Apple Silicon and Intel Mac. All three packaged apps opened in both themes. We also opened the Apple Silicon trial on a Mac and the x64 EXE in a Windows 11 ARM virtual machine.

Physical switches, real power-supply failures, restricted logins and firmware variants still need field checks. We have not tested this release on physical Windows PCs or macOS 12 to 14, or with live AV traffic, real DHCP exports or manual installations.

---

## v1.3.0 (Stable) · Interactive switch map

29 December 2026. [Download v1.3.0](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v1.3.0) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 checksum. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

### Using the map

- Explore fresh and saved polls on **Map** beside Results. Drag to pan, zoom with the wheel or buttons and use **Fit** to see every switch. Search switches, addresses, ports and protocols. Use **⌘/Ctrl + 4** to open Map and **⌘/Ctrl + F** to search it.
- Select a switch or connection with the mouse or keyboard. Expand a bundle to inspect its physical members and reported states. **Show in Results** opens the selected port, including when its switch was collapsed or a filter hid the row.
- Matching LLDP, CDP and FDP reports from both directions produce one solid line. One-sided or partly confirmed reports use dashed lines. Separate parallel links stay separate. Expand the neighbour reports to check the original directions and port identifiers.
- Unread switches remain unknown. Ambiguous names, unmatched ports and missing peers stay visible in the list without a guessed connection. Shared matching recognises shorter FastIron Ethernet port names and avoids matching dotted chassis IDs as hostnames or using an unknown address to choose between namesakes.
- The map works from the loaded inventory, including ordinary polls with no neighbour records. It adds no network queries or monitoring. Missing reports cannot establish that a cable is absent. Saved poll and Excel formats are unchanged.
- Added a [synthetic example](https://github.com/ReeceRRG12/PiNT-Live/blob/v1.3.0/scripts/map_example.py) and offline tests. Updated local application, build and trial version references.

### What we tested

The synthetic example kept a two-member bundle, a separate parallel link, a one-sided neighbour and an unread switch after saving and reopening. We tested repeated names, conflicting addresses, missing ports, retries and empty polls. The native Mac walkthrough used both themes with socket and DNS calls blocked. v1.2.1 and v1.3.0 opened each other's ordinary and AV examples. We compared all 22 Excel sheets.

GitHub ran 566 tests and opened the packaged app in both themes on Windows x64, Apple Silicon and Intel Mac. We also opened the Apple Silicon trial on a Mac and the x64 EXE in a Windows 11 ARM virtual machine.

We haven't tried this version on physical switches, physical Windows PCs or macOS 12 to 14. Restricted logins, live AV traffic, real Windows DHCP exports and manual installation still need field checks.

---

## v1.2.1 (Stable) · Safer saves and clearer switch results

28 December 2026. [Download v1.2.1](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v1.2.1) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 checksum. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

### Saving and comparing polls

- Excel exports and saved polls now finish writing to a separate file before replacing your previous result. A failed write leaves the previous file in place. Saving a poll also leaves unrelated temporary files alone.
- Polls record the time zone offset when each switch answers. Changing time zone before saving keeps the original instant. Live explains when a saved file has an invalid format version.
- Compare skips apparent removals when a port row is unreadable or a neighbour or bundle command failed. It still shows confirmed Cisco port-channel VLAN changes, even when the channel summary was refused.
- Searching for a VLAN and comparing tagged lists use VLAN numbers separately from names. Names containing numbers, commas or brackets no longer create extra VLANs.

### Switch details

- Live flags empty inventory replies and page breaks. It leaves paged tables out of the results. An unfinished Cisco interface section no longer supplies guessed trunk settings. Earlier complete interface sections remain usable if the reply has no page break.
- Cisco IOS and IOS-XE recognise more port states, private VLAN layouts, wrapped MAC lists, active bundle members and software and model details. Neighbour details retain more of the reported device name, remote port, platform and capabilities.
- HP/Aruba matches port and trunk names across commands regardless of capitalisation. Trunk health includes down members. Conflicting membership stays blank. A MAC with no reported entry type is no longer labelled dynamic. LLDP retains more visible port and device names.
- Ruckus and Brocade FastIron recognise shorter port numbers and wrapped member lists. Comma-separated ports remain supported. Live prefers the switch's reported members over a partial configuration. It warns about repeated physical ports or shifted columns and avoids using a MAC's age as its type. A command echo or a port name containing the switch name no longer ends a reply early.

### Address imports and AV checks

- Invalid IP and MAC cells are skipped. Merging files keeps track of address changes and uncertain assignments. Selecting reservations no longer brings back an expired lease explicitly marked as unreserved.
- DHCP imports handle quoted names, short rows with optional fields, more line endings and unfamiliar status text. Live flags files with more values than headings to help catch shifted lease details.
- AV checks keep querier addresses, snooping state and fast leave settings with the right VLAN. Live recognises more multicast groups, router ports and policy names. It withholds conclusions when it cannot confirm a member’s allowed VLANs, switch participation or the HP priority settings.

### Using the app

- Failed starts no longer leave polling, export or update controls busy. A new AV poll clears stale row status. The vendor selector announces its current choice.
- Opening an editor cancels a pending close after export. The AV report, SSH key review and licences adapt when the window changes size. The raw export warning describes sensitive data that may be present even with restricted access.

The Excel layout and saved poll format are unchanged. You can open v1.2.0 polls. Reopening a file cannot recover details the original poll missed. The minimum systems remain macOS 12 and Windows 10 version 1809.

### What we tested

We used simulated switches to check polling, saved files, comparisons and Excel exports. GitHub ran 551 tests and opened the packaged app on Windows x64, Apple Silicon and Intel Mac.

We haven’t tested this version on physical switches. Ruckus enable prompts, HP/Aruba Operator logins and restricted Cisco accounts still need field checks. We also haven’t tested live AV traffic, real Windows DHCP exports, manual installation, physical Windows PCs or macOS 12 to 14.

---

## v1.2.0 (Stable) · SSH host keys, enable passwords and Cisco VLANs

26 December 2026. [Download v1.2.0](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v1.2.0) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 file. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

### Before your first poll

- **Verify new switches.** Live stops before SSH authentication. After the poll, one list shows each new address, key type and SHA-256 fingerprint. Nothing starts selected. Verify fingerprints with the device administrator, then trust the matching switches. Live saves their public keys and retries just those rows, keeping any successful results and AV VLAN choices.
- **Check every changed key separately.** Compare the saved and new fingerprints. A reset, replacement or reuse of an address at another site can explain a change. It can also mean the wrong device answered. Cancel is the default. Live checks keys on ordinary polls, AV polls, Retry and automatic reconnects. An unreadable key file blocks SSH. Telnet still sends credentials in plain text.
- **Enable password** is optional on the shared login, individual switches and groups. Live keeps both passwords in memory. It reports a rejected enable password without automatically resubmitting it. HP/Aruba uses the login name for a Manager username challenge. A Cisco login at `>` without an enable password keeps readable results with a warning.

### Cisco visibility

- Live runs `show privilege` on IOS and IOS-XE. If level 15 cannot be confirmed, the collection notes warn that `show running-config` may hide settings. Visible VLANs remain available. Hidden settings no longer imply native VLAN 1, all VLANs allowed, or no voice VLAN. Compare skips unknown values.
- The same rule covers AV port channels and C9300 DSCP preservation. A native VLAN alone cannot establish that an uplink carries it. Restricted command views may still hide lines at level 15.
- **Polls saved by older versions may contain guessed VLAN or DSCP values.** Opening them does not correct those values. Poll again with suitable read permissions before relying on a baseline.

### Packaged builds and checks

The three packages use Python 3.12.16 from [Astral's 15 December standalone builds](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215) with pinned SHA-256 checksums and Qt 6.9.3. The build includes the updated Python licence, records the Python version during startup checks and checks that every bundled Mac binary targets macOS 12 or earlier.

Local checks use simulated switches. Confirm a Ruckus enable challenge, an HP/Aruba Operator login and a restricted Cisco command view on real devices before relying on the results.

---

## v1.1.0 (Stable) · IGMP and QoS for AV networks

26 December 2026. [Download v1.1.0](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v1.1.0) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer versions require macOS 12 or later, or Windows 10 version 1809 or later.

From v1.0.0 onwards, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a SHA-256 file. Windows builds are unsigned. Mac apps are ad hoc signed and have no Apple notarisation.

### AV network checks

- **AV poll** runs additional read-only show commands only on highlighted switches. Enter AV VLANs and specify which expect an active querier. AV retries retain the scope and use selected failed rows. Ordinary inventory polling is unchanged.
- **Ruckus FastIron, Cisco IOS/IOS-XE and HP/Aruba ProCurve** collect IGMP and QoS evidence alongside existing inventory. AV polls add Cisco EtherChannel, CDP and LLDP details and HP LLDP. A failed optional command leaves missing information unknown.
- **AV findings** in Results separate observations, unknowns and suspected faults. Search by switch, VLAN or policy. Review both ends of likely uplinks, including active aggregate members, explicit best-effort DSCP rewrites, inconsistent snooping, missing active queriers and potentially unsafe fast leave. Missing trust alone never triggers a fault.
- **Excel and saved polls** retain AV scope and parsed evidence. The new IGMP and QoS sheets link from Summary and include findings, next checks and filterable inventories. AV polls discard raw output. Existing saved polls and ordinary exports still work.
- The [offline example and hardware checklist](docs/av.md) cover healthy and faulty three-vendor networks. Compare continues to cover ordinary inventory. Use the same polling mode on both sides of a cutover.

### Interpreting the evidence

Live keeps configured settings separate from observed state. The uplink check considers neighbours, trunks, logical links, member policies, inherited settings and known defaults. It looks for explicit rewrites of DSCP 34, 46 or 56 to best effort. Check the markings used by your Dante and AES67 endpoints. Only compare the same VLAN number across switches in the same broadcast domain.

### Checks

All 432 local tests passed, including 44 new AV tests. Synthetic switch output went through the pollers, parsers, saved polls, interface and Excel export. The faulty example reported four suspected faults and the healthy example reported none. Unsupported reads remained unknown. Real switches have yet to be tested. Confirm packet markings, queue counters, query elections and downstream listener behaviour before acting.

---

## v1.0.2 (Stable) · Switch details and VLANs in Excel

26 December 2026. [Download v1.0.2](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v1.0.2) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** This release needs macOS 12 or later, or Windows 10 version 1809 or later.

On v1.0.0 or v1.0.1, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a matching SHA-256 file. The builds are unsigned by a publisher and are not Apple-notarised.

### Fixes

- **HP/Aruba system details** keep the firmware revision separate from the base MAC address in two-column output. PiNT Live looks for the model in the system details, then for the product number in the configuration header. It leaves the model blank if neither is available.
- **Ruckus models** now include hardware lines beginning with `HW: Stackable ICX`.
- **Ruckus tagged ports and LAGs** now show their reported PVID when the configuration omits the untagged VLAN. Explicit membership takes priority. A tagged-only exclusion or a PVID already listed as tagged prevents the fallback. Compare reports LAG VLAN changes separately from physical port totals.
- **HP/Aruba descriptions** now use configured port and trunk names, including names applied to a range of ports. Results, Compare and Excel use the same names. HP and Ruckus parsers ignore implausibly large interface ranges.
- **Cisco voice VLANs and Excel** keep the voice setting separate from the data VLAN. Search and inspect voice VLANs in Results, or compare two complete access port settings. The new **MAC VLAN** and **Voice VLAN** columns appear at the end of each switch sheet. Learned VLANs follow the MAC addresses in order, including repeated addresses and empty positions for unknown VLANs.
- **Mac builds** retry disk image creation or verification after a `Resource busy` error. There are at most two retries, after one and two seconds. Other failures stop the build immediately.
- **Project maintenance** removes unused collector fields, imports and vendor flags, corrects the HP MAC format description and excludes Finder metadata from Git.

### Comparing saved polls

Existing polls still open. Compare ignores the old HP firmware field’s trailing base MAC address. Missing HP names, previously unrecorded Ruckus untagged VLANs and unknown Cisco voice settings do not count as changes. Poll again to capture those details.

### Checks

All 388 local tests passed on Apple Silicon with synthetic switch replies, saved polls, the Qt interface and Excel workbooks. A temporary Mac disk image was created and verified. Busy errors were simulated. Live switches have yet to be tested for this version.

---

## v1.0.1 (Stable) · More reliable poll comparisons and Excel data

26 December 2026. [Download v1.0.1](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v1.0.1) for Windows x64, Apple Silicon or Intel Mac.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** This release needs macOS 12 or later, or Windows 10 version 1809 or later.

On v1.0.0, use **Settings → Check for updates**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download the package manually.

Save your work and quit PiNT Live. Run the portable EXE on Windows, or open the DMG and drag PiNT Live into Applications on Mac. Each package has a matching SHA-256 file. The builds are unsigned by a publisher and are not Apple-notarised.

### Fixes

- **Cisco VLANs.** If a configuration ends partway through a trunk, Compare skips its uncertain VLANs. It still checks completed interfaces and access VLANs reported separately.
- **HP/Aruba trunks.** If the switch refuses to show its configuration, Compare no longer reports ports leaving a trunk just because the membership list is missing. It still recognises a change of trunk shown beside the port.
- **Cisco port status.** Monitoring and suspended ports stay in Results, Excel and saved polls. A change to either state no longer looks like a removed port. Monitoring counts as Up and Suspended counts as Down. Port details and Excel show the specific state.
- **Ruckus LLDP.** Several neighbours can share one local port. If a name or port description is missing, the advertised chassis or port ID can identify the neighbour.
- **Excel port totals.** Ruckus ports reporting `Disable` or `ERR-DIS` count as disabled and use the disabled row colour, matching Results.
- **ARP and DHCP imports.** Reading an Excel file now includes rows and columns beyond an incorrectly recorded worksheet range. This also preserves hostnames and IP assignments in those columns.
- **Retry.** A saved poll shows as unsaved if a retry changes a failed switch’s address or failure reason. Closing during a retry protects changed failure details, even if an earlier export finishes in the background. An identical failure or a retry stopped before anything changes leaves the saved status alone.

### Comparing with older polls

Existing poll files still open. If v0.9.4 or v1.0.0 recorded an incomplete Cisco configuration, Compare skips trunk VLAN changes for that switch because those files cannot identify the last complete interface. Older polls can also lack ports and neighbours that v1.0.1 now reads.

### Checks

All 355 tests passed locally on Apple Silicon, including 16 new tests covering the seven fixes with synthetic switch replies, saved polls, Excel files and the Qt interface. Live switches and a real Windows DHCP export still need field checks.

---

## v1.0.0 (Stable) · A new look for PiNT Live

Released 24 December 2026. [Download v1.0.0](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v1.0.0) for Windows x64, Apple Silicon or Intel Mac.

PiNT Live has a completely new interface. Polling, Excel exports and saved polls work as before, and this release also fixes missing data on Ruckus and HP/Aruba switches.

**Upgrading from v0.8.0 or later?** Use **About → Check for updates**. From v0.7.0 or earlier, download the v1.0.0 package for your computer and install it manually.

**On a Mac, v1.0.0 needs macOS 12 or later.** On macOS 11, stay on v0.9.4.

### The new interface

- **Switches, Results, Compare and Settings** each have their own page, in a dark or light theme.
- **Adding switches is quicker.** Paste a whole list straight into the box. Double-click a switch to change it, or select several to set their vendor or login together. If you remove one by mistake, you can undo it.
- **You can follow a poll.** Each switch shows how it is getting on, with the reason beside any that fail.
- **Results show everything about a port.** Select one to see its VLANs, LAG and neighbour, and the IP address and hostname of every device on it.
- **Neighbours are in the app**, not only in the Excel export, and you can search for them.
- **Search for “VLAN 20” or “LAG 6”** to see its ports.
- **A small map on each switch** shows which of its ports are up.
- **You can copy from any table.** Right-click a value, or select rows and press ⌘C or Ctrl+C.
- **More keyboard shortcuts** for polling, saving, opening and moving between pages. The [README](https://github.com/ReeceRRG12/PiNT-Live/blob/v1.0.0/README.md#getting-started) lists them.
- **A switch without a login is pointed out** before the poll starts.
- **PiNT Live asks before it clears results** you have not saved or exported, whether you poll again, open a saved poll or close the app. If you close it during an export, the export finishes first.

### Fixed

- Ruckus: every switch was marked ⚠, because PiNT Live asked for CDP neighbours with a command FastIron does not have. It now uses the right one, so CDP neighbours are listed and ⚠ means something is missing.
- HP/Aruba: ports in a trunk had no VLANs or MAC addresses. They now show the trunk’s VLANs. The trunk has a row of its own with its MAC addresses, and appears on the LAG sheet in Excel.
- HP/Aruba: if the switch lists a VLAN beside each MAC address, PiNT Live now reads it. The VLAN of each MAC, from any vendor, is shown when you select its port.

### Changed

- Update checks are now in **Settings**. **Check automatically on launch** has become **Check when PiNT Live opens**, and keeps the choice you made.
- The MAC address total counts each address once. It used to count every entry in the MAC tables, so a device was counted again on each switch that could see it.
- Messages about failed connections are shorter, because the switch is named beside them.
- PiNT Live is now built with Qt, so the downloads are slightly larger. **Settings → Licences** has the licences of everything included.

### Comparing with older polls

Polls saved by earlier versions still open. CDP neighbours on a Ruckus switch are only compared when both polls were made with v1.0.0 or later.

### Installation

Save or export any results you want to keep, then quit PiNT Live before switching versions.

- **Windows x64** users can run the new portable EXE. It needs Windows 11, or Windows 10 version 1809 or later.
- **Mac** users should choose the Apple Silicon or Intel DMG, open it and drag PiNT Live into Applications.

Each package has a matching SHA-256 file. The builds are not publisher-signed or Apple-notarised. Follow your operating system’s security prompts.

### Validation

Checked on macOS and Windows 11 with made-up switches, synthetic data and earlier Ruckus output. Not checked on live switches. The Ruckus and HP/Aruba fixes follow published command examples. No Mac older than macOS 15 has been tried.

---

## v0.9.4 (Stable) · More complete switch data

Released 24 December 2026. [Download v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4) for Windows x64, Apple Silicon or Intel Mac.

This maintenance release reads MACs, VLANs and ports that earlier versions could miss, tells you when a switch’s data is incomplete, and exports large sites much faster.

**Upgrading from v0.8.0 or later?** Use **About → Check for updates**. From v0.7.0 or earlier, download the v0.9.4 package for your computer and install it manually.

### Fixed

- Cisco: some models lay out the MAC table differently, so their MAC addresses were missing or not matched to a port. They now appear on the right ports.
- Cisco: VLAN names were blank on switches that are VTP servers or clients. PiNT Live now also runs `show vlan brief` to get them. VLAN lists in the configuration, such as `vlan 20,30-40`, are read too.
- HP/Aruba: 10G ports showed the wrong speed and no duplex. Ports with a RADIUS override, which the switch marks with `*`, lost their VLANs and MACs. Empty transceiver slots were left out.
- Ruckus: if a switch paused for more than three seconds part-way through a command, the rest of that output was lost. PiNT Live now waits up to 30 seconds for it to carry on.
- Exporting to Excel froze the window. It now runs in the background and is much faster, most of all with raw CLI output included.
- ARP and DHCP workbooks: MAC addresses that Excel had stored as numbers were skipped.
- Two quick clicks on **Edit** opened two dialogs.

### Changed

- A switch is now also marked ⚠ if some of its MAC addresses couldn’t be read, or if a Cisco or Ruckus configuration was cut short. The reason is under **Collection notes** on the Excel Summary.
- You can search for a MAC address in any format, such as `aa:bb:cc:dd:ee:ff` or `aabb.ccdd.eeff`.
- ARP imports accept the column headings used by Cisco, Windows and Linux ARP tables.
- Cisco: multicast and broadcast addresses, and the switch’s own, are left out of the MAC list because they aren’t devices on a port.
- For DHCP, the advice is now to export **Address Leases**, which includes reservations. Lists exported from **Reservations** have been reported without MAC addresses.

### Comparing with older polls

Details that an earlier version missed, such as Cisco VLAN names, count as changes when you compare its poll with a new one. For a clean comparison, make both polls with v0.9.4.

### Installation

Save or export any results you want to keep, then quit PiNT Live before switching versions.

- **Windows x64** users can run the new portable EXE.
- **Mac** users should choose the Apple Silicon or Intel DMG, open it and drag PiNT Live into Applications.

Each package has a matching SHA-256 file. The builds are not publisher-signed or Apple-notarised. Follow your operating system’s security prompts.

### Validation

Checked on macOS and Windows 11 with synthetic data, a simulated Ruckus switch, earlier Ruckus output and public Cisco and HP samples. Not checked on live switches.

---

## v0.9.3 (Stable) · SSH to older switches

Released 24 December 2026. [Download v0.9.3](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.3) for Windows x64, Apple Silicon or Intel Mac.

This maintenance release lets PiNT Live connect over SSH to older switches again, and says why a connection failed.

**Upgrading from v0.8.0 or later?** Use **About → Check for updates**. From v0.7.0 or earlier, download the v0.9.3 package for your computer and install it manually.

### Fixed

- Versions v0.7.0 to v0.9.2 could not use SSH with older switches that only offer SHA-1 algorithms, such as some Cisco Catalyst and HP ProCurve models. They can connect again. Switches with only a DSA host key, the default on some older Ruckus releases, can now connect too. Modern algorithms are still used wherever the switch supports them.
- Almost every failed SSH connection was reported as a timeout. PiNT Live now says when the switch refuses the connection, closes it early or shares no SSH algorithm, and when its name can't be found.

### Changed

- Packaged versions are now built with exact library versions, so a release can't pick up an untested one. Paramiko, the SSH library, is held at 3.5.1 because later releases dropped the algorithms older switches need. A low-severity advisory, [CVE-2026-44405](https://nvd.nist.gov/vuln/detail/CVE-2026-44405), covers that SHA-1 support.

### Installation

Save or export any results you want to keep, then quit PiNT Live before switching versions.

- **Windows x64** users can run the new portable EXE.
- **Mac** users should choose the Apple Silicon or Intel DMG, open it and drag PiNT Live into Applications.

Each package has a matching SHA-256 file. The builds are not publisher-signed or Apple-notarised. Follow your operating system’s security prompts.

### Validation

Checked on macOS and Windows 11 against local SSH servers limited to older algorithms. Not checked on live switches.

[All three native builds](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/51471618014) passed 227 tests each and started the packaged app with the correct update target. The published downloads matched their sizes, SHA-256 files and GitHub digests. Both Mac disk images passed integrity checks.

---

## v0.9.2 (Stable) · MACs learned on Ruckus LAGs

Released 23 December 2026. [Download v0.9.2](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.2) for Windows x64, Apple Silicon or Intel Mac.

This maintenance release shows the MAC addresses that earlier versions left out on Ruckus LAGs, and fills a wide window with the results table.

**Upgrading from v0.8.0 or later?** Use **About → Check for updates**. From v0.7.0 or earlier, download the v0.9.2 package for your computer and install it manually.

### Fixed

- Ruckus: MAC addresses learned on a LAG were missing from the results and the Excel export. Each LAG now has its own row after the switch's ports, such as `lg1`, with its MACs, link, speed, VLANs and name. Port totals still count ports only.
- In a wide window, the results table left empty space while switch names and long lists were cut off. It now fills the window, as the comparison table does. Names and addresses get the room they need first.

### Changed

- The results columns start narrower, so a small window needs less sideways scrolling. Where long switch names need the room, Tagged VLANs, MAC(s) and Description show less than before.
- When comparing polls, a column you drag to a new width now keeps it when you resize the window.

### Excel files you already have

Files exported by earlier versions are still missing the MACs learned on Ruckus LAGs. Poll the switches again, or open a poll saved by v0.9.0 or v0.9.1 and export it. Those polls hold the MACs, but not a LAG's speed or duplex.

### Installation

Save or export any results you want to keep, then quit PiNT Live before switching versions.

- **Windows x64** users can run the new portable EXE.
- **Mac** users should choose the Apple Silicon or Intel DMG, open it and drag PiNT Live into Applications.

Each package has a matching SHA-256 file. The builds are not publisher-signed or Apple-notarised. Follow your operating system’s security prompts.

### Validation

Checked on macOS and Windows 11 with synthetic data, and with Ruckus output collected earlier. Not checked on live switches.

[All three native builds](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/51202940631) passed 224 tests each and started the packaged app with the correct update target. The published downloads matched their sizes, SHA-256 files and GitHub digests. Both Mac disk images passed integrity checks.

---

## v0.9.1 (Stable) · Better use of your screen

Released 22 December 2026. [Download v0.9.1](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.1) for Windows x64, Apple Silicon or Intel Mac.

This maintenance release opens PiNT Live at a more useful size and makes comparisons easier to read on a wide screen.

**Upgrading from v0.8.0 or later?** Use **About → Check for updates**. From v0.7.0 or earlier, download the v0.9.1 package for your computer and install it manually.

### Fixed

- Windows: with display scaling above 100%, the app opened smaller than it should. It now opens at the right size, in the centre of the screen.
- In a wide window, the comparison table left empty space while switch names and long lists were cut off. Names now get the room they need first, and the rest shows more of each VLAN or MAC list.

### Changed

- The app opens up to 1,570 pixels wide where the screen has room. Every results column then shows without scrolling sideways, unless ARP or DHCP files are loaded.

On smaller screens, long switch names can still be cut off. Select a row to read it in full.

### Installation

Export any results you want to keep and quit PiNT Live before switching versions.

- **Windows x64** users can run the new portable EXE.
- **Mac** users should choose the Apple Silicon or Intel DMG, open it and drag PiNT Live into Applications.

Each package has a matching SHA-256 file. The builds are not publisher-signed or Apple-notarised. Follow your operating system’s security prompts.

### Validation

Checked on macOS and Windows 11 with synthetic data, and with Ruckus output collected earlier. Not checked on live switches. On Windows, the opening size was checked at 125% display scaling only.

[All three native builds](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/51189488376) passed 211 tests each and started the packaged app with the correct update target. The published downloads matched their sizes, SHA-256 files and GitHub digests. Both Mac disk images passed integrity checks.

---

## v0.9.0 (Stable) · Save and compare polls

Released 22 December 2026. [Download v0.9.0](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.0) for Windows x64, Apple Silicon or Intel Mac.

Save a poll before a cutover, poll again afterwards, and PiNT Live lists what changed on each switch and port.

**Upgrading from v0.8.0 or later?** Use **About → Check for updates**. From v0.7.0 or earlier, download the v0.9.0 package for your computer and install it manually.

### Save and reopen

- **Save poll…** keeps the results on screen in a file. **Open poll…** brings them back to search, export or compare.
- Saved polls leave out credentials and raw CLI output. They still hold addresses, names, VLANs and port descriptions, so handle them as confidential.
- Excel exports cannot be opened as polls. Save a poll with this version before your next change, because the next poll replaces the results on screen.

### Compare

- **Compare…** checks the results on screen against a saved poll. The earlier poll is always shown as Before.
- Link, VLAN, speed, LAG, neighbour and description changes are listed by port. Select a row to read it in full.
- Ports where only the MAC addresses differ have their own list. MAC tables age out, so a quiet device can look gone without having moved.
- A switch that failed to poll, or that Stop left unreached, shows as Unknown with the reason. It is never reported as removed.
- Details a switch refused to give are not counted as changes.
- Switches are matched by name as well as address, so one given a new management address is still compared.

### Also changed

- The search box no longer loses its hint when a poll starts.

### Installation

Export any results you want to keep and quit PiNT Live before switching versions.

- **Windows x64** users can run the new portable EXE.
- **Mac** users should choose the Apple Silicon or Intel DMG, open it and drag PiNT Live into Applications.

Each package has a matching SHA-256 file. The builds are not publisher-signed or Apple-notarised. Follow your operating system’s security prompts.

### Validation

Comparisons were checked with synthetic data and with Ruckus output collected earlier, not on live switches. HP/Aruba and Cisco comparisons have only been tested with synthetic data.

[All three native builds](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/51178062098) passed 209 tests each and started the packaged app with the correct update target. The published downloads matched their sizes, SHA-256 files and GitHub digests. Both Mac disk images passed integrity checks.

---

## v0.8.1 (Stable) · More accurate switch data

Released 22 December 2026. [Download v0.8.1](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.8.1) for Windows x64, Apple Silicon or Intel Mac.

This maintenance release fixes ports, VLANs, descriptions and MAC addresses that could be missing or misleading in results and Excel exports. If you documented a site with an earlier version, poll it again to pick up the corrections.

**Upgrading from v0.8.0?** Use **About → Check for updates**. From v0.7.0 or earlier, download the v0.8.1 package for your computer and install it manually.

### All vendors

- Refused commands are no longer hidden. If a switch rejects a command such as `show running-config`, its other data is kept, it is marked ⚠ in the results, and the reason appears in a new **Collection notes** column on the Excel Summary.
- A response timeout while connecting now gets the same single retry as one during collection.

### Cisco IOS

- Ports whose names fill the 18-character column are no longer missing, and longer descriptions are exported in full.
- Port-channel, 2.5G and 5G interfaces now show their trunk VLANs. Trunks left on default settings show native VLAN 1 and all VLANs allowed instead of blanks.

### Ruckus ICX

- Untagged ports that the configuration does not list under a VLAN now show the PVID reported by the switch.
- VLANs assigned to a LAG now also appear on its member ports.
- Quoted VLAN names containing spaces, such as `"Guest WiFi"`, are read in full and without the quotes.

### HP/Aruba

- Stacked and modular port ranges such as `1/1-1/24` no longer make the whole switch fail. A range spanning different modules keeps its two end ports instead of guessing the ports between them.
- 2.5G links are no longer shown as 2G.

### Excel and app

- The **Polled** time is when the switch was polled, not when the workbook was exported.
- A port with more MAC addresses than one cell can hold continues on further rows instead of losing the rest.
- Loading ARP or DHCP files during a retry no longer shows values under the wrong headings.
- An error while updating the display no longer stops later progress and results from appearing.

### Installation

Export any results you want to keep and quit PiNT Live before switching versions.

- **Windows x64** users can run the new portable EXE.
- **Mac** users should choose the Apple Silicon or Intel DMG, open it and drag PiNT Live into Applications.

Each package has a matching SHA-256 file. The builds are not publisher-signed or Apple-notarised. Follow your operating system’s security prompts.

### Validation

These fixes are tested with synthetic switch output only. They have not been checked against live switches. Cisco IOS support has not yet been tested on real hardware in any version.

[All three native builds](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/51028460045) passed 162 tests each and started the packaged app with the correct update target. The published downloads matched their sizes, SHA-256 files and GitHub digests. Both Mac disk images passed integrity checks.

---

## v0.8.0 (Stable) · In-app updates

Released 18 December 2026. [Download v0.8.0](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.8.0) for Windows x64, Apple Silicon or Intel Mac.

PiNT Live can now check GitHub for newer stable releases and download the right package for your computer.

**Upgrading from v0.7.0 or earlier?** Download the v0.8.0 package for your computer and install it manually. Once you have v0.8.0, use **About → Check for updates** for future releases.

### What’s new

- Compare your installed version with the available version and read the release notes in PiNT Live. Beta releases and drafts are excluded.
- Turn on **Check automatically on launch** if you want a background check at startup. It is off by default, remembers your choice and stays quiet when offline.
- Choose **Download update** or **Not now**. Follow download progress and cancel at any time before completion.
- PiNT Live verifies the file size and SHA-256 before making a download available. Existing files are never overwritten.

### Installation

Export any results you want to keep and quit PiNT Live before switching versions.

- **Windows x64** users can run the new portable EXE.
- **Mac** users should choose the Apple Silicon or Intel DMG, open it and drag PiNT Live into Applications.

Each package has a matching SHA-256 file. The builds are not publisher-signed or Apple-notarised. Follow your operating system’s security prompts. PiNT Live preserves download protections and never runs downloaded files or installs updates automatically.

### Verification

[All three native builds](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/50305317175) passed 137 tests each and started the packaged app with the correct update target. The published downloads matched their sizes, SHA-256 files and GitHub digests. Both Mac disk images passed integrity checks.

---

## v0.7.0: DHCP imports and IP assignment (Stable)

Released 25 October 2026 as the latest stable release.

- Import DHCP lease and reservation lists from Windows DHCP console TXT/CSV, PowerShell CSV, tabular router/firewall exports and XLSX workbooks. Combine these with existing ARP imports.
- Excel exports include an **IP assignment** column with Static, DHCP lease, DHCP reserved or Unknown. Imported IP, hostname and assignment fields stay aligned with each port's MAC addresses. Results display and search include assignment when imports are loaded.
- Recognise Windows reservation markers and Ethernet client IDs, keep reservations when ordinary lease data for the same binding is reloaded, and discard old assignment evidence if a MAC's IP changes. No static-IP inference from ARP or MAC-table entry types.
- Import failures retain existing data and report errors per file. Loaded ARP/DHCP data is included in export automatically; Clear all removes it from both the results and export.

Validation: all 110 automated tests passed, including mixed imports, uncertainty handling and workbook save/reload checks. macOS ARM64 source startup and an offline 980×620 import/display/export/clear workflow passed with no callback errors. Screenshot capture was unavailable, so visual inspection remains outstanding. All three native jobs passed the 110 tests, packaging, architecture and frozen-app startup checks. Published downloads match their SHA-256 files and GitHub digests, both DMGs passed local integrity checks, and GitHub confirms v0.7.0 is Latest and not a prerelease. Real Windows DHCP exports and interactive Windows validation remain outstanding. Native DHCP backup/netsh exports and full-server XML are not supported.

---

## v0.7.0-beta.5: Bulk Polling and Retries (Beta)

Released 13 October 2026.

- Paste a list of IP addresses or hostnames, separated by lines, spaces, tabs, commas or semicolons. Duplicate entries are skipped while existing switch settings are kept.
- Choose from 1 to 20 simultaneous switch connections. The default remains 1 and Stop preserves completed results.
- Retry only failed switches after correcting their IPs, credentials, vendor or protocol. Successful results stay available and recovered switches return to their original position in the results and Excel export.

Validation: all 81 automated tests, native package builds, architecture checks and frozen-app startup checks passed on Windows x64, Apple Silicon and Intel macOS. Downloaded binaries match their published SHA-256 checksums and GitHub asset digests; both DMGs passed local verification. The first Apple Silicon attempt hit a temporary DMG-verification resource error; its rerun passed with no source or tag change. Live-switch and interactive Windows validation remain outstanding. Builds remain unsigned and not Apple-notarised.

---

## v0.7.0-beta.4 — Polling and Data Accuracy (Beta)

Released 10 October 2026. Live switch validation is still outstanding; v0.6.1 remains stable.

- Cisco VLAN reporting respects observed access, trunk, and routed interface modes, keeping inactive configuration from appearing as active VLAN membership.
- Missing ARP hostnames retain their slots so hostnames stay aligned with MAC and IP addresses in the results table and Excel exports.
- Stop requests during final timeout handling, retry cleanup, or the last command preserve completed results and report **Stopped**.

Validation: all 53 automated tests, native package builds, and frozen-app startup checks passed on Windows x64, Apple Silicon, and Intel macOS. Downloaded binaries match both published SHA-256 checksums and GitHub asset digests; both Mac disk images passed verification. Builds are not publisher-signed or Apple-notarized. Live switch polling and interactive Windows validation remain required before stable promotion.

---

## v0.7.0-beta.3 — Desktop Experience (Beta)

Released 3 October 2026. Live switch validation is still outstanding; v0.6.1 remains stable.

- Refreshed slate-and-teal workspace with readable platform fonts, clearer spacing, onboarding guidance, and switch/port/link/MAC totals.
- Numbered setup steps, visible credential readiness, per-switch vendor labels, and larger configuration dialogs with Return/Escape controls.
- Poll, Stop, progress, and navigation remain visible as setup scrolls.
- Search across switch identity, ports, VLANs, MACs, descriptions and loaded ARP fields; combine search with link-state filters. Exports still include every collected result.
- Native Cmd/Ctrl shortcuts for search and export, Retina-quality logo loading, and screen-fitting window sizing without applying Windows DPI multiple times.
- Native Windows x64 portable EXE plus Apple Silicon and Intel macOS DMGs. Mac users drag the app to Applications; no Python installation is required.
- Release publishing waits for every platform's tests, frozen-app smoke check, and build. Downloads include SHA-256 checksums.

Validation: all 44 tests and frozen GUI startup checks pass on Windows x64, Apple Silicon, and Intel macOS. Downloaded checksums and both DMG images were verified. Details are recorded in `PROJECT_STATE.md`. Builds are not publisher-signed or Apple-notarized, so operating-system trust prompts may appear. Real switch polling and interactive Windows validation remain required before stable promotion.

---

## v0.6.2-beta.1 — Polling and Export Reliability (Beta)

Beta release prepared 3 October 2026. These changes are awaiting live hardware validation; v0.6.1 remains the stable release.

- Telnet now uses its correct default port (23), while SSH retains port 22 and explicit port overrides remain supported.
- Excel worksheet names now tolerate IPv6 addresses, unsupported characters, duplicate/long hostnames, and switches named `Summary`; navigation continues to point to the correct sheets.
- Device and ARP strings remain literal text throughout exports, preventing descriptions or hostnames beginning with `=` from becoming formulas. Unsupported Excel control characters are removed.
- Interface worksheets now include column filters, matching the existing LAG and raw-output sheets.
- ARP imports retain one entry per MAC, use the newest IP and last nonblank hostname, and avoid inflating the file count when the same path is reloaded. Failed validation or lazy worksheet-reading errors close the workbook and leave other files loadable.
- Repeated polls of the same host display each snapshot's own MAC addresses.
- Cisco parsing recognises the hardware model separately from the software banner and applies allowed-VLAN lists and modifiers in order.
- macOS/Linux use the PNG window icon path; delayed Windows icon failures are handled without a Tk callback traceback.

Validation: all 33 automated tests pass, Python compilation and dependency checks pass, and a macOS desktop startup check completes without callback errors. The Windows release workflow reruns the suite before building the standalone executable and SHA-256 checksum. Live hardware and interactive Windows validation remain outstanding for this beta.

---

## v0.6.1 — Stable LLDP/CDP Neighbour Discovery

Released 4 August 2026.

This stable maintenance release fixes faults found during live hardware testing of the v0.6 beta. Ruckus LLDP/CDP neighbour discovery is now validated against real FastIron output and v0.6.1 supersedes the beta for normal use.

### Fixes from the v0.6 beta
- Fixed missing neighbour management IPs when FastIron labels the field as `Management address (IPv4)` rather than `Management address`
- Added support for parenthesized IPv4/IPv6 management-address field variants
- Fixed blank **Remote Port** cells by recognising FastIron's `Port description` field
- Removed surrounding CLI quotation marks from neighbour device names, remote ports, platforms, and capabilities

### Validation
- Validated with a real v0.6 workbook and captured Ruckus ICX FastIron `show lldp neighbors detail` output
- Added regression coverage using the hardware output format that exposed the beta issue
- All 12 automated tests pass
- The Windows release workflow reruns the complete suite before producing the standalone executable and checksum

---

## v0.6 — LLDP/CDP Neighbour Discovery (Beta)

Released 2 August 2026.

> **Beta — hardware untested.** The LLDP/CDP collection and export path has passed automated and local synthetic testing, but has not yet been validated against live Ruckus ICX hardware. Use this build for testing and retain v0.5.0 for production work until validation is complete.

### Ruckus neighbour discovery
- Collects detailed LLDP and CDP neighbour output from Ruckus ICX switches
- Parses local port, neighbour name, management IP, remote port, platform, and capabilities
- Adds neighbour protocol, device, management IP, remote port, and platform columns to each switch worksheet, independently of optional ARP-list enrichment
- Includes both neighbour commands in optional RAW worksheets

### Validation and known limitations
- Parser, collector, Python compilation, and Excel export smoke tests passed with representative LLDP/CDP detail output
- Live FastIron command output can vary by firmware; field parsing may need adjustment after hardware testing
- The CDP detail command may be unavailable when CDP is disabled or unsupported on a particular FastIron release; LLDP and all other collected data remain available

---

## v0.5.0 — Reliability, LAG Discovery, and Navigable Exports

Released 31 July 2026.

This release hardens multi-switch polling for real client-site use, adds Ruckus LAG visibility, scales the desktop results view to larger sites, and turns the Excel workbook into a linked navigation hub.

### Reliable polling
- A failure on one switch no longer terminates the entire polling thread or leaves the interface permanently busy
- Transient Netmiko read timeouts receive one retry using a fresh connection
- SSH sessions are closed in all success and failure paths
- Unexpected command and parser errors are reported per switch while remaining switches continue
- Empty/unrecognised interface output is treated as an error instead of a blank success
- New **Stop** button cooperatively stops between commands or switches and preserves completed results

### FastIron 09.x compatibility
- Ruckus commands use timing-based reads to avoid prompt-detection failures observed on FastIron `09.0.10h` after `skip-page-display`
- Ruckus hostname parsing falls back to `hostname ...` in the running configuration when `show version` omits `System Name`

### Ruckus LAG discovery
- Collects `show lag` in addition to the existing Ruckus command set
- Parses LAG ID, name, mode, deployment state, interface, trunk type, LACP key, physical members, and member link health
- Resolves `tagged lag` / `untagged lag` configuration, including ranges such as `lag 6 to 17`
- Adds a dedicated LAG worksheet per Ruckus switch with member and VLAN details

### Excel improvements
- Summary rows now link to each switch's **Main**, **RAW**, and **LAG** worksheets
- Every detail worksheet includes a **Back to Summary** link in cell A1
- Optional raw CLI worksheets provide command names, line numbers, and one output line per row
- Raw output remains disabled by default and displays a sensitive-data warning when enabled
- Raw text is forced to Excel string cells to prevent device output beginning with `=` from becoming a formula

### Desktop UI improvements
- Replaced the cell-per-widget results grid with one lightweight native table, eliminating long post-poll hangs on larger sites
- Added horizontal and vertical results scrolling with expandable switch groups
- Made the complete left sidebar scrollable so Poll, Stop, and export options remain reachable with long switch lists

### Validation
- Ruckus and HP/Aruba polling validated against lab hardware, including mixed-vendor polling over a VPN
- Ruckus FastIron `09.0.10h` and `10.0.10g` behaviours exercised during development
- Automated coverage added for timeout retry, error isolation, cleanup, cancellation, parser validation, Ruckus hostname/LAG parsing, raw export safety, and Excel navigation links

### Known limitations
- Stop waits for the active Netmiko command to return or time out; it does not forcibly terminate a socket from the GUI thread
- Cisco IOS / IOS-XE parsing remains awaiting validation against real hardware
- Raw-output workbooks may contain sensitive client configuration and must be protected accordingly

---

## v0.4.0 — Multi-Vendor Polling

Each switch in your polling list can now be set to its own vendor, so you can poll a mixed Ruckus / Cisco / HP-Aruba site in a single run. Credentials can be shared across the whole site (the common case) or overridden per switch.

### What's new in v0.4.0

#### Per-switch vendor selection
- Every switch row in the sidebar now has its own **⚙ cog button**
- Clicking the cog opens a per-switch popup where you pick the vendor (Ruckus / Cisco IOS / HP-Aruba) and — if you've turned shared credentials off — set per-switch username/password overrides
- The status line during polling now shows which vendor is being talked to: `Connecting to 192.168.1.1 (Ruckus)…`

#### Bulk configuration modal
- New **Configure all switches…** button below the IP list opens a modal with:
  - **Shared credentials** at the top — used by every switch unless overridden
  - A **per-switch table** with IP / Vendor / Username / Password columns
  - **Use same credentials for all switches** checkbox — when checked, per-row cred fields are greyed out
- Designed for the two common cases: (a) one cred set, mixed vendors, and (b) different creds per switch

#### Duplicate-IP guard
- If the same IP/host appears more than once in the list, the poll now flags it with a Yes/No warning before running. Avoids accidental double-polling and duplicate sheets in the export.
- Case-insensitive comparison, defaults to **No** so an accidental Enter doesn't push through.

#### Sidebar layout cleanup
- The old global Vendor and Username/Password sections are gone — that state now lives on the bulk modal (shared) or each row (per-switch)
- Sidebar is noticeably less busy as a result

### Behaviour preserved from v0.3.x
- Optional **ARP list (.xlsx)** loading and per-port IP/Hostname enrichment in the Excel export — unchanged
- Excel export Summary tab and per-switch colour-coded tabs — unchanged
- Protocol toggle (SSH / Telnet with security warning) — unchanged

### Architecture notes
- `_SwitchRow` now owns its own `vendor` / `username` / `password` state
- The sidebar emits a per-switch job list — `{host, vendor, username, password}` — instead of one shared vendor for all hosts
- `_start_poll` resolves device_type / collector / parser per switch, so the worker thread is vendor-agnostic
- `theme.font_symbol()` helper added — uses **Segoe UI Symbol** so the ⚙ glyph renders as an actual gear on Windows

### Known limitations
- Cisco IOS and HP/Aruba parsers are still awaiting validation against real gear
- Scheduled / unattended polling is on the v0.5 roadmap (see README)

---

## v0.3.0-rc2 — Multi-file ARP Loading (Pre-release · Hardware Testing Pending)

> ⚠️ **Pre-release.** Rolls up rc1 and adds multi-file ARP support. Hardware testing against a real switch is still pending — `v0.2.0` remains the recommended stable build.

### What's new since rc1

#### Load multiple ARP lists at once
- The file picker now supports **multi-select** — hold Ctrl/Shift to pick one ARP file per VLAN/subnet in a single click
- Each subsequent **Load ARP List(s)…** click is **additive** — appends to the loaded set instead of replacing it. Hit **Clear** to start over.
- Sidebar status switches between single-file (`arp_vlan10.xlsx — 12 entries`) and multi-file (`4 files — 187 entries`) summaries automatically
- Designed for the PiNT Desktop workflow: pull one ARP export per VLAN, then drop them all into PiNT Live

#### Smart merge across ARP sources
- Duplicate MACs across files are deduplicated automatically (last-write-wins on IP)
- **Hostnames are preserved** — a blank hostname in a later file will never overwrite a populated one from an earlier file. Useful when ARP sources vary (DHCP server vs. router ARP cache)
- One bad file no longer kills the whole load — failures are reported per-file and the rest continue to load

#### Updated export prompt
- When ARP data is already loaded, the export dialog now offers **"load more first"** instead of the previous "swap" — matching the new additive model

---

## v0.3.0-rc1 — ARP Resolution (Pre-release · Hardware Testing Pending)

> ⚠️ **Pre-release.** This build adds the ARP-resolution feature on top of v0.2.0. It has been unit-smoke-tested but **not yet validated against a real switch in a lab**. Use for testing only — `v0.2.0` remains the recommended stable build.

### What's new in v0.3.0-rc1

#### ARP list → Port → IP → Hostname
- Load an ARP table from an Excel workbook (`.xlsx`) and PiNT Live will map every MAC seen on a switch port to its IP and (where available) its hostname
- Flexible header detection — columns named `IP` / `IP Address`, `MAC` / `MAC Address`, and `Hostname` / `Host` / `Name` are all recognised (case-insensitive)
- MAC normalisation handles every common format — colon (`AA:BB:CC:DD:EE:FF`), dotted (`AABB.CCDD.EEFF`), and dash (`AA-BB-CC-DD-EE-FF`) — so switch-table MACs and ARP-list MACs always compare equal
- Ports with multiple MACs (uplinks, trunks) show comma-separated IPs and hostnames in MAC order; unmatched entries leave their slot blank so positions stay aligned

#### Sidebar
- New **ARP List (optional)** section with **Load ARP List…** and **Clear** buttons
- Status line shows the loaded file name and entry count
- On-screen results table refreshes immediately to show the new **IP (ARP)** and **Hostname (ARP)** columns when a list is loaded

#### Export flow
- When you click **Export to Excel**:
  - If an ARP list is loaded → choose to use it, swap to a different file, or skip the ARP columns entirely
  - If none is loaded → choose to load one now or skip
- Each per-switch tab gains **IP (from ARP)** and **Hostname (from ARP)** columns inserted directly after the MAC column — colour-coding and the Summary tab are unchanged

---

### Architecture notes
- New `pint_live/arp.py` module — single responsibility, no UI dependencies, easily unit-testable
- `ArpTable` exposes `lookup` / `resolve_ips` / `resolve_hostnames` so any future exporter or UI panel can re-use the same logic
- Excel exporter and on-screen results table both take an optional `arp_table` parameter — when `None`, output is identical to v0.2.0
- Zero new runtime dependencies — uses `openpyxl`, already bundled

---

### Known limitations
- Hardware testing against Ruckus / Cisco IOS / HP Aruba switches has not yet been completed for this build — please report any column-misalignment or matching issues
- Only `.xlsx` ARP files are supported in this release; CSV / TSV input may be added in a follow-up if useful
- The ARP list is held in memory only — it is not persisted between app launches

---

### Installation
Download `PiNT Live.exe` from the pre-release assets and run it. No installer, no Python, no dependencies. Windows SmartScreen may flag the unsigned binary — click *More info → Run anyway*.

---

## v0.2.0 — First Public Release

### What is PiNT Live?
PiNT Live automates network switch documentation. Point it at your switches, give it credentials, and it SSHes in, pulls live data, and hands you a clean, accurate Excel workbook — port states, VLAN assignments, MAC addresses, and more — in minutes rather than days.

---

### What's included in v0.2.0

#### Desktop GUI
- Dark theme desktop application matching PiNT family styling
- PiNT Live logo in the sidebar and About panel
- Sidebar layout with configuration form always visible alongside results
- DPI-aware scaling — looks sharp on high-resolution displays
- About panel with version info and links

#### Switch polling
- Add multiple switch IPs in a single run — poll your whole site at once
- **SSH** (recommended) or **Telnet** protocol selection
  - Telnet displays a security warning before connecting — credentials sent in plaintext
- Shared credentials option — enter once, use for all switches

#### Vendor support
| Vendor | Commands collected | Status |
|---|---|---|
| **Ruckus ICX** (FastIron OS) | `show version` · `show interfaces brief` · `show mac-address` · `show running-config` | ✅ Tested & confirmed working |
| **Cisco IOS / IOS-XE** | `show version` · `show interfaces status` · `show mac address-table` · `show running-config` | 🔶 Implemented — awaiting hardware testing |
| **HP/Aruba ProCurve** (ArubaOS-Switch) | `show system` · `show interfaces brief` · `show mac-address` · `show running-config` | 🔶 Implemented — awaiting hardware testing |

#### Data collected per switch
- Hostname, model, and firmware version
- Per-interface: link state (Up / Down / Disabled), speed, duplex
- VLAN assignments from running config — **Untagged VLAN** and **Tagged VLANs** per port, including VLAN names
- MAC address to port mapping

#### Excel export
- **Summary tab** — all polled switches at a glance with port counts
- **Per-switch tab** — every interface with full detail, colour-coded by link state
  - 🟢 Up · 🔴 Down · ⚫ Disabled
- Save dialog with timestamped default filename
- Credentials are never written to the spreadsheet or saved to disk

#### Standalone executable
- Single `PiNT Live.exe` — no Python install required on the target machine
- Built with PyInstaller, bundling all dependencies
- Distribute directly via GitHub Releases

---

### Architecture highlights
- Modular codebase — GUI, backend, and vendor logic fully separated
- Adding a new vendor requires only a new collector + parser; no GUI changes needed
- All vendors produce identical data structures consumed by the exporter and GUI
- Background threading keeps the UI responsive during polling

---

### Known limitations / coming in future releases
- Cisco IOS and HP/Aruba parsers are written to standard output formats — minor regex tweaks may be needed against specific firmware versions once hardware tested
- Juniper and Cisco NX-OS planned for a future release
- **v0.3 planned:** Push/pull desired-state management — diff a spreadsheet against live switch state and push only the delta
- **v0.4 planned:** L2 topology mapping — correlate nmap XML scan results with switch MAC tables (Port → MAC → IP → Hostname)

---

### Installation
Download `PiNT Live.exe` from the release assets and run it. No installer, no Python, no dependencies.

---

*Part of the PiNT (Pi Network Tools) project family.*
*Built by Reece Rainer — [reece@pinetworktools.com](mailto:reece@pinetworktools.com)*
