# 🍺 PiNT Live

### Pi Network Tools — Live

> **Automated network documentation. Pull live switch data, map every port to a MAC to an IP, and export clean, accurate spreadsheets — in minutes, not days.**

![PiNT Live showing the results of a poll: totals across the top, then every port on each switch, with one port's details open beside the table](docs/results.png)

---

## What is PiNT Live?

Network documentation is painful. It's out of date the moment you write it, and half the time it never gets written at all.

PiNT Live fixes that. Provide it with a list of switch IPs and credentials, point it at your network, and it does the rest — SSHing into each device, pulling live data, and building you a structured, accurate Excel workbook that reflects your network *right now*.

---

## ✨ Features

- **Multi-switch polling** checks SSH host keys before login. Approve new switches together and verify any changed key separately. Telnet has a separate warning.
- **Mixed-vendor polling in one run** — each switch can be set to **Ruckus**, **Cisco IOS / IOS-XE**, or **HP/Aruba ProCurve** independently, with the correct command set used for each
- **Shared and individual logins** include an optional enable password. Set overrides for a single switch or several at once.
- **Resilient polling** keeps successful results and retries an ordinary read timeout once. A refused enable password is never retried automatically.
- **Collection notes** flag detected refusals, incomplete replies and limited Cisco privileges in Results and on the Excel Summary. The Summary also lists unfinished PoE and optic reads and any switch that failed to poll.
- **Live progress**: watch each switch connect, be read and finish, with the reason beside any that fail
- **Everything about a port in one place**: select it to see its VLANs, LAG, neighbour and every device on it
- **[Find a device](#find-a-device)** traces MAC, IP and hostname evidence offline.
- **[Fibre health](#fibre-health)** shows signed optical readings, module limits and both directions of confirmed physical links.
- **[Suspect ports](#suspect-ports)** compares link modes and offers short, read-only SSH counter checks.
- **[AV comparison](#av-comparison)** separates configuration, observations, group membership and coverage across polls.
- **[Multicast groups](#multicast-groups)** shows IGMP membership and coverage by VLAN.
- **[Trace a VLAN](#trace-a-vlan)** inspects candidate paths between two ports.
- **[Switch map](#switch-map)** shows reported connections, parallel links and expandable bundles in fresh or reopened polls.
- **Before and after comparison**: save a poll, reopen it and see what changed after a cutover. Ports where only MAC addresses differ are listed separately, and a switch that failed to poll shows as Unknown, not removed.
- **Stop control** — cooperatively stop between commands or switches while preserving completed results
- **Live data collection** reads system details, interfaces, MAC tables and running configuration. FastIron polls also read LAGs, LLDP and the mixed CDP/FDP neighbour table.
- **LAGs and trunks**: maps Ruckus LAG names and IDs to physical members, member health, tagged/untagged VLANs and the MACs learned on each LAG. HP/Aruba trunks show their members, VLANs and MACs too.
- **AV networks**. Check IGMP and QoS on selected switches, review the evidence for suspected uplink and multicast problems, and export both inventories to Excel. See the [AV guide](docs/av.md).
- **Optional address enrichment**: combine ARP workbooks (.xlsx) with DHCP exports (.txt, .csv, .tsv or .xlsx) to map port MACs to IPs and hostnames.
- **Structured Excel export** includes a summary, per-switch and LAG sheets with port-state colours, VLANs, MACs and neighbour reports. Optional IP and hostname columns show imported addresses. The assignment column distinguishes static addresses, DHCP leases, reservations and unknown assignments.
- **Workbook navigation** — Summary links open each switch's Main, RAW, and LAG sheets; every detail sheet links back to Summary
- **Optional raw-output sheets for ordinary polls** — include searchable, line-numbered CLI output when needed, with an explicit sensitive-data warning
- **Large-site UI performance** — a lightweight results table handles site-sized polls without creating thousands of individual GUI widgets
- **Dark and light**: choose **Midnight** or **Daylight** in **Settings**, or match your computer
- **Clean, readable output** — built for sharing with teams and clients, not just engineers

---

## Download the desktop app

[**Download the latest stable PiNT Live**](https://github.com/ReeceRRG12/PiNT-Live/releases/latest). No Python installation needed.

**On macOS 11, stay on [v0.9.4](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4).** Newer releases require macOS 12 or later.

| Platform | Download | Open the app |
|---|---|---|
| Windows 11, or Windows 10 version 1809 or later, x64 | `PiNT-Live-vX.Y.Z-Windows-x64.exe` | Download and double-click the portable EXE. |
| macOS 12 or later, Apple Silicon (M-series) | `PiNT-Live-vX.Y.Z-macOS-Apple-Silicon.dmg` | Open the DMG, drag **PiNT Live** into **Applications**, then launch it there. |
| macOS 12 or later, Intel | `PiNT-Live-vX.Y.Z-macOS-Intel.dmg` | Open the DMG, drag **PiNT Live** into **Applications**, then launch it there. |

From v2.2.3, the Mac app and disk image are Developer ID signed and Apple-notarised. Earlier versions, including v2.2.2, are not notarised. The Windows EXE remains unsigned and SmartScreen may ask for approval. Each download has a SHA-256 checksum alongside it. The Mac apps are built on macOS 15, and have not been tried on anything older. The [validation sheet](docs/validation.md) lists what has been tested on real switches and what has not. Real Windows DHCP exports are still untested.

### Checking for updates

From v1.0.0 onwards, check for updates in **Settings**. On v0.8.0 to v0.9.4, use **About → Check for updates**. On v0.7.0 or earlier, download and install the latest compatible version manually first.

1. Open **Settings** and select **Check for updates**. **Check when PiNT Live opens** is off by default. If you turn it on, PiNT Live checks once in the background each time it starts, and shows an **Update to** button at the bottom left when there is a new version. It stays quiet when offline or up to date.
2. Review the new version, its notes, file name and size. PiNT Live selects the Windows x64 EXE, Apple Silicon DMG or Intel Mac DMG for this computer. Choose **Download…** and pick a folder, or leave it for another time.
3. Follow progress or choose **Cancel**. A stalled connection may take a few seconds to stop. Choose a local folder that supports download security metadata and hard links, such as Downloads on NTFS or APFS. Existing files are never replaced.
4. When verification completes, the app shows the saved path. Export any results you want to keep and quit PiNT Live. On Windows, launch the new portable EXE yourself. On macOS, open the DMG in Finder and drag PiNT Live into Applications. Follow your system's security prompts.

Checks use the public [PiNT Live GitHub Releases](https://github.com/ReeceRRG12/PiNT-Live/releases) API over HTTPS. They send no switch details, credentials, exports or installed version. The app examines up to 100 recent releases and offers only the highest newer stable `vX.Y.Z` version. It excludes drafts, prereleases and beta tags even if GitHub marks them as stable. The app only downloads a package after you request it. It checks the saved size and SHA-256 against the matching release checksum and, when present, GitHub's digest. Failed or cancelled downloads are discarded. Windows Internet zone metadata or macOS quarantine must be applied before the package becomes available.

These checks detect corruption. Both the package and checksum come from GitHub, so verifying the publisher still requires signing. PiNT Live never launches a download, runs an installer or replaces the running app. Installation remains manual on both platforms.

The launch and appearance preferences are stored separately in `%APPDATA%\PiNT Live\updates.json` on Windows or `~/Library/Application Support/PiNT Live/updates.json` on macOS. They persist when you replace the app. Live keeps approved SSH public keys in its own OpenSSH-format `known_hosts` file beside `updates.json`. Checks and downloads leave polling sessions, imported data and exported files alone.

### Getting started

![The switch list during a poll, with one line per switch showing how it is getting on](docs/switches.png)

1. On **Switches**, enter the shared username and password. Add an **Enable password** only if required.
2. Choose a vendor, then type or paste your switch IPs or hostnames and press **Add**. Lines, spaces, tabs, commas and semicolons separate entries; duplicates are skipped.
3. Double-click a switch to change its address, vendor or login. To change several at once, select them and use the controls under the list. Each blank login field uses the corresponding shared value.
4. Keep **SSH** selected and set **Switches at once** to **1–20** (default **1**), then click **Poll switches**. At the end of the poll, [verify any new or changed SSH keys](#ssh-host-keys-and-enable-mode).
5. If some switches fail, correct their addresses, logins or vendors and click **Retry**. It uses the current settings and keeps successful results.
6. On **Results**, search, filter by link state, or select a port to see everything about it. A MAC address can be searched for in any format, and searching for “VLAN 20” or “LAG 6” finds its ports.
7. Choose **Export**. The workbook includes all collected results regardless of the visible filter. **Address data** adds IPs and hostnames from ARP or DHCP exports, before or after polling.

**Poll switches** starts a fresh run. **Retry** only polls the failed switches still in the list; newly added switches and those cancelled or not started by **Stop** are not included. The concurrency setting applies to the next run or retry and lasts for the current app session. PiNT Live asks before a fresh run, opening a saved poll or closing the app clears results you have not saved or exported.

| Shortcut (⌘ on a Mac, Ctrl on Windows) | Does |
|---|---|
| ⌘/Ctrl + R | Poll switches |
| ⌘/Ctrl + . | Stop polling |
| ⌘/Ctrl + F | Search the map when open, otherwise search Results |
| ⌘/Ctrl + E | Export to Excel |
| ⌘/Ctrl + S | Save the poll, or save a new encrypted copy while a workspace is open |
| ⌘/Ctrl + Shift + S | Save an encrypted copy |
| ⌘/Ctrl + Shift + O | Open an encrypted workspace |
| ⌘/Ctrl + Shift + L | Lock the workspace |
| ⌘/Ctrl + O | Open a saved poll |
| ⌘/Ctrl + 1, 2 or 3 | Go to Switches, Results or Compare |
| ⌘/Ctrl + 4 | Go to Map |
| ⌘/Ctrl + , | Settings |

### Switch map

Open **Map** after polling or opening a saved poll. Drag to pan, scroll or use **+** and **−** to zoom, and choose **Fit** to bring every switch back into view. Search by switch, address, port or protocol. Select a line or switch, or use the arrow keys in **Links and switches**. Press Return to move into the port details. Expand a bundle with the right arrow, then choose **Show in Results** or press Return on a port. This clears Results filters and opens the correct switch.

- A solid line means both ends reported the same port pair through eligible LLDP or CDP reports. A dashed line means one-sided or partial evidence. If the poll includes a Ruckus switch, a pair seen only over CDP is dashed too, because Ruckus switches can pass CDP through. Expand **neighbour reports** to see who reported what.
- Search **FDP** for mixed FastIron reports or **LLDP-MED** for advertised voice and power evidence. These readings alone cannot confirm a switch link. See [neighbour evidence and coverage limits](docs/discovery.md).
- Members of the same pair of bundles share a line. Separate parallel links stay separate. A member's state comes from the saved interface or membership record. A reported bundle alone cannot confirm a physical pairing.
- A switch that did not answer remains unknown. Missing peers, ambiguous names and unmatched ports stay in the list without a guessed connection. A missing reply cannot tell you whether a cable is present.
- The map only uses this poll. Ordinary FastIron polls can include neighbours. Cisco IOS/IOS-XE and HP/Aruba ProCurve collect neighbour evidence in AV polls. Switches remain browsable even when no neighbours were collected. The map adds no switch commands, DNS lookups or background monitoring.

For an offline example from the source folder, run `.venv/bin/python -m scripts.map_example map-example.json`. Open that file in PiNT Live and choose **Map**. Compare the two-member **lg6** to **Po2** bundle with the separate **1/1/22** to **Gi1/0/3** link. Only Stage reports Booth. The fourth address did not answer.

### Multicast groups

Open a fresh or saved AV poll and choose **Map → Multicast groups**. Search by VLAN, group or source, then select a switch row. **Show port** or Return opens the reported port on the map. Choose **Show in Results** to inspect it. If the report has no unique port match, **Show switch** opens the switch without selecting a port.

- A **Member** row records one switch port for that VLAN and group. Repeated reports on an uplink appear once. Two downstream ports can share it. A **Router** row describes the VLAN’s observed router evidence, separately from group membership. One port can have both roles.
- The source column keeps explicit source addresses, wildcard `*` and exclusions distinct. **Unspecified** means the poll has no source for that observation. The detail shows the switch poll time, operational snooping and active querier, with configuration labelled separately. The time applies to the switch poll as a whole.
- Select **Coverage** to distinguish an explicit empty table from a missing VLAN, incomplete read or unsupported platform. Some older polls combine refusal and unsupported output into a single warning. **Unclassified** keeps evidence Live could not safely interpret. Groups outside the selected AV checks are labelled. An ordinary poll supplies no membership evidence.

The view uses the existing IGMP strings and [AV reads](docs/av.md). It adds no commands or workbook tabs. A group list can expand to 4,096 ports, with a shared limit of 65,536 observations across the view. Oversized lists remain unclassified and the view flags an incomplete index. Membership is a snapshot. It cannot tell you how many listeners were downstream or whether they received a usable stream.

Generate offline examples with `.venv/bin/python -m scripts.multicast_example .local/multicast-190`. Open `shared.json` and compare **239.20.0.1** on VLANs 20 and 30. VLAN 20 shows Core Po7 once, Hall Gi1/0/8 and Gi1/0/9, and the router ports separately. VLAN 30 shows Hall Gi1/0/10 with source 192.0.2.7, an empty table on Core and an unavailable read on Stage. Try `legacy.json` and `ordinary.json` for incomplete and absent AV evidence.

### Trace a VLAN

Open **Map → Trace a VLAN**. Choose **From** and **To** by searching the loaded switches, addresses or port names. Enter a single VLAN ID from 1 to 4094 and choose **Trace**. Live uses only the current or reopened poll. It adds no commands, background checks or changes to saved polls or Excel files.

Read from **Start** (the selected ingress) to **End** (the selected egress). Each numbered hop shows the outgoing port on one switch and the incoming port on the next. Select a row for both sets of readings. **Show outgoing** and **Show incoming** return to the exact map locations. Choose **Show in Results** there to see the inventory. Reopen the trace to inspect the other end. Opening a different poll clears the selection.

- **Last verified hop** marks the end of the continuous evidence from the start. Live checks reciprocal reports, tagged or untagged membership, the native VLAN on each side and the forwarding state. Cisco and HP/Aruba polls say that a port is connected but not whether spanning tree forwards on it, so those hops read **Evidence agrees · forwarding not read**. A link that is merely up leaves forwarding unknown. A raw PVID remains visible even when an untagged assignment cannot be established.
- **First issue** identifies the first supported inconsistency on the selected route. Check both ends before changing a trunk. A native mismatch can coexist with matching tags for the requested VLAN. If the VLAN is missing at one end as well, both are named. A blocked member is shown separately from the state of the whole bundle. Parent readings are labelled.
- **Previous** and **Next** compare alternative routes or separate gaps. One-sided reports leave a gap. Ambiguous links and a switch that did not answer cannot join two paths. The search considers up to 12 routes, 16 links per route, 1,024 visits and 4,096 link inspections. It flags loops and limits. Agreement in a snapshot cannot establish packet delivery.

Generate six synthetic examples with `.venv/bin/python -m scripts.vlan_example .local/vlan-180`. Open a JSON file, choose **Stage Gi1/0/1** to **Hall Gi1/0/8**, and trace **20**.

| Example | What to inspect |
| --- | --- |
| `consistent.json` | Both hops have supporting evidence. Select hop 2 to see the Po7 parent and members. |
| `missing-tag.json` | Hop 1 is the last verified hop. Hall Po7 lists VLAN 30 and omits 20. |
| `native-mismatch.json` | Core Po7 reports native VLAN 1 and Hall Po7 reports 99. Both list tagged VLAN 20. |
| `loop.json` | Compare the direct link with the route through Core. The actual path is uncertain. |
| `blocked-member.json` | Hall Gi1/0/24 reports blocking. Its sibling and parent report forwarding. |
| `unreadable.json` | Core timed out. The two reports cannot establish what happened inside it. |

### PoE headroom

Turn on **Include PoE** for the next poll. Open **Results → PoE headroom** to check a pool, see denied ports and try adding devices. Results and Map also show power for individual ports. The [PoE guide](docs/poe.md) covers the offline example, command support, Excel and calculation limits.

### Suspect ports

Open **Results → Suspect ports** and choose a known-good poll, or set a speed or duplex expectation on one port. **Review** narrows the table to changes, half duplex and counter findings. Select a port for its evidence and next check. An expected 100 Mb/s link is normal.

Try it offline with `.venv/bin/python -m scripts.suspect_example .local/suspect-150`. Open `suspect-ports.json` as the current poll and select `known-good.json` inside Suspect ports. The camera has fallen from 1 Gb/s to 100 Mb/s. The printer is meant to run at 100 Mb/s.

The [counter guide](docs/counters.md) explains **Read once**, **Watch 30 s**, the supported switch outputs and the difference between totals and increases. Saved polls never start a watch.

### Find a device

Open **Results → Find a device** (**Find** in a narrow window). Enter a complete MAC, IP address or hostname. Search only uses the loaded poll and imported address files. It sends no traffic. **Address data** lets you import an ARP workbook or DHCP export and return to the same search. Check the site and date first. Imports stay in memory separately from saved polls. Clear earlier imports before changing sites.

Select a sighting to see its switch, port, VLAN, MAC, address evidence and switch poll time. **Show port** and **Show on map** open that exact inventory entry when it can be identified. A likely access port has one dynamically learnt device on an active link. Other plausible ports, multiple access VLANs, conflicting address matches or incomplete evidence can prevent a suggestion. A switch sampled over five minutes before the newest switch in the poll is treated as stale. A saved poll shows historical sightings. A failed switch leaves a gap.

Try it offline with `.venv/bin/python -m scripts.device_example .local/device-170`. Open `one-edge.json` and search for `02:00:00:00:00:AB`. Stage Gi1/0/3 is the likely access port and Core Po7 is a bundle. Load `addresses.xlsx` as an ARP list to search for `camera` or `192.0.2.40`. Open `two-edges.json` and repeat. Both Stage and Hall are possible, so neither is suggested.

### Fibre health

Turn on **Fibre** for the next ordinary or AV poll. Open **Results → Fibre health** to inspect the optics, compare both directions of a confirmed link and jump to either port. Readings without limits stay ungraded unless the module provides an explicit warning or alarm.

Try it offline with `.venv/bin/python -m scripts.fibre_example .local/fibre-160`. Open `fibre-example.json` and choose **Alarm** to inspect the one-way low reading on Stage. See the [Fibre health guide](docs/fibre.md) for the example, supported commands, timing and Excel evidence.

### SSH host keys and enable mode

- **First connection.** Live stops before sending the SSH login. At the end of the poll, check each address, key type and SHA-256 fingerprint with the device administrator through a trusted channel. No switches start selected. Select only the verified ones. Check the count on the button before clicking it, for example **Trust 2 and retry**. Live saves the approved keys and retries only those switches. It keeps the other results and the AV scope.
- **Returning switch.** A matching key lets the login continue. Live repeats the check on every connection, including AV polls, Retry and the second attempt after a read timeout.
- **Changed key.** Live shows the old and new fingerprints for one switch at a time. **Cancel** is the default. A reset, replacement, key rotation or another site using the same IP can explain a change. You may also have reached a different device. Choose **Replace key and retry** only after independent verification.
- **Enable mode.** Leave the optional shared field blank if no switch needs it. If only some need it, set it on those rows. When a login stops at `>`, give Live an enable password or use an account that goes straight to `#`. A failed enable exchange stops the attempt. Check the details before pressing **Retry**. HP/Aruba and Ruckus use the login username when challenged for a name. A different Manager username is not supported. Cisco can still return partial data without enable.

**Cisco IOS and IOS-XE.** Live runs `show privilege`. If the command fails or the level is below 15, Live warns that `show running-config` may hide settings. It keeps visible VLANs and leaves missing values unknown. It also withholds the C9300 default for DSCP preservation. Restricted command views can hide lines even at level 15. Check the account's command access before treating a poll as complete. Older saved polls may contain inferred values. Collect a fresh baseline before comparing.

### AV polls

Choose **AV poll** and enter the AV VLANs. It covers every switch in the list. To poll only some, highlight them first. The button shows how many it will poll. Choose which VLANs should have an active querier. Open **AV findings** in Results to inspect uplink DSCP handling, snooping consistency, querier visibility and fast leave on shared links. Excel includes **IGMP** and **QoS** sheets for AV polls. To retry an AV poll, select the failed rows and click **Retry**. Live keeps your AV VLAN choices. Raw CLI output is unavailable in this mode.

To try this without connecting to any switches, run `python -m scripts.av_example build/av` in the activated project environment. Open `build/av/AV-example.json` in this build or inspect the accompanying workbook. See the [AV guide](docs/av.md) for the healthy replay, command list, interpretation and hardware checks still needed.

### Encrypted workspaces

Choose **Workspace** to save an encrypted copy, open it in a fresh session or lock the current workspace. Keep the passphrase separately. Existing JSON files and Excel exports stay unencrypted. See the [workspace guide](docs/encrypted-workspaces.md) for the save and unlock steps and recovery limits.

### Comparing polls

Save a poll before a cutover, then compare it with one taken afterwards.

![Two polls compared, with the ports that changed listed under each switch](docs/compare.png)

1. Poll the switches and choose **Save** on **Results** before starting work. The next poll replaces the results on screen, so save first.
2. After the work, poll the same switches again and retry any that failed. Choose **Compare** and pick the saved file. The earlier poll is always shown as Before.
3. Check each list, and select a row to read it in full.

| List | Shows |
|---|---|
| **Port changes** | Ports with a different link, VLAN, speed, port state, LAG, neighbour or description, including any MAC changes on them |
| **MAC only** | Ports where only the MAC addresses differ. MAC tables age out, so a quiet device can look gone without having moved |
| **Switches** | The result for every switch, with any change to its address, name, model, firmware or VLANs |

A switch that failed to poll, or that Stop left unreached, shows as **Unknown** with the reason. It is never reported as removed. Details a switch refused to give are not counted as changes. Switches are matched by name as well as address, so one that moved to a new management address is still compared.

**Open** brings back a saved poll to search, export or compare with another. Excel exports cannot be opened as polls.

### AV comparison

Choose **Compare → AV comparison** when either poll contains AV evidence. The earlier poll is **Before** whichever file you opened. Select a row to see both switch readings, their sample times and the next check. The heading shows each poll's start time, VLAN selection and Live version.

- **Configuration** compares IGMP settings and QoS policies at the same scope. A global setting, a bundle and a physical member can each have their own policy. Look at the parent shown in the detail before interpreting a member override.
- **Observed** compares operational readings such as the elected querier and router ports. A configured querier address cannot establish who won an election.
- **Membership** compares group snapshots on the same switch and VLAN. A port listed only in the earlier poll may have aged out. Check the source and receivers before drawing conclusions about delivery.
- **Coverage** explains unread switches, settings that could not be read, incompatible scopes and incomplete group reports. These notes can appear even for two identical files and do not count as changes. If both configurations were read in full, a DSCP trust, QoS policy or querier setting that has gone counts as a change. An ordinary poll has no AV readings.

For a [synthetic walkthrough](docs/av.md#compare-two-av-polls), run `.venv/bin/python -m scripts.av_compare_example .local/av-200`. Open `after.json`, compare with `before.json` and look for CORE’s VLAN 20 snooping change. Then open `members-after.json` and compare with `members-before.json`. Hall lists Gi1/0/9 only in the earlier snapshot of 239.20.0.1 on VLAN 20.

### DHCP and ARP imports

On **Results**, choose **Address data**. Load ARP workbooks, or choose whether the DHCP file contains **Leases** or **Reservations**, then click **Load DHCP exports…**. Multiple files can be combined before or after polling. Results, Find a device and Excel use the same imports. Choose **Clear all** before loading another site’s files.

**From v2.1.1.** If imports are loaded when you open a saved poll or replace a poll, Live offers **Clear imports** by default. This continues without the old address data and leaves your files on disk. Choose **Reuse imports** only if all the files belong to the same site and collection period. **Cancel** keeps the current poll and imports.

A retry keeps imports for unchanged switch addresses and asks again if a retry target has changed. Live cannot detect a physical move behind the same address. Start a fresh poll or clear the imports when moving between sites. In v2.1.0 and earlier, always use **Address data → Clear all** before changing sites.

- **Windows DHCP console**: select **Address Leases**, then **Export List**, and import the resulting delimited `.txt` or `.csv` file. This list includes reservations, with their MAC under **Unique ID**. Lists exported from the console's **Reservations** folder have been reported without MACs, so they cannot be matched to a port. Windows reservation markers such as `Reservation (active)`, `Reservation (inactive)`, `ActiveReservation` and `InactiveReservation` are recognised automatically.
- **Windows PowerShell**: pipe `Get-DhcpServerv4Scope | Get-DhcpServerv4Lease` into `Export-Csv leases.csv` for every scope at once. Use `Get-DhcpServerv4Reservation` instead for a reservation-only list, and select **Reservations** in PiNT Live before loading it. Keep `IPAddress`, `ClientId`, `HostName` or `Name`, and `AddressState` where available. The full-server XML and native `netsh` configuration exports are not supported.
- **Router/firewall or generic exports**: use a header-based comma, semicolon or tab-separated TXT/CSV/TSV, or the active worksheet of an XLSX workbook. IP and MAC/client ID columns are required; hostname is optional. Device configuration files and vendor-specific command dumps are not supported.

Common headers include `IP`, `IP Address`, `Client IP Address`, `IPAddress`, `MAC`, `MAC Address`, `Unique ID` and `ClientId`. ARP workbooks can also use the headings from a Cisco, Windows or Linux ARP table, such as `Hardware Addr` or `Physical Address`. Text files can use UTF-8, Windows Unicode (UTF-16 with a byte-order mark) or Windows ANSI (cp1252). Only Ethernet MAC-based client IDs can be matched to the switch MAC table; other client IDs and DHCPv6 DUIDs are skipped.

**IP assignment** reports `Static`, `DHCP lease`, `DHCP reserved` or `Unknown`, in the same order as each port's MAC and IP values. Explicit assignment, reservation and address-state fields take priority over the selected file kind. ARP alone, a static ARP entry, or a static switch MAC-table entry does not prove that an IP is manually configured. To record a confirmed static IP, include an `IP assignment` column containing `Static` in the ARP workbook or DHCP-format table. Unrecognised or conflicting classification fields remain Unknown. Windows DHCP/BOOTP `Type` describes protocol support and does not establish reservation status, as documented in [Microsoft's client information structure](https://learn.microsoft.com/en-us/windows/win32/api/dhcpsapi/ns-dhcpsapi-dhcp_client_info_vq).

Later imported rows replace an earlier IP for the same MAC and keep the last nonblank hostname. For the same MAC/IP pair, an unclassified refresh preserves a known assignment and a reservation takes precedence over an ordinary lease. When the IP changes, the old assignment is discarded. Results and Excel show one IP per MAC. **Find a device** keeps earlier observations visible so you can spot conflicting imports. Use exports from the same site and collection period.

These imports describe an exported snapshot. Rows explicitly marked expired, offered, declined or otherwise inactive are skipped for ordinary leases; inactive reservations remain valid reservation records. Expiry timestamps are not interpreted because text exports can use different regional date formats. Refresh exports when documenting current assignments. Windows TXT fixtures are synthetic and still need confirmation against a real site export.

---

## ▶️ Run from source

PiNT Live requires Python 3.10 or newer. From the project directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
pint-live
```

On Windows, activate the environment with `.venv\Scripts\activate` instead.

On later launches, activate the existing environment and run `pint-live` again.

To run the automated checks from the project directory:

```bash
python -m unittest discover -s tests -v
```

The checks use simulated switch data and do not connect to live hardware. Current maintenance work and its verification status are recorded in [PROJECT_STATE.md](PROJECT_STATE.md).

---

## 🗺️ Roadmap

### Next — Automation / Scheduled Logging
- Run polls on a schedule (every N hours / cron) and auto-export to a configured directory
- Headless CLI mode so a server can keep a rolling log of network state for forensics
- Time-series friendly output (CSV/SQLite append) to make diffing across snapshots tractable

### Future — Push/Pull (Desired-State Management)
- Use the exported Excel sheet as a source of truth
- PiNT Live diffs the spreadsheet against live switch state and pushes only the delta
- Dry-run / preview mode before any changes are committed
- Turn your documentation into your deployment tool

---

## 🧰 Tech Stack

| Component | Library |
|---|---|
| SSH / Telnet device comms | [Netmiko](https://github.com/ktbyers/netmiko) |
| Excel I/O (export + ARP load) | [openpyxl](https://openpyxl.readthedocs.io/) |
| Desktop UI | [Qt](https://www.qt.io/), through [Qt for Python](https://doc.qt.io/qtforpython-6/) (PySide6) |
| Windows EXE / macOS app build | [PyInstaller](https://pyinstaller.org/) |

---

## 🔒 Security

Use a trusted management network and the least privileged login that can read the required commands. Live keeps login and enable passwords in memory only. Live excludes both password fields from preferences, host key records, saved polls and Excel exports. Telnet has no host key and sends both passwords and all switch data in plain text. Prefer SSH.

Protect Live's `known_hosts` file. It contains addresses and public keys shared across sites for this user. Names are stored in lower case. Ports other than 22 use `[host]:port`. If Live cannot read the file, SSH stops. If it cannot save an approval, it will not retry those switches. Check the file and folder permissions before trying again.

SSH connections prefer modern algorithms. Older switches that offer only SHA-1 or DSA can still connect, with weaker protection.

Optional raw-output worksheets can contain the complete running configuration, including any plain-text credentials returned by the switch, password hashes, SNMP communities, usernames, management addresses, and other sensitive client data. They are disabled by default and should be handled as confidential when enabled.

Saved polls leave out raw CLI output, but they hold hostnames, addresses, VLANs, port descriptions and any recognised LLDP-MED policy and power advertisements. Handle them as confidential too.

---

## 📁 Project Structure

```
pint_live/
├── core/           # SSH connections, polling and the results being shown
├── collectors/     # Per-vendor command sets and data collection
├── parsers/        # Per-vendor CLI output parsing
├── av/             # Optional show commands, IGMP and QoS evidence and findings
├── exporters/      # Excel workbook generation
└── ui/             # Desktop GUI and reusable interface components
```

---

## 🚧 Status

**v2.2.3 adds signed, notarised Mac packages.** It retains the v2.2.2 fixes for the faults that v2.2.1 showed on real HP and Ruckus switches, and lets one AV poll cover the whole switch list. Those fixes were tested with made-up replies and have not been repeated on the real switches. See the [release notes](RELEASE_NOTES.md) and the [validation sheet](docs/validation.md).

Ruckus enable, HP/Aruba Operator and restricted Cisco logins still need field checks.

---

## 🤝 Contributing

Contributions, ideas, and feedback are welcome — especially from network engineers who've felt this pain firsthand. Open an issue to start a conversation.

---

## 📄 License

[MIT](LICENSE)

---

*Part of the PiNT (Pi Network Tools) project family.*
