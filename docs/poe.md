# Plan PoE headroom

PiNT Live v1.4.0 adds an optional power read. You can also explore the example below without connecting to any switches.

## Try it without a network

From the project folder, run `.venv/bin/python -m scripts.poe_example poe-example.json` with a new filename. Open that poll in this build. Choose **Results → PoE headroom** and use the arrow keys to move between pools.

| Pick | Try | What to expect |
| --- | --- | --- |
| Core | Set six devices at 15 W each, then seven | 370 W budget less 280 W allocated leaves 90 W. Six use the balance exactly. Seven are 15 W short. The measured 210 W stays separate. |
| Stage | Set one 15 W device, then change members | Member 1 is 7 W short. Member 2 has 175 W left. Their budgets stay separate. |
| Booth | Set one 15 W device and choose **Lose one supply** | The switch reports a 300 W failover budget and 290 W reserved. Another 15 W leaves a 5 W shortfall. |
| Annex | Inspect the refused read | Power stays unknown. Its ordinary port remains available. |

On **Core**, select port **1/1/23** in Results to see a denial. On **Map**, choose the **lg6** to **Po2** link. Expand **1/1/20** to see 12.25 W drawn and 15 W allocated, then use **Show in Results**. This synthetic poll shows selected interfaces. The pool totals cover the entire switch.

## Collect a snapshot

On **Switches**, turn on **Include PoE** before starting a normal or AV poll. AV polls use the selected switches. The option resets when a new poll starts. A retry keeps the choice for a failed row only if its address and vendor still match. The existing connection and SSH host checks apply.

Live sends up to two read-only commands at the end of the session, with a 30-second read timeout per command. It checks Stop between reads. The parser rejects replies over one million characters or lines over 4,096 characters. An unsuccessful optional read stops further power commands on that switch. There is no extra connection, per-port command loop or power retry. Unsupported, unrecognised, refused and incomplete replies can leave gaps. Usable earlier evidence and ordinary inventory remain available.

## Read the figures

- **Budget** covers one reported switch, chassis, member or module. Overlapping chassis and module totals must stay separate. Never add their spare watts together.
- **Draw** is measured consumption. **Allocated** is power assigned or reserved. A port limit is a separate ceiling. The **Free** column keeps the switch's figure even when it differs from the computed balance.
- **Headroom** uses budget less allocation when both are known. Otherwise an explicit free figure can provide the starting balance. An incomplete FastIron module subtotal or an allocation that implies more than the reported free power blocks planning. Live keeps the reported free figure visible. Draw alone cannot establish how much power can be reserved. Missing figures stay unknown, including when a reply contains only port readings.
- **Additional devices** reserves the count times watts each against that one balance. The calculation is local. Set the count to zero to see the starting balance. A negative result is a shortfall. Check power class, per-port limits and free sockets separately.
- **Lose one supply** requires an explicit, positive failover budget no greater than the normal budget and a known allocation in that same pool. It replaces the normal budget with the failover figure. A supply count or a redundancy reserve alone cannot enable this calculation.
- **Denied on switch** lists observed denials across that switch. A denial can reflect a port limit. A fault, a sleeping device or a historic counter alone cannot establish a current denial. Read the sample times and any partial coverage notes before relying on the list.

## Platform coverage

These are documented layouts exercised with synthetic replies. Firmware, command access, power hardware and stack layouts still need field checks.

| Platform | Reads | Evidence used |
| --- | --- | --- |
| Ruckus ICX FastIron | `show inline power` | Capacity, current free, consumed and allocated columns, explicit denials. A device grand total takes precedence over module totals. A lone module total is usable for a single observed module. Repeated capacities need distinct member evidence. Dynamic reserved and unconsumed figures keep their labels. |
| Cisco IOS and IOS XE | `show power inline`, then `show power inline police` where supported | Available, used and remaining describe the allocation budget. The first port table describes assigned power and limits. The second can supply measured operating watts. A combined draw cannot be split between members. Changed states and conflicting records leave gaps. |
| HP/Aruba ProCurve, ArubaOS-Switch | `show power-over-ethernet`, then `show power-over-ethernet brief` | Chassis and module summaries, explicit draw, reservation and failover figures where supplied. An unspecified used figure stays separate. Older port tables report a limit and actual draw. Newer tables distinguish PSE reservation and device draw. Legacy PoE enabled with detection disabled signals a module power shortage. ArubaOS-CX is outside this driver. |

### Vendor references

- Ruckus [FastIron 10.0.20 command reference](https://docs.ruckusnetworks.com/prod/ruckus-docs/fastiron-10020-commandref/$/showinlinepowerGUID-EF640C54-C125-4249-9289-CCB904D988D16en-US) and [dynamic power examples](https://docs.ruckusnetworks.com/prod/ruckus-docs/fastiron-10020-managementguide/$/DisplayingdetailedinformationaboutPoEpowersuppliesGUID-0A7B2416-A905-40FE-BF31-AED0C81B64438en-US).
- Cisco [IOS 3750-X command reference, Tables 2-40 and 2-41](https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst3750x_3560x/software/release/12-2_53_se/command/reference/3750xcr/cli2.html) and [IOS XE C9300 command reference, Tables 17 and 18](https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9300/software/release/17-14/command_reference/b_1714_9300_cr/interface_and_hardware_commands.html).
- HPE Aruba [2930 M/F AOS-S 16.11 guide, pages 101 to 108](https://www.arubanetworks.com/techdocs/AOS-Switch/16.11/Aruba%202930%20M%26F%20Management%20and%20Configuration%20Guide%20for%20AOS-S%2016.11.pdf#page=101) and [Aruba OS Switch examples, page 36](https://www.arubanetworks.com/assets/_ja/support/cg/UG_ArubaOS_Switches.pdf#page=36).

## Save and export

Saved polls keep integer milliwatts, original unit labels, command outcomes and sample times with UTC offsets. The PoE replies themselves are discarded. Opening a poll or changing a scenario makes no network requests. Existing polls without PoE stay usable. Older builds ignore the new readings and drop them if you save again. Keep the original file.

Excel adds a **PoE** sheet with the basis, headroom, free watts, observed denials and sample history, and appends power columns to the switch sheets. Numeric power columns use watts. A blank reading means unknown. Exports record the observed evidence, leaving temporary what-if settings out of the workbook.
