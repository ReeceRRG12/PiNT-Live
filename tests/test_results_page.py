"""What the results table shows for each port, and how it is searched and filtered."""

import unittest

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtTest import QTest

from pint_live.arp import ArpEntry, ArpTable
from pint_live.models import InterfaceEntry, LagEntry, MacEntry, NeighborEntry
from pint_live.ui import app, theme
from pint_live.ui.results_page import _tagged, faceplate, link_cell
from tests.qt import WindowCase, parsed, right_click, rows, text_of, wait_until

MAC_1, MAC_2, MAC_3 = "0000.0000.0001", "0000.0000.0002", "0000.0000.0003"


class ResultsPageTests(WindowCase):
    def show(self, *switches, addresses=()):
        self.window.space.add_addresses(ArpTable(entries=list(addresses)))
        self.polled(*switches)
        self.page = self.window.results
        self.table = self.page.table

    def search(self, query):
        """Type a search and return the ports it leaves."""
        self.page.search.setText(query)
        wait_until(lambda: self.page._query == query)
        return [row.entry.port for group in self.table.groups for row in group.rows]

    def filter(self, state):
        self.page.filter._buttons[state].click()
        return [row.entry.port for group in self.table.groups for row in group.rows]

    def test_voice_vlan_is_searchable_and_shown_separately_from_data(self):
        switch = parsed(ports=("Gi1/0/1", "Gi1/0/2"))
        phone = switch.interfaces[1]
        phone.untagged_vlan = "20 (USERS)"
        phone.voice_vlan = "301 (PHONES)"
        self.show(switch)
        self.assertEqual(self.search("VLAN 30"), [])
        for query in ("VLAN 301", "phones", "voice", "VLAN 20"):
            self.assertEqual(self.search(query), ["Gi1/0/2"])
        self.assertIn("301 Voice", rows(self.table)[1])
        self.table.select(self.table.groups[0].rows[0])
        details = text_of(self.page.details)
        for value in ("Untagged", "20 (USERS)", "Voice", "301 (PHONES)"):
            self.assertIn(value, details)

    def test_totals_count_ports_and_mention_lags(self):
        down = parsed("192.0.2.2", "SW-02", ports=("1", "2", "3"), link="Down")
        down.interfaces[0].link = "Disabled"
        self.show(
            parsed(macs=[(MAC_1, "1/1/1")], lags=[LagEntry("6", "UPLINK", interface="lg6", link="Up"), LagEntry("7", "SPARE")]),
            down)
        stats = {name: (stat.number.text(), stat.note.text()) for name, stat in self.page.stats.items()}
        self.assertEqual(stats, {
            "switches": ("2", ""), "ports": ("4", "and 2 LAGs"), "up": ("1", "25%"), "macs": ("1", "")})
        self.assertEqual(self.page._shown.text(), "5 ports and LAGs", "a LAG without an interface has no row")
        self.assertEqual([button.text() for button in self.page.filter._buttons.values()],
                         ["All  5", "Up  2", "Down  2", "Disabled  1", "Unknown  0"])
        self.assertEqual(self.table.groups[1].counts, [("0 up", "success"), ("2 down", "muted"), ("1 disabled", "faint")])

    def test_a_port_channel_in_an_ordinary_poll_is_a_lag_not_a_port(self):
        switch = parsed(ports=("Gi1/0/1", "Gi1/0/2", "Po1"))
        self.show(switch)
        stats = self.page.stats["ports"]
        self.assertEqual((stats.number.text(), stats.note.text()), ("2", "and 1 LAG"))
        self.assertEqual(self.table.groups[0].counts[0], ("2 up", "success"))
        self.assertEqual(sum(map(len, faceplate(switch))), 2)
        self.window.go(app.MAP)
        self.assertIn("2 ports", self.window.map_page.main.item(0).text())

    def test_a_port_that_left_its_bundle_is_still_listed_with_it(self):
        self.show(parsed(ports=("Gi1/0/1", "Gi1/0/2", "Gi1/0/3"), lags=[LagEntry(
            "1", interface="Po1", link="Up", members=["Gi1/0/1", "Gi1/0/2"],
            member_states={"Gi1/0/1": "Up", "Gi1/0/2": "Down", "Gi1/0/3": "Standalone"})]))
        self.table.select(self.table.groups[0].rows[0])
        self.assertIn("Gi1/0/1 (Up), Gi1/0/2 (Down), Gi1/0/3 (Standalone)", text_of(self.page.details))

    def test_unknown_links_stay_visible_and_separate_from_down(self):
        switch = parsed(ports=("1", "2", "3", "4", "5", "6"))
        for entry, value in zip(switch.interfaces, ("Up", "Down", "ERR-DIS", "", "Unknown", "Testing")):
            entry.link = value
        self.show(switch)
        self.assertEqual(self.page.stats["up"].note.text(), "3 unknown")
        self.assertEqual(self.table.groups[0].counts, [
            ("1 up", "success"), ("1 down", "muted"), ("1 disabled", "faint"), ("3 unknown", "warning"),
        ])
        self.assertEqual(faceplate(switch)[0][-3:], ["warning"] * 3)
        self.assertEqual(self.filter("down"), ["2"])
        self.assertEqual(self.filter("unknown"), ["4", "5", "6"])
        self.assertEqual([r[1] for r in rows(self.table)[1:]], ["Unknown", "Unknown", "Testing"])
        self.assertEqual(self.search("testing"), ["6"])
        self.assertEqual(self.page.filter._buttons["down"].text(), "Down  0")
        self.assertEqual(self.search("unknown"), ["4", "5", "6"])
        self.assertEqual(self.filter("down"), [])
        self.assertEqual(self.filter("all"), ["4", "5", "6"])

    def test_the_tools_fit_the_smallest_window_whatever_the_counts(self):
        self.show(parsed())
        page, button = self.page, self.page.addresses_button
        self.window.go("results")
        self.window.resize(1360, 860)
        self.assertEqual(button.text(), "Address data")
        self.window.resize(self.window.minimumSize())
        page.filter.set_counts({"all": 12345, "up": 5789, "down": 4567, "disabled": 989, "unknown": 1000})
        bold = QFontMetrics(theme.font(weight=600))
        wait_until(lambda: all(
            choice.width() >= bold.horizontalAdvance(choice.text()) + 26 for choice in page.filter._buttons.values()))   # padding and border
        self.assertEqual((button.text(), button.accessibleName()), ("", "Address data"))
        self.assertTrue(page._tools.rect().contains(page.filter.geometry()))
        self.window.resize(1440, 860)
        wait_until(lambda: page.filter.y() < page.search.geometry().bottom())

    def test_search_covers_the_switch_the_port_and_its_devices(self):
        self.show(
            parsed("192.0.2.1", "ACCESS-LOBBY", ports=("1/1/1", "1/1/2"), macs=[(MAC_1, "1/1/1"), (MAC_2, "1/1/1")], model="ICX 7150"),
            addresses=[ArpEntry("192.0.2.11", MAC_2, "Lobby-AP", "DHCP reserved")])
        for query, expected in (
            ("lobby 1/1/2", ["1/1/2"]), ("192.0.2.1 icx", ["1/1/1", "1/1/2"]), ("lobby-ap", ["1/1/1"]),
            ("dhcp reserved", ["1/1/1"]), ("00:00:00:00:00:02", ["1/1/1"]), ("missing", []),
        ):
            with self.subTest(query):
                self.assertEqual(self.search(query), expected)
        self.assertIs(self.page._stack.currentWidget(), self.page._nothing)
        self.assertEqual(self.page._shown.text(), "0 of 2 ports and LAGs shown")
        self.page._nothing.findChild(type(self.page.open_button)).click()
        self.assertEqual((self.page.search.text(), self.page._shown.text()), ("", "2 ports and LAGs"))
        self.assertFalse(self.page.search._icons[1][0].isVisible(), "nothing left to clear")

    def test_what_was_searched_for_comes_first_in_its_cell(self):
        self.show(parsed(macs=[(MAC_1, "1/1/1"), (MAC_2, "1/1/1"), (MAC_3, "1/1/1")]),
                  addresses=[ArpEntry("192.0.2.12", MAC_2, "till", "Static"), ArpEntry("192.0.2.13", MAC_3, "kiosk", "DHCP lease")])
        self.assertIn(f"{MAC_2} +2", rows(self.table)[1], "the first with a known address")
        self.assertIn("192.0.2.12 Static", rows(self.table)[1])
        self.search("kiosk")
        self.assertIn(f"{MAC_3} +2", rows(self.table)[1])
        self.assertIn("192.0.2.13 Lease", rows(self.table)[1])
        self.search("unknown")
        self.assertIn(f"{MAC_1} +2", rows(self.table)[1], "the one without an address")
        self.table.select(self.table.items[1])
        for query, first in (("unknown", MAC_1), ("till", MAC_2), (MAC_3, MAC_3)):
            self.search(query)
            shown = text_of(self.page.details)
            self.assertEqual(shown[shown.index("3 MAC addresses") + 1], first, "even if there are too many to list")

    def test_link_filter_works_with_a_search_and_leaves_the_results_alone(self):
        self.show(parsed(ports=("1/1/1",), macs=[(MAC_1, "1/1/1")]), parsed("192.0.2.2", "SW-02", link="Down"))
        self.assertEqual(self.filter("down"), ["1/1/1"])
        self.assertEqual([group.title for group in self.table.groups], ["SW-02"], "a switch with nothing to show is left out")
        self.assertEqual(self.search(MAC_1), [])
        self.assertEqual(self.filter("up"), ["1/1/1"])
        self.assertEqual(len(self.window.space.results), 2)

    def test_macs_learned_on_a_lag_are_shown_and_found_against_it(self):
        self.show(parsed(macs=[(MAC_1, "lg6")], lags=[
            LagEntry("10", "SPARE", interface="lg10", link="Down"),
            LagEntry("6", "UPLINK", "Dynamic", interface="lg6", link="Up", duplex="Full", speed="2G",
                     members=["1/1/1"], member_states={"1/1/1": "Up"}, untagged_vlan="1", tagged_vlans="20 (SERVERS)"),
        ]))
        self.assertEqual([row[0] for row in rows(self.table)[1:]], ["1/1/1 LAG 6", "lg6 LAG 6 UPLINK", "lg10 LAG 10 SPARE"])
        self.assertEqual(rows(self.table)[2][1:6], ["Up", "2G", "1", "20 SERVERS", MAC_1])
        self.assertEqual(self.search(MAC_1), ["lg6"])
        self.table.select(self.table.groups[0].rows[0])
        shown = text_of(self.page.details)
        for text in ("LAG 6 UPLINK", "Dynamic", "1/1/1 (Up)", MAC_1):
            self.assertIn(text, shown)

    def test_two_polls_of_one_address_keep_their_own_devices(self):
        switches = [parsed(macs=[(MAC_1, "1/1/1")]), parsed(macs=[(MAC_2, "1/1/1")])]
        self.window.space.add("one two")
        jobs = self.window.space.start()
        self.window.space.add_addresses(ArpTable(entries=[
            ArpEntry("192.0.2.11", MAC_1, "first"), ArpEntry("192.0.2.12", MAC_2, "second")]))
        self.window._on_polled({job["row_id"]: (switch, None) for job, switch in zip(jobs, switches)}, False)
        self.assertEqual([row[5:8] for row in rows(self.window.results.table) if row[1]],
                         [[MAC_1, "192.0.2.11", "first"], [MAC_2, "192.0.2.12", "second"]])

    def test_the_selected_port_is_shown_in_full(self):
        switch = parsed(macs=[(MAC_1, "1/1/1"), (MAC_2, "1/1/1"), (MAC_3, "1/1/1")], neighbors=[
            NeighborEntry("LLDP", "1/1/1", "ap-lobby", "192.0.2.50", "eth0", "R650", "WLAN AP")])
        port = switch.interfaces[0]
        port.description, port.untagged_vlan = "<b>AP</b> & lobby", "10 (STAFF)"
        port.tagged_vlans = "20 (VOICE), 30 (GUEST)"
        self.show(switch, addresses=[ArpEntry("192.0.2.11", MAC_1), ArpEntry("192.0.2.13", MAC_3, "kiosk", "Static")])
        self.assertFalse(self.page.details.isVisibleTo(self.page))
        QTest.keyClick(self.table, Qt.Key_Down)
        QTest.keyClick(self.table, Qt.Key_Down)
        self.assertTrue(self.page.details.isVisibleTo(self.page))
        shown = text_of(self.page.details)
        for text in ("1/1/1", "SW-01  ·  192.0.2.1", "1G Full", "<b>AP</b> & lobby", "10 (STAFF)", "20 (VOICE)\n30 (GUEST)",
                     "Neighbour, from LLDP", "ap-lobby", "192.0.2.50", "eth0", "R650", "WLAN AP", "3 MAC addresses"):
            self.assertIn(text, shown)
        # Each address stays with its own MAC, and one that is not listed has none.
        devices = shown[shown.index("3 MAC addresses") + 1:]
        self.assertEqual([text for text in devices if text != "VLAN 1"],
                         [MAC_1, "192.0.2.11  ·  Unknown", MAC_3, "192.0.2.13  ·  kiosk  ·  Static", MAC_2])
        QTest.keyClick(self.table, Qt.Key_Escape)
        self.assertFalse(self.page.details.isVisibleTo(self.page))

    def test_headings_say_what_a_switch_is_and_what_is_missing(self):
        self.show(parsed(model="ICX7150", firmware="09.0.10h", warnings=["show lag was refused", "show vlan was cut short"]),
                  parsed("192.0.2.2", ""))
        self.assertEqual([row[0] for row in rows(self.table) if not row[1]], [
            "SW-01, 192.0.2.1, ICX7150, 09.0.10h, 1 up, 0 down, show lag was refused; show vlan was cut short",
            "192.0.2.2, 1 up, 0 down",
        ])
        self.assertEqual(self.page.stats["switches"].note.text(), "1 incomplete")

    def test_every_switch_can_be_folded_away(self):
        self.show(parsed(), parsed("192.0.2.2", "SW-02"))
        fold = self.page.fold_button
        fold.click()
        self.assertEqual((len(rows(self.table)), fold.toolTip()), (2, "Expand all switches"))
        self.table.toggle(self.table.groups[0])
        self.assertEqual((len(rows(self.table)), fold.toolTip()), (3, "Collapse all switches"))
        self.table.toggle(self.table.groups[0])
        fold.click()
        self.assertEqual(len(rows(self.table)), 4)

    def test_a_closed_heading_stays_with_its_switch(self):
        self.show("Timed out", parsed("192.0.2.2", "SW-02"), parsed("192.0.2.3", "SW-03"))
        self.table.toggle(self.table.groups[0])
        is_open = lambda: {group.title: self.table.is_open(group) for group in self.table.groups}
        self.assertEqual(is_open(), {"SW-02": False, "SW-03": True})
        job, = self.window.space.start(retry=True)
        self.window._on_polled({job["row_id"]: (parsed("192.0.2.1", "SW-01"), None)}, False)
        self.assertEqual(is_open(), {"SW-01": True, "SW-02": False, "SW-03": True})
        self.polled(parsed("192.0.2.1", "SW-01"), parsed("192.0.2.2", "SW-02"))
        self.assertEqual(is_open(), {"SW-01": True, "SW-02": True}, "a new poll starts with everything open")

    def test_shortened_cells_are_copied_in_full(self):
        switch = parsed(macs=[(MAC_1, "1/1/1"), (MAC_2, "1/1/1"), (MAC_3, "1/1/1")], neighbors=[
            NeighborEntry("LLDP", "1/1/1", "ap-lobby"), NeighborEntry("LLDP", "1/1/1", "phone")])
        switch.interfaces[0].tagged_vlans = "10 (A), 20 (B), 30 (C), 40 (D), 50 (E), 99 (F)"
        self.show(switch, addresses=[ArpEntry("192.0.2.12", MAC_2, "till"), ArpEntry("192.0.2.13", MAC_3)])
        for column, choice, expected in (
            (4, "Copy Tagged VLANs (all 6)", "10, 20, 30, 40, 50, 99"), (5, "Copy MAC address (all 3)", f"{MAC_2}, {MAC_3}, {MAC_1}"),
            (6, "Copy IP address (all 2)", "192.0.2.12, 192.0.2.13"), (7, "Copy Hostname", "till"),
            (8, "Copy Neighbour (all 2)", "ap-lobby, phone"),
        ):
            with self.subTest(choice):
                self.assertEqual(right_click(self.table, 1, column, choice), expected)
        self.assertEqual(right_click(self.table, 1, 0, "Copy row").split("\t")[4:9], [
            "10, 20, 30, 40, 50, 99", f"{MAC_2}, {MAC_3}, {MAC_1}", "192.0.2.12, 192.0.2.13, ", "till, , ", "ap-lobby, phone"])

    def test_a_device_seen_more_than_once_is_counted_once(self):
        core = parsed(macs=[(MAC_1, "1/1/1"), (MAC_2, "1/1/1")])
        core.mac_table += [MacEntry(MAC_1, "1/1/1", vlan, "Dynamic") for vlan in ("10", "20", "20")]
        self.show(core, parsed("192.0.2.2", "SW-02", ports=("1",), macs=[(MAC_1.replace(".", ""), "1")]))
        self.assertEqual(self.page.stats["macs"].number.text(), "2", "on two switches, in several VLANs and in two formats")
        self.assertIn(f"{MAC_1} +1", rows(self.table)[1])
        self.assertEqual(right_click(self.table, 1, 5, "Copy MAC address (all 2)"), f"{MAC_1}, {MAC_2}")
        self.table.select(self.table.items[1])
        shown = text_of(self.page.details)
        self.assertEqual(shown[shown.index("2 MAC addresses") + 1:], [MAC_1, "VLANs 1, 10, 20", MAC_2, "VLAN 1"])

    def test_the_selected_port_stays_selected_when_addresses_arrive(self):
        self.show(parsed(ports=("1/1/1", "1/1/2"), macs=[(MAC_1, "1/1/2")]), parsed("192.0.2.2", "SW-02", ports=("1/1/1", "1/1/2")))
        self.table.select(self.table.items[2])
        self.window._add_addresses(ArpTable(entries=[ArpEntry("192.0.2.77", MAC_1, "till")]), [])
        self.assertEqual([port.entry.port for port in self.table.selection()], ["1/1/2"])
        self.assertIn("192.0.2.77  ·  till  ·  Unknown", text_of(self.page.details))

    def test_find_goes_to_the_search_box_once_there_is_something_to_find(self):
        self.window._find()
        self.assertIs(self.window._stack.currentWidget(), self.window.switches)
        self.show(parsed())
        self.window.go("compare")
        self.window._find()
        self.assertIs(self.window._stack.currentWidget(), self.page)


class CellTests(unittest.TestCase):
    def test_tagged_vlans_are_counted_when_there_are_too_many_to_list(self):
        for vlans, expected in (
            ("", ""), ("20 (VOICE)", "20 VOICE"), ("10 (STAFF), 20 (VOICE)", "10, 20"), ("10, 20, 30", "10, 20, 30"),
            ("10 (A), 20 (B), 30 (C), 40 (D), 50 (E), 99 (F)", "10, 20, 30 +3"), ("1001, 1002, 1003, 1004", "1001, 1002 +2"),
            ("All", "All"), ("10 (STAFF, UPSTAIRS), 20 (VOICE)", "10 (STAFF, UPSTAIRS), 20 (VOICE)"),
        ):
            with self.subTest(vlans):
                self.assertEqual(str(_tagged(vlans)), expected)

    def test_links_keep_the_switchs_own_wording(self):
        for link, tone in (("Up", "success"), ("Down", "muted"), ("ERR-DIS", "faint"), ("", "muted")):
            cell = link_cell(link)
            self.assertEqual((cell.text, cell.tone), (link or "Unknown", tone))

    def test_ports_are_drawn_in_blocks_of_one_unit_and_module(self):
        switch = parsed(ports=("1/1/1", "1/1/2", "1/2/1", "2/1/1"))
        switch.interfaces.append(InterfaceEntry("mgmt1", "Down", "None", "None", "None", "No", ""))
        self.assertEqual([len(block) for block in faceplate(switch)], [2, 1, 1, 1])


if __name__ == "__main__":
    unittest.main()
