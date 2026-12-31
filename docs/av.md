# IGMP and QoS in PiNT Live

PiNT Live can replay a complete three-switch example without any network access. The switch output is synthetic. No hardware has been checked with these new commands.

## Try it offline

From the project root with the Live virtual environment active, run the following commands.

```sh
python -m scripts.av_example build/av
python -m scripts.av_example build/av --healthy
```

Each run goes through the real job queue, vendor collectors and parsers using in-memory replies. It prints the findings and writes an Excel workbook and a saved poll. Open `build/av/AV-example.json` in this build of Live. Choose **Results → AV findings**, select a row and inspect the evidence, AV impact and next check. Search for `AUDIO-IN` or filter by assessment. **Export → Excel workbook** writes the full poll regardless of the visible filter. Use **Go to inventory** on the IGMP or QoS sheet to reach the filterable rows.

| Example path | Evidence | Interpretation |
|---|---|---|
| VLAN 20, STAGE Po2 to CORE lg6 | Both active Cisco members Gi1/0/1 and Gi1/0/2 have the input policy AUDIO-IN. It maps DSCP 34, 46 and 56 to 0. The Ruckus bundle classifies DSCP. | One possible DSCP break. Compare markings on both sides and check policy hits. |
| VLAN 20, STAGE, CORE and BOOTH | Only CORE reports snooping disabled. | Verify the broadcast domain and group forwarding. |
| VLAN 20, BOOTH port 1 to STAGE Gi1/0/3 | Forced fast leave on a tagged link to another switch. | Check how quickly a leave could interrupt other listeners. |
| VLAN 30, STAGE and BOOTH | Both report no active querier, and the scope expects one. | Confirm the election and look for periodic general queries. |

The healthy replay uses identity mappings on the Cisco members, enables snooping on CORE, removes forced leave and reports a querier on VLAN 30. Both examples deliberately refuse legacy Cisco MLS commands. Their unknown queue details stay visible, including when there are no suspected faults.

## Using the AV controls

1. In **Switches**, choose **AV poll** to check every switch in the list. If some belong to another network, highlight only the ones you intend to check first. The button shows how many it will poll. The ordinary **Poll switches** action still runs the existing inventory poll against the listed switches.
2. Enter AV VLAN IDs from 1 to 4094, separated by commas or spaces. For the active querier check, leave the second box blank for all selected VLANs, enter a subset, or type `none`. Scope affects analysis. No text entered here is sent to the switches.
3. **Poll** checks SSH host keys before login, then runs the ordinary read-only inventory commands and additional show commands in each session. It never follows a neighbour address. **Retry** in an AV poll uses only highlighted failed switches from that poll and retains its VLAN choices. A timeout on an extra command stops the remaining reads on that session so a late answer cannot be mistaken for another command.
4. Save the poll to review the same scope and parsed evidence later. AV polls discard raw CLI output, including running configurations. Ordinary polls retain the existing separate, warned raw export. Workbooks and saved polls still contain potentially sensitive inventory such as switch names, IP and MAC addresses, port descriptions and policy names. Share accordingly.

Polls saved before v1.1.0 have no AV evidence. A v1.1.0 AV poll may already contain inferred Cisco settings. Poll again with suitable permissions to refresh them. Compare continues to compare ordinary inventory, including any extra LAG and neighbour information available during an AV poll. For a cutover use the same poll mode on both sides. For Cisco AV polls saved by v1.1.0, the AV comparison shows a coverage note because the earlier settings may have been inferred.

## Compare two AV polls

PiNT Live v2.0.0 adds **AV comparison** alongside the existing lists in Compare. It uses the same switch matching and poll order. Only VLANs selected in both polls are compared for VLAN-specific IGMP settings and group membership. Global, port and bundle settings have separate scopes. Each switch has one sample time for the whole read. Check dates and offsets if the polls overlap.

Run `python -m scripts.av_compare_example build/av-pairs` from the project root with the virtual environment active. These examples use synthetic responses and fixed times.

1. Open `build/av-pairs/after.json` and choose **Compare**. Select `before.json` and choose **AV comparison**. In **Configuration**, check CORE’s snooping setting on VLAN 20 and the AUDIO-IN policy on STAGE’s two physical bundle members. The DSCP assessment is inferred. Live did not measure packet markings.
2. In **Observed**, compare elected queriers on VLAN 30. **None** is an explicit absence. Missing data remains unknown. **Coverage** shows which legacy Cisco MLS commands were refused or unsupported. A missing fast leave port list cannot establish that fast leave was disabled.
3. Open `members-after.json` and compare with `members-before.json`. **Membership** shows Hall Gi1/0/9 only in the earlier poll. Gi1/0/8 remains listed. The shared uplink and the same group on VLAN 30 have no membership change. Stage’s refused read stays in Coverage.

Coverage rows do not count as changes. If a group table is incomplete, unclassified or ambiguous, check that reading before interpreting missing ports. Live uses the bounded multicast index and flags a partial comparison after 16,384 rows. The switch commands, saved poll format and Excel sheets stay the same.

## Reading the report

The two sheets show the findings first, then inventory for the switches in scope. IGMP lists known VLANs, including any outside the AV checks. QoS lists interfaces and logical bundles. The reports distinguish configuration, operational output and the assessment inferred from them. **Unknown** means there was no usable answer for that field. **None** requires explicit evidence. A **suspected fault** needs corroboration on the network. An **observation** describes evidence without claiming fault or verified packet delivery.

- **DSCP.** The first check uses common Dante and AES67 codepoints 56 (CS7), 46 (EF) and 34 (AF41). Confirm the markings used by the actual endpoints. See [Audinate's Dante network guide](https://assets.audinate.com/wp-content/uploads/2019/08/adding-dante-to-your-network-audinate.pdf) and [Shure's QoS guide](https://service.shure.com/articles/en_US/Knowledge/QOS-In-Depth).
- Link candidates come from switch neighbours, trunks, tagged ports and LAGs. Live matches a peer by unambiguous identity and port inside the poll, including member ports. An allowed-all trunk needs other evidence of the VLAN. A possible break requires an explicit best-effort rewrite on a relevant, up interface. Missing trust, a different queue number, a policy name or a missing peer alone cannot trigger it. An explicit local ambiguity blocks fallback to a global default. A peer outside the poll stays unresolved.
- **Snooping.** The same VLAN ID is compared across polled switches, operational against operational or configured against configured. Independently reused VLAN numbers can produce misleading results. Poll separate broadcast domains separately.
- **Querier.** A configured address, router port, group or local non-querier role does not prove an election. Absence is suspected only when all identified participants explicitly report none and there are no unpolled switches or unresolved membership gaps. A blank, unsupported or failed read cannot establish absence. Different active queriers on one VLAN are a suspected fault, because a VLAN elects one. First check that the switches share a broadcast domain. If a ProCurve switch names only itself, Live shows its address in that VLAN, or **This switch** if the configuration has none.
- **Fast leave.** A switch peer, a tagged bundle with neighbour evidence or several learned MACs on the VLAN suggest a shared path. A tag alone leaves sharing unknown. Confirm actual downstream listeners before drawing conclusions.

## Extra commands and hardware checks still needed

All three platforms reuse the existing inventory and running configuration read. The additional commands below are fixed. The one exception, a neighbour read on HP/Aruba, only adds a port number. No configuration mode, packet capture, test traffic or discovery of further targets is involved. Availability and output formats vary by release and privilege level.

### Ruckus ICX / FastIron

`show ip multicast`, `show ip multicast group`, `show qos-tos`, `show qos-profiles all`.

Live reuses LLDP, CDP/FDP and LAG membership. Check stack port naming, elected-querier fields, group continuation rows, ACL precedence, per-member overrides and edge-only fast leave. A local query address alone is insufficient. A traffic class may share a hardware queue. The displayed traffic-class map and scheduler are separate. Custom scheduler profiles and ACL bodies remain unresolved. See [FastIron multicast status](https://docs.ruckusnetworks.com/prod/ruckus-docs/fastiron-09010-commandref/%24/showipmulticastGUID-2B3A01CF-6D8B-41D9-91F8-3D2596B0135C3en-US) and [FastIron DSCP remarking](https://docs.ruckusnetworks.com/prod/ruckus-docs/fastiron-10010-trafficguide/%24/DSCPRemarkingOverviewGUID-B1440984-DA9E-47B0-A557-FF5A9D008FF94en-US).

### Cisco IOS / IOS-XE

`show cdp neighbors detail`, `show lldp neighbors detail`, `show etherchannel summary`, `show ip igmp snooping`, `show ip igmp snooping querier detail`, `show ip igmp snooping mrouter`, `show ip igmp snooping groups`, `show mls qos interface`, `show mls qos interface queueing`, `show mls qos maps dscp-output-q`, `show policy-map interface`.

The standard poll checks `show privilege`. Below level 15, or if Live cannot read the level, a missing trunk setting stays unknown, including on a port channel. Live keeps explicit VLANs and skips the C9300 default for DSCP preservation. Restricted command views can hide lines even at level 15.

Live recognises both `P` and `bndl` as active membership. A member that is down, suspended or waiting stays in its bundle with that state. Standalone, hot standby and unsuitable ports are listed beside the bundle and keep their own settings. If the summary is unavailable, a configured member does not establish its own default allowed VLAN list. An explicit list on an independent trunk is still usable.

Check member flags, VLAN pruning and the actual policy direction. The wired default is inferred only for a recognised C9300 running 17.12.x with level 15, a complete configuration and no overriding evidence. On that platform, verify the physical EtherChannel members. Other models can have different binding rules. See [Cisco's EtherChannel restrictions](https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9300/software/release/17-12/configuration_guide/qos/b_1712_qos_9300_cg.pdf#page=46) and [wired trust defaults](https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9300/software/release/17-12/configuration_guide/qos/b_1712_qos_9300_cg.pdf#page=75).

Simple DSCP classes, identity mappings, attached service policies and a single static source template are recognised. Nested policies, dynamic bindings, ACLs, table maps and hardware-specific IOS-XE queues require manual verification. Legacy MLS commands can be unavailable. The configured query interval in local querier detail is not a measured interval from the elected device.

### HP / Aruba ProCurve

`show ip igmp`, `show ip igmp config`, `show qos type-of-service`, `show qos queue-config`, `show bandwidth output`, `show lldp info remote-device`.

Some firmware shortens long port IDs and names in that last table. For those rows only, Live then sends `show lldp info remote-device PORT`, for up to 96 ports. It uses the full report only if it agrees with everything visible in the row.

This covers ProVision / ArubaOS-Switch, excluding CX. A partial priority table alone cannot confirm that all three AV markings are preserved. Confirm truncated LLDP identities, IGMPv3 ports, source-port and VLAN classifier precedence, and per-model queue layouts. Diff-services and 802.1p queue tables document settings. They cannot prove on-wire classification. The automatic single-client optimisation is distinguished from forced fast leave. See [Aruba's multicast guide](https://www.arubanetworks.com/techdocs/AOS-Switch/16.11/Aruba%202930%20M%26F%20Multicasting%20and%20Routing%20Guide%20for%20AOS-S%2016.11.pdf#page=13).

## Field validation

The next step is to compare the parsed fields with approved, sanitised output from each model and firmware in use. For a suspected reset, confirm the VLAN and physical path, then compare actual ingress and egress DSCP and queue counters under representative traffic. For multicast, confirm the active querier and its query cadence, group membership and what happens to a second listener when the first leaves. None of those traffic behaviours can be verified from a single software snapshot.
