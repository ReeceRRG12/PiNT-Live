"""Use the installed drivers, with a synthetic channel in place of the network."""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from netmiko.base_connection import BaseConnection
from netmiko.exceptions import ReadTimeout

from pint_live.core.enable import EnableError
from pint_live.core.polling import run_poll
from pint_live.core.session import Credentials, SwitchTarget, open_session
from pint_live.models import InterfaceEntry, ParsedSwitchData
from pint_live.vendors import REGISTRY


class _Switch:
    def __init__(self, *, prompt=">", reject="Password:", challenge="Password:"):
        self.prompt = prompt
        self.reject = reject
        self.challenge = challenge
        self.writes = []
        self.reply = "Copyright\n"
        self.waiting = ""
        self.connections = 0

    def connect(self, connection):
        self.connections += 1
        connection.channel = self
        connection.read_timeout_override = 0.2
        # The Ruckus driver pauses two seconds for the initial welcome message.
        connection.read_channel_timing = lambda **kwargs: connection.read_channel()

    def write_channel(self, text):
        command = text.rstrip("\r\n")
        self.writes.append(command)
        if self.waiting == "username":
            self.waiting = "password"
            self.reply += "Password:"
        elif self.waiting == "password":
            if command == "correct-enable":
                self.prompt = "#"
                self.waiting = ""
                self.reply += "\nLab#"
            else:
                if isinstance(self.reject, Exception):
                    raise self.reject
                self.reply += self.reject
        elif command == "enable":
            if self.challenge.endswith("#"):
                self.prompt = "#"       # No enable password is set.
            else:
                self.waiting = "username" if "Name" in self.challenge else "password"
            self.reply += "enable\n" + self.challenge
        elif command == "logout":
            self.reply += "Do you want to log out?"
        else:
            self.reply += command + "\nLab" + self.prompt

    def read_channel(self):
        reply, self.reply = self.reply, ""
        return reply


def _drivers():
    for vendor in REGISTRY.values():
        yield vendor["device_type_ssh"]
        yield vendor["device_type_telnet"]


class EnableTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch("pint_live.update_settings._path", return_value=Path(directory) / "updates.json"))

    def _open(self, switch, driver, secret):
        target = SwitchTarget("192.0.2.1", Credentials("operator", "login-pass", secret))
        with patch.object(BaseConnection, "establish_connection", autospec=True, side_effect=switch.connect):
            return open_session(target, driver)

    def test_drivers_reach_privileged_prompt_and_answer_manager_username(self):
        for driver in _drivers():
            with self.subTest(driver=driver):
                challenge = "Password:" if driver.startswith("cisco") else "User Name:"
                switch = _Switch(challenge=challenge)
                with self._open(switch, driver, "correct-enable") as connection:
                    self.assertEqual(switch.prompt, "#")
                    self.assertEqual(switch.writes.count("correct-enable"), 1)
                    self.assertEqual(switch.writes.count("operator"), int(challenge == "User Name:"))
                    self.assertNotIn("login-pass", switch.writes)
                    self.assertFalse(hasattr(connection, "enable_warning"))

    def test_privileged_login_never_submits_enable_password(self):
        for driver in _drivers():
            with self.subTest(driver=driver):
                switch = _Switch(prompt="#")
                with self._open(switch, driver, "unused-enable"):
                    self.assertNotIn("enable", switch.writes)
                    self.assertNotIn("unused-enable", switch.writes)

    def test_blank_password_when_the_driver_needs_enable(self):
        for driver in ("hp_procurve", "ruckus_fastiron"):
            with self.subTest(driver=driver):
                with self.assertRaisesRegex(EnableError, r"stopped at >.*enable password.*#"):
                    self._open(_Switch(), driver, "")

    def _poll(self, switch, driver, secret, *, av=False):
        parser = Mock()
        parser.parse.return_value = ParsedSwitchData(
            "192.0.2.1",
            interfaces=[InterfaceEntry("1", "Up", "", "", "", "", "")],
            raw_outputs={"show running-config": "% Authorization failed"},
        )
        job = dict(host="192.0.2.1", credentials=Credentials("operator", "login-pass", secret),
                   device_type=driver, av=av, collector=Mock(), parser=parser)
        with patch.object(BaseConnection, "establish_connection", autospec=True, side_effect=switch.connect):
            return run_poll([job], threading.Event(), 1, open_session, Mock(), Mock())[:2]

    def test_unprivileged_cisco_login_keeps_partial_results_with_an_explanation(self):
        switch = _Switch()
        results, errors = self._poll(switch, "cisco_ios", "")
        self.assertEqual(errors, [])
        self.assertNotIn("enable", switch.writes)
        self.assertIn("show running-config was refused", results[0].warnings)
        self.assertRegex(" ".join(results[0].warnings), r"stopped at >.*enable password.*#")

    def test_repeated_password_prompt_does_not_trigger_a_second_poll(self):
        for driver in ("cisco_ios", "hp_procurve", "ruckus_fastiron"):
            with self.subTest(driver=driver):
                switch = _Switch()
                results, errors = self._poll(switch, driver, "wrong-enable", av=driver == "hp_procurve")
                self.assertEqual(results, [])
                self.assertIn("enable password was refused", errors[0][1])
                self.assertNotIn("wrong-enable", str(errors))
                self.assertEqual(switch.connections, 1)
                self.assertEqual(switch.writes.count("wrong-enable"), 1)
                self.assertEqual(switch.writes[-1], "wrong-enable")

    def test_disconnect_during_enable_is_not_a_pre_login_error_or_a_second_attempt(self):
        for driver in ("cisco_ios", "hp_procurve", "ruckus_fastiron"):
            with self.subTest(driver=driver):
                switch = _Switch(reject=EOFError())
                _, errors = self._poll(switch, driver, "wrong-enable")
                self.assertIn("enable password", errors[0][1])
                self.assertEqual(switch.connections, 1)
                self.assertEqual(switch.writes[-1], "wrong-enable")

    def test_enable_password_keeps_its_trailing_spaces(self):
        for driver in ("cisco_ios", "hp_procurve", "ruckus_fastiron"):
            with self.subTest(driver=driver):
                switch = _Switch(reject="Access denied\nLab>")
                with self.assertRaises(EnableError):
                    self._open(switch, driver, "correct-enable ")
                self.assertEqual(switch.writes.count("correct-enable "), 1)
                self.assertNotIn("correct-enable", switch.writes)

    def test_ruckus_does_not_retry_on_explicit_incorrect_password(self):
        switch = _Switch(reject="Error: Incorrect password\nLab>")
        with self.assertRaisesRegex(EnableError, "enable password was refused"):
            self._open(switch, "ruckus_fastiron", "wrong-enable")
        self.assertEqual(switch.writes.count("enable"), 1)
        self.assertEqual(switch.writes.count("wrong-enable"), 1)

    def test_ruckus_without_an_enable_password_reaches_the_privileged_prompt(self):
        for driver in ("ruckus_fastiron", "ruckus_fastiron_telnet"):
            for secret in ("", "unused-enable"):
                with self.subTest(driver=driver, secret=secret):
                    switch = _Switch(challenge="No password has been assigned yet...\nLab#")
                    with self._open(switch, driver, secret):
                        self.assertEqual(switch.prompt, "#")
                        self.assertEqual(switch.writes.count("enable"), 1)
                        self.assertNotIn("unused-enable", switch.writes)

    def test_no_password_message_does_not_send_the_secret_to_the_shell(self):
        for driver, reply in [
            ("cisco_ios", "% No password set"),
            ("hp_procurve", "% No password set"),
            ("ruckus_fastiron", "No password has been assigned"),
        ]:
            with self.subTest(driver=driver):
                switch = _Switch(challenge=reply + "\nLab>")
                with self.assertRaisesRegex(EnableError, "Could not enter enable mode"):
                    self._open(switch, driver, "unused-enable")
                self.assertNotIn("unused-enable", switch.writes)

    def test_timeout_finding_the_initial_prompt_remains_retryable(self):
        for driver in ("cisco_ios", "hp_procurve", "ruckus_fastiron"):
            with self.subTest(driver=driver), patch.object(
                BaseConnection, "check_enable_mode", side_effect=ReadTimeout("no prompt"),
            ), self.assertRaises(ReadTimeout):
                self._open(_Switch(), driver, "unused-enable")
