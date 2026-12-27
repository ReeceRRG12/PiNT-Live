import unittest


class DataChecks(unittest.TestCase):
    def test_prompt_with_spaces(self):
        from unittest.mock import Mock, patch
        from pint_live.collectors.ruckus import _read_to_prompt
        with patch("pint_live.collectors.ruckus._PAUSE_LIMIT", 0):
            self.assertTrue(_read_to_prompt(Mock(base_prompt="CORE"), "ports\n  CORE# ", lambda: False)[1])
