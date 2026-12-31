# Neighbour evidence in PiNT Live

## Reading a report

Open a fresh or saved poll. In **Map**, search for `FDP`, `LLDP-MED`, a device or a port. Select a report in **Links and switches**, expand **neighbour reports** and use **Show in Results** on the local port. The switch name, port, source protocol and advertised address belong to that observation. A report can outlive a connection. Confirm cabling separately.

| Platform or protocol | Evidence Live can use | Limits |
| --- | --- | --- |
| Ruckus FastIron including older Brocade and Foundry layouts | The ordinary read `show fdp neighbors detail` can contain both Foundry Discovery Protocol and intercepted CDP. The same poll already reads `show lldp neighbors detail`. | Live keeps the mixed source as **CDP/FDP**. A platform name or port spelling cannot distinguish the two protocols. Older CLI patterns have synthetic coverage only. |
| FastIron LLDP-MED | Recognised MED sections under a single LLDP neighbour can supply the device class, voice policy and advertised power. | The management address and port ID come from the LLDP record. Local IDs and MAC IDs alone cannot identify a physical interface. FastIron usually sends a MAC address as its port ID and names the port in its description. Live uses that description if the polled neighbour has a port of that name. |
| Cisco IOS and IOS-XE | An AV poll reads CDP detail and LLDP detail separately. Recognised LLDP **MED Information** can include voice and voice signalling policies and power. | Ordinary Cisco polls omit these commands. A generic VLAN field cannot fill in a missing MED policy. |
| HP ProCurve and ArubaOS-Switch | An AV poll reads the LLDP summary with `show lldp info remote-device`. | MED detail needs a port selection. Live does not make per-port requests. |
| Extreme EDP | Unsupported. EDP advertises Extreme switch information that can age out. | No Switch Engine poller. An Extreme switch seen over LLDP remains an LLDP observation. |
| Legacy Nortel and Bay Networks SONMP, also called TDP | Unsupported. A topology table can include its own device, and a topology address can also appear in LLDP. | No Fabric Engine or legacy Nortel poller. A shared IP cannot establish a link between two devices. |

## Which links count

- **Reciprocal** requires reports for the same two physical ports in opposite directions from eligible LLDP or CDP records. It describes the reports. It cannot prove the cable route or packet delivery. Parallel links and individual bundle members keep separate port identities.
- **Direct link unverified** means the FastIron mixed table alone cannot establish adjacency. An FDP advertisement can cross another switch. Live keeps it in the list, including after reopening an older poll. An exact port pair already reported by LLDP or CDP can show the additional source without gaining a reverse report. Duplicate copies of the same report do not add lines.
- **CDP only · direct link unverified** appears when the poll includes a Ruckus switch and only CDP reports the pair. FastIron passes CDP on without reading it unless CDP is switched on, so two Cisco switches can list each other from either side of a Ruckus. The Map draws a dashed line and a trace stops there. A switch does not normally pass LLDP on, so turn on LLDP on both Ciscos if the cable is direct.
- **Seen through another switch** means that LLDP names a Ruckus switch on the same port. Live lists the CDP report and draws no line for it. If the Ruckus was not polled and LLDP does not name it, Live cannot tell that it is there and the pair reads **Reciprocal**.
- **LLDP-MED endpoint** identifies an advertised endpoint class. A phone may advertise a bridge and use a switch-like port name. Live keeps the endpoint in Results and off the switch drawing. Missing or conflicting MED class evidence with an advertised policy or power also leaves the device type unverified.
- Incomplete, unsupported or conflicting evidence cannot confirm a hop in **Trace a VLAN**, pair optics in **Fibre health** or establish an AV peer. A blank, refused or unreadable FDP reply cannot establish that an earlier neighbour disappeared. FDP is off by default on FastIron, so a blank reply does not mark the switch incomplete. An explicit empty table is different.

## Advertised policy and power

For example, **Voice VLAN 24 tagged, L2 5, DSCP 46** records what a neighbour advertised. Check switch configuration and forwarding separately. **PD 5.3 W** is a powered device advertisement. **PSE** identifies the power sourcing equipment. Neither reading measures draw or alters PoE headroom. Unknown and conflicting readings stay labelled. Voice policy does not change configured VLAN membership, switch QoS or an AV comparison.

Saved polls keep the optional MED readings on their LLDP record. The parsed MED fields exclude location, serial number and asset details. Saved polls still contain network identifiers. The normal Excel layout is unchanged. An explicitly requested raw worksheet can include sensitive original output. Keep these files private.

## Evidence and field checks

All examples and tests here use synthetic data. This change adds no switch commands. Live never connects to a discovered device, captures packets or configures a switch as part of discovery. No physical platform or firmware was verified for this change. For a future authorised field check, record model, software version, command availability and sanitised examples of the corresponding local port, remote ID, MED policy and power. Compare with a separately verified cable path.

- RUCKUS [FDP behaviour and pass-through](https://docs.ruckusnetworks.com/prod/ruckus-docs/fastiron-10010-managementguide/%24/FoundryDiscoveryProtocoloverviewGUID-4C951D0A-F050-4DC7-96AA-FDBEC3D20C094en-US), [mixed table and FastIron formats](https://docs.ruckusnetworks.com/prod/ruckus-docs/fastiron-10010-managementguide/%24/VerifyingFDPGUID-DFE26FD1-5464-4601-81D6-B9F81E1C348E6en-US) and [command detail](https://docs.ruckusnetworks.com/prod/ruckus-docs/fastiron-08095-commandref/%24/showfdpneighborsGUID-96516BFE-31B6-47BC-8C7C-EA894EF7EDC03en-US). CDP is [off by default](https://docs.ruckuswireless.com/fastiron/08.0.60/fastiron-08060-commandref/GUID-8F7C2481-5A81-4329-80A6-67A3FC6FB2D9.html).
- RUCKUS [FastIron 08.0.61 management guide, pages 151 to 156](https://docs-be.commscope.com/bundle/fastiron-08061-managementguide/raw/resource/enus/fastiron-08061-managementguide.pdf?save_local=true#page=155) and Cisco [IOS XE LLDP examples, page 13](https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/cether/configuration/xe-16/ce-xe-16-book/ce-lldp-multivend.pdf#page=13).
- HPE Aruba [remote-device summary and per-port detail](https://arubanetworking.hpe.com/techdocs/AOS-S/16.10/MRG/WB/content/common%20files/vie-adv-cur-nei-mib.htm).
- Extreme [Switch Engine EDP](https://documentation.extremenetworks.com/switchengine_32.5/GUID-8791FAA9-2996-459A-8689-21B51ABBB611.shtml) and [Fabric Engine SONMP](https://documentation.extremenetworks.com/FABRICENGINE/SW/86/FabricEngineUserGuide/GUID-9F6E20E1-0785-4159-928B-F3D47A6A8C01.shtml).
