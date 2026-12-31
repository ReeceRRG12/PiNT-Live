"""Faults found on real switches with v2.2.1, repeated with made-up replies."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QAccessible, QAccessibleActionInterface, QContextMenuEvent, QKeyEvent
from PySide6.QtWidgets import QApplication, QScrollArea

from pint_live.av import hp_aruba as hp, ruckus as icx
from pint_live.av.collect import collect_av
from pint_live.av.models import Evidence
from pint_live.compare import Change, PortChange, compare_polls
from pint_live.core.polling import PollCancelled
from pint_live.models import InterfaceEntry, MacEntry, NeighborEntry, ParsedSwitchData, Poll
from pint_live.parsers import power_hp, ruckus
from pint_live.poe import PowerData
from pint_live.saved_poll import load_poll, save_poll
from pint_live.switch_map import build_map
from pint_live.ui.av import AvScope
from pint_live.ui.compare_page import ChangeRow, _change_cells, _show_difference
from pint_live.ui.widgets import Label, LongLabel
from tests.qt import WindowCase, parsed

LLDP = "show lldp info remote-device"
TABLE = """
 LLDP Remote Devices Information

  LocalPort | ChassisId                 PortId PortDescr SysName
  --------- + ------------------------- ------ --------- ----------------------
  1         | 02 00 00 00 00 11         Gi0    Gigabi... AP-1
  17        | 02 00 00 00 00 17         02 ...
  23        | 02 00 00 00 00 01         02 ... Gigabi... CORE
"""
DETAIL = """
 LLDP Remote Device Information Detail

  Local Port   : 23
  ChassisType  : mac-address
  ChassisId    : 02 00 00 00 00 01
  PortType     : mac-...
  PortId       : 02 00 00 00 00 05
  SysName      : CORE
  System Descr : Example switch
  PortDescr    : GigabitEthernet1/1/5
"""
PORTS = {str(n): str(n) for n in range(1, 25)}


def _polls(*polls):
    """Give each poll its own time, in order."""
    for hour, poll in enumerate(polls):
        for switch in poll.switches:
            switch.polled_at = datetime(2026, 12, 31, 9, tzinfo=timezone.utc) + timedelta(hours=hour)
    return polls


def _port(name):
    return InterfaceEntry(name, "Up", "Forward", "Full", "1G", "No", "1")


class HpNeighbourTests(unittest.TestCase):
    def _read(self, detail=DETAIL, table=TABLE):
        data, evidence = ParsedSwitchData("192.0.2.2", "EDGE", interfaces=[_port(p) for p in PORTS]), Evidence()
        hp._lldp(data, table, PORTS, evidence, {f"{LLDP} 23": detail} if detail else {})
        return data, evidence

    def test_a_shortened_row_is_completed_from_its_own_port(self):
        self.assertEqual(hp.follow_ups(LLDP, TABLE), [f"{LLDP} 17", f"{LLDP} 23"])
        self.assertEqual(hp.follow_ups("show ip igmp", TABLE), [])
        data, evidence = self._read()
        peer = data.neighbors[-1]
        self.assertEqual((peer.local_port, peer.device_id, peer.remote_port, peer.port_id),
                         ("23", "CORE", "GigabitEthernet1/1/5", "02 00 00 00 00 05"))
        self.assertTrue(evidence.gaps)      # port 17 still names nobody

    def test_a_table_with_no_neighbours_is_complete(self):
        data, evidence = self._read(table=TABLE.split("  1  ")[0])
        self.assertEqual((data.neighbors, evidence.gaps), ([], []))
        self.assertTrue(self._read(table="other layout")[1].gaps)

    def test_a_nameless_report_counts_even_beside_a_rival(self):
        def switch(number, name, port, *neighbours):
            return ParsedSwitchData(f"192.0.2.{number}", name, interfaces=[_port(port)], neighbors=list(neighbours))
        def heard(local, device, remote):
            return NeighborEntry("LLDP", local, device, "", remote, port_source="Port ID")
        blank = NeighborEntry("LLDP", "1", issue="Incomplete neighbour report")
        links = build_map(Poll([switch(1, "A", "1", heard("1", "B", "2"), blank), switch(2, "B", "2", heard("2", "A", "1")),
                                switch(3, "C", "3", heard("3", "A", "1"))], app_version="2.2.2")).links
        self.assertNotIn("Reciprocal", [link.status for link in links])

    def test_a_report_that_disagrees_or_is_missing_is_not_used(self):
        for detail in ("", DETAIL.replace("CORE", "OTHER"), DETAIL.replace("Port   : 23", "Port   : 24"),
                       DETAIL + DETAIL, DETAIL.replace("CORE", "CO...")):
            with self.subTest(detail=detail[:60]):
                peer = self._read(detail)[0].neighbors[-1]
                self.assertEqual((peer.device_id, peer.issue), ("", "Incomplete neighbour report"))

    def test_follow_ups_are_limited_and_only_name_real_ports(self):
        head = TABLE.split("  1  ")[0]
        many = head + "".join(f"  {n:<9} | 02 00 00 00 00 11         02 ... Gigabi... X\n" for n in range(1, 200))
        self.assertEqual(len(hp.follow_ups(LLDP, many)), hp._MAX_DETAIL)
        odd = head + "  1; reload | 02 00 00 00 00 11         02 ... Gigabi... X\n"
        self.assertEqual(hp.follow_ups(LLDP, odd), [])

    def test_the_collector_reads_each_port_and_stops_when_asked(self):
        class Session:
            def __init__(self):
                self.sent = []

            def send_command(self, command, read_timeout):
                self.sent.append(command)
                return {LLDP: TABLE, f"{LLDP} 23": DETAIL}.get(command, "")

        def switch():
            return ParsedSwitchData("192.0.2.2", "EDGE", interfaces=[_port(p) for p in PORTS])

        session, data = Session(), switch()
        collect_av(data, "HP/Aruba", session, lambda: False)
        self.assertEqual(session.sent, [*hp.COMMANDS, f"{LLDP} 17", f"{LLDP} 23"])
        self.assertIn("CORE", [n.device_id for n in data.neighbors])
        session = Session()
        with self.assertRaises(PollCancelled):
            collect_av(switch(), "HP/Aruba", session, lambda: len(session.sent) > len(hp.COMMANDS))
        self.assertEqual(session.sent[-1], f"{LLDP} 17")

    def test_the_map_joins_both_ends_and_an_unnamed_report_is_not_a_conflict(self):
        core = ParsedSwitchData("192.0.2.1", "CORE", interfaces=[_port("1/1/5")], neighbors=[
            NeighborEntry("LLDP", "1/1/5", "EDGE", "192.0.2.2", "23", port_id="23", port_source="Port ID (interface name)")])
        edge = self._read()[0]
        poll, = _polls(Poll([core, edge], app_version="2.2.2"))
        with tempfile.TemporaryDirectory() as folder:
            saved = load_poll(save_poll(poll, Path(folder) / "poll.json"))
        for item in (poll, saved):
            link, = [link for link in build_map(item).links if link.drawable]
            self.assertEqual((link.status, link.shared), ("Reciprocal", False))
        # Without the full report, the link is unconfirmed but nothing contradicts it.
        edge.neighbors = self._read("")[0].neighbors
        link, = [link for link in build_map(poll).links if link.drawable]
        self.assertFalse(link.shared)
        self.assertNotIn("conflict", link.status.lower())
        self.assertNotEqual(link.status, "Reciprocal")


class HpReadingTests(unittest.TestCase):
    TABLE = """
  PoE   | Power  Power    Alloc Alloc Actual Configured  Detection   Power Pre-std
  Port  | Enable Priority By    Power Power  Type        Status      Class Detect
  ----- + ------ -------- ----- ----- ------ ----------- ----------- ----- ------
  1     | Yes    low      lldp  17 W  9.8 W              Delivering  4     off
  2     | Yes    low      usage 17 W  0.0 W              Searching   0     off
"""

    def test_poe_ports_with_a_prestandard_column(self):
        data = PowerData()
        power_hp.parse(data, "show power-over-ethernet brief", self.TABLE)
        self.assertEqual([(p.name, p.status, p.draw, p.limit) for p in data.ports],
                         [("1", "Delivering", 9800, 17000), ("2", "Searching", 0, 17000)])

    def test_dscp_and_igmp_that_are_off_are_read_as_off(self):
        outputs = {
            "show ip igmp": " Total VLANs with IGMP enabled : 1\n\n VLAN ID : 1\n VLAN Name : DEFAULT\n"
                            " IGMP version : 2\n IGMP is not enabled\n",
            "show qos type-of-service": "  DSCP-based Prioritization : Disabled\n",
        }
        evidence = hp.parse(ParsedSwitchData("192.0.2.2"), "", outputs)
        self.assertEqual(evidence.igmp["1"].observed, "Disabled")
        self.assertEqual(evidence.gaps, [])


class RuckusReadingTests(unittest.TestCase):
    def _names(self, config, shown):
        data = ParsedSwitchData("192.0.2.1", interfaces=[_port("1/1/1")])
        data.interfaces[0].description = shown
        ruckus._parse_port_names(config, data)
        return data.interfaces[0].description

    def test_port_names_are_completed_from_the_configuration(self):
        config = "interface ethernet 1/1/1\n port-name Stage left rack uplink\n!\n"
        self.assertEqual(self._names(config, "Stage left rack"), "Stage left rack uplink")
        self.assertEqual(self._names(config, "Another name"), "Another name")
        self.assertEqual(self._names(config, ""), "")
        lag = "lag AV dynamic id 6\n ports ethe 1/1/1\n port-name Stage left rack uplink ethernet 1/1/1\n!\n"
        self.assertEqual(self._names(lag, "Stage left rack"), "Stage left rack uplink")
        other = "interface ethernet 1/1/2\n port-name Stage left rack uplink\n!\n"
        self.assertEqual(self._names(other, "Stage left rack"), "Stage left rack")

    def test_a_reported_count_of_no_groups_is_not_unknown(self):
        summary = "VL40: dft V2, glb cfg active, 0 grp, 0 (*G) cache, no rtr port,\nMy Query address: None\n"
        table = ("VL20 : 1 groups, 1 group-ports\n      group         p-port  ST   QR  life  mode   source\n"
                 "1     239.69.1.4    e1/1/2  no   no  260   EX     0\n")
        read = lambda **out: icx.parse(ParsedSwitchData("192.0.2.1"), "", {
            "show ip multicast": out["summary"], "show ip multicast group": out["table"]}).igmp["40"].groups
        self.assertEqual(read(summary=summary, table=table), ["None"])
        self.assertEqual(read(summary=summary.replace("0 grp", "10 grp"), table=table), [])
        self.assertEqual(read(summary=summary, table="other layout"), [])


class CompareTests(unittest.TestCase):
    def _changes(self, old, new, versions=("2.2.2", "2.2.2")):
        polls = []
        for neighbours, version in zip((old, new), versions):
            switch = ParsedSwitchData("192.0.2.1", "CORE", interfaces=[_port("1/1/1")],
                                      neighbors=[NeighborEntry("LLDP", "1/1/1", *n[:3], issue=n[3] if n[3:] else "")
                                                 for n in neighbours])
            polls.append(Poll([switch], app_version=version))
        return [c.kind for s in compare_polls(*_polls(*polls)).switches for p in s.changed for c in p.changes]

    def test_an_address_that_only_appears_or_goes_is_not_a_change(self):
        with_ip, without = ("AP-1", "192.0.2.9", "Gi0"), ("AP-1", "", "Gi0")
        self.assertEqual(self._changes([with_ip], [without]), [])
        self.assertEqual(self._changes([without], [with_ip]), [])
        self.assertEqual(self._changes([with_ip], [("AP-1", "192.0.2.8", "Gi0")]), ["Neighbour"])
        self.assertEqual(self._changes([without], [("AP-2", "", "Gi0")]), ["Neighbour"])
        self.assertEqual(self._changes([with_ip], []), ["Neighbour"])

    def test_an_unreadable_report_hides_only_what_it_could_explain(self):
        partial = ("", "", "", "Incomplete neighbour report")
        self.assertEqual(self._changes([partial], [("CORE", "", "1/1/5")]), [])
        self.assertEqual(self._changes([("CORE", "", "1/1/5"), partial], [("EDGE", "", "23")]), ["Neighbour"])
        # A report without its port still names the device.
        named = [("CORE", "", "", partial[3])], [("EDGE", "", "", partial[3])]
        self.assertEqual(self._changes(*named), ["Neighbour"])

    def test_names_cut_by_older_versions_are_not_changes(self):
        def changes(old, new, version, port="1/1/1", tag="No", pvid="1"):
            polls = [Poll([ParsedSwitchData("192.0.2.1", interfaces=[
                InterfaceEntry(port, "Up", "Forward", "Full", "1G", tag, pvid)])], app_version=v)
                     for v in (version, "2.2.2")]
            for poll, name in zip(polls, (old, new)):
                poll.switches[0].interfaces[0].description = name
            return bool(compare_polls(*_polls(*polls)).switches[0].changed)
        self.assertFalse(changes("Stage left rack", "Stage left rack uplink", "2.2.1"))
        self.assertTrue(changes("Stage left rack", "Stage left rack uplink", "2.2.2"))
        self.assertTrue(changes("Stage", "Stage left", "2.2.1"))
        # Only Ruckus polls cut names there, so an HP or Cisco rename still counts.
        self.assertTrue(changes("Stage left rack", "Stage left rack B", "2.2.1", "5", "", ""))
        self.assertTrue(changes("Stage left rack", "Stage left rack B", "2.2.1", "Gi1/0/1"))

    def test_the_table_leads_with_the_part_that_differs(self):
        device = "Example-Access-Point-Long-Name GigabitEthernet0"
        before, after = _show_difference(f"{device} (192.0.2.8)", f"{device} (192.0.2.9)")
        self.assertEqual((before, after), ("… (192.0.2.8)", "… (192.0.2.9)"))
        self.assertEqual(_show_difference("A 1, B 2", "A 1, C 3"), ("B 2, A 1", "C 3, A 1"))
        self.assertEqual(_show_difference("CORE 1", "EDGE 1"), ("CORE 1", "EDGE 1"))


    def test_copying_a_change_gives_the_whole_value(self):
        whole = [f"Example-Access-Point-Long-Name GigabitEthernet0 (192.0.2.{n})" for n in (8, 9)]
        cells = _change_cells(ChangeRow(None, PortChange("1/1/1"), Change("Neighbour", *whole)))
        self.assertEqual([cell.whole for cell in cells[2:4]], whole)
        self.assertEqual(cells[2].text, "… (192.0.2.8)")


class WindowTests(WindowCase):
    def test_copied_details_have_no_hidden_characters(self):
        path = "/ws/build/example_rel_longcodename/code"
        label = LongLabel(path)
        label.setSelection(0, len(label.text()))
        QApplication.clipboard().clear()
        label.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_C, Qt.ControlModifier))
        self.assertEqual(QApplication.clipboard().text(), path)
        QApplication.clipboard().clear()
        with patch("pint_live.ui.widgets.menu") as menu:
            label.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(1, 1), QPoint(1, 1)))
            copy = next(c.args[1] for c in menu.return_value.addAction.call_args_list if c.args[0] == "Copy")
        copy()
        self.assertEqual(QApplication.clipboard().text(), path)

    def test_a_long_platform_does_not_hide_the_vlan(self):
        switch = parsed(ports=("1/1/5",))
        switch.mac_table = [MacEntry("0000.0000.0001", "1/1/5", "20", "Dynamic")]
        platform = "Example Switch, ROM X.1 (/ws/build/example_rel_longcodename/code/build/example(example_rel_longcodename_final))"
        switch.neighbors = [NeighborEntry("LLDP", "1/1/5", "EDGE", "192.0.2.9", "23", platform)]
        self.polled(switch)
        page = self.window.results
        self.window.resize(1440, 900)
        self.window.show()
        page.table.select(page.table.groups[0].rows[0])
        for _ in range(20):
            QApplication.processEvents()
        area = page.details.findChildren(QScrollArea)[0]
        self.assertLessEqual(area.widget().width(), area.viewport().width())
        label = next(l for l in page.details.findChildren(Label) if "longcodename" in l.text())
        label.setSelection(0, len(label.text()))
        self.assertEqual(label.selectedText(), platform)

    def test_page_buttons_answer_an_accessibility_press(self):
        for name, button in self.window.nav.items():
            with self.subTest(name):
                actions = QAccessible.queryAccessibleInterface(button).actionInterface()
                actions.doAction(QAccessibleActionInterface.toggleAction())
                self.assertIs(self.window._stack.currentWidget(), self.window.pages[name])

    def test_av_poll_covers_the_list_unless_switches_are_chosen(self):
        window, page = self.window, self.window.switches
        self.assertFalse(page.av_button.isEnabled())
        for host in ("192.0.2.1", "192.0.2.2", "192.0.2.3"):
            window.space.add(host, "Ruckus")
        for switch in window.space.switches:
            switch.username, switch.password = "test", "mock-login"
        page.refresh()
        self.assertTrue(page.av_button.isEnabled())
        self.assertEqual(page.av_button.text(), "AV poll 3 switches…")
        with patch.object(AvScope, "run", return_value=(("20",), ("20",))), \
                patch.object(window.space, "start", return_value=[]) as start:
            page.av_button.click()
            self.assertEqual(start.call_args.kwargs["selected"], {s.row_id for s in window.space.switches})
            page.table.select(window.space.switches[1])
            self.assertEqual(page.av_button.text(), "AV poll 1 switch…")
            page.av_button.click()
            self.assertEqual(start.call_args.kwargs["selected"], {window.space.switches[1].row_id})


if __name__ == "__main__":
    unittest.main()
