"""Workbook round-trip checks for literal data and worksheet navigation."""

from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from pint_live import poll_errors
from pint_live.arp import ArpEntry, ArpTable
from pint_live.exporters.excel import export
from pint_live.fibre import FibreSample
from pint_live.models import (
    InterfaceEntry, LagEntry, MacEntry, NeighborEntry, ParsedSwitchData, Poll, UnpolledSwitch,
)
from pint_live.poe import PowerSample


def _interface(**overrides) -> InterfaceEntry:
    values = dict(
        port="1/1/1", link="Up", state="Forward", duplex="Full",
        speed="1G", tag="No", pvid="1",
    )
    values.update(overrides)
    return InterfaceEntry(**values)


def _linked_sheet(workbook, cell):
    target = cell.hyperlink.target
    name = target.removeprefix("#'").removesuffix("'!A1").replace("''", "'")
    return workbook[name]


class ExcelExportTests(unittest.TestCase):
    def test_summary_names_unfinished_optional_reads_and_failed_switches(self):
        stamp = "2026-12-31T09:00:00+00:00"
        switches = [ParsedSwitchData(f"192.0.2.{n}", interfaces=[_interface()]) for n in range(1, 6)]
        fine, power, optics, skipped, warned = switches
        power.power.samples = [PowerSample("show inline power", stamp, "Timed out")]
        optics.fibre.samples = [FibreSample("show optic", stamp, "Access refused")]
        skipped.fibre.samples = [FibreSample("Fibre health", stamp, "Skipped after incomplete PoE read")]
        warned.warnings = ["show mac-address was refused"]
        warned.power.samples = [PowerSample("show inline power", stamp, "Read")]
        poll = Poll(switches, [UnpolledSwitch("=192.0.2.256", poll_errors.NAME_UNKNOWN)])
        with tempfile.TemporaryDirectory() as folder:
            workbook = load_workbook(export(poll, Path(folder) / "book.xlsx"))
        rows = list(workbook["Summary"].iter_rows(min_row=2, values_only=True))
        self.assertEqual([row[11] for row in rows], [
            None, "Incomplete: PoE: show inline power (Timed out)", "Incomplete: Fibre health: show optic (Access refused)",
            "Incomplete: Fibre health: Skipped after incomplete PoE read",
            "Incomplete: show mac-address was refused; PoE: some readings are missing",
            f"Not polled: {poll_errors.NAME_UNKNOWN}"])
        self.assertEqual(rows[-1][:11], ("=192.0.2.256", "=192.0.2.256", *[None] * 9))
        self.assertEqual(workbook["Summary"].cell(7, 1).data_type, "s")

    def test_totals_leave_out_port_channels_and_lost_members_are_shown(self):
        """An ordinary Cisco poll lists its port-channels among the ports."""
        one, two = "Gi1/0/1", "Gi1/0/2"
        ports = [_interface(port=one), _interface(port=two, link="Down"), _interface(port="Po1")]
        lags = [LagEntry(str(number), interface=f"Po{number}", members=members, member_states={one: "Up"} | second)
                for number, (members, second) in enumerate((
                    ([one, two], {two: "Up"}), ([one, two], {two: "Down"}), ([one], {two: "Standalone"}), ([one], {}),
                ), start=1)]
        with tempfile.TemporaryDirectory() as folder:
            workbook = load_workbook(export([ParsedSwitchData("192.0.2.1", interfaces=ports, lags=lags)],
                                            Path(folder) / "book.xlsx"))
        self.assertEqual([cell.value for cell in workbook["Summary"][2]][4:8], [2, 1, 1, 0])
        self.assertEqual([(row[7], row[8]) for row in workbook["192.0.2.1 LAGs"].iter_rows(min_row=3, values_only=True)], [
            ("Gi1/0/1, Gi1/0/2", "2/2"), ("Gi1/0/1, Gi1/0/2", "1/2"),
            ("Gi1/0/1, Gi1/0/2 (Standalone)", "1/2"), ("Gi1/0/1", "1/1")])

    def test_sheet_names_are_valid_unique_and_navigation_resolves(self):
        names = [
            "Summary", "summary", "Site:West/[]?*\\", "'quoted'", "O'Brien",
            "x" * 40, "x" * 39 + "y", "Core", "Core Raw",
        ]
        devices = [
            ParsedSwitchData(
                host=f"10.0.0.{index}", hostname=name,
                interfaces=[_interface()], lags=[LagEntry(lag_id="1")],
                raw_outputs={"show version": "version"},
            )
            for index, name in enumerate(names, start=1)
        ]
        with tempfile.TemporaryDirectory() as directory:
            output = export(devices, Path(directory) / "navigation.xlsx", include_raw_outputs=True)
            workbook = load_workbook(output)
            try:
                self.assertEqual(workbook.sheetnames[0], "Summary")
                self.assertEqual(len(workbook.sheetnames), 1 + 3 * len(devices))
                self.assertEqual(len({name.casefold() for name in workbook.sheetnames}), len(workbook.sheetnames))
                for name in workbook.sheetnames:
                    self.assertLessEqual(len(name), 31)
                    self.assertNotRegex(name, r"[\\/*?:\[\]]")
                    self.assertFalse(name.startswith("'") or name.endswith("'"))
                summary = workbook["Summary"]
                for row, device in enumerate(devices, start=2):
                    self.assertEqual(summary.cell(row, 1).value, device.hostname)
                    for column, suffix in [(9, ""), (10, " Raw"), (11, " LAGs")]:
                        sheet = _linked_sheet(workbook, summary.cell(row, column))
                        self.assertNotEqual(sheet.title, "Summary")
                        self.assertTrue(sheet.title.endswith(suffix))
                        self.assertEqual(sheet["A1"].hyperlink.target, "#'Summary'!A1")
                    main = _linked_sheet(workbook, summary.cell(row, 9))
                    self.assertEqual(main["A5"].value, "1/1/1")
                    self.assertEqual(main.auto_filter.ref, "A4:Q5")
            finally:
                workbook.close()

    def test_device_and_arp_strings_remain_literal_and_counts_remain_numeric(self):
        device = ParsedSwitchData(
            host="10.0.0.1", hostname="=switch", model="=model", firmware="=firmware",
            interfaces=[_interface(description="=1+1", state="#N/A", voice_vlan="=voice")],
            mac_table=[MacEntry(mac="0011.2233.4455", port="1/1/1", vlan="=mac-vlan", entry_type="Dynamic")],
            neighbors=[NeighborEntry(
                protocol="=protocol", local_port="1/1/1", device_id="=device",
                management_ip="=address", remote_port="=port", platform="=platform",
            )],
            lags=[LagEntry(lag_id="1", name="=lag", mode="=mode", interface="=interface")],
            raw_outputs={"=command": "=raw-output\n#N/A"},
        )
        arp = ArpTable(entries=[ArpEntry(ip="10.0.0.5", mac="001122334455", hostname="=arp-host")])
        with tempfile.TemporaryDirectory() as directory:
            output = export([device], Path(directory) / "literal.xlsx", arp_table=arp, include_raw_outputs=True)
            workbook = load_workbook(output, data_only=False)
            try:
                summary = workbook["Summary"]
                main = _linked_sheet(workbook, summary["I2"])
                lag = _linked_sheet(workbook, summary["K2"])
                raw = _linked_sheet(workbook, summary["J2"])
                for sheet, address, expected in [
                    (summary, "A2", "=switch"), (summary, "C2", "=model"),
                    (summary, "D2", "=firmware"), (main, "C5", "#N/A"),
                    (main, "J5", "=arp-host"), (main, "L5", "=protocol"),
                    (main, "M5", "=device"), (main, "N5", "=address"),
                    (main, "O5", "=port"), (main, "P5", "=platform"),
                    (main, "Q5", "=1+1"), (main, "R5", "=mac-vlan"),
                    (main, "S5", "=voice"), (main, "A6", "=interface"),
                    (main, "Q6", "=lag"), (lag, "B3", "=lag"),
                    (lag, "C3", "=mode"), (lag, "E3", "=interface"),
                    (raw, "A5", "=command"), (raw, "C5", "=raw-output"),
                    (raw, "C6", "#N/A"),
                ]:
                    with self.subTest(sheet=sheet.title, address=address):
                        self.assertEqual(sheet[address].value, expected)
                        self.assertEqual(sheet[address].data_type, "s")
                for address, expected in [("E2", 1), ("F2", 1), ("G2", 0), ("H2", 0)]:
                    self.assertEqual(summary[address].value, expected)
                    self.assertEqual(summary[address].data_type, "n")
                self.assertEqual(raw["B5"].data_type, "n")
                self.assertEqual(main.auto_filter.ref, "A4:S6")
                self.assertEqual(main["A2"].data_type, "s")
            finally:
                workbook.close()

    def test_fastiron_disabled_ports_share_the_results_totals_and_row_colours(self):
        links = ["Up", "Down", "Disabled", "Disable", "ERR-DIS", "Err-dis"]
        device = ParsedSwitchData(
            host="192.0.2.1", hostname="ICX",
            interfaces=[_interface(port=f"1/1/{n}", link=link) for n, link in enumerate(links, 1)],
        )
        with tempfile.TemporaryDirectory() as directory:
            workbook = load_workbook(export([device], Path(directory) / "links.xlsx"))
            try:
                self.assertEqual([c.value for c in workbook["Summary"][2][4:8]], [6, 1, 1, 4])
                cells = workbook["ICX"]["B"][4:]
                self.assertEqual([c.value for c in cells], links)
                self.assertEqual(len({c.fill.fgColor.rgb for c in cells[:3]}), 3)
                for cell in cells[3:]:
                    self.assertEqual(cell.fill.fgColor.rgb, cells[2].fill.fgColor.rgb)
            finally:
                workbook.close()

    def test_unrecognised_links_retain_evidence_and_collection_notes(self):
        links = ["Up", "Down", "ERR-DIS", "", "Unknown", "Testing", "  "]
        switch = ParsedSwitchData(
            host="192.0.2.1", hostname="Edge", warnings=["show running-config was refused"],
            interfaces=[_interface(port=str(i), link=link) for i, link in enumerate(links, 1)],
            lags=[LagEntry("7", interface="lg7", members=["4"])],
        )
        with tempfile.TemporaryDirectory() as folder:
            workbook = load_workbook(export([switch], Path(folder) / "mixed.xlsx"))
            try:
                summary = workbook["Summary"]
                self.assertEqual([c.value for c in summary[2][4:8]], [7, 1, 1, 1])
                self.assertEqual(summary["L2"].value,
                                 "Incomplete: show running-config was refused; Unknown link state on 4 ports")
                cells = _linked_sheet(workbook, summary["I2"])["B"][4:]
                self.assertEqual([c.value for c in cells], links[:3] + ["Unknown", "Unknown", "Testing", "Unknown", "Unknown"])
                self.assertEqual(len({c.fill.fgColor.rgb for c in cells}), 4)
                self.assertTrue(all(c.fill.fgColor.rgb == cells[3].fill.fgColor.rgb
                                    for c in cells[3:]))
                self.assertEqual(switch.warnings, ["show running-config was refused"])
            finally:
                workbook.close()

    def test_macs_learned_on_a_lag_are_exported_against_the_lag(self):
        device = ParsedSwitchData(
            host="10.0.0.1", hostname="SW-01", interfaces=[_interface(), _interface(port="1/1/2")],
            mac_table=[MacEntry("0000.0000.0001", "lg6", "20", "Dynamic")],
            lags=[LagEntry(
                "6", "UPLINK", interface="lg6", members=["1/1/2"], untagged_vlan="1",
                tagged_vlans="20 (SERVERS)", link="Up", state="Forward", duplex="Full", speed="2G",
            )],
        )
        arp = ArpTable(entries=[ArpEntry("10.0.0.5", "000000000001", "ap-01", "DHCP lease")])
        with tempfile.TemporaryDirectory() as directory:
            workbook = load_workbook(export([device], Path(directory) / "lag.xlsx", arp_table=arp))
            try:
                rows = [[cell.value for cell in row] for row in workbook["SW-01"].iter_rows(min_row=5)]
                self.assertEqual([row[0] for row in rows], ["1/1/1", "1/1/2", "lg6"])
                self.assertEqual(rows[2][:11], [
                    "lg6", "Up", "Forward", "Full", "2G", "1", "20 (SERVERS)",
                    "0000.0000.0001", "10.0.0.5", "ap-01", "DHCP lease",
                ])
                self.assertEqual(rows[2][-3:], ["UPLINK", "20", None])
                # Port totals count real ports only.
                self.assertEqual([cell.value for cell in workbook["Summary"][2][4:8]], [2, 2, 0, 0])
            finally:
                workbook.close()

    def test_learned_vlans_keep_duplicate_macs_and_missing_vlan_positions(self):
        macs = ["0000.0000.0001", "0000.0000.0002", "0000.0000.0001", "0000.0000.0003"]
        vlans = ["20", "", "30", ""]
        device = ParsedSwitchData(
            "192.0.2.1", interfaces=[_interface(untagged_vlan="20")],
            mac_table=[MacEntry(mac, "1/1/1", vlan, "Dynamic") for mac, vlan in zip(macs, vlans)],
        )
        device.interfaces[0].voice_vlan = "30 (VOICE)"
        arp = ArpTable(entries=[ArpEntry("192.0.2.20", macs[0], "phone", "DHCP lease")])
        for table in (None, arp):
            with self.subTest(arp=table is not None), tempfile.TemporaryDirectory() as folder:
                workbook = load_workbook(export([device], Path(folder) / "out.xlsx", arp_table=table))
                try:
                    sheet = workbook["192.0.2.1"]
                    row = {head.value: cell.value for head, cell in zip(sheet[4], sheet[5])}
                    self.assertEqual(row["MAC (from table)"].split(", "), macs)
                    self.assertEqual(row["MAC VLAN"].split(", "), vlans)
                    self.assertEqual(row["Voice VLAN"], "30 (VOICE)")
                    self.assertEqual(row["Untagged VLAN"], "20")
                    self.assertIsNone(row["Tagged VLANs"])
                    if table is not None:
                        self.assertEqual(row["IP address"].split(", "), ["192.0.2.20", "", "192.0.2.20", ""])
                        self.assertEqual(row["Hostname"].split(", "), ["phone", "", "phone", ""])
                finally:
                    workbook.close()

    def test_voice_vlan_is_exported_on_ports_without_learned_addresses(self):
        device = ParsedSwitchData("192.0.2.1", interfaces=[
            _interface(port="Gi1/0/1", voice_vlan="30 (VOICE)"),
            _interface(port="Gi1/0/2", voice_vlan="dot1p"),
            _interface(port="Gi1/0/3"),
        ])
        with tempfile.TemporaryDirectory() as folder:
            workbook = load_workbook(export([device], Path(folder) / "voice.xlsx"))
            try:
                sheet = workbook["192.0.2.1"]
                headers = [c.value for c in sheet[4]]
                rows = [dict(zip(headers, row)) for row in sheet.iter_rows(min_row=5, values_only=True)]
                self.assertEqual([row["Voice VLAN"] for row in rows], ["30 (VOICE)", "dot1p", None])
                self.assertTrue(all(row["MAC VLAN"] is None for row in rows))
            finally:
                workbook.close()

    def test_illegal_controls_are_removed_without_losing_tabs_and_newlines(self):
        device = ParsedSwitchData(
            host="10.0.0.1", hostname="SW\x08-01", model="model\x00name",
            interfaces=[_interface(description="rack\x08name\tline\nnext")],
            raw_outputs={"show\x00 version": "version\x08text"},
        )
        with tempfile.TemporaryDirectory() as directory:
            output = export([device], Path(directory) / "controls.xlsx", include_raw_outputs=True)
            workbook = load_workbook(output)
            try:
                self.assertEqual(workbook["Summary"]["A2"].value, "SW-01")
                self.assertEqual(workbook["SW-01"]["O5"].value, "rackname\tline\nnext")
                self.assertIn("modelname", workbook["SW-01"]["A2"].value)
                self.assertEqual(workbook["SW-01 Raw"]["A5"].value, "show version")
                self.assertEqual(workbook["SW-01 Raw"]["C5"].value, "versiontext")
            finally:
                workbook.close()

    def test_title_shows_when_the_switch_was_polled(self):
        for polled_at, expected in [
            (datetime(2026, 1, 2, 3, 4), "Polled: 2026-01-02 03:04"), (None, "Polled: Unknown"),
        ]:
            with self.subTest(polled_at=polled_at), tempfile.TemporaryDirectory() as folder:
                data = ParsedSwitchData("192.0.2.1", interfaces=[_interface()], polled_at=polled_at)
                workbook = load_workbook(export([data], Path(folder) / "out.xlsx"))
                self.assertTrue(workbook["192.0.2.1"]["A2"].value.endswith(expected))
                workbook.close()

    def test_incomplete_collection_is_explained_on_the_summary(self):
        complete = ParsedSwitchData("192.0.2.1", interfaces=[_interface()])
        partial = ParsedSwitchData(
            "192.0.2.2", interfaces=[_interface()], warnings=["show running-config was refused"],
        )
        with tempfile.TemporaryDirectory() as folder:
            workbook = load_workbook(export([complete, partial], Path(folder) / "out.xlsx"))
            summary = workbook["Summary"]
            self.assertEqual(summary["L1"].value, "Collection notes")
            self.assertFalse(summary["L2"].value)
            self.assertEqual(summary["L3"].value, "Incomplete: show running-config was refused")
            workbook.close()

    def test_busy_port_continues_on_more_rows_with_every_mac_aligned(self):
        macs = [f"0000.{i >> 16:04X}.{i & 0xFFFF:04X}" for i in range(5000)]
        vlans = [str(i % 4094 + 1) if i % 5 else "" for i in range(len(macs))]
        data = ParsedSwitchData(
            "192.0.2.1", interfaces=[_interface(voice_vlan="30"), _interface(port="1/1/2")],
            mac_table=[MacEntry(mac, "1/1/1", vlan, "Dynamic") for mac, vlan in zip(macs, vlans)],
        )
        # Long hostnames reach the limit well before the MAC column does.
        hosts = {mac: f"host-{i}-{'x' * 40}" for i, mac in enumerate(macs) if i % 3}
        arp = ArpTable(entries=[ArpEntry(f"ip-{mac}", mac, name) for mac, name in hosts.items()])
        for table in (None, arp):
            with self.subTest(arp=table is not None), tempfile.TemporaryDirectory() as folder:
                workbook = load_workbook(export([data], Path(folder) / "out.xlsx", arp_table=table))
                sheet = workbook["192.0.2.1"]
                headers = [cell.value for cell in sheet[4]]
                rows = [dict(zip(headers, row)) for row in sheet.iter_rows(min_row=5, values_only=True)]
                workbook.close()
                busy = [row for row in rows if row["Interface"] == "1/1/1"]
                self.assertGreater(len(busy), 1)
                self.assertEqual(len(rows), len(busy) + 1)

                def column(name):
                    return [value for row in busy for value in row[name].split(", ")]

                self.assertEqual(column("MAC (from table)"), macs)
                self.assertEqual(column("MAC VLAN"), vlans)
                for row in busy:
                    self.assertEqual(row["Voice VLAN"], "30")
                    self.assertEqual(len(row["MAC VLAN"].split(", ")), len(row["MAC (from table)"].split(", ")))
                self.assertEqual(len(column("IP assignment")), len(macs))
                if table is not None:
                    self.assertEqual(column("Hostname"), [hosts.get(mac, "") for mac in macs])
                    self.assertEqual(
                        column("IP address"), [f"ip-{mac}" if mac in hosts else "" for mac in macs],
                    )

    def test_a_long_vlan_list_continues_on_more_rows_without_losing_one(self):
        """Excel holds 32,767 characters in a cell, and openpyxl cuts the rest without a word."""
        vlans = [f"{n} (BUILDING-{n:04}-FLOOR-1-AV-CONTROL)" for n in range(100, 1300)]
        text = ", ".join(vlans)
        self.assertGreater(len(text), 32_767)
        switch = ParsedSwitchData(
            "192.0.2.10", "CORE", interfaces=[_interface(port="1/1/1", tagged_vlans=text), _interface(port="1/1/2")],
            mac_table=[MacEntry("0200.0000.0001", "1/1/1", "100", "Dynamic")],
            lags=[LagEntry("1", "UPLINK", members=["1/1/1"], interface="lg1", tagged_vlans=text)])
        with tempfile.TemporaryDirectory() as folder:
            workbook = load_workbook(export([switch], Path(folder) / "book.xlsx"))
        for title, header, key, name in (("CORE", 4, "Interface", "1/1/1"), ("CORE", 4, "Interface", "lg1"),
                                         ("CORE LAGs", 2, "LAG ID", "1")):
            with self.subTest(title=title, name=name):
                heads, *rows = workbook[title].iter_rows(min_row=header, values_only=True)
                rows = [dict(zip(heads, row)) for row in rows]
                own = [row for row in rows if row[key] == name]
                self.assertEqual(len(own), 2)
                self.assertEqual([v for row in own for v in row["Tagged VLANs"].split(", ")], vlans)
        rows = [row for row in workbook["CORE"].iter_rows(min_row=5, values_only=True) if row[0] == "1/1/1"]
        self.assertEqual([row[7] for row in rows], ["0200.0000.0001", None])    # One MAC, listed once.
        self.assertEqual(sum(row[0] == "1/1/2" for row in workbook["CORE"].iter_rows(values_only=True)), 1)

    def test_long_output_does_not_rescan_the_sheet_for_every_line(self):
        # ``max_row`` reads every cell, which made large exports take half a minute.
        read, scans = Worksheet.max_row.fget, []
        counted = property(lambda sheet: scans.append(sheet) or read(sheet))
        counts = []
        with tempfile.TemporaryDirectory() as directory, patch.object(Worksheet, "max_row", counted):
            for size in (5, 200):
                scans.clear()
                device = ParsedSwitchData(
                    host="10.0.0.1", interfaces=[_interface(port=f"1/1/{n}") for n in range(size)],
                    lags=[LagEntry(str(n)) for n in range(size)], raw_outputs={"show version": "line\n" * size},
                )
                export([device] * 2, Path(directory) / "large.xlsx", include_raw_outputs=True)
                counts.append(len(scans))
        self.assertEqual(counts[0], counts[1])

    def test_empty_export_still_has_a_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            output = export([], Path(directory) / "empty.xlsx")
            workbook = load_workbook(output)
            try:
                self.assertEqual(workbook.sheetnames, ["Summary"])
                self.assertEqual(workbook["Summary"]["A1"].value, "Switch")
            finally:
                workbook.close()

    def test_partial_arp_matches_keep_mac_ip_and_hostname_positions(self):
        macs = ["0000.0000.0001", "0000.0000.0002", "0000.0000.0003", "0000.0000.0004"]
        device = ParsedSwitchData(
            host="192.0.2.1",
            interfaces=[_interface()],
            mac_table=[MacEntry(mac, "1/1/1", "1", "Dynamic") for mac in macs],
        )
        arp = ArpTable(entries=[
            ArpEntry("192.0.2.12", macs[1], "printer"),
            ArpEntry("192.0.2.13", macs[2], ""),
        ])
        with tempfile.TemporaryDirectory() as directory:
            output = export([device], Path(directory) / "partial-arp.xlsx", arp_table=arp)
            workbook = load_workbook(output)
            try:
                main = _linked_sheet(workbook, workbook["Summary"]["I2"])
                self.assertEqual(main["H5"].value.split(", "), macs)
                self.assertEqual(main["I5"].value.split(", "), ["", "192.0.2.12", "192.0.2.13", ""])
                self.assertEqual(main["J5"].value.split(", "), ["", "printer", "", ""])
                self.assertEqual(main["K5"].value.split(", "), ["Unknown"] * 4)
            finally:
                workbook.close()

    def test_assignments_remain_aligned_with_macs_ips_and_empty_ports(self):
        macs = [f"0000.0000.000{index}" for index in range(1, 6)]
        device = ParsedSwitchData(
            host="192.0.2.1",
            interfaces=[_interface(), _interface(port="1/1/2")],
            mac_table=[MacEntry(mac, "1/1/1", "1", "Dynamic") for mac in macs],
        )
        addresses = ArpTable(entries=[
            ArpEntry("192.0.2.11", macs[0], "static-host", "Static"),
            ArpEntry("192.0.2.12", macs[1], "", "DHCP lease"),
            ArpEntry("192.0.2.13", macs[2], "reserved-host", "DHCP reserved"),
            ArpEntry("192.0.2.14", macs[3]),
        ])
        with tempfile.TemporaryDirectory() as directory:
            output = export([device], Path(directory) / "assignments.xlsx", arp_table=addresses)
            workbook = load_workbook(output)
            try:
                main = _linked_sheet(workbook, workbook["Summary"]["I2"])
                self.assertEqual([main.cell(4, col).value for col in range(9, 12)], [
                    "IP address", "Hostname", "IP assignment",
                ])
                self.assertEqual(main["H5"].value.split(", "), macs)
                self.assertEqual(main["I5"].value.split(", "), [
                    "192.0.2.11", "192.0.2.12", "192.0.2.13", "192.0.2.14", "",
                ])
                self.assertEqual(main["J5"].value.split(", "), [
                    "static-host", "", "reserved-host", "", "",
                ])
                self.assertEqual(main["K5"].value.split(", "), [
                    "Static", "DHCP lease", "DHCP reserved", "Unknown", "Unknown",
                ])
                self.assertEqual(main["K5"].data_type, "s")
                self.assertIsNone(main["K6"].value)
                self.assertEqual(main.auto_filter.ref, "A4:S6")
            finally:
                workbook.close()

    def test_without_imports_mac_table_type_does_not_imply_ip_assignment(self):
        device = ParsedSwitchData(
            host="192.0.2.1",
            interfaces=[_interface(), _interface(port="1/1/2")],
            mac_table=[
                MacEntry("0000.0000.0001", "1/1/1", "1", "Static"),
                MacEntry("0000.0000.0002", "1/1/1", "1", "Dynamic"),
            ],
        )
        with tempfile.TemporaryDirectory() as directory:
            output = export([device], Path(directory) / "unknown.xlsx")
            workbook = load_workbook(output)
            try:
                main = _linked_sheet(workbook, workbook["Summary"]["I2"])
                self.assertEqual(main["I4"].value, "IP assignment")
                self.assertEqual(main["I5"].value, "Unknown, Unknown")
                self.assertIsNone(main["I6"].value)
                self.assertEqual(main.auto_filter.ref, "A4:Q6")
                self.assertNotIn("IP address", [cell.value for cell in main[4]])
            finally:
                workbook.close()


if __name__ == "__main__":
    unittest.main()
