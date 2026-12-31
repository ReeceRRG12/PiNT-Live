"""Synthetic FastIron SFP and QSFP readings. No device access."""

import unittest

from pint_live.fibre import Metric
from pint_live.parsers.fibre_ruckus import COMMAND, MODEL_COMMAND, models, parse


STAMP = "2026-12-29T14:00:00+00:00"
HEADER = "Port  Temperature  Voltage  Tx Power  Rx Power  Tx Bias Current"
SFP = "Port Temperature Tx Power Rx Power Tx Bias Current"
BAR = "+-----+-------------+-------------+--------------+---------------------+"
OPTIC = "1/2/3  -002.52 C  3.23 volts  -001.2345 dBm  -021.2345 dBm  7.145 mA"
STATES = "Normal Normal Normal Low-Alarm High-Warn"


def _read(*lines):
    return parse(COMMAND, "\r\n".join(lines), STAMP)


def _channels(key, values):
    return ["Chan " + " ".join(f"{key} #{i}" for i in range(1, 5)), BAR, values,
            "Normal Low-Warn Normal Low-Alarm"]


class FastIronFibreTests(unittest.TestCase):
    def test_signed_measurements_and_vendor_indications_without_inventing_thresholds(self):
        self.assertEqual(COMMAND, "show optic")
        item, = _read("lab> show optic", HEADER, BAR, OPTIC, STATES)
        self.assertEqual((item.port, item.status, item.command, item.timestamp),
                         ("1/2/3", "present", COMMAND, STAMP))
        self.assertEqual(item.readings, {
            "temperature": Metric(-2.52, "°C", indicator="normal"),
            "voltage": Metric(3.23, "V", indicator="normal"),
            "tx": Metric(-1.2345, "dBm", indicator="normal"),
            "rx": Metric(-21.2345, "dBm", indicator="alarm"),
            "bias": Metric(7.145, "mA", indicator="warning"),
        })
        self.assertIn("low-alarm", item.note)
        self.assertIn("high-warn", item.note)

    def test_stack_messages_do_not_supply_missing_values(self):
        items = _read("Optic is not present on port 1/1/1", HEADER, BAR,
                      "1/1/2  32.50 C  3.00 volts  N/A  N/A  N/A", "Normal Normal",
                      "Port 1/1/3 is copper and not capable of optical monitoring",
                      "Port 2/1/3: Not Available", HEADER,
                      "2/1/4 36.01 C 3.35 volts 0.0 dBm -040.0000 dBm N/A",
                      "Normal Normal Normal Low-Alarm")
        self.assertEqual([(item.port, item.status) for item in items], [
            ("1/1/1", "absent"), ("1/1/2", "present"), ("1/1/3", "non-optical"),
            ("2/1/3", "unsupported"), ("2/1/4", "present")])
        self.assertEqual(set(items[1].readings), {"temperature", "voltage"})
        self.assertEqual(items[4].readings["tx"].value, 0)
        self.assertEqual(items[4].readings["rx"], Metric(-40, "dBm", indicator="alarm"))
        self.assertNotIn("bias", items[4].readings)

    def test_no_light_shown_as_none_keeps_its_alarm(self):
        """The public IronWare capture has NONE under Rx Power, over a Low-Alarm."""
        item, = _read(SFP, BAR, "1/1/10   48.4179 C  -005.8888 dBm       NONE       37.400 mA",
                      "       Normal       Normal        Low-Alarm      Normal")
        self.assertEqual(item.readings["rx"], Metric(None, "dBm", indicator="alarm"))
        self.assertEqual(item.readings["tx"].value, -5.8888)
        self.assertEqual(item.note, "Rx low-alarm.")

    def test_a_message_between_rows_does_not_end_the_table(self):
        row = "31.5 C -3.71 dBm -7.12 dBm 6.999 mA"
        for line, extra in (("Optic is not present on port 1/2/2", [("1/2/2", "absent")]),
                            ("1/2/2 is Not Available", [("1/2/2", "unsupported")]),
                            ("Port 1/2/2 : an unfamiliar message", [])):
            with self.subTest(line=line):
                items = _read(SFP, BAR, f"1/2/1 {row}", line, f"1/2/3 {row}", f"1/2/4:2 {row}")
                self.assertEqual([(i.port, i.status) for i in items],
                                 [("1/2/1", "present"), *extra, ("1/2/3", "present"), ("1/2/4:2", "present")])

    def test_a_port_that_cannot_be_monitored_needs_no_heading(self):
        for line in ("1/2/2 is Not Available", "1/2/2 Not Available", "Port 1/2/2 : Not Available"):
            with self.subTest(line=line):
                self.assertEqual([(i.port, i.status) for i in _read(line)], [("1/2/2", "unsupported")])

    def test_rows_under_an_unknown_heading_are_reported_and_never_guessed(self):
        """The two power columns share a unit, so only the heading tells them apart."""
        row = "31.5 C -3.71 dBm -7.12 dBm 6.999 mA"
        swapped = SFP.replace("Tx Power Rx Power", "Rx Power Tx Power")
        first, second = _read(SFP, f"1/2/1 {row}", swapped, f"1/2/3 {row}")
        self.assertEqual((first.port, first.status), ("1/2/1", "present"))
        self.assertEqual((second.port, second.status, second.readings), ("1/2/3", "unknown", {}))
        self.assertIn("Unrecognised", second.note)

    def test_sfp_without_voltage_or_flags_is_only_measured(self):
        item, = _read(SFP, BAR, "2/1/18 31.5 C -3.71 dBm -7.12 dBm 6.999 mA")
        self.assertNotIn("voltage", item.readings)
        self.assertEqual(item.readings["rx"], Metric(-7.12, "dBm"))
        self.assertEqual(item.readings["tx"], Metric(-3.71, "dBm"))

    def test_explicit_numbered_channels_remain_separate_from_shared_values(self):
        module, *lanes = _read(
            "100GBASE-ER4", "========", HEADER, BAR, OPTIC, STATES,
            *_channels("Rx Power", "-10.4 dBm -11.2 dBm -12.0 dBm -21.0 dBm"),
            *_channels("Tx Bias", "7.5 mA 6.4 mA 5.0 mA 2.5 mA"),
            *_channels("Tx Power", "1.25 dBm -0.2 dBm 0.0 dBm -5.0 dBm"))
        self.assertEqual((module.lane, set(module.readings)), ("", {"temperature", "voltage"}))
        self.assertEqual([optic.lane for optic in lanes], ["1", "2", "3", "4"])
        self.assertTrue(all(optic.port == "1/2/3" and optic.model == "100GBASE-ER4" for optic in lanes))
        self.assertEqual([optic.readings["rx"].value for optic in lanes], [-10.4, -11.2, -12.0, -21.0])
        self.assertEqual(lanes[1].readings["tx"], Metric(-0.2, "dBm", indicator="warning"))
        self.assertEqual(lanes[-1].readings["bias"], Metric(2.5, "mA", indicator="alarm"))

    def test_unnumbered_alarm_is_preserved_even_when_all_lanes_look_normal(self):
        from pint_live.fibre_report import assessment
        channels = _channels("Rx Power", "-10 dBm -12 dBm -11 dBm -13 dBm")
        channels[-1] = "Normal Normal Normal Normal"
        module, *lanes = _read(HEADER, OPTIC, STATES.replace("High-Warn", "Normal"), *channels)
        self.assertEqual(module.module_alerts, {"rx": "alarm"})
        self.assertEqual(assessment(module, None), "Alarm")
        self.assertIn("Channel flags differ", module.note)
        self.assertTrue(all(assessment(o, None) == "Measured" for o in lanes))
        failed, = _read(HEADER, OPTIC, "Unreadable Normal Normal Low-Alarm Normal", *channels)
        self.assertEqual(failed.status, "unknown")

    def test_unnumbered_tx_cannot_be_copied_to_four_lanes(self):
        module, *lanes = _read(
            "40GBASE_SR4", SFP, "1/2/2 32 C +0.8 dBm -12 dBm 50 mA", "Normal Normal Normal Normal",
            *_channels("Rx Power", "-12 dBm N/A -15 dBm -22 dBm"),
            *_channels("Tx Bias", "50 mA 43.7 mA 42.6 mA 41.8 mA"))
        self.assertEqual(module.readings["tx"].value, 0.8)
        self.assertEqual(len(lanes), 4)
        self.assertFalse(any("tx" in lane.readings for lane in lanes))
        self.assertEqual(lanes[1].readings["rx"], Metric(None, "dBm", indicator="warning"))

    def test_partial_headers_units_and_status_rows_do_not_shift_columns(self):
        wrong = HEADER.replace("Tx Power  Rx Power", "Rx Power  Tx Power")
        self.assertFalse(_read(wrong, OPTIC, STATES))
        for row in (OPTIC.replace("3.23 volts", "3.23 dBm"), OPTIC.replace("3.23 volts", ""),
                    OPTIC.replace("-021.2345 dBm", "unknown")):
            item, = _read(HEADER, row, STATES)
            self.assertEqual((item.status, item.readings), ("unknown", {}))
        item, = _read(HEADER, OPTIC, "Normal Normal Low-Alarm")
        self.assertTrue(all(not metric.indicator for metric in item.readings.values()))

    def test_partial_or_duplicate_lane_tables_do_not_spill_into_another_port(self):
        channels = _channels("Tx Power", "-2 dBm -3 dBm -4 dBm -5 dBm")
        for rows in (channels[:2], channels * 2, ["Normal unreadable Normal", *channels],
                     [channels[0].replace("#2", "#3"), *channels[1:]]):
            first, second = _read(HEADER, OPTIC, *rows, HEADER, OPTIC.replace("1/2/3", "2/2/3"))
            self.assertEqual((first.status, first.readings), ("unknown", {}))
            self.assertEqual((second.port, second.readings["rx"].value), ("2/2/3", -21.2345))

    def test_conflicts_pages_and_unrequested_commands(self):
        item, = _read(HEADER, OPTIC, "Optic is not present on port 1/2/3")
        self.assertEqual((item.status, item.readings), ("unknown", {}))
        self.assertFalse(_read(HEADER, OPTIC, "--More--", STATES))
        self.assertFalse(parse("show optic thresholds 1/2/3", HEADER + "\n" + OPTIC, STAMP))

    def test_switch_media_types_exclude_serial_numbers_copper_and_conflicts(self):
        self.assertEqual(MODEL_COMMAND, "show media")
        result = models("""
            Port 1/1/1 : Type : 1G M-C (Gig-Copper)
            Port 1/1/2 : Type : EMPTY
            Port 1/2/1: Type : 10GE SR 300m (SFP +)
            Vendor: SYNTHETIC Version: Z
            Part# : 00000-001 Serial#: not-a-real-serial
            Port 1/2/2 : Type : 40GE-SR4 100m (QSFP+)
            Port 1/2/3 : Type : 100GBASE-ER4 40km (QSFP28)
            Port 1/2/4 : Type : 1GE M-SX(SFP)
            Port 1/2/5 : Type : 10GE SR 300m (SFP +) Serial#: untrusted
            Port 1/2/6 : Type : 1G Twinax 1m (SFP)
            Port 1/2/7 : Type : 40GE-SR4 100m (QSFP+)
            Port 1/2/7 : Type : EMPTY
            Port 1/2/8:1: Type : 10GE SR 300m (SFP +)
        """)
        self.assertEqual(result, {
            "1/2/1": "10GE SR 300m (SFP +)", "1/2/2": "40GE-SR4 100m (QSFP+)",
            "1/2/3": "100GBASE-ER4 40km (QSFP28)", "1/2/4": "1GE M-SX(SFP)",
            "1/2/8:1": "10GE SR 300m (SFP +)",      # Part of a split port, never the whole of 1/2/8.
        })
