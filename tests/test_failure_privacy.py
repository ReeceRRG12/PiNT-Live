"""Synthetic driver errors must not become retained switch diagnostics."""

import errno
import json
import threading
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from netmiko.exceptions import NetmikoAuthenticationException, NetmikoTimeoutException, ReadTimeout
from openpyxl import load_workbook
from paramiko.ssh_exception import IncompatiblePeer, SSHException

from pint_live import poll_errors as reasons
from pint_live.arp import ArpEntry, ArpTable
from pint_live.core.enable import EnableError
from pint_live.core.host_keys import HostKeyError
from pint_live.core.polling import Stage, run_poll
from pint_live.core.session import Credentials, SessionError, _failure_message
from pint_live.models import Poll, UnpolledSwitch
from pint_live.saved_poll import load_poll, save_poll
from pint_live.ui import app, theme
from tests.qt import MadeUpSwitch, WindowCase, parsed, wait_until

MARKER = "SYNTHETIC-DRIVER-DETAIL"
HOST = "192.0.2.1"


class FailureTests(unittest.TestCase):
    def poll(self, connect, *, av=False, collect=None, result=None):
        stages, reviews = [], {}
        job = dict(host=HOST, credentials=Credentials("operator", " login-test ", " enable-test "),
                   device_type="cisco_ios", vendor="Cisco IOS", collector=Mock(), parser=Mock(), av=av)
        job["collector"].collect.side_effect = collect
        job["parser"].parse.return_value = result or parsed()
        results, errors, stopped, outcomes = run_poll(
            [job], threading.Event(), 1, connect, lambda *s: stages.append(s), Mock(), reviews.__setitem__,
        )
        self.assertFalse(stopped)
        self.assertNotIn(MARKER, repr((stages, results, errors, outcomes)))
        if errors:
            self.assertEqual(errors, [(HOST, outcomes[0][1])])
            self.assertEqual(stages[-1], (0, Stage.FAILED, errors[0][1]))
        return outcomes[0], reviews

    def test_first_line_nested_details_and_both_passwords_are_private(self):
        class Unprintable(Exception):
            def __str__(self):
                raise AssertionError("An unknown exception was rendered")

        for exc, expected in [
            (RuntimeError(f"\n{MARKER}\nmore"), reasons.POLL_FAILED),
            (Unprintable(MARKER), reasons.POLL_FAILED),
            (RuntimeError(), reasons.POLL_FAILED),
            (ConnectionError(f"Connection refused\n{MARKER}"), reasons.POLL_FAILED),
            (SessionError(f"{reasons.LOGIN_REFUSED} {MARKER}"), reasons.POLL_FAILED),
            (EnableError(MARKER), reasons.ENABLE_FAILED),
            (NetmikoAuthenticationException(MARKER), reasons.LOGIN_REFUSED),
            (TimeoutError(MARKER), reasons.CONNECT_TIMEOUT),
            (RuntimeError("login-test"), reasons.POLL_FAILED),
            (RuntimeError("enable-test"), reasons.POLL_FAILED),
        ]:
            with self.subTest(kind=type(exc).__name__):
                outcome, _ = self.poll(Mock(side_effect=exc))
                self.assertEqual(outcome, (None, expected))

    def test_ssh_review_is_separate_from_failure_text_even_for_av(self):
        review = object()
        for av in (False, True):
            for text, expected in [(MARKER, reasons.KEY_FAILED), (reasons.KEY_CHANGED, reasons.KEY_CHANGED)]:
                outcome, reviews = self.poll(Mock(side_effect=HostKeyError(text, review)), av=av)
                self.assertEqual(outcome, (None, expected))
                self.assertIs(reviews[0], review)
        outcome, _ = self.poll(Mock(side_effect=SessionError(reasons.LOGIN_REFUSED)), av=True)
        self.assertEqual(outcome, (None, reasons.AV_FAILED))

    def test_distinguish_read_from_login_and_only_retry_driver_read_timeout(self):
        for error, attempts in [(TimeoutError(MARKER), 1), (ReadTimeout(MARKER), 2)]:
            connect = Mock()
            outcome, _ = self.poll(connect, collect=error)
            self.assertEqual(outcome, (None, reasons.READ_TIMEOUT))
            self.assertEqual(connect.call_count, attempts)
            self.assertEqual(connect.return_value.disconnect.call_count, attempts)

    def test_connection_classification_never_copies_strerror_or_wrapped_text(self):
        for cause, reason in [
            (OSError(errno.EIO, MARKER), reasons.CONNECT_FAILED),
            (OSError(errno.EHOSTUNREACH, MARKER), reasons.NO_ROUTE),
            (IncompatiblePeer(MARKER), reasons.INCOMPATIBLE),
            (SSHException(f"Error reading SSH protocol banner {MARKER}"), reasons.CLOSED),
            (RuntimeError(MARKER), reasons.CONNECT_FAILED),
        ]:
            wrapped = NetmikoTimeoutException(MARKER)
            wrapped.__context__ = cause
            self.assertEqual(_failure_message("cisco_ios", wrapped), reason)
            self.assertEqual(UnpolledSwitch(HOST, reason).reason, reason)

    def test_enable_warning_without_ports_never_becomes_a_free_text_failure(self):
        for warning, expected in [(MARKER, reasons.ENABLE_WARNING), (reasons.NEEDS_ENABLE, reasons.NEEDS_ENABLE),
                                  ("", reasons.NO_INTERFACES)]:
            connect = Mock(return_value=Mock(enable_warning=warning))
            outcome, _ = self.poll(connect, result=parsed(ports=()))
            self.assertEqual(outcome, (None, expected))


class RetainedDiagnosticsTests(WindowCase):
    def test_partial_poll_and_warning_through_results_json_and_excel(self):
        switch = MadeUpSwitch("SW-01")
        switch.enable_warning = MARKER
        self.network = {HOST: switch, "192.0.2.2": RuntimeError(f"{MARKER}\nlogin-test")}
        self.start_poll(*self.network)
        self.finish_poll()
        w = self.window
        self.assertIn(reasons.POLL_FAILED, w.results.banner.text.text())
        self.assertIn(reasons.ENABLE_WARNING, w.results.table.groups[0].warning)
        self.assertNotIn(MARKER, repr(w.space.poll))
        path = self.folder / "poll.json"
        self.choose_file(path)
        w.save_poll()
        self.assertNotIn(MARKER, path.read_text())
        self.assertEqual(load_poll(path).unpolled[0].reason, reasons.POLL_FAILED)
        book = self.folder / "report.xlsx"
        self.choose_file(book)
        w._export_action.trigger()
        wait_until(lambda: not w.exporting)
        with ZipFile(book) as archive:
            for name in archive.namelist():
                self.assertNotIn(MARKER.encode(), archive.read(name))
        workbook = load_workbook(book)
        self.addCleanup(workbook.close)
        self.assertIn(reasons.ENABLE_WARNING, workbook["Summary"]["L2"].value)

    def test_v1_legacy_failure_is_filtered_on_load_and_again_on_save(self):
        source = self.folder / "old.json"
        save_poll(Poll([parsed(warnings=["show version was refused"])], app_version="2.1.2"), source)
        doc = json.loads(source.read_text())
        doc["unpolled"] = [{"host": "192.0.2.2", "reason": reasons.NEEDS_ENABLE + "\n" + MARKER},
                           {"host": "192.0.2.3", "reason": reasons.LOGIN_REFUSED}]
        original = json.dumps(doc).encode()
        source.write_bytes(original)
        self.choose_file(source)
        self.window.open_poll()
        poll = self.window.space.poll
        self.assertEqual([s.reason for s in poll.unpolled], [reasons.POLL_FAILED, reasons.LOGIN_REFUSED])
        self.assertNotIn(MARKER, self.window.results.banner.text.text())
        poll.unpolled[0].reason = MARKER
        copy = save_poll(poll, self.folder / "copy.json")
        self.assertEqual(source.read_bytes(), original)
        self.assertNotIn(MARKER, copy.read_text())
        self.assertEqual(json.loads(copy.read_text())["format_version"], 1)
        reopened = load_poll(copy)
        self.assertEqual(reopened.app_version, "2.1.2")
        self.assertEqual(reopened.switches[0].warnings, ["show version was refused"])
        self.assertEqual(reopened.unpolled[0].reason, reasons.POLL_FAILED)

    def test_excel_scope_matches_hidden_rows_and_address_imports_in_both_themes(self):
        self.addCleanup(theme.apply, theme.MIDNIGHT)
        mac = "0011.2233.4455"
        self.polled(parsed(macs=[(mac, "1/1/1")], raw_outputs={"show version": MARKER}))
        w = self.window
        w._add_addresses(ArpTable(entries=[ArpEntry("192.0.2.51", mac, "test-printer")]), [])
        w.results.filter._buttons["down"].click()
        self.assertFalse(w.results.table.groups)
        button = w.results.export_button
        ordinary = button._menu.actions()[0]
        for mode, action in ((theme.DAYLIGHT, ordinary), (theme.MIDNIGHT, w._export_action)):
            theme.apply(mode)
            self.assertIn("all rows", action.text())
            for text in (button.toolTip(), button.accessibleDescription(), action.toolTip()):
                for phrase in ("hidden by filters", "ARP", "DHCP", "unencrypted"):
                    self.assertIn(phrase, text)
            book = self.folder / f"{mode}.xlsx"
            self.choose_file(book)
            action.trigger()
            wait_until(lambda: not w.exporting)
            self.assertIn("all rows to Excel with ARP/DHCP matches", self.files.call_args.args[1])
            with ZipFile(book) as archive:
                data = b"".join(archive.read(name) for name in archive.namelist())
            for value in (b"192.0.2.51", b"test-printer"):
                self.assertIn(value, data)
            self.assertNotIn(MARKER.encode(), data)
        self.ask.assert_not_called()
        self.ask.return_value = False
        w.export(True)
        self.assertIn("password hashes", self.ask.call_args.args[2])
        self.assertIn("hidden by filters", self.ask.call_args.args[2])
        w.space.av_vlans = ["20"]
        w.export(True)
        self.ask.assert_called_once()
        self.assertIsNone(w.exporting)

    def test_poll_coordinator_does_not_render_driver_details(self):
        with patch.object(app, "run_poll", side_effect=RuntimeError(MARKER)):
            self.start_poll(HOST)
            self.finish_poll()
        self.assertEqual(self.window.space.unpolled[0].reason, reasons.POLL_FAILED)
