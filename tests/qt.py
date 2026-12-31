"""Qt without a display, and a window with nothing real behind it, for the interface tests."""

import os
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":     # without a display, Qt does not look for the fonts Windows has
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ["WINDIR"], "Fonts"))

import shiboken6
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QLabel

from pint_live import update_settings
from pint_live.models import InterfaceEntry, MacEntry, ParsedSwitchData
from pint_live.ui import app, theme

POLLED = datetime(2026, 12, 24, 9, 14)

qt = QApplication([])
theme.prepare(qt)
theme.apply(theme.MIDNIGHT)


def wait_until(ready, seconds=10):
    """Let the window get on with things until something is true."""
    late = time.monotonic() + seconds
    while not ready():
        if time.monotonic() > late:
            raise AssertionError("It never happened")
        qt.processEvents(QEventLoop.AllEvents, 20)
        time.sleep(0.002)


def while_open(sheet, act):
    """Run a dialog, do something once it is up, and return what it was closed with."""
    failed = []

    def acting():
        try:
            act()
        except BaseException as error:
            # Qt would print this and leave the dialog open, so the tests would never end.
            failed.append(error)
            sheet.close_with(None)

    QTimer.singleShot(0, acting)
    result = sheet.run()
    if failed:
        raise failed[0]
    return result


def rows(table):
    """What a table says, as a list for each row. A heading has only its first column."""
    model = table.model()
    columns = [column for column in range(model.columnCount()) if not table.isColumnHidden(column)]
    return [[model.index(row, column).data() for column in columns] for row in range(model.rowCount())]


def right_click(table, row, column, choice):
    """Pick something from a cell's menu, and return what is then on the clipboard."""
    table.clearSelection()      # what is picked can leave less room for columns
    table._context_menu(table.visualRect(table.model().index(row, column)).center())
    choices = QApplication.activePopupWidget()
    next(action for action in choices.actions() if action.text() == choice).trigger()
    choices.close()
    return QApplication.clipboard().text()


def text_of(widget):
    """Every label's text in a widget, in the order they were added."""
    return [label.text() for label in widget.findChildren(QLabel) if label.text()]


def parsed(host="192.0.2.1", hostname="SW-01", ports=("1/1/1",), macs=(), link="Up", **changes):
    """A switch as a poll returns it. ``macs`` pairs each MAC with its port."""
    changes.setdefault("polled_at", POLLED)
    return ParsedSwitchData(
        host=host, hostname=hostname,
        interfaces=[InterfaceEntry(port, link, "Forward", "Full", "1G", "No", "1") for port in ports],
        mac_table=[MacEntry(mac, port, "1", "Dynamic") for mac, port in macs], **changes,
    )


class MadeUpSwitch:
    """Answers commands like a small Cisco switch. ``hold`` keeps it waiting until it is set."""

    def __init__(self, name, hold: threading.Event | None = None, refuse=""):
        self.hold = hold
        self.replies = {
            "show version": f"Cisco IOS Software, Version 15.2(7)E4\n{name} uptime is 2 weeks\n",
            "show interfaces status": (
                "Port      Name               Status       Vlan       Duplex  Speed Type\n"
                "Gi1/0/1   UPLINK             connected    trunk        full   1000 10/100/1000BaseTX\n"
                "Gi1/0/2                      notconnect   20           auto   auto 10/100/1000BaseTX\n"
            ),
            "show mac address-table": "   20    aabb.cc11.2233    DYNAMIC     Gi1/0/1\n",
            "show privilege": "Current privilege level is 15",
            "show vlan brief": "20   VOICE                            active    Gi1/0/2\n",
            "show running-config": "hostname X\ninterface GigabitEthernet1/0/1\n switchport mode trunk\nend\n",
        }
        if refuse:
            self.replies[refuse] = "% Invalid input detected at '^' marker."

    def send_command(self, command, read_timeout):
        if self.hold is not None and not self.hold.wait(10):
            raise TimeoutError("Nothing let this switch go on")
        return self.replies[command]

    def disconnect(self):
        pass


class WindowCase(unittest.TestCase):
    """A window for each test, with its own preferences, made-up switches and no dialogs to answer.

    ``network`` gives the switch or the error that each address answers with.
    """

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(update_settings, "_path", return_value=self.folder / "updates.json"))
        self.files = self.enterContext(patch.object(app, "QFileDialog"))
        self.ask = self.enterContext(patch.object(app.dialogs, "ask", return_value=True))
        self.tell = self.enterContext(patch.object(app.dialogs, "tell"))
        self.network = {}
        self.logins = []        # (address, username, password, device type) for each connection
        self.enterContext(patch.object(app, "open_session", self._connect))
        self.window = app.MainWindow()
        self.addCleanup(self._close, self.window)
        self.window.show()

    @staticmethod
    def _close(window):
        if shiboken6.isValid(window):
            window._sure = True         # or it might ask first
            window.close()
            shiboken6.delete(window)

    def _connect(self, target, device_type):
        login = target.credentials
        self.logins.append((target.host, login.username, login.password, device_type))
        answer = self.network[target.host]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def choose_file(self, path):
        """The file picked in the next open or save dialog. None cancels it."""
        chosen = str(path) if path else ""
        self.files.getOpenFileName.return_value = (chosen, "")
        self.files.getOpenFileNames.return_value = ([chosen] if path else [], "")
        self.files.return_value.exec.return_value = bool(path)
        self.files.return_value.selectedFiles.return_value = [chosen]

    def start_poll(self, *hosts):
        """List these switches with a login and press Poll."""
        page = self.window.switches
        page.username.setText("admin")
        page.password.setText("secret")
        self.window.space.add(" ".join(hosts), "Cisco IOS")
        page.refresh()
        page.poll_button.click()

    def finish_poll(self):
        wait_until(lambda: not self.window.polling)

    def polled(self, *answers, stopped=False):
        """Pretend to have polled a switch for each answer: a result, why it failed, or None if never reached."""
        space = self.window.space
        space.remove(list(space.switches))
        space.add(" ".join(answer.host if isinstance(answer, ParsedSwitchData) else f"192.0.2.{number}"
                           for number, answer in enumerate(answers, start=1)))
        jobs = space.start()
        self.window._on_polled({
            job["row_id"]: (None, answer) if isinstance(answer, str) else (answer, None)
            for job, answer in zip(jobs, answers) if answer is not None
        }, stopped)
