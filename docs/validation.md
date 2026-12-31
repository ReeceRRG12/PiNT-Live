# PiNT Live validation

This sheet covers [v2.2.1](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v2.2.1), commit [755d44c](https://github.com/ReeceRRG12/PiNT-Live/commit/755d44c1ea2a56933ef49c33734a15829ac6feb5). Reviewed 31 December 2026.

**v2.2.1 has been tested on two real switches,** one HP and one Ruckus, and compared with their own output. Ports, VLANs, MACs, a LAG, counters, Compare and Excel matched, apart from the [faults found](#faults-found). **No Cisco switch has been tested.** Other results used simulated switches, public captures, saved polls and hosted packages. Results from earlier versions stay with those versions.

- [Live results for v2.2.1](#live-results-for-v221)
- [Recorded checks](#recorded-checks)
- [Earlier results on real switches](#earlier-results-on-real-switches)
- [Still to check](#still-to-check)
- [Field checklist](#field-checklist)
- [Results template](#results-template)

## Live results for v2.2.1

The installed app ran on an Apple Silicon Mac with macOS 27.3. Models and firmware are left out on purpose. Both switches were polled over SSH with logins that land at `#`, which is Manager on the HP.

| Date | Switch | Check | Result | Outcome |
| --- | --- | --- | --- | --- |
| 31 Dec 2026 | Both switches below | 01, in part | The tester approved both switches together at the prompt, and both polls finished. Comparing the key fingerprints with the switches is not recorded. | Passed, fingerprints not recorded |
| 31 Dec 2026 | HP | 03, in part | Link state and speed match on every port. The untagged and tagged VLANs match on one uplink. VLANs on the other ports were not compared. | Passed for what was compared |
| 31 Dec 2026 | HP | 04, in part | MACs match on every port, apart from one device that left between the poll and the check. Neighbours need an AV poll. | Passed for MACs |
| 31 Dec 2026 | Ruckus | 03 | Link state, speed and untagged VLAN match on every port, including a disabled one. The tagged VLANs match on one uplink. | Passed, except for long port names |
| 31 Dec 2026 | Ruckus | 04, in part | Every MAC and port entry matches. An LACP LAG shows the right members, state and speed. The neighbour on the uplink names the right port. Other neighbours were not compared. | Passed for MACs and the LAG |
| 31 Dec 2026 | HP | 10, in part | The PoE budget, power used and power free match the switch. The port table was not read, so port status, limits and draw were missing. | Passed for totals, failed for ports |
| 31 Dec 2026 | Ruckus | 10, in part | Budget, allocation and free power match the switch. So do the ports compared, apart from a small change in one draw between the two readings. | Passed for what was compared |
| 31 Dec 2026 | Both switches above | 11, not covered | Neither switch has fibre modules. Live reported "Unrecognised reply" on the HP and "Unsupported" on the Ruckus, and marked both polls incomplete. | Needs a switch with optics |
| 31 Dec 2026 | Both switches above | 15, in part | An AV poll read both switches together. IGMP snooping matches the switches on every VLAN chosen, both on and off. The active querier is right where one was reported. | Passed for snooping and the querier. DSCP is unknown |
| 31 Dec 2026 | HP | 13 and 15, in part | Neighbours were read on some ports but not on the uplink to the Ruckus, so Live could not join the two ends. `show qos type-of-service` was not recognised. `show bandwidth output` is not a valid command on this switch, so that gap is reported correctly. | Failed for the uplink neighbour and QoS |
| 31 Dec 2026 | Both switches above | 13, in part | The Map drew the one link between the two switches, with the right ports. It labelled the link "Shared port, conflicting reports", but the switches agree. | Right link, wrong label |
| 31 Dec 2026 | Both switches above | 14, in part | A trace of a VLAN missing from one end of a link named the right switch and port. A trace of a VLAN carried at both ends stopped at the link because of the wrong label above. | Passed for the missing VLAN, failed for the working one |
| 31 Dec 2026 | Ruckus | 12, in part | **Read once** gave the right input error totals, on ports with none and on ports with many. **Watch 30 s** showed no increase on ports that were down. It reached the time limit after two readings per port. | Passed for input errors. CRC was not compared |
| 31 Dec 2026 | HP | 12, in part | One reading on the uplink over SSH gave zero receive errors and discards, as the switch does. **Stop** ended a check and Live kept its reading. **Watch 30 s** took three readings about ten seconds apart and showed no increase. No port on this switch has errors. | Passed, zero counts only |
| 31 Dec 2026 | One of the switches above, not recorded which | 05, in part | The tester says a mistyped username was refused. The message was not recorded. **Retry**, and **Stop** during a poll, were not tried. Live also declined to start a poll while one switch had no login. | Tester report only |
| 31 Dec 2026 | Both switches above | 18 | The export has every port and the LAG, and its totals match Live. Link, speed, VLANs, names and MACs match a poll saved shortly before, apart from known changes. PoE draw and allocation add up to the switch totals. Raw output was not exported. | Passed |
| 31 Dec 2026 | Both switches above | 19 | One unused port was disabled on each switch between two polls. Live showed exactly those two changes. After both ports were enabled again, a third poll showed them back to normal. It also reported a neighbour change when a report only gained an IP address. | Passed for the known changes, one false neighbour change |
| 31 Dec 2026 | Both switches above | 19, AV | Two AV polls with no AV change between them gave no changes. The VLANs chosen were not the same, and Live said so and compared only those in both. A real AV change was not tried. | Passed, no false changes |
| 31 Dec 2026 | Both switches above, saved on an Apple Silicon Mac with macOS 27.3 | 20, in part | A poll and the switch list were saved to an encrypted copy, locked and reopened. The tester says a wrong passphrase was refused. The poll came back with the same port and link totals, and both switches came back without their logins. A search of the file found no readable switch names, addresses or usernames. Windows and OneDrive were not tried. | Passed on this Mac |
| 31 Dec 2026 | Ruckus | 15, in part | Live read as many multicast groups on one VLAN as the switch reports. The group addresses and ports were not compared. | Count matches |

### Faults found

These are in v2.2.1. None of them changes a VLAN, MAC or link reading. **All are fixed in v2.2.2**, which was checked with made-up replies in the same layouts. Those fixes have not been repeated on the real switches.

- **HP PoE ports are not read.** `show power-over-ethernet brief` has an extra last column on this switch, `Pre-std Detect`, which Live does not recognise. The switch gives no total for draw or allocation, so those totals would stay Unknown even with the ports read.
- **Some HP neighbours are not named in an AV poll.** The table shortens the port ID, such as `02 ...`, and Live then drops the neighbour's name even when it is complete. This leaves the link between the two switches unmatched, and the Map then marks it as conflicting and VLAN traces stop there. The command for a single port gives the full details.
- **The HP QoS setting is not read.** It says `DSCP-based Prioritization`, where Live expects `Type of Service`.
- **HP VLANs with IGMP off** show their operational snooping as Unknown, although the switch says `IGMP is not enabled`.
- **Long Ruckus port names are cut to 15 characters.** Live uses `show interfaces brief`, which shortens them. The full name is in the running configuration that Live already reads.
- **A long neighbour platform hides the VLAN beside each MAC** in the port details panel. The panel becomes wider than its space.
- **Page buttons do not respond to an accessibility press.** The button is highlighted but the page stays the same. A mouse click works. VoiceOver has not been tried.
- **Compare reports a neighbour change when only a missing IP address is filled in**, or goes missing. The device and port are the same. It should count only when both polls have an address and they differ.
- **Compare can hide the difference in a long value.** The Before and After columns cut long neighbour text, so both sides can look the same. Selecting the row shows the full text.
- **Ruckus VLANs with no multicast groups show as Unknown.** The switch says `0 grp` in `show ip multicast`, but Live does not use that count.

Any check not listed above is still open for both switches.

## Recorded checks

Dates are in UTC. Each result applies only to the version, platform and scope shown.

| Version | Date | Platform | Scope and evidence | Status |
| --- | --- | --- | --- | --- |
| 2.2.2 candidate | 31 Dec 2026 | Windows Server 2022 x64, hosted | 1,080 tests passed and two were skipped, for the same reasons as v2.2.1 below. The EXE passed its startup check. [Trial build](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52982355611) | Hosted package test |
| 2.2.2 candidate | 31 Dec 2026 | macOS 15, Apple Silicon and Intel, hosted | 1,082 tests passed on each. Both apps passed their startup checks. [Trial build](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52982355611) | Hosted package test |
| 2.2.2 candidate | 31 Dec 2026 | Windows 11 ARM virtual machine and an Apple Silicon Mac | The [trial packages](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52982355611) passed their startup checks. The Mac app ran from the mounted disk image, with a macOS sandbox warning. Neither was installed. | Startup check |
| 2.2.1 | 31 Dec 2026 | Windows Server 2022 x64, hosted | 1,060 tests passed and two were skipped. One needs permission to create links, the other checks Mac file permissions. The EXE passed its startup check. [Tagged build](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52951858281) | Hosted package test |
| 2.2.1 | 31 Dec 2026 | macOS 15, Apple Silicon and Intel, hosted | 1,062 tests passed on each. Both apps passed their startup checks. [Tagged build](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52951858281) | Hosted package test |
| 2.2.1 candidate | 31 Dec 2026 | Windows 11 ARM virtual machine, x64 EXE | The [trial package](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52950394744) passed its startup check. | Startup check |
| 2.2.1 candidate | 31 Dec 2026 | Apple Silicon Mac | The [trial package](https://github.com/ReeceRRG12/PiNT-Live/actions/runs/52950394744) passed its startup check from the mounted disk image, with a macOS sandbox warning. It was not installed. | Startup check |
| 2.2.1 candidate | 31 Dec 2026 | macOS, saved polls from real Ruckus switches | Links and VLAN traces were checked in four polls collected earlier. They were not compared with the cabling. | Saved data |
| 2.2.1 candidate | 31 Dec 2026 | macOS, 125 public switch captures | Readings were compared with v2.2.0. The differences were expected. | Saved data |
| 2.2.1 | 31 Dec 2026 | Simulated Ruckus, Cisco and HP/Aruba | Inventory for [Ruckus](../tests/test_ruckus_parser.py), [Cisco](../tests/test_cisco_inventory.py) and [HP/Aruba](../tests/test_hp_aruba_parser.py). Also [SSH](../tests/test_session.py), [enable mode](../tests/test_enable.py), [PoE](../tests/test_poe.py), [optics](../tests/test_fibre_collection.py), [counters](../tests/test_counters.py) and [AV](../tests/test_av_flow.py). | Simulated |

A startup check shows that the app opens. It does not cover installation, file pickers or a poll.

## Earlier results on real switches

| Version | Date | Equipment | What is recorded | What is missing |
| --- | --- | --- | --- | --- |
| A 0.6 or 0.7 beta | Oct 2026 | Ruckus ICX | Ordinary polls and Excel exports of several models. | The exact version, computer, protocol and access level. No comparison with the switches is recorded. No AV, PoE or optic readings were taken. |
| 0.6 beta | Aug 2026 | Ruckus ICX | Live LLDP output exposed faults that [v0.6.1](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.6.1) fixed. The fixes were checked against that captured output. | Models and firmware. |
| 0.5.0 | Jul 2026 | Ruckus ICX and HP/Aruba in a lab | Polling, including both makes together. [Release notes](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.5.0) | HP/Aruba models and firmware. |

**Cisco IOS and IOS-XE have no recorded test on a real switch in any version.**

## Still to check

| Area | What needs evidence on v2.2.1 | Checks |
| --- | --- | --- |
| Ruckus ICX | Enable mode, SSH fingerprints and other models. The replies with FDP switched off and on a model without PoE, and the names of split ports. | 01 to 07 |
| Cisco IOS and IOS-XE | Everything, including port-channels and logins below level 15. | 01 to 05, 08 |
| HP/Aruba ProCurve and ArubaOS-Switch | Operator access, trunks, VLANs on more ports and newer models. | 01 to 05, 09 |
| Optional readings | Optics and stacks on every make. PoE and counters on Cisco. | 10 to 12 |
| Map, traces and AV | Links against known cabling. AV findings against a working AV network. | 13 to 16 |
| Address files | A real Windows DHCP export and an ARP list. | 17 |
| Files and computers | Encrypted workspaces on Windows. Installation on physical Windows PCs and on macOS 12 to 14. | 18 to 22 |

**Not supported:** ArubaOS-CX, counter checks over Telnet and macOS 11 or older. macOS 11 stays on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).

## Field checklist

Only poll switches you are authorised to access. Live sends read-only commands, but every poll still opens a login session.

Tick a check once you have tried it, then record whether it passed, failed or was inconclusive in the [results template](#results-template). A login that works shows only that login works. Compare the readings with the switch itself or another trusted source.

### Every make

Repeat these for Ruckus, Cisco and HP/Aruba, on each firmware version you can reach.

- [x] **01 First login.** Over SSH, does Live stop for the new host key? Does the fingerprint match the switch? Does the poll finish after you approve it? **Tried** on Ruckus and HP, without comparing fingerprints. Cisco is still to do.
- [ ] **02 Telnet.** If the site uses it, does the same switch return the same inventory over Telnet?
- [x] **03 Ports and VLANs.** Do the model, firmware, port totals, link state, speed, untagged VLAN and tagged VLANs match the switch? Check at least one access port, one trunk, one port that is down and one that is disabled. **Tried** on Ruckus and HP. Cisco is still to do.
- [x] **04 MACs, LAGs and neighbours.** Do a few known devices appear on the right ports? Does each LAG, trunk or port-channel show the right members, including any that are down? Ruckus supplies neighbours in an ordinary poll. Cisco and HP/Aruba need an **AV poll**. **Tried** on Ruckus and HP. Cisco is still to do.
- [ ] **05 Problems.** Does a wrong password give a clear reason? Does **Retry** repeat only the failed switches? Does **Stop** keep the finished ones? **Part done** on one switch.

### Ruckus ICX

- [ ] **06 Enable mode.** Try a login that stops at `>`, with an enable password and, if you have one, on a switch with none set.
- [ ] **07 Unconfirmed replies.** Compare Live with `show fdp neighbors detail` while FDP is off, and `show inline power` on a model without PoE. On a port split by a breakout cable, such as 1/2/4:1, check its name, VLANs and neighbour.

### Cisco IOS and IOS-XE

- [ ] **08 Access and port-channels.** Compare a level 15 login with a lower one. Does Live warn that settings may be hidden and leave them unknown? Does a port-channel list every member, including one that is down or suspended?

### HP/Aruba

- [ ] **09 Access and IGMP.** Compare Manager and Operator logins. In an AV poll, do the IGMP and querier results match `show ip igmp` and `show ip igmp config`?

### Optional readings

- [x] **10 PoE.** Turn on **Include PoE** before polling. Do the budget, allocated power and any draw match the switch? Include a stack if you have one. **Tried** on Ruckus and HP. The HP port table failed. Cisco and stacks are still to do.
- [ ] **11 Optics.** Turn on **Fibre** before polling. Do the module, Tx and Rx readings match the switch? Does **Fibre health** pair the right two ends?
- [x] **12 Counters.** In **Suspect ports**, use **Read once** and **Watch 30 s** on a port over SSH. Do the totals match the switch? Does **Stop** end the watch? **Tried** on Ruckus and HP. Cisco is still to do.

### Map, traces and AV

- [x] **13 Map.** Compare every link between two switches with cabling you know is right. Note any missing, extra or conflicting link. **Tried** with one link. The label was wrong.
- [x] **14 Trace a VLAN.** Trace one VLAN that works end to end and one you know is missing from a trunk. Does Live name the right port? **Tried** with one link. The working VLAN stopped there.
- [x] **15 AV findings.** Run an **AV poll** on a working AV network. Do the active querier, snooping, DSCP and fast leave results match the switches? Do **Multicast groups** list the right ports? **Tried** without a full AV network. Fast leave and group ports are still to do.
- [ ] **16 AV traffic.** Check separately that streams arrive and that a second listener keeps its stream when the first leaves. Live reads settings and tables. It cannot confirm delivery.

### Address files

- [ ] **17 DHCP and ARP.** Export leases and reservations from a real Windows DHCP server, then import them with an ARP list through **Address data**. Do known devices get the right address, hostname and assignment? Does **Find a device** go to the right port?

### Files and computers

- [x] **18 Excel.** Export the poll and open it in Excel. Do the totals and a few ports match Live? **Passed** on a Mac.
- [x] **19 Compare.** Save a poll, make one known change, then poll again and compare. Does Live show that change and nothing unexpected? **Tried.** Both known changes were found, with one false neighbour change.
- [ ] **20 Encrypted workspace.** Save, lock and reopen a copy in a local folder on a Windows PC and on a Mac. Try a wrong passphrase. If the PC uses OneDrive, note what happens in a OneDrive folder. **Passed** on a Mac. Windows is still to do.
- [ ] **21 Windows.** On a physical Windows 11 PC, and Windows 10 version 1809 or later if you have one, download and open the EXE. Note any SmartScreen prompt. Try the file pickers and your usual display scaling.
- [ ] **22 Mac.** On macOS 12, 13 or 14, install from the disk image and open the app. Note any Gatekeeper prompt. Try the file pickers.

Losing power during a save is also untested. Try it only with sample data on a spare computer.

## Results template

Copy this once for each computer and switch. Write `unknown` for anything you did not note.

```text
Live version:
Date and time zone:
Computer, OS version and architecture:
Switch make, model and firmware:
SSH or Telnet:
Access level (for example enable, level 15, Operator):
```

Copy this for each check.

```text
Check number:
What you did:
What you compared it with:
What matched:
What differed or could not be read:
Outcome (passed / failed / inconclusive):
```

**Before sharing**, remove passwords, client names, usernames, addresses, hostnames, serial numbers and port descriptions. Do not attach saved polls, workbooks, raw output or screenshots from a real site. A sanitised result can go in a [GitHub issue](https://github.com/ReeceRRG12/PiNT-Live/issues).
