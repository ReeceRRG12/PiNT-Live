import errno
import socket
import threading
import unittest
import warnings
from unittest.mock import patch

import paramiko
from netmiko import ConnectHandler
from netmiko.exceptions import ReadTimeout
from paramiko.ssh_exception import (
    AuthenticationException, IncompatiblePeer, NoValidConnectionsError, SSHException,
)

from pint_live.core.session import Credentials, SessionError, SwitchTarget, open_session
from pint_live.vendors import REGISTRY


class SessionPortTests(unittest.TestCase):
    def _offline_session(self, target, device_type):
        # Exercise the installed Netmiko driver without opening a socket.
        with patch(
            "pint_live.core.session.ConnectHandler",
            side_effect=lambda **kwargs: ConnectHandler(auto_connect=False, **kwargs),
        ):
            return open_session(target, device_type=device_type)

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


class ConnectionFailureTests(unittest.TestCase):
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
             "Could not connect: Incompatible ssh peer (no acceptable kex algorithm)"),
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

    def test_telnet_failures_name_telnet(self):
        refused = ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
        self.assertEqual(
            self._message(refused, "telnet"),
            "The connection was refused. Is Telnet enabled on the switch?",
        )


class _Switch(paramiko.ServerInterface):
    """Accepts any login and opens a silent shell."""

    def check_auth_password(self, username, password):
        return paramiko.AUTH_SUCCESSFUL

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED

    def check_channel_pty_request(self, *args):
        return True

    def check_channel_shell_request(self, channel):
        return True


class OlderSwitchTests(unittest.TestCase):
    """Log in to a local server that offers only what older switches do."""

    def _log_in(self, host_key, key_type, key_exchange):
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)

        def serve():
            client, _ = listener.accept()
            transport = paramiko.Transport(client)
            self.addCleanup(transport.close)
            try:
                transport.add_server_key(host_key)
                options = transport.get_security_options()
                options.kex, options.key_types = [key_exchange], [key_type]
                transport.start_server(server=_Switch())
            except Exception:
                client.close()      # fail the login now rather than at its timeout

        threading.Thread(target=serve, daemon=True).start()
        target = SwitchTarget(
            "127.0.0.1", Credentials("user", "password"), port=listener.getsockname()[1],
        )
        return open_session(target, device_type="terminal_server")

    def test_switches_with_only_older_algorithms_can_log_in(self):
        # Paramiko 4 removed DSA host keys, and Paramiko 5 removed SHA-1.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")     # DSA is deprecated in cryptography
            rsa, dsa = paramiko.RSAKey.generate(2048), paramiko.DSSKey.generate(1024)
            for host_key, key_type, key_exchange in [
                (rsa, "ssh-rsa", "diffie-hellman-group14-sha1"),
                (rsa, "ssh-rsa", "diffie-hellman-group1-sha1"),
                (dsa, "ssh-dss", "diffie-hellman-group1-sha1"),
            ]:
                with self.subTest(key_type=key_type, key_exchange=key_exchange):
                    connection = self._log_in(host_key, key_type, key_exchange)
                    self.addCleanup(connection.disconnect)
                    self.assertTrue(connection.is_alive())


if __name__ == "__main__":
    unittest.main()
