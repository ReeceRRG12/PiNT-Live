import unittest


class DataChecks(unittest.TestCase):
    def test_echo_or_port_name_is_not_a_prompt(self):
        from unittest.mock import Mock, patch
        from netmiko.exceptions import ReadTimeout
        from pint_live.collectors.ruckus import collect
        connection = Mock(base_prompt="CORE")
        connection.send_command_timing.side_effect = ["version\nCORE#", "CORE#show interfaces brief\nTO-CORE"] + ["ok\nCORE#"] * 5
        with patch("pint_live.collectors.ruckus._PAUSE_LIMIT", -1), self.assertRaises(ReadTimeout):
            collect(connection, "lab")
