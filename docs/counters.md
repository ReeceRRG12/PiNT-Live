# Suspect ports and counter readings

Open **Results → Suspect ports** after a poll or when reviewing a saved poll. Choose a known-good poll or set an expectation on an individual port. A port expectation takes priority. Check the baseline source alongside the observed speed and duplex.

A link at 100 Mb/s may be exactly right for a controller. The same reading on a port previously running at 1 Gb/s merits a check of both ends and the cable. A half-duplex reading describes this end only. Confirm the far end before diagnosing a mismatch.

Use **Set expectation** to specify a whole number of Mb/s, a duplex mode or both. Choose **Remove expectation** to return to the comparison poll. Save the current poll to keep your expectations. A known-good file is a reference for this session, so select it again after reopening a poll. It stays separate from the file you save. If a switch or port cannot be identified uniquely, review the two source polls before drawing conclusions.

## Read one port or watch a small group

Counter reads are optional. Start from a fresh SSH poll and select one to four physical ports on the same switch. Changing the effective username, password or enable password requires a fresh SSH poll before another check on that switch. Saved polls are for offline review only.

- **Read once** collects one set of totals.
- **Watch 30 s** attempts up to three reads per port, with at least ten seconds between requests for the same port. The 30-second limit includes connection time. A slow response can leave fewer samples.
- **Stop** ends the check. A refusal also ends the run, without retrying. The normal SSH host checks still apply.

Each request names one port. PiNT Live issues no counter clear, configuration change or ping. Each command has a five-second read timeout. The parser rejects replies over 65,536 characters, more than 512 lines or any line longer than 2,048 characters. Paged replies, a different port and multiple port headings leave counters unavailable. The sample keeps the command, time with UTC offset, status, unit and recognised counts. It excludes the raw reply.

Use Shift or Command on Mac, or Shift or Ctrl on Windows, to select several rows. The elapsed time includes SSH login. Close the view or change site to stop. Save the poll to retain readings. History keeps the most recent 12 checks with readings per switch. Switching sites clears the comparison poll.

## Interpret a change

Totals can include events since boot or the last counter clear. A historic CRC count of 24 followed by 24 shows no increase during that interval. A rise from 24 to 29 in ten seconds gives five additional events, or 0.5 events/s. CRC errors can also contribute to input errors. Do not add the two counts.

Only compare consecutive readings for the same port within one run. A falling total could indicate a reset or wrap. Live also checks a reported IOS counter clear time. If a counter disappears between two readings and then falls, the reset could belong to either interval. Live withholds both rates unless another reading establishes which interval changed. PiNT Live withholds the changes and rates for that interval. Missing fields remain unknown. **Port counters** in Excel keeps totals, changes and rates separate. Blank readings mean unknown.

The **Review** filter keeps a rise or reset in the latest check for each port even if the last interval was quiet. The detail panel shows the individual intervals. The **Suspect ports** sheet uses the selected baseline and port expectations at export time. Excel includes the **Port counters** sheet when samples are available. Older releases can open the poll but omit these additions when saving again.

## Platform coverage

These commands and layouts were checked against vendor documentation and synthetic replies. Physical switches, firmware variants and restricted logins still need field checks.

| Platform | Example request | Readings and limits |
| --- | --- | --- |
| Ruckus FastIron | `show interfaces ethernet 1/1/7` | CRC, input errors and output errors. Individual queues are not combined into a port discard total. [FastIron Management Guide, pages 51 and 63](https://docs-be.commscope.com/bundle/fastiron-08090-managementguide/raw/resource/enus/fastiron-08090-managementguide.pdf#page=51) |
| Cisco IOS and IOS XE | `show interfaces Gi2/0/7` | CRC, input errors, output errors and the labelled input queue drop count. [Catalyst 2960 IOS reference](https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst2960/software/release/15-0_1_se/command/reference/cr_2960/cli2.pdf#page=88), [Catalyst 9200 IOS XE reference](https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9200/software/release/17-12/command_reference/b_1712_9200_cr/interface_and_hardware_commands.html) |
| HP/Aruba ProCurve, ArubaOS-Switch | `show interfaces B9` | Receive FCS errors, total receive errors, receive discards and transmit drops. The reviewed output does not supply total transmit errors. [Aruba 3810 / 5400R guide, page 125](https://www.arubanetworks.com/techdocs/AOS-Switch/16.09/Aruba%203810%20_%205400R%20Management%20and%20Configuration%20Guide%20for%20ArubaOS-Switch%2016.09.pdf#page=125) |

Cisco's input figure covers [full input queue drops](https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/interface/command/ir-xe-3se-3850-cr-book/show_cable_diagnostics_tdr_through_switchport_voice_vlan.pdf#page=55). Unlabelled output drops stay unknown because [Catalyst software can report bytes or packets](https://www.cisco.com/c/en/us/support/docs/switches/catalyst-9300-switch/216236-troubleshoot-output-drops-on-catalyst-90.pdf#page=2).

None of these reviewed layouts provides a reliable total of physical link transitions. PiNT Live leaves that field unknown. Interface resets, up time and FastIron microflaps over a configured interval measure different things.

Run `.venv/bin/python -m unittest tests.test_counters` to exercise the parsers offline.
