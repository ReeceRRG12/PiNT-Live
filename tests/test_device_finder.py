"""Offline device lookup from real saved poll and address workbook formats."""

from datetime import timedelta
from unittest import TestCase
from unittest.mock import patch

from openpyxl import load_workbook

from pint_live.arp import ArpEntry, ArpTable, load_arp_xlsx
from pint_live.av.topology import topology
from pint_live.device_finder import DeviceIndex
from pint_live.dhcp import load_dhcp_file
from pint_live.exporters.excel import export
from pint_live.models import FDP_EMPTY, MacEntry, NeighborEntry
from pint_live.saved_poll import load_poll
from pint_live.ui import app, theme
from pint_live.ui.find_device import FindDevice
from scripts.device_example import CAMERA, PRINTER, sample, write
from tests.qt import WindowCase, qt, text_of, wait_until, while_open


class DeviceTests(TestCase):
    def test_equivalent_macs_keep_core_and_edge(self):
        index = DeviceIndex(sample(), None)
        for query in (CAMERA, "02:00:00:00:00:AB", "0200000000ab", " 02-00-00-00-00-ab "):
            (edge, core), summary = index.search(query)
            self.assertEqual((edge.port, edge.entry.vlan, edge.switch.hostname), ("Gi1/0/3", "20", "Stage"))
            self.assertTrue(edge.likely)
            self.assertIn("single dynamically learnt", summary)
            self.assertEqual(core.port, "Po7")
            self.assertIn("LAG", core.reason)
            self.assertFalse(core.likely)
            self.assertIn("2026-12-30", edge.time)

    def test_two_edges_and_duplicate_switch_names(self):
        poll = sample(True)
        poll.switches[-1].hostname = "Stage"
        rows, summary = DeviceIndex(poll, None).search(CAMERA)
        self.assertEqual(len(rows), 3)
        self.assertEqual(len({r.switch.host for r in rows}), 3)
        self.assertIn("Multiple", summary)
        self.assertFalse(any(r.likely for r in rows))

    def test_multiple_addresses_retain_their_bindings(self):
        table = ArpTable(entries=[ArpEntry("192.0.2.13", CAMERA, "Cam")])
        table.extend(ArpTable(entries=[ArpEntry("192.0.2.14", CAMERA, "new-name")]))
        self.assertEqual(table.lookup(CAMERA).ip, "192.0.2.14")
        for query in ("cam", "new-name", "192.0.2.13", "192.0.2.14"):
            rows, summary = DeviceIndex(sample(), table).search(query)
            self.assertIn("Conflicting", summary)
            self.assertIn("192.0.2.13 · Cam", rows[0].address)
            self.assertIn("192.0.2.14 · new-name", rows[0].address)
            self.assertFalse(any(r.likely for r in rows))

    def test_duplicate_import_names_and_ips(self):
        table = ArpTable(entries=[ArpEntry("192.0.2.40", CAMERA, "desk"),
                                  ArpEntry("192.0.2.40", PRINTER, "DESK.")])
        for query in ("Desk", "192.0.2.40"):
            rows, summary = DeviceIndex(sample(), table).search(query)
            self.assertEqual(len(rows), 3)
            self.assertIn("2 MACs", summary)
            self.assertFalse(any(r.likely for r in rows))

    def test_missing_and_unmatched_imports_and_ip_precedence(self):
        poll = sample()
        poll.switches[2].mac_table[0].mac = "1921.6810.0200"
        for query in ("camera", "192.168.100.200"):
            rows, summary = DeviceIndex(poll, None).search(query)
            self.assertFalse(rows)
            self.assertIn("ARP or DHCP", summary)
        table = ArpTable(entries=[ArpEntry("2001:db8::a", CAMERA, "camera")])
        index = DeviceIndex(poll, table)
        self.assertTrue(index.search("2001:0db8::000A")[0][0].likely)
        self.assertIn("current ARP", index.search("nobody")[1])
        self.assertIn("No port sighting", index.search(PRINTER)[1])

    def test_stale_missing_or_non_dynamic_evidence(self):
        poll = sample()
        edge = poll.switches[1]
        edge.polled_at -= timedelta(minutes=6)
        edge.mac_table[0].entry_type = "Static"
        edge.interfaces[0].link = "Down"
        rows, _ = DeviceIndex(poll, None).search(CAMERA)
        self.assertFalse(any(r.likely for r in rows))
        for text in ("Stale", "Static", "Link not up"):
            self.assertIn(text, rows[1].reason)
        edge.polled_at = None
        edge.interfaces.clear()
        rows, _ = DeviceIndex(poll, None).search(CAMERA)
        self.assertFalse(rows[1].port)
        self.assertIn("Time unknown", rows[1].reason)

    def test_incomplete_table_alias_and_conflicting_vlans(self):
        poll = sample()
        edge = poll.switches[1]
        edge.mac_table[0].port = "GigabitEthernet1/0/3"
        edge.warnings.append("Incomplete MAC table")
        rows, _ = DeviceIndex(poll, None).search(CAMERA)
        self.assertIn("Incomplete", rows[1].reason)
        self.assertEqual(rows[1].port, "Gi1/0/3")
        self.assertFalse(any(r.likely for r in rows))
        edge.warnings.clear()
        edge.mac_table.append(MacEntry(CAMERA, "Gi1/0/3", "30", "Dynamic"))
        rows, summary = DeviceIndex(poll, None).search(CAMERA)
        self.assertIn("VLAN", summary)
        self.assertEqual(len(rows), 3)
        self.assertFalse(any(r.likely for r in rows))

    def test_only_a_gap_that_affects_the_location_counts(self):
        poll = sample()
        edge = poll.switches[1]
        for warning in (FDP_EMPTY, "show fdp neighbors detail had incomplete or conflicting neighbour details",
                        "show version returned nothing", "Optional collection cancelled."):
            with self.subTest(warning=warning):
                edge.warnings = [warning]
                self.assertTrue(DeviceIndex(poll, None).search(CAMERA)[0][0].likely)
        for warning in ("show mac address-table stopped at a page break", "show running-config was refused",
                        "show lldp neighbors detail was refused"):
            with self.subTest(warning=warning):
                edge.warnings = [warning]
                self.assertFalse(any(r.likely for r in DeviceIndex(poll, None).search(CAMERA)[0]))

    def test_another_spelling_of_a_name_is_an_alias(self):
        table = ArpTable(entries=[ArpEntry("192.0.2.40", CAMERA, "cam-lobby")])
        table.extend(ArpTable(entries=[ArpEntry("192.0.2.40", CAMERA, "cam-lobby.site.example")]))
        for query in ("192.0.2.40", "cam-lobby", "cam-lobby.site.example"):
            with self.subTest(query=query):
                rows, summary = DeviceIndex(sample(), table).search(query)
                self.assertTrue(rows[0].likely)
                self.assertNotIn("Conflicting", summary)
                self.assertIn("192.0.2.40 · cam-lobby · ", rows[0].address)
                self.assertIn("192.0.2.40 · cam-lobby.site.example · ", rows[0].address)

    def test_hp_tables_have_no_type_column(self):
        poll = sample()
        for switch in poll.switches:
            for entry in switch.mac_table:
                entry.entry_type = ""
        self.assertTrue(DeviceIndex(poll, None).search(CAMERA)[0][0].likely)
        edge = poll.switches[1]
        edge.mac_table.append(MacEntry(PRINTER, "Gi1/0/3", "20", ""))
        rows, _ = DeviceIndex(poll, None).search(CAMERA)
        self.assertIn("Shared segment", rows[1].reason)
        end = next(e for e in topology(poll.switches) if e.switch is edge and e.port == "Gi1/0/3")
        self.assertEqual(end.shared("20"), "2 learned MACs in VLAN 20")
        edge.mac_table[-1].entry_type = "Static"        # A table that does have types.
        self.assertEqual(end.shared("20"), "")

    def test_shared_segment_and_neighbour_are_explained(self):
        poll = sample()
        edge = poll.switches[1]
        edge.mac_table.append(MacEntry(PRINTER, "Gi1/0/3", "30", "Dynamic"))
        rows, _ = DeviceIndex(poll, None).search(CAMERA)
        self.assertIn("Shared segment", rows[1].reason)
        self.assertFalse(any(r.likely for r in rows))
        edge.mac_table.pop()
        edge.neighbors = [NeighborEntry("LLDP", "Gi1/0/3", "Bridge", capabilities="Bridge")]
        rows, _ = DeviceIndex(poll, None).search(CAMERA)
        self.assertIn("LLDP", rows[1].reason)
        self.assertFalse(any(r.likely for r in rows))


class DeviceFlow(WindowCase):
    def test_reopened_snapshots_real_imports_and_excel(self):
        write(self.folder)
        poll = load_poll(self.folder / "one-edge.json")
        self.assertNotIn("camera", (self.folder / "one-edge.json").read_text())
        data = load_arp_xlsx(self.folder / "addresses.xlsx")
        rows, _ = DeviceIndex(poll, data).search(" CAMera. ")
        self.assertEqual(len(rows), 2)
        self.assertIn("DHCP lease", rows[0].address)
        other = load_poll(self.folder / "two-edges.json")
        rows, _ = DeviceIndex(other, data).search("192.0.2.40")
        self.assertEqual(len(rows), 3)
        self.assertFalse(any(r.likely for r in rows))
        path = export(poll, self.folder / "demo.xlsx", data)
        book = load_workbook(path, read_only=True)
        self.addCleanup(book.close)
        values = [str(value) for sheet in book for row in sheet.values for value in row if value]
        self.assertIn("192.0.2.40", values)
        self.assertIn("camera", values)

    def test_dhcp_import_skips_expired_lease_and_returns_to_search(self):
        data = self.folder / "leases.csv"
        data.write_text("IPAddress,MACAddress,HostName,AddressState\n"
                        f"192.0.2.40,{CAMERA},camera,Active\n"
                        f"192.0.2.50,{PRINTER},camera,Expired\n")
        self.assertEqual(len(load_dhcp_file(data)), 1)
        self.polled(*sample().switches)
        self.window.go(app.RESULTS)
        self.choose_file(data)
        steps = []

        def choose(form, focus):
            steps.append(form.search.text())
            if len(steps) == 1:
                form.search.setText("camera")
                self.assertIsNone(form.current)
                form.imports.click()
            else:
                self.assertTrue(form.current.likely)
                self.assertIn("DHCP lease", form.current.address)
                form.port.click()
            return form._result

        with patch.object(FindDevice, "run", choose), patch.object(
                self.window, "address_data", lambda: self.window._load_dhcp("DHCP lease")):
            self.window.results._find_device()
        self.assertEqual(steps, ["", "camera"])
        self.assertFalse(self.logins)

    def test_closing_the_window_from_address_data_ends_the_search(self):
        write(self.folder)
        self.choose_file(self.folder / "one-edge.json")
        self.window.open_poll()
        opened = []

        def choose(form, focus):
            opened.append(form)
            form.imports.click()
            return form._result

        with patch.object(FindDevice, "run", choose), patch.object(
                self.window, "address_data", lambda: self.window.close()):
            self.window.results._find_device()
        self.assertFalse(self.window.isVisible())
        self.assertEqual(len(opened), 1)

    def test_both_themes_failed_switch_and_reopened_poll(self):
        write(self.folder)
        self.choose_file(self.folder / "one-edge.json")
        self.window.open_poll()
        for mode in (theme.DAYLIGHT, theme.MIDNIGHT):
            theme.apply(mode)
            self.window.resize(1000, 560)
            form = FindDevice(self.window, self.window.space)
            self.addCleanup(form.close)
            form.show()
            qt.processEvents()
            self.assertIn("192.0.2.4", " ".join(text_of(form)))
            self.assertIn("historical", " ".join(text_of(form)))
            self.assertFalse(form.map.isEnabled() or form.port.isEnabled())
            form.search.setText(CAMERA)
            wait_until(lambda: len(form.table.items) == 2)
            self.assertTrue(form.current.likely)
            self.assertIn("Gi1/0/3", form.details.text())
            self.assertLessEqual(form.panel.width(), self.window.width())
            self.assertLessEqual(form.panel.height(), self.window.height())
            self.assertTrue(form.map.isEnabled() and form.port.isEnabled())
            form.search.setText("camera")
            wait_until(lambda: not form.table.items)
            self.assertFalse(form.map.isEnabled() or form.port.isEnabled())
            form.close()
        self.assertFalse(self.logins)

    def test_the_buttons_stay_in_a_window_that_shrinks(self):
        self.polled(*sample().switches)
        self.window.resize(1440, 900)
        form = FindDevice(self.window, self.window.space)
        fits = []

        def shrink():
            for size in ((1440, 900), (1000, 560), (1300, 700)):
                self.window.resize(*size)
                qt.processEvents()
                fits.append(self.window.rect().contains(form.panel.geometry()))
            form.close_with(None)

        while_open(form, shrink)
        self.assertEqual(fits, [True] * 3)

    def test_results_and_map_open_correct_edge_and_bundle(self):
        self.polled(*sample().switches)
        self.window.go(app.RESULTS)
        results = self.window.results
        for target, number, port in (("port", 0, "Gi1/0/3"), ("map", 0, "Gi1/0/3"), ("map", 1, "Po7")):
            def choose(form, focus):
                form.search.setText(CAMERA)
                form.refresh()
                form.table.select(form.table.items[number])
                getattr(form, target).click()
                return form._result

            with patch.object(FindDevice, "run", choose):
                results._find_device()
            qt.processEvents()
            if target == "port":
                item, = results.table.selection()
                self.assertEqual(item.entry.port, port)
            else:
                self.assertEqual(self.window.map_page.details.currentItem().port.entry.port, port)
            self.window.go(app.RESULTS)
        self.assertFalse(self.logins)
