import errno
import socket
import tempfile
import threading
import unittest
import warnings
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import paramiko
from netmiko.base_connection import BaseConnection
from netmiko.exceptions import ReadException, ReadTimeout
from paramiko.ssh_exception import (
    AuthenticationException, ChannelException, IncompatiblePeer, NoValidConnectionsError, SSHException,
)

from pint_live.core.host_keys import HostKeyError, HostKeyPolicy, save_approved
from pint_live.core.polling import run_poll
from pint_live.core.session import Credentials, SessionError, SwitchTarget, open_session
from pint_live.models import UnpolledSwitch
from pint_live.vendors import REGISTRY


class _IsolatedSession(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("pint_live.update_settings._path", return_value=folder / "updates.json"))
        self.file = folder / "known_hosts"


class SessionPortTests(_IsolatedSession):
    def _offline_session(self, target, device_type):
        with patch("pint_live.core.session.open_with_enable") as start:
            connection = open_session(target, device_type=device_type)
        self.addCleanup(connection.disconnect)
        start.assert_called_once_with(connection, device_type, target.credentials.enable_password)
        return connection

    def test_pinned_netmiko_has_the_deferred_connection_hook(self):
        self.assertTrue(callable(BaseConnection._open))
        constraints = Path(__file__).resolve().parents[1] / "scripts" / "build-constraints.txt"
        self.assertIn("netmiko==4.8.0", constraints.read_text().splitlines())

    def test_each_vendor_uses_default_port_for_selected_protocol(self):
        target = SwitchTarget("192.0.2.1", Credentials("user", "password"))
        for vendor, config in REGISTRY.items():
            for protocol, expected_port in (("ssh", 22), ("telnet", 23)):
                with self.subTest(vendor=vendor, protocol=protocol):
                    connection = self._offline_session(
                        target, config[f"device_type_{protocol}"],
                    )
                    self.assertEqual(connection.port, expected_port)
                    self.assertEqual(connection.protocol, protocol)

    def test_explicit_port_is_preserved_for_both_protocols(self):
        target = SwitchTarget("192.0.2.1", Credentials("user", "password"), port=2223)
        for protocol in ("ssh", "telnet"):
            with self.subTest(protocol=protocol):
                connection = self._offline_session(
                    target, REGISTRY["Ruckus"][f"device_type_{protocol}"],
                )
                self.assertEqual(connection.port, 2223)

    def test_read_timeout_while_connecting_stays_retryable(self):
        target = SwitchTarget("192.0.2.1", Credentials("user", "password"))
        for raised, expected in [
            (ReadTimeout("prompt not found"), ReadTimeout),
            (RuntimeError("no matching key exchange"), SessionError),
        ]:
            with self.subTest(raised=raised), patch(
                "pint_live.core.session.ConnectHandler", side_effect=raised,
            ), self.assertRaises(expected):
                open_session(target)


class ConnectionFailureTests(_IsolatedSession):
    """Netmiko reports nearly all of these as a timeout, except a refused login."""

    def _message(self, cause, protocol="ssh"):
        # Fail inside the installed Netmiko, so its own error wraps the cause.
        opener = {
            "ssh": "paramiko.SSHClient.connect",
            "telnet": "netmiko.base_connection.telnetlib.Telnet",
        }[protocol]
        target = SwitchTarget("192.0.2.1", Credentials("user", "password"))
        with patch(opener, side_effect=cause), self.assertRaises(SessionError) as caught:
            open_session(target, REGISTRY["Ruckus"][f"device_type_{protocol}"])
        return str(caught.exception)

    def test_the_actual_cause_is_reported(self):
        refused = ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
        no_route = OSError(errno.EHOSTUNREACH, "No route to host")
        closed = "The switch closed the connection before login. Are all its sessions in use?"
        for cause, expected in [
            (TimeoutError("timed out"), "The connection timed out. Is the switch reachable?"),
            (socket.gaierror(socket.EAI_NONAME, "Name not known"),
             "The name could not be found. Check it, or use the switch's IP address."),
            (NoValidConnectionsError({("2001:db8::1", 22): no_route, ("192.0.2.1", 22): refused}),
             "The connection was refused. Is SSH enabled on the switch?"),
            (NoValidConnectionsError({("192.0.2.1", 22): no_route}),
             "Could not connect: No route to host"),
            (IncompatiblePeer("Incompatible ssh peer (no acceptable kex algorithm)"),
             "The switch and client could not agree on SSH algorithms."),
            (SSHException("Error reading SSH protocol banner"), closed),
            (SSHException("Negotiation failed."), closed),
            (ConnectionResetError(errno.ECONNRESET, "Connection reset by peer"), closed),
            (EOFError(), closed),
            (SSHException("No existing session"),
             "The switch answered but did not finish setting up SSH. It may be busy."),
            (AuthenticationException("Authentication failed."),
             "The login was refused. Check the username and password."),
        ]:
            with self.subTest(cause=repr(cause)):
                self.assertEqual(self._message(cause), expected)

    def test_a_session_dropped_after_login_does_not_blame_the_address(self):
        dropped = "The switch closed the session after login. Are all its sessions in use?"
        for cause in (SSHException("SSH session not active"), ChannelException(4, "Resource shortage")):
            with self.subTest(cause=repr(cause)), patch("paramiko.SSHClient.connect"), \
                    patch("paramiko.SSHClient.invoke_shell", side_effect=cause):
                with self.assertRaises(SessionError) as caught:
                    open_session(SwitchTarget("192.0.2.1", Credentials("user", "password")))
                self.assertEqual(str(caught.exception), dropped)
        for driver in ("ruckus_fastiron", "ruckus_fastiron_telnet"):
            for cause in (ReadException("Channel stream closed by remote device."), OSError("Socket is closed")):
                with self.subTest(driver=driver, cause=repr(cause)), patch.object(
                        BaseConnection, "establish_connection"), patch.object(
                        BaseConnection, "_try_session_preparation", side_effect=cause):
                    with self.assertRaises(SessionError) as caught:
                        open_session(SwitchTarget("192.0.2.1", Credentials("user", "password")), driver)
                    self.assertEqual(str(caught.exception), dropped)
        self.assertEqual(UnpolledSwitch("192.0.2.1", dropped).reason, dropped)

    def test_telnet_failures_name_telnet(self):
        refused = ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
        self.assertEqual(
            self._message(refused, "telnet"),
            "The connection was refused. Is Telnet enabled on the switch?",
        )


class _Switch(paramiko.ServerInterface):
    """Accepts any login and opens a silent shell."""

    def __init__(self, logins):
        self.logins = logins

    def check_auth_password(self, username, password):
        self.logins.append((username, password))
        return paramiko.AUTH_SUCCESSFUL

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED

    def check_channel_pty_request(self, *args):
        return True

    def check_channel_shell_request(self, channel):
        return True


class OlderSwitchTests(_IsolatedSession):
    """Exercise the installed Netmiko and Paramiko against loopback only."""

    @classmethod
    def setUpClass(cls):
        cls.rsa = paramiko.RSAKey.generate(2048)

    def setUp(self):
        super().setUp()
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.listener.settimeout(5)
        self.addCleanup(self.listener.close)
        self.target = SwitchTarget(
            "127.0.0.1", Credentials("user", "login-only", "enable-only"), port=self.listener.getsockname()[1],
        )
        self.logins = []

    def _offer(self, *keys, key_type=None, key_exchange=None, attempts=1):
        def serve():
            for _ in range(attempts):
                client, _ = self.listener.accept()
                transport = paramiko.Transport(client)
                self.addCleanup(transport.close)
                for key in keys:
                    transport.add_server_key(key)
                options = transport.get_security_options()
                if key_exchange:
                    options.kex = [key_exchange]
                if key_type:
                    options.key_types = [key_type]
                try:
                    transport.start_server(server=_Switch(self.logins))
                except (SSHException, EOFError):
                    transport.close()  # e.g. replacement has only another key type

        threading.Thread(target=serve, daemon=True).start()

    def _connect(self):
        connection = open_session(self.target, device_type="terminal_server")
        self.addCleanup(connection.disconnect)
        return connection

    def _blocked(self, *keys, attempts=1):
        before = list(self.logins)
        self._offer(*keys, attempts=attempts)
        with self.assertRaises(HostKeyError) as raised:
            self._connect()
        self.assertEqual(self.logins, before)
        review = raised.exception.review
        self.assertIsNotNone(review)
        return review

    def _trust(self, host_key):
        policy = HostKeyPolicy(self.target.host, self.target.port)
        with self.assertRaises(HostKeyError) as caught:
            policy.missing_host_key(None, policy.address, host_key)
        save_approved([caught.exception.review])

    def test_password_waits_for_approval_and_changed_keys_need_separate_approval(self):
        first = self._blocked(self.rsa)
        self.assertIsNone(first.previous)
        self.assertFalse(self.file.exists())
        self.assertEqual(first.key.fingerprint, self.rsa.fingerprint)
        save_approved([first])
        self._offer(self.rsa)
        self.assertTrue(self._connect().is_alive())
        self.assertEqual(self.logins, [("user", "login-only")])

        new = paramiko.RSAKey.generate(2048)
        changed = self._blocked(new)
        self.assertEqual(changed.previous.fingerprint, first.key.fingerprint)
        self.assertEqual(changed.key.fingerprint, new.fingerprint)
        self.assertIn(self.rsa.get_base64(), self.file.read_text())
        save_approved([changed])
        self.assertNotIn(self.rsa.get_base64(), self.file.read_text())
        self._offer(new)
        self.assertTrue(self._connect().is_alive())
        self.assertEqual(self.logins, [("user", "login-only")] * 2)

    def test_saved_rsa_keeps_sha2_even_if_switch_also_offers_ecdsa(self):
        self._trust(self.rsa)
        self._offer(self.rsa, paramiko.ECDSAKey.generate())
        transport = self._connect().remote_conn_pre.get_transport()
        self.assertIn(transport.host_key_type, ("rsa-sha2-512", "rsa-sha2-256"))
        self.assertEqual(self.logins, [("user", "login-only")])

    def test_switch_with_only_a_different_key_type_is_still_a_replacement(self):
        self._trust(self.rsa)
        new = paramiko.ECDSAKey.generate()
        # Both peers report the intentionally incompatible first negotiation.
        with self.assertLogs("paramiko.transport", level="ERROR"):
            review = self._blocked(new, attempts=2)
        self.assertEqual((review.previous, review.key), (self.rsa, new))
        self.assertEqual(self.logins, [])

    def test_av_timeout_reconnect_checks_the_key_before_sending_another_login(self):
        self._trust(self.rsa)
        new = paramiko.RSAKey.generate(2048)
        self._offer(self.rsa)
        def collect(*_):
            self._offer(new)
            raise ReadTimeout("lost prompt")

        job = dict(host=self.target.host, credentials=self.target.credentials, device_type="terminal_server",
                   port=self.target.port, row_id="one", av=True, collector=SimpleNamespace(collect=collect))
        reviews = {}
        _, errors, _, _ = run_poll([job], threading.Event(), 1, open_session, Mock(), Mock(),
                                   on_key=reviews.__setitem__)
        self.assertEqual(self.logins, [("user", "login-only")])
        self.assertIn("SSH host key changed", errors[0][1])
        self.assertEqual(reviews["one"].key, new)

    def test_switches_with_only_older_algorithms_can_log_in(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")     # DSA is deprecated in cryptography
            dsa = paramiko.DSSKey.generate(1024)
            self._trust(self.rsa)
            for host_key, key_type, key_exchange in [
                (self.rsa, "ssh-rsa", "diffie-hellman-group14-sha1"),
                (self.rsa, "ssh-rsa", "diffie-hellman-group1-sha1"),
                (dsa, "ssh-dss", "diffie-hellman-group1-sha1"),
            ]:
                with self.subTest(key_type=key_type, key_exchange=key_exchange):
                    if host_key is dsa:
                        self._trust(dsa)
                    self._offer(host_key, key_type=key_type, key_exchange=key_exchange)
                    self.assertTrue(self._connect().is_alive())
                    self.assertEqual(self.logins[-1], ("user", "login-only"))


class HostKeyFileTests(_IsolatedSession):
    def setUp(self):
        super().setUp()
        self.key = paramiko.ECDSAKey.generate()

    def _review(self, host, port=22, key=None):
        policy = HostKeyPolicy(host, port)
        with self.assertRaises(HostKeyError) as caught:
            policy.missing_host_key(None, policy.address, key or self.key)
        return caught.exception.review

    def test_lowercase_names_and_independent_ports_in_openssh_format(self):
        other = paramiko.ECDSAKey.generate()
        save_approved([self._review("CORE"), self._review("core", 2222, other), self._review("2001:DB8::1", 2222)])
        HostKeyPolicy("core", 22).missing_host_key(None, "CoRe", self.key)
        HostKeyPolicy("CORE", 2222).missing_host_key(None, "[CORE]:2222", other)
        loaded = paramiko.HostKeys(str(self.file))
        self.assertEqual(set(loaded.keys()), {"core", "[core]:2222", "[2001:db8::1]:2222"})
        self.assertTrue(loaded.check("core", self.key))
        self.assertTrue(loaded.check("[core]:2222", other))
        self.assertIsNone(self._review("core", 2223).previous)

    def test_replacement_preserves_aliases_comments_and_other_ports(self):
        record = f"{self.key.get_name()} {self.key.get_base64()}"
        self.file.write_text(f"# lab\ncore,alias {record} comment\n[core]:2222 {record}\n")
        new = paramiko.ECDSAKey.generate()
        save_approved([self._review("CORE", key=new)])
        self.assertIn(f"# lab\nalias {record} comment\n[core]:2222 {record}", self.file.read_text())
        self.assertEqual(HostKeyPolicy("core", 22).previous, new)
        self.assertEqual(HostKeyPolicy("core", 2222).previous, self.key)

    def test_invalid_or_unreadable_file_blocks_ssh_before_connecting(self):
        target = SwitchTarget("core", Credentials("user", "password"))
        for data in (b"core", b"core ssh-rsa not-base64", b"\xff", b"core invalid AAAA"):
            self.file.write_bytes(data)
            with patch("pint_live.core.session.ConnectHandler") as driver, self.assertRaisesRegex(
                HostKeyError, "Could not read",
            ):
                open_session(target)
            driver.assert_not_called()
            self.assertEqual(self.file.read_bytes(), data)
        with patch.object(Path, "read_bytes", side_effect=PermissionError), self.assertRaises(HostKeyError):
            open_session(target)
        with patch("pint_live.core.session.open_with_enable"):
            open_session(target, "cisco_ios_telnet").disconnect()

    def test_failed_save_and_stale_approval_leave_no_trust_or_temporary_file(self):
        save_approved([self._review("existing")])
        previous = self.file.read_bytes()
        new = self._review("new")
        with patch.object(Path, "replace", side_effect=OSError), self.assertRaisesRegex(HostKeyError, "save"):
            save_approved([new])
        self.assertEqual(self.file.read_bytes(), previous)
        self.assertEqual(list(self.file.parent.iterdir()), [self.file])
        self.file.write_bytes(previous + b"# edited\n")
        with self.assertRaisesRegex(HostKeyError, "changed during"):
            save_approved([new])
        self.assertIsNone(HostKeyPolicy("new", 22).previous)


if __name__ == "__main__":
    unittest.main()
