import queue
import threading
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from netmiko import ConnectHandler
from netmiko.exceptions import ReadTimeout
from openpyxl import load_workbook

from pint_live.collectors import ruckus
from pint_live.core.polling import PollCancelled
from pint_live.models import InterfaceEntry, ParsedSwitchData
from pint_live.exporters.excel import export
from pint_live.parsers import ruckus as ruckus_parser
from pint_live.ui.app import PintLiveApp


def _parsed(host: str) -> ParsedSwitchData:
    return ParsedSwitchData(
        host=host,
        interfaces=[InterfaceEntry("1/1/1", "Up", "Forward", "Full", "1G", "No", "1")],
    )


def _job(host: str, collector, parser) -> dict:
    return {
        "host": host,
        "vendor": "Ruckus",
        "device_type": "ruckus_fastiron",
        "collector": collector,
        "parser": parser,
        "credentials": SimpleNamespace(username="user", password="pass"),
    }


def _worker_app() -> PintLiveApp:
    app = object.__new__(PintLiveApp)
    app._msg_queue = queue.Queue()
    app._stop_event = threading.Event()
    return app


def _done_message(app: PintLiveApp) -> tuple:
    messages = []
    while not app._msg_queue.empty():
        messages.append(app._msg_queue.get_nowait())
    return next(message for message in messages if message[0] == "done")


class PollWorkerTests(unittest.TestCase):
    def test_read_timeout_retries_with_fresh_connection_and_recovers(self):
        app = _worker_app()
        first_connection = Mock()
        second_connection = Mock()
        collector = Mock()
        collector.collect.side_effect = [ReadTimeout("prompt lost"), object()]
        parser = Mock()
        parser.parse.return_value = _parsed("10.0.0.1")

        with patch(
            "pint_live.ui.app.open_session",
            side_effect=[first_connection, second_connection],
        ) as connect:
            app._poll_worker([_job("10.0.0.1", collector, parser)])

        done = _done_message(app)
        self.assertEqual(len(done[1]), 1)
        self.assertEqual(done[2], [])
        self.assertFalse(done[3])
        self.assertEqual(connect.call_count, 2)
        first_connection.disconnect.assert_called_once()
        second_connection.disconnect.assert_called_once()

    def test_one_switch_failure_does_not_stop_remaining_switches(self):
        app = _worker_app()
        failed_connection = Mock()
        good_connection = Mock()
        failed_collector = Mock()
        failed_collector.collect.side_effect = RuntimeError("VPN dropped")
        good_collector = Mock()
        good_collector.collect.return_value = object()
        parser = Mock()
        parser.parse.return_value = _parsed("10.0.0.2")

        jobs = [
            _job("10.0.0.1", failed_collector, parser),
            _job("10.0.0.2", good_collector, parser),
        ]
        with patch(
            "pint_live.ui.app.open_session",
            side_effect=[failed_connection, good_connection],
        ):
            app._poll_worker(jobs)

        done = _done_message(app)
        self.assertEqual([result.host for result in done[1]], ["10.0.0.2"])
        self.assertEqual(done[2], [("10.0.0.1", "VPN dropped")])
        self.assertFalse(done[3])
        failed_connection.disconnect.assert_called_once()
        good_connection.disconnect.assert_called_once()

    def test_stop_before_next_switch_finishes_cleanly(self):
        app = _worker_app()
        app._stop_event.set()

        with patch("pint_live.ui.app.open_session") as connect:
            app._poll_worker([_job("10.0.0.1", Mock(), Mock())])

        done = _done_message(app)
        self.assertEqual(done[1], [])
        self.assertEqual(done[2], [])
        self.assertTrue(done[3])
        connect.assert_not_called()

    def test_stop_during_last_switch_timeout_preserves_completed_results(self):
        for stop_attempt in (1, 2):
            with self.subTest(stop_attempt=stop_attempt):
                app = _worker_app()
                connections = [Mock() for _ in range(1 + stop_attempt)]
                good_collector = Mock()
                good_collector.collect.return_value = object()
                stopped_collector = Mock()
                attempts = 0

                def timeout(*args):
                    nonlocal attempts
                    attempts += 1
                    if attempts == stop_attempt:
                        app._stop_event.set()
                    raise ReadTimeout("prompt lost")

                stopped_collector.collect.side_effect = timeout
                parser = Mock()
                parser.parse.return_value = _parsed("10.0.0.1")

                with patch("pint_live.ui.app.open_session", side_effect=connections) as connect:
                    app._poll_worker([
                        _job("10.0.0.1", good_collector, parser),
                        _job("10.0.0.2", stopped_collector, parser),
                    ])

                done = _done_message(app)
                self.assertEqual([result.host for result in done[1]], ["10.0.0.1"])
                self.assertEqual(done[2], [])
                self.assertTrue(done[3])
                self.assertEqual(connect.call_count, 1 + stop_attempt)
                for connection in connections:
                    connection.disconnect.assert_called_once()

    def test_stop_during_retry_cleanup_does_not_reconnect(self):
        app = _worker_app()
        connection = Mock()
        connection.disconnect.side_effect = app._stop_event.set
        collector = Mock()
        collector.collect.side_effect = ReadTimeout("prompt lost")

        with patch("pint_live.ui.app.open_session", return_value=connection) as connect:
            app._poll_worker([_job("10.0.0.1", collector, Mock())])

        done = _done_message(app)
        self.assertEqual(done[1], [])
        self.assertEqual(done[2], [])
        self.assertTrue(done[3])
        connect.assert_called_once()
        connection.disconnect.assert_called_once()

    def test_stop_during_last_command_preserves_completed_switch(self):
        app = _worker_app()
        connection = Mock()
        collector = Mock()

        def finish_command(*args):
            app._stop_event.set()
            return object()

        collector.collect.side_effect = finish_command
        parser = Mock()
        parser.parse.return_value = _parsed("10.0.0.1")

        with patch("pint_live.ui.app.open_session", return_value=connection):
            app._poll_worker([_job("10.0.0.1", collector, parser)])

        done = _done_message(app)
        self.assertEqual([result.host for result in done[1]], ["10.0.0.1"])
        self.assertEqual(done[2], [])
        self.assertTrue(done[3])
        connection.disconnect.assert_called_once()

    def test_empty_parser_result_is_reported_and_chain_continues(self):
        app = _worker_app()
        connections = [Mock(), Mock()]
        collector = Mock()
        collector.collect.return_value = object()
        parser = Mock()
        parser.parse.side_effect = [ParsedSwitchData(host="10.0.0.1"), _parsed("10.0.0.2")]

        with patch("pint_live.ui.app.open_session", side_effect=connections):
            app._poll_worker([
                _job("10.0.0.1", collector, parser),
                _job("10.0.0.2", collector, parser),
            ])

        done = _done_message(app)
        self.assertEqual([result.host for result in done[1]], ["10.0.0.2"])
        self.assertIn("No interfaces were recognised", done[2][0][1])


class CollectorCancellationTests(unittest.TestCase):
    def test_collector_honours_stop_between_commands(self):
        connection = Mock()
        with self.assertRaises(PollCancelled):
            ruckus.collect(connection, "10.0.0.1", lambda: True)
        connection.send_command.assert_not_called()


class RuckusCollectionTests(unittest.TestCase):
    PROMPT = "\nSSH@SW-01 - Main Hall#"

    def setUp(self):
        self.enterContext(patch.object(ruckus, "_PAUSE_LIMIT", 0.3))

    def _connection(self, replies):
        """A switch whose replies arrive in pieces, one after each pause."""
        # The installed driver, without a connection, so its own prompt handling is used.
        connection = ConnectHandler(device_type="ruckus_fastiron", host="192.0.2.1", auto_connect=False)
        connection.base_prompt = "SSH@SW-01 - Main Hall"
        pieces = [list(reply) for reply in replies]
        waiting = []

        def send(command, **kwargs):
            waiting[:] = pieces.pop(0)
            return waiting.pop(0)

        connection.send_command_timing = Mock(side_effect=send)
        connection.send_command = Mock()
        connection.read_channel = Mock(side_effect=lambda: waiting.pop(0) if waiting else "")
        return connection

    def _collect(self, replies):
        connection = self._connection(replies)
        return ruckus.collect(connection, "192.0.2.1"), connection

    def test_commands_use_timing_reader(self):
        names = ["version", "interfaces", "macs", "lags", "lldp", "cdp", "config"]
        raw, connection = self._collect([[name + self.PROMPT] for name in names])

        self.assertEqual(
            [raw.version_output, raw.interfaces_output, raw.mac_table_output, raw.lag_output,
             raw.lldp_neighbors_output, raw.cdp_neighbors_output, raw.running_config_output], names,
        )
        connection.send_command.assert_not_called()
        connection.read_channel.assert_not_called()     # nothing to wait for
        for call in connection.send_command_timing.call_args_list:
            self.assertEqual(call.kwargs, {"last_read": 3.0, "read_timeout": 120, "strip_prompt": False})

    def test_output_that_pauses_is_read_to_the_end(self):
        quick = [["ok" + self.PROMPT]]
        raw, _ = self._collect(
            quick * 2 + [["", "", "mac 1\nma", "", "c 2" + self.PROMPT]] + quick * 3
            + [["Current configuration:\n", "vlan 10\n", "end" + self.PROMPT]],
        )
        self.assertEqual(raw.mac_table_output, "mac 1\nmac 2")
        self.assertEqual(raw.lag_output, "ok")
        self.assertEqual(raw.running_config_output, "Current configuration:\nvlan 10\nend")

    def test_prompts_left_over_from_logging_in_do_not_end_the_first_command(self):
        late = self.PROMPT + "skip-page-display" + self.PROMPT + "show version"
        raw, _ = self._collect(
            [[late + "\nCopyright", "", "\nSW: Version 09.0.10h" + self.PROMPT]] + [["ok" + self.PROMPT]] * 6,
        )
        self.assertTrue(raw.version_output.endswith("Copyright\nSW: Version 09.0.10h"))
        self.assertEqual(raw.interfaces_output, "ok")

    def test_message_printed_after_the_prompt_does_not_fail_the_switch(self):
        message = "\nDynamic Log: port 1/1/1 up"
        raw, _ = self._collect(
            [["ok" + self.PROMPT]] + [["ports" + self.PROMPT + message]] + [["ok" + self.PROMPT]] * 5,
        )
        self.assertTrue(raw.interfaces_output.startswith("ports\n"))
        self.assertEqual(raw.running_config_output, "ok")

    def test_switch_that_stops_answering_is_retried_not_kept(self):
        with self.assertRaises(ReadTimeout):
            self._collect([["ok" + self.PROMPT], ["Port    Link"]])

    def test_unrecognised_prompt_leaves_the_timing_in_charge(self):
        raw, connection = self._collect([["version\nother#"], ["ports\nother#"]] + [["ok"]] * 5)
        self.assertEqual(raw.interfaces_output, "ports\nother#")
        self.assertEqual(connection.send_command_timing.call_count, 7)

    def test_stop_is_honoured_while_waiting_for_a_paused_switch(self):
        connection = self._connection([["version", "", "", ""]])
        with self.assertRaises(PollCancelled):
            ruckus.collect(connection, "192.0.2.1", Mock(side_effect=[False, False, True]))
        connection.read_channel.assert_called_once()    # and not until the pause limit


class RuckusParserTests(unittest.TestCase):
    def test_lldp_and_cdp_neighbor_details_include_management_ips(self):
        raw = SimpleNamespace(
            host="10.0.0.1", version_output="", interfaces_output="", mac_table_output="",
            lag_output="", running_config_output="",
            lldp_neighbors_output='''
Local port: 1/1/1
  Neighbor: 80f0.cf1a.e0fb, TTL 92 seconds
  + Chassis ID (MAC address): 80f0.cf1a.e0c8
  + Port ID (MAC address): 80f0.cf1a.e0fb
  + System name         : "AP-LOBBY"
  + Port description    : "25GigabitEthernet1/2/3"
  + System description  : "Ruckus R750"
  + System capabilities : Bridge, WLAN AP
- Management address (IPv4): 10.20.30.40
''',
            cdp_neighbors_output='''
Device ID: ACCESS-SW-02
Local Interface: 1/1/48
Interface: GigabitEthernet1/0/48
IP Address: 10.20.30.2
Platform: cisco C9200L
Capabilities: Switch IGMP
''',
        )

        parsed = ruckus_parser.parse(raw)

        self.assertEqual(len(parsed.neighbors), 2)
        self.assertEqual(parsed.neighbors[0].device_id, "AP-LOBBY")
        self.assertEqual(parsed.neighbors[0].management_ip, "10.20.30.40")
        self.assertEqual(parsed.neighbors[0].remote_port, "25GigabitEthernet1/2/3")
        self.assertEqual(parsed.neighbors[0].platform, "Ruckus R750")
        self.assertEqual(parsed.neighbors[1].local_port, "1/1/48")
        self.assertEqual(parsed.neighbors[1].management_ip, "10.20.30.2")

    def test_lags_include_members_health_and_vlan_assignments(self):
        raw = SimpleNamespace(
            host="10.0.0.1",
            version_output="System Name: CORE-01",
            interfaces_output="",
            mac_table_output="",
            lag_output='''
=== LAG "ACCESS-SW-01" ID 6 (dynamic Deployed) ===
LAG Configuration:
   Ports:         e 1/1/20 to 1/1/21 e 2/1/20 to 2/1/21
   Lag Interface: lg6
   Trunk Type:    hash-based
   LACP Key:      20006
Port       Link    State   Dupl Speed Trunk Tag Pvid Pri MAC Name
1/1/20     Up      Forward Full 25G   6     Yes 1    0   0000.0000.0000
1/1/21     Up      Forward Full 25G   6     Yes 1    0   0000.0000.0000
2/1/20     Down    None    None None  6     Yes 1    0   0000.0000.0000
2/1/21     Down    None    None None  6     Yes 1    0   0000.0000.0000
Port       [Sys P] [Port P] [ Key ] [Act]
''',
            running_config_output='''
lag ACCESS-SW-01 dynamic id 6
 ports ethe 1/1/20 to 1/1/21 ethe 2/1/20 to 2/1/21
!
vlan 1 name DEFAULT-VLAN by port
 untagged lag 6
!
vlan 36 name Dante by port
 tagged lag 6 to 7
!
''',
        )

        parsed = ruckus_parser.parse(raw)

        self.assertEqual(len(parsed.lags), 1)
        lag = parsed.lags[0]
        self.assertEqual(lag.lag_id, "6")
        self.assertEqual(lag.name, "ACCESS-SW-01")
        self.assertEqual(lag.members, ["1/1/20", "1/1/21", "2/1/20", "2/1/21"])
        self.assertEqual(lag.member_states["1/1/20"], "Up")
        self.assertEqual(lag.member_states["2/1/21"], "Down")
        self.assertEqual(lag.untagged_vlan, "1 (DEFAULT-VLAN)")
        self.assertEqual(lag.tagged_vlans, "36 (Dante)")

    def test_export_adds_lag_worksheet(self):
        raw = SimpleNamespace(
            host="10.0.0.1",
            version_output="System Name: CORE-01",
            interfaces_output="",
            mac_table_output="",
            lag_output='=== LAG "ACCESS-SW-01" ID 6 (dynamic Deployed) ===\n   Ports: e 1/1/20 e 2/1/20\n',
            running_config_output="vlan 36 name Dante by port\n tagged lag 6\n!\n",
        )
        parsed = ruckus_parser.parse(raw)

        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "lags.xlsx"
            export([parsed], output)
            workbook = load_workbook(output, read_only=False)
            self.assertIn("CORE-01 LAGs", workbook.sheetnames)
            self.assertNotIn("CORE-01 Raw", workbook.sheetnames)
            lag_sheet = workbook["CORE-01 LAGs"]
            self.assertEqual(lag_sheet["A1"].value, "← Back to Summary")
            self.assertEqual(lag_sheet["A1"].hyperlink.target, "#'Summary'!A1")
            self.assertEqual(lag_sheet["A3"].value, "6")
            self.assertEqual(lag_sheet["K3"].value, "36 (Dante)")
            summary = workbook["Summary"]
            self.assertEqual(summary["I2"].hyperlink.target, "#'CORE-01'!A1")
            self.assertIsNone(summary["J2"].hyperlink)
            self.assertEqual(summary["K2"].hyperlink.target, "#'CORE-01 LAGs'!A1")
            workbook.close()

    def test_raw_output_worksheet_is_opt_in_and_line_based(self):
        raw = SimpleNamespace(
            host="10.0.0.1",
            version_output="System Name: CORE-01\n=not-a-formula",
            interfaces_output="",
            mac_table_output="",
            lag_output="",
            running_config_output="hostname CORE-01\n!\n",
        )
        parsed = ruckus_parser.parse(raw)

        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "raw.xlsx"
            export([parsed], output, include_raw_outputs=True)
            workbook = load_workbook(output, read_only=False, data_only=False)
            self.assertIn("CORE-01 Raw", workbook.sheetnames)
            sheet = workbook["CORE-01 Raw"]
            self.assertEqual(sheet["A1"].hyperlink.target, "#'Summary'!A1")
            self.assertEqual(sheet["A5"].value, "show version")
            self.assertEqual(sheet["B5"].value, 1)
            self.assertEqual(sheet["C6"].value, "=not-a-formula")
            self.assertEqual(sheet["C6"].data_type, "s")
            self.assertEqual(
                workbook["Summary"]["J2"].hyperlink.target,
                "#'CORE-01 Raw'!A1",
            )
            workbook.close()

    def test_hostname_falls_back_to_running_config(self):
        raw = SimpleNamespace(
            host="10.0.0.1",
            version_output="SW: Version 09.0.10",
            interfaces_output="",
            mac_table_output="",
            running_config_output="hostname LAB-ICX-01\n!\n",
        )

        parsed = ruckus_parser.parse(raw)

        self.assertEqual(parsed.hostname, "LAB-ICX-01")

    def test_show_version_hostname_takes_precedence(self):
        raw = SimpleNamespace(
            host="10.0.0.1",
            version_output="System Name: LIVE-NAME",
            interfaces_output="",
            mac_table_output="",
            running_config_output="hostname CONFIG-NAME\n!\n",
        )

        parsed = ruckus_parser.parse(raw)

        self.assertEqual(parsed.hostname, "LIVE-NAME")


if __name__ == "__main__":
    unittest.main()
