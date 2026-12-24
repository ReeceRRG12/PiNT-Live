# 🍺 PiNT Live

### Pi Network Tools — Live

> **Automated network documentation. Pull live switch data, map every port to a MAC to an IP, and export clean, accurate spreadsheets — in minutes, not days.**

---

## What is PiNT Live?

Network documentation is painful. It's out of date the moment you write it, and half the time it never gets written at all.

PiNT Live fixes that. Provide it with a list of switch IPs and credentials, point it at your network, and it does the rest — SSHing into each device, pulling live data, and building you a structured, accurate Excel workbook that reflects your network *right now*.

---

## ✨ Features

- **Multi-switch polling** — provide a list of IPs and credentials, PiNT Live connects to each one automatically over SSH (or Telnet, with a warning)
- **Mixed-vendor polling in one run** — each switch can be set to **Ruckus**, **Cisco IOS / IOS-XE**, or **HP/Aruba ProCurve** independently, with the correct command set used for each
- **Per-switch or shared credentials** — use one username/password for the whole site, or override per switch in **Credentials & vendors…**
- **Resilient site polling** — a failed switch is recorded without breaking the chain; transient read timeouts receive one clean reconnect/retry, and every session is closed reliably
- **Incomplete data is marked**: if a switch refuses a command, or part of its reply is cut short or cannot be read, its other data is kept, it is marked ⚠ in the results, and the reason appears under **Collection notes** on the Excel Summary
- **Before and after comparison**: save a poll, reopen it and see what changed after a cutover. Ports where only MAC addresses differ are listed separately, and a switch that failed to poll shows as Unknown, not removed.
- **Stop control** — cooperatively stop between commands or switches while preserving completed results
- **Live data collection** — collects version/system, interface, MAC-table, running configuration, and Ruckus LAG and LLDP/CDP neighbour information using vendor-appropriate commands
- **Ruckus LAG visibility** — maps LAG names and IDs to physical members, member health, tagged/untagged VLANs and the MACs learned on each LAG
- **Optional address enrichment**: combine ARP workbooks (.xlsx) with DHCP exports (.txt, .csv, .tsv or .xlsx) to map port MACs to IPs and hostnames.
- **Structured Excel export**: Summary, per-switch and Ruckus LAG sheets with port-state colour coding, VLANs, MACs, LLDP/CDP neighbours and optional imported IP/hostname columns. Includes an IP assignment column: Static, DHCP lease, DHCP reserved or Unknown.
- **Workbook navigation** — Summary links open each switch's Main, RAW, and LAG sheets; every detail sheet links back to Summary
- **Optional raw-output sheets** — include searchable, line-numbered CLI output when needed, with an explicit sensitive-data warning
- **Large-site UI performance** — a lightweight results table handles site-sized polls without creating thousands of individual GUI widgets
- **Scrollable sidebar** — all controls remain reachable when many switches are added
- **Clean, readable output** — built for sharing with teams and clients, not just engineers

---

## Download the desktop app

[**Download PiNT Live v0.9.4 Stable**](https://github.com/ReeceRRG12/PiNT-Live/releases/tag/v0.9.4). No Python installation needed.

| Platform | Download | Open the app |
|---|---|---|
| Windows 10/11, x64 | `PiNT-Live-v0.9.4-Windows-x64.exe` | Download and double-click the portable EXE. |
| macOS, Apple Silicon (M-series) | `PiNT-Live-v0.9.4-macOS-Apple-Silicon.dmg` | Open the DMG, drag **PiNT Live** into **Applications**, then launch it there. |
| macOS, Intel | `PiNT-Live-v0.9.4-macOS-Intel.dmg` | Open the DMG, drag **PiNT Live** into **Applications**, then launch it there. |

These builds are not publisher-signed or Apple-notarised. Windows SmartScreen or macOS Gatekeeper may ask for approval. On macOS, if launch is blocked, follow [Apple's first-launch guidance](https://support.apple.com/en-gb/102445) only for the download you trust. Each download has a SHA-256 checksum alongside it. The macOS build workflow targets macOS 15; older versions are not yet validated. Live-switch, real Windows DHCP export and interactive Windows validation remain outstanding.

### Checking for updates

If you have v0.8.0 or later, you can get v0.9.4 from **About → Check for updates**. If you have v0.7.0 or earlier, download and install v0.9.4 manually first. You can then check for future releases from PiNT Live.

1. Open **About** and select **Check for updates**. **Check automatically on launch** is off by default. If enabled, it checks once in the background each time the app starts. Automatic checks stay quiet when offline or up to date.
2. Review the installed and available versions, notes, file name and size. PiNT Live selects the Windows x64 EXE, Apple Silicon DMG or Intel Mac DMG for this computer. Choose **Not now** to dismiss the offer or **Download update** to choose a folder.
3. Follow progress or choose **Cancel**. A stalled connection may take a few seconds to stop. Choose a local folder that supports download security metadata and hard links, such as Downloads on NTFS or APFS. Existing files are never replaced.
4. When verification completes, the app shows the saved path. Export any results you want to keep and quit PiNT Live. On Windows, launch the new portable EXE yourself. On macOS, open the DMG in Finder and drag PiNT Live into Applications. Follow your system's security prompts.

Checks use the public [PiNT Live GitHub Releases](https://github.com/ReeceRRG12/PiNT-Live/releases) API over HTTPS. They send no switch details, credentials, exports or installed version. The app examines up to 100 recent releases and offers only the highest newer stable `vX.Y.Z` version. It excludes drafts, prereleases and beta tags even if GitHub marks them as stable. The app only downloads a package after you request it. It checks the saved size and SHA-256 against the matching release checksum and, when present, GitHub's digest. Failed or cancelled downloads are discarded. Windows Internet zone metadata or macOS quarantine must be applied before the package becomes available.

These checks detect corruption. Both the package and checksum come from GitHub, so verifying the publisher still requires signing. PiNT Live never launches a download, runs an installer or replaces the running app. Installation remains manual until publisher signing is available.

The launch preference is stored separately in `%APPDATA%\PiNT Live\updates.json` on Windows or `~/Library/Application Support/PiNT Live/updates.json` on macOS. It persists when you replace the app. Checks and downloads leave polling sessions, imported data and exported files alone.

### Getting started

1. Add your switch IPs or hostnames individually, or use **Paste list…** to add a whole list. Lines, spaces, tabs, commas and semicolons separate entries; duplicates are skipped.
2. Open **Credentials & vendors…** to set shared credentials or per-switch overrides. Use **Edit** to configure an individual switch.
3. Keep **SSH** selected and set **Switches at once** to **1–20** (default **1**). Optionally load ARP workbooks or DHCP exports, then click **Poll switches**.
4. If some switches fail, correct their IPs, credentials or vendor settings and click **Retry failed**. For different credentials on individual switches, untick **Use same credentials for all** in **Credentials & vendors…** first. Retry uses the current settings and keeps successful results.
5. Search or filter the results, then **Export to Excel**. A MAC address can be searched for in any format. The workbook includes all collected results regardless of the visible filter.

**Poll switches** starts a fresh run. **Retry failed** only retries failed rows still in the list; newly added rows and switches cancelled or not started by Stop are not included. The concurrency setting applies to the next run or retry and lasts for the current app session.

**⌘F / Ctrl+F** focuses search; **⌘E / Ctrl+E** starts export when results are available. Poll and Stop stay visible while the setup panel scrolls.

### Comparing polls

Save a poll before a cutover, then compare it with one taken afterwards.

1. Poll the switches and choose **Save poll…** before starting work. The next poll replaces the results on screen, so save first.
2. After the work, poll the same switches again and retry any that failed. Choose **Compare…** and pick the saved file. The earlier poll is always shown as Before.
3. Check each list, and select a row to read it in full.

| List | Shows |
|---|---|
| **Port changes** | Ports with a different link, VLAN, speed, port state, LAG, neighbour or description, including any MAC changes on them |
| **MAC only** | Ports where only the MAC addresses differ. MAC tables age out, so a quiet device can look gone without having moved |
| **Switches** | The result for every switch, with any change to its address, name, model, firmware or VLANs |

A switch that failed to poll, or that Stop left unreached, shows as **Unknown** with the reason. It is never reported as removed. Details a switch refused to give are not counted as changes. Switches are matched by name as well as address, so one that moved to a new management address is still compared.

**Open poll…** brings back a saved poll to search, export or compare with another. Excel exports cannot be opened as polls.

### DHCP and ARP imports

Under **Enrich your results**, load ARP workbooks or choose whether the DHCP file contains **Leases** or **Reservations**, then click **Load DHCP exports…**. Multiple files can be combined before or after polling. The results view and Excel export use the same loaded data; **Clear all** removes both sources.

- **Windows DHCP console**: select **Address Leases**, then **Export List**, and import the resulting delimited `.txt` or `.csv` file. This list includes reservations, with their MAC under **Unique ID**. Lists exported from the console's **Reservations** folder have been reported without MACs, so they cannot be matched to a port. Windows reservation markers such as `Reservation (active)`, `Reservation (inactive)`, `ActiveReservation` and `InactiveReservation` are recognised automatically.
- **Windows PowerShell**: pipe `Get-DhcpServerv4Scope | Get-DhcpServerv4Lease` into `Export-Csv leases.csv` for every scope at once. Use `Get-DhcpServerv4Reservation` instead for a reservation-only list, and select **Reservations** in PiNT Live before loading it. Keep `IPAddress`, `ClientId`, `HostName` or `Name`, and `AddressState` where available. The full-server XML and native `netsh` configuration exports are not supported.
- **Router/firewall or generic exports**: use a header-based comma, semicolon or tab-separated TXT/CSV/TSV, or the active worksheet of an XLSX workbook. IP and MAC/client ID columns are required; hostname is optional. Device configuration files and vendor-specific command dumps are not supported.

Common headers include `IP`, `IP Address`, `Client IP Address`, `IPAddress`, `MAC`, `MAC Address`, `Unique ID` and `ClientId`. ARP workbooks can also use the headings from a Cisco, Windows or Linux ARP table, such as `Hardware Addr` or `Physical Address`. Text files can use UTF-8, Windows Unicode (UTF-16 with a byte-order mark) or Windows ANSI (cp1252). Only Ethernet MAC-based client IDs can be matched to the switch MAC table; other client IDs and DHCPv6 DUIDs are skipped.

**IP assignment** reports `Static`, `DHCP lease`, `DHCP reserved` or `Unknown`, in the same order as each port's MAC and IP values. Explicit assignment, reservation and address-state fields take priority over the selected file kind. ARP alone, a static ARP entry, or a static switch MAC-table entry does not prove that an IP is manually configured. To record a confirmed static IP, include an `IP assignment` column containing `Static` in the ARP workbook or DHCP-format table. Unrecognised or conflicting classification fields remain Unknown. Windows DHCP/BOOTP `Type` describes protocol support and does not establish reservation status, as documented in [Microsoft's client information structure](https://learn.microsoft.com/en-us/windows/win32/api/dhcpsapi/ns-dhcpsapi-dhcp_client_info_vq).

Later imported rows replace an earlier IP for the same MAC and keep the last nonblank hostname. For the same MAC/IP pair, an unclassified refresh preserves a known assignment and a reservation takes precedence over an ordinary lease. When the IP changes, the old assignment is discarded. Use exports from the same site and collection period; only one IP per MAC is retained.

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
| Desktop UI | [customtkinter](https://github.com/TomSchimansky/CustomTkinter) |
| Asset / image handling | [Pillow](https://python-pillow.org/) |
| Windows EXE / macOS app build | [PyInstaller](https://pyinstaller.org/) |

---

## 🔒 Security

Credentials are held in application memory for the polling session and are not written to project files, Excel exports or saved polls. Telnet is supported with an explicit warning, but SSH is strongly recommended.

SSH connections prefer modern algorithms. Older switches that offer only SHA-1 or DSA can still connect, with weaker protection.

Optional raw-output worksheets can contain the complete running configuration, including password hashes, SNMP communities, usernames, management addresses, and other sensitive client data. They are disabled by default and should be handled as confidential when enabled.

Saved polls leave out raw CLI output, but they hold hostnames, addresses, VLANs and port descriptions. Handle them as confidential too.

---

## 📁 Project Structure

```
pint-live/
├── core/           # SSH connections, session management
├── collectors/     # Per-vendor command sets and data collection
├── parsers/        # Per-vendor CLI output parsing
├── exporters/      # Excel workbook generation
└── ui/             # Desktop GUI and reusable interface components
```

---

## 🚧 Status

**v0.9.4 (stable)** reads MACs, VLANs and ports that earlier versions could miss, marks more kinds of incomplete data, and exports large sites much faster. The fixes have been checked with sample and synthetic data, not on live switches. See [RELEASE_NOTES.md](RELEASE_NOTES.md) for changes and validation details.

---

## 🤝 Contributing

Contributions, ideas, and feedback are welcome — especially from network engineers who've felt this pain firsthand. Open an issue to start a conversation.

---

## 📄 License

[MIT](LICENSE)

---

*Part of the PiNT (Pi Network Tools) project family.*
