"""Keep vendor settings and collected data aligned with their consumers."""

import unittest
from dataclasses import fields

from pint_live.vendors import REGISTRY


class VendorTests(unittest.TestCase):
    def test_registry_supplies_jobs_for_both_transports_without_unused_flags(self):
        for vendor, settings in REGISTRY.items():
            with self.subTest(vendor=vendor):
                self.assertEqual(set(settings), {"device_type_ssh", "device_type_telnet", "collector", "parser"})
                self.assertTrue(callable(settings["collector"].collect))
                self.assertTrue(callable(settings["parser"].parse))

    def test_every_collected_field_reaches_the_raw_output(self):
        # Errors belong to the poll worker, never to a successful switch reply.
        for vendor, settings in REGISTRY.items():
            with self.subTest(vendor=vendor):
                raw = settings["collector"].RawSwitchData("192.0.2.1")
                replies = {item.name for item in fields(raw) if item.name != "host"}
                for name in replies:
                    setattr(raw, name, name)
                parsed = settings["parser"].parse(raw)
                self.assertEqual(parsed.host, raw.host)
                self.assertCountEqual(parsed.raw_outputs.values(), replies)
