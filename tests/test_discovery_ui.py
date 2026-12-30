"""Open a saved synthetic poll, search Map and inspect advertisements in Results."""

from copy import deepcopy

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from pint_live.saved_poll import save_poll
from pint_live.ui import app, theme
from pint_live.ui.results_page import port_cells
from scripts.map_example import sample
from tests.qt import WindowCase, qt, text_of, wait_until
from tests.test_discovery import fastiron, phone


def discovery_poll():
    poll = sample()
    core, stage, _ = poll.switches
    core.interfaces.append(deepcopy(core.interfaces[-1]))
    core.interfaces[-1].port = "1/1/23"
    stage.neighbors = [n for n in stage.neighbors if n.local_port != "Gi1/0/3"]
    core.neighbors = core.neighbors[:2] + fastiron(phone().replace("Stage", "Lobby-Phone"), """Device ID: Booth
Entry address(es):
  IP address: 192.0.2.3
Platform: Brocade ICX, Capabilities: Switch
Interface: Eth 1/1/23
Port ID (outgoing port): A2
Holdtime: 92 seconds""").neighbors
    return poll


class DiscoveryPageTests(WindowCase):
    def test_open_find_med_and_inspect_in_results(self):
        self.addCleanup(theme.apply, theme.MIDNIGHT)
        poll = discovery_poll()
        self.choose_file(save_poll(poll, self.folder / "discovery.json"))
        page = self.window.map_page
        self.window.go(app.MAP)
        page.open_button.click()
        self.assertTrue(self.window.space.opened)
        for mode, size in ((theme.MIDNIGHT, (1360, 860)), (theme.DAYLIGHT, (1000, 560))):
            theme.apply(mode)
            self.window.resize(*size)
            for query, status, port, field in (
                ("FDP", "Direct link unverified", "1/1/23", "Port ID (outgoing port)"),
                ("LLDP-MED Voice", "LLDP-MED endpoint", "1/1/22", "PD 5.3 W"),
            ):
                self.window.nav[app.MAP].click()
                page.search.setText(query)
                QTest.keyClick(page.search, Qt.Key_Return)
                self.assertEqual(page.main.count(), 1)
                self.assertIn(status, page.context.text())
                self.assertFalse(page._shown[0].drawable)
                if "MED" in query:
                    report = page.details.topLevelItem(1).child(0)
                    self.assertIn("Voice VLAN 24 tagged", report.child(0).text(0))
                QTest.keyClick(page.main, Qt.Key_Return)
                QTest.keyClick(page.details, Qt.Key_Return)
                results = self.window.results
                qt.processEvents()
                self.assertTrue(results.details.isVisible())
                selected, = results.table.selection()
                self.assertEqual(selected.entry.port, port)
                self.assertIn(field, text_of(results.details))
                if "MED" in query:
                    self.assertIn("Advertised by neighbour", text_of(results.details))
                    self.assertIn("Voice VLAN 24 tagged, L2 5, DSCP 46", text_of(results.details))
                    results.search.setText(query)
                    wait_until(lambda: results._query == query)
                    self.assertEqual([r.entry.port for g in results.table.groups for r in g.rows], [port])
                    results.search.reset()
        self.assertFalse(self.logins)

    def test_conflicting_remote_ports_do_not_select_the_first(self):
        from pint_live.port_rows import port_rows

        row = port_rows(discovery_poll().switches[0])[0]
        self.assertTrue(port_cells(row, "")[8].after)
        other = deepcopy(row.neighbours[0])
        other.remote_port = "Gi1/0/4"
        row.neighbours.append(other)
        self.assertFalse(port_cells(row, "")[8].after)
