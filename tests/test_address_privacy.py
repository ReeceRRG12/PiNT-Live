"""Keep ARP and DHCP imports private to the poll they were chosen for."""

from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import Workbook
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest

from pint_live.arp import ArpEntry, ArpTable
from pint_live.core.workspace import Workspace
from pint_live.models import Poll
from pint_live.saved_poll import save_poll
from pint_live.ui import app, dialogs, theme
from pint_live.ui.av import AvScope
from pint_live.ui.find_device import FindDevice
from tests.qt import MadeUpSwitch, WindowCase, parsed, qt, rows, text_of, wait_until

MAC = "aabb.cc11.2233"
SECOND = "0200.0000.0002"
SITE_A = ("192.0.2.177", "first-printer", "192.0.2.178", "first-laptop")


def imported():
    return ArpTable(entries=[ArpEntry(SITE_A[0], MAC, SITE_A[1])])


def site(name):
    # Both sites use the same switch address, port and MACs.
    return Poll([parsed(hostname=name, macs=[(MAC, "1/1/1"), (SECOND, "1/1/1")])])


class WorkspaceAddressTests(TestCase):
    def test_preload_then_replace_and_explicit_reuse(self):
        space = Workspace()
        table = imported()
        space.add_addresses(table)
        space.add("192.0.2.1")
        first, = space.start()
        self.assertIs(space.addresses, table)
        space.finish({first["row_id"]: (None, "No reply")})
        self.assertEqual(space.start(selected=set()), [])
        self.assertIs(space.addresses, table)
        space.start()
        self.assertIsNone(space.addresses, "Even a failed previous poll has a site")
        space.add_addresses(table)
        space.open(site("A"), keep_addresses=True)
        self.assertIs(space.addresses, table)
        space.start(keep_addresses=True)
        self.assertIs(space.addresses, table)
        space.open(site("B"))
        self.assertIsNone(space.addresses)

    def test_only_selected_retry_destinations_matter(self):
        space = Workspace()
        a, b = space.add("one two")
        space.start()
        space.finish({s.row_id: (None, "Refused") for s in (a, b)})
        table = imported()
        space.add_addresses(table)
        a.host, b.host = "ONE", "three"
        space.start(retry=True, selected={a.row_id})
        self.assertIs(space.addresses, table)
        space.finish({a.row_id: (parsed(), None)})
        space.start(retry=True, selected={b.row_id})
        self.assertIsNone(space.addresses)


class AddressPrivacyTests(WindowCase):
    def setUp(self):
        super().setUp()
        self.a = save_poll(site("A"), self.folder / "a.json")
        other = self.folder / "other"
        other.mkdir()
        self.b = save_poll(site("B"), other / "b.json")
        self.choose_file(self.a)
        self.window.open_poll()
        self.imports = imported()
        self.window._add_addresses(self.imports, [])
        self.choose_file(self.b)

    def export_xml(self):
        path = self.folder / "report.xlsx"
        self.choose_file(path)
        self.window._export_action.trigger()
        wait_until(lambda: not self.window.exporting)
        with ZipFile(path) as book:
            return b"\n".join(book.read(n) for n in book.namelist() if n.endswith(".xml"))

    def test_open_clears_both_files_in_results_search_details_and_excel(self):
        w = self.window
        w._clear_addresses()
        arp = self.folder / "arp.xlsx"
        book = Workbook()
        book.active.append(["IP", "MAC", "Hostname"])
        book.active.append([SITE_A[0], MAC, SITE_A[1]])
        book.save(arp)
        book.close()
        dhcp = self.folder / "leases.csv"
        dhcp.write_text("IPAddress,MACAddress,HostName,AddressState\n"
                        f"{SITE_A[2]},{SECOND},{SITE_A[3]},Active\n")
        self.choose_file(arp)
        w._load_arp()
        self.choose_file(dhcp)
        w._load_dhcp("DHCP lease")
        self.assertEqual(w.space.addresses.file_count, 2)
        before = self.export_xml()
        for value in SITE_A:
            self.assertIn(value.encode(), before)
        w.results.table.select(w.results.table.groups[0].rows[0])
        self.assertIn(SITE_A[1], " ".join(text_of(w.results.details)))
        self.choose_file(self.b)
        with patch.object(dialogs.AddressReview, "run", return_value=False) as decide:
            w._open_action.trigger()
        decide.assert_called_once()
        self.assertEqual(w.space.results[0].hostname, "B")
        self.assertIsNone(w.space.addresses)
        self.assertEqual(w.results.addresses_button.accessibleName(), "Address data")
        self.assertTrue(arp.exists() and dhcp.exists())
        w.results.table.select(w.results.table.groups[0].rows[0])
        shown = str(rows(w.results.table)) + " ".join(text_of(w.results.details))
        finder = FindDevice(w, w.space)
        self.addCleanup(finder.close)
        finder.search.setText(MAC)
        self.assertIsNotNone(finder.current)
        after = self.export_xml()
        self.assertIn(MAC.encode(), after)
        for value in SITE_A:
            self.assertNotIn(value, shown)
            finder.search.setText(value)
            self.assertIsNone(finder.current)
            self.assertNotIn(value.encode(), after)
        w.results.search.setText(SITE_A[1])
        wait_until(lambda: w.results._query == SITE_A[1])
        self.assertFalse(w.results.table.groups)
        # A later import with a blank hostname must not revive the old binding.
        w._add_addresses(ArpTable(entries=[ArpEntry("198.51.100.42", MAC)]), [])
        self.assertEqual(w.space.addresses.lookup(MAC).hostname, "")
        self.assertEqual(len(w.space.addresses.observations), 1)

    def test_reuse_is_for_one_transition_and_does_not_enter_json(self):
        w = self.window
        with patch.object(dialogs.AddressReview, "run", side_effect=[True, False]) as decide:
            w.map_page.open_button.click()
            self.assertIs(w.space.addresses, self.imports)
            self.assertIn(SITE_A[1].encode(), self.export_xml())
            path = self.folder / "copy.json"
            self.choose_file(path)
            w.save_poll()
            self.assertNotIn(SITE_A[1], path.read_text())
            w.open_poll()
            self.assertEqual(decide.call_count, 2)
            self.assertIsNone(w.space.addresses)
        self.assertFalse(self.logins)

    def test_cancel_preserves_session_and_compare_never_replaces_it(self):
        w = self.window
        original = w.space.results
        w.results.search.setText("printer")
        with patch.object(dialogs.AddressReview, "run", return_value=None) as decide:
            w.open_poll()
            self.assertIs(w.space.results, original)
            self.assertEqual((w._file, w._folder), (self.a.name, self.a.parent))
            self.assertEqual(w.results.search.text(), "printer")
            w.compare()
            self.assertIs(w.space.results, original)
            self.assertIs(w.space.addresses, self.imports)
            decide.assert_called_once()
        self.assertFalse(self.logins)

    def test_unreadable_or_declined_open_skips_the_decision(self):
        w = self.window
        with patch.object(dialogs.AddressReview, "run", return_value=False) as decide:
            w.space.at_risk = True
            self.ask.return_value = False
            w.open_poll()
            self.b.write_text("not a saved poll")
            w.open_poll()
            self.tell.assert_called_once()
            decide.assert_not_called()
        self.assertIs(w.space.addresses, self.imports)
        self.assertEqual(w._file, self.a.name)

    def test_default_return_clears_escape_cancels_and_reuse_is_explicit(self):
        self.addCleanup(theme.apply, theme.MIDNIGHT)
        self.imports.source_paths = [self.folder / "first.xlsx", self.folder / "second.csv"]
        self.window.resize(1000, 560)
        for mode in (theme.DAYLIGHT, theme.MIDNIGHT):
            theme.apply(mode)
            for key, expected in ((Qt.Key_Return, False), (Qt.Key_Escape, None), (None, True)):
                form = dialogs.AddressReview(self.window, self.imports, "Open this saved poll?")
                self.assertIn("1 address from 2 files", text_of(form))
                self.assertNotIn(str(self.folder), " ".join(text_of(form)))
                layout = []

                def choose():
                    qt.processEvents()
                    layout.append(self.window.rect().contains(form.panel.geometry()))
                    if key is None:
                        form.reuse_button.click()
                    else:
                        QTest.keyClick(form, key)

                # Bound the nested event loop even if a keyboard shortcut stops working.
                timeout = QTimer(form, singleShot=True)
                timeout.timeout.connect(lambda: form.close_with("timeout"))
                timeout.start(3000)
                QTimer.singleShot(0, choose)
                self.assertIs(form.run(form.accept_button), expected)
                self.assertEqual(layout, [True])


class PollAddressTests(WindowCase):
    def setUp(self):
        super().setUp()
        self.network = {"192.0.2.1": MadeUpSwitch("A"), "192.0.2.2": ConnectionError("Refused")}
        self.start_poll(*self.network)
        self.finish_poll()
        self.imports = imported()
        self.window._add_addresses(self.imports, [])

    def test_fresh_poll_prompts_even_for_the_same_targets(self):
        w = self.window
        old = w.space.results
        with patch.object(dialogs.AddressReview, "run", side_effect=[None, True, False]) as decide:
            w.poll()
            self.assertIs(w.space.results, old)
            self.assertIs(w._stack.currentWidget(), w.results)
            self.assertEqual(len(self.logins), 2)
            self.assertIs(w.space.addresses, self.imports)
            w.poll()
            self.finish_poll()
            self.assertIs(w.space.addresses, self.imports)
            w.poll()
            self.finish_poll()
            self.assertEqual(decide.call_count, 3)
        self.assertIsNone(w.space.addresses)
        self.assertNotIn(SITE_A[1], str(rows(w.results.table)))

    def test_retry_unchanged_keeps_imports_but_changed_host_requires_a_decision(self):
        w = self.window
        with patch.object(dialogs.AddressReview, "run", side_effect=[None, False]) as decide:
            w.retry()
            self.finish_poll()
            decide.assert_not_called()
            self.assertIs(w.space.addresses, self.imports)
            failed = w.space.switches[1]
            failed.host = "198.51.100.2"
            self.network[failed.host] = MadeUpSwitch("B")
            w.retry()
            self.assertEqual(len(self.logins), 3)
            self.assertIs(w.space.addresses, self.imports)
            w.retry()
            self.assertIsNone(w.space.addresses)
            self.assertNotIn(SITE_A[1], str(rows(w.results.table)))
            self.finish_poll()
        self.assertEqual(len(w.space.results), 2)
        self.assertIsNone(w.space.addresses)

    def test_cancelled_av_scope_and_address_review_do_not_start_jobs(self):
        w = self.window
        w.switches.table.select(w.space.switches[0])
        with patch.object(AvScope, "run", side_effect=[None, (("20",), ())]), patch.object(
                dialogs.AddressReview, "run", return_value=None) as decide:
            w.poll(av=True)
            decide.assert_not_called()
            w.poll(av=True)
            decide.assert_called_once()
        self.assertIs(w.space.addresses, self.imports)
        self.assertEqual(len(self.logins), 2)
