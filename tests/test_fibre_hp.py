"""Synthetic ArubaOS-Switch transceiver details. No switch session."""

import unittest
from dataclasses import asdict
from unittest.mock import patch

from pint_live.fibre import Metric
from pint_live.parsers.fibre_hp import COMMAND, parse


TIME = "2026-12-29T10:21:36.123+01:00"
SINGLE = """
Transceiver in 2/A5
   Interface Index    : 157
   Type               : 1000SX
   Model              : TEST-1G
   Connector Type     : LC
   Wavelength         : Channel #0: 850nm, #1:0nm, #2:0nm, #3:0nm
   Diagnostic Support : DOM
   Serial Number      : SYNTHETIC-PRIVATE
Status
   Temperature : -3.125C
   Voltage     : 3.3100V
   TX Bias     : 4.85mA
   TX Power    : 0.5000mW, -3.010dBm
   RX Power    : 0.0100mW, -20.000dBm
"""
CHANNELS = """
Transceiver in F2
  Interface Index : 210
  Type : QSFP+SR4
  Model : TEST-40G
  Diagnostic Support : DOM
Status
  Temperature : 34.75C
  Voltage : 3.30V
              Tx Bias   Rx Power        Tx Power
   Channel#   (mA)      (mW/dbM)        (mW/dbM)
   ---------  --------  --------------  --------------
   1          5.60      0.1000, -10.0   0.2512, -6.0
   2          6.10      0.0631, -12.0   0.6310, -2.0
   3          7.01      0.0100, -20.0   1.0000, 0.0
   4          n/a       n/a             1.2589, +1.0
Current Alarms:
   Channel 1 :
       Tx bias low alarm
   Channel 2 :
       Rx power low warning
   Channel 3 :
       Rx power low alarm
       Rx power low warning
Current Errors:
   Channel 4 :
       Rx Loss of Signal
"""


def details(reply):
    return parse(COMMAND, reply, TIME)


class ProCurveFibreTests(unittest.TestCase):
    def test_single_read_with_signed_dbm_and_source(self):
        self.assertEqual(COMMAND, "show interfaces transceiver detail")
        with patch("socket.socket", side_effect=AssertionError):
            optic, = details(SINGLE + "Time stamp : Tue Dec 29 10:21:34 2026")
        self.assertEqual((optic.port, optic.lane, optic.model), ("2/A5", "", "TEST-1G"))
        self.assertEqual((optic.command, optic.timestamp, optic.status), (COMMAND, TIME, "present"))
        self.assertIn("Tue Dec 29 10:21:34 2026", optic.note)
        self.assertNotIn("SYNTHETIC-PRIVATE", str(asdict(optic)))
        self.assertEqual(optic.readings, {
            "temperature": Metric(-3.125, "°C"), "voltage": Metric(3.31, "V"),
            "bias": Metric(4.85, "mA"), "tx": Metric(-3.01, "dBm"), "rx": Metric(-20, "dBm"),
        })
        self.assertEqual(optic.readings["rx"].assessment, "Measured")

    def test_channel_order_scope_and_explicit_flags(self):
        module, *optics = details(CHANNELS)
        self.assertEqual((module.port, module.lane, module.model), ("F2", "", "TEST-40G"))
        self.assertEqual(module.readings, {"temperature": Metric(34.75, "°C"), "voltage": Metric(3.3, "V")})
        self.assertEqual([(o.port, o.lane, o.model) for o in optics],
                         [("F2", lane, "TEST-40G") for lane in "1234"])
        one, two, three, four = optics
        self.assertEqual([o.readings["tx"].value for o in optics], [-6, -2, 0, 1])
        self.assertEqual([o.readings["rx"].value for o in optics[:3]], [-10, -12, -20])
        self.assertEqual(one.readings["bias"], Metric(5.6, "mA", indicator="alarm"))
        self.assertEqual(two.readings["bias"].indicator, "")
        self.assertEqual(one.readings["rx"].assessment, "Measured")
        self.assertEqual(two.readings["rx"].assessment, "Warning")
        self.assertEqual(three.readings["rx"].assessment, "Alarm")
        self.assertNotIn("rx", four.readings)
        self.assertNotIn("bias", four.readings)
        self.assertIn("loss of signal", four.note)
        self.assertNotIn("loss of signal", three.note)
        self.assertTrue(all(not o.readings.keys() & {"temperature", "voltage"} for o in optics))

    def test_unscoped_current_alarm_remains_visible_on_module_only(self):
        from pint_live.fibre_report import assessment
        module, *lanes = details(CHANNELS.partition("Current Alarms:")[0] +
                                 "Current Alarms:\n  Rx power low alarm")
        self.assertEqual(assessment(module, None), "Alarm")
        self.assertEqual(module.module_alerts, {"rx": "alarm"})
        self.assertIn("channel unspecified", module.note)
        self.assertEqual([assessment(o, None) for o in lanes], ["Measured"] * 4)

    def test_recent_events_are_not_live_thresholds_or_alarms(self):
        optic, = details(SINGLE + """
        Recent Alarms:
          RX power low alarm
          TX power high warning
        Recent Errors:
          Receive optical power fault
        """)
        self.assertEqual(optic.readings["rx"], Metric(-20, "dBm"))
        self.assertEqual(optic.readings["tx"], Metric(-3.01, "dBm"))
        self.assertIn("Recent history only", optic.note)
        self.assertIn("rx power low alarm", optic.note)

    def test_module_alarm_and_unscoped_power_do_not_mix(self):
        flags = "Current Alarms:\nTemp high alarm\nTx power high alarm"
        module, *optics = details(CHANNELS.replace("Current Alarms:", flags))
        self.assertEqual(len(optics), 4)
        self.assertEqual(module.readings["temperature"].assessment, "Alarm")
        self.assertNotIn("tx", module.readings)
        self.assertIn("channel unspecified", module.note)
        for optic in optics:
            self.assertEqual(optic.readings["tx"].assessment, "Measured")

    def test_no_module_readings_do_not_create_an_extra_row(self):
        reply = CHANNELS.replace("34.75C", "n/a").replace("3.30V", "-")
        self.assertEqual([o.lane for o in details(reply)], list("1234"))

    def test_blank_optional_label_does_not_hide_adjacent_reading(self):
        optic, = details(SINGLE.replace("TEST-1G", "").replace("3.3100V", ""))
        self.assertNotIn("voltage", optic.readings)
        self.assertFalse(optic.model)
        self.assertEqual(optic.readings["rx"].value, -20)

    def test_missing_readings_cannot_create_a_zero_or_threshold(self):
        optic, = details("""
        Transceiver in B7
          Diagnostic support : DOM
        Status
          Voltage : n/a
          Temperature : 65 F
          TX Power : 0.20 mW
          RX Power : 0.0 mW, -infdBm
          TX Bias : 0.006 A
        Current Alarms:
          Rx power low alarm
        """)
        self.assertEqual(optic.readings, {"rx": Metric(None, "dBm", indicator="alarm")})

    def test_no_generic_limits_or_assumed_presence(self):
        optics = details("""
        No Transceiver found on interface 2
        Transceiver in A3:
          Model : TEST-D
          Diagnostic Support : VCT
        Transceiver in 1/5
          Model : TEST-L
          Diagnostic Support : None
        Transceiver in 6
          Type : 1000SX
        Transceiver in 7
          Model : TEST-T
          Connector Type : RJ45
        """)
        self.assertEqual([(o.port, o.status) for o in optics],
                         [("2", "absent"), ("A3", "non-optical"), ("1/5", "unsupported"),
                          ("6", "unknown"), ("7", "non-optical")])
        self.assertTrue(all(not o.readings for o in optics))
        self.assertFalse(details("No transceivers found"))
        self.assertFalse(details("Transceiver Technical Information:\n12 | 1000SX | unknown"))
        self.assertFalse(details("% Authorization failed"))
        self.assertFalse(parse("show interfaces transceiver", SINGLE, TIME))

    def test_malformed_header_cannot_append_to_previous_optic(self):
        first, second = details(SINGLE + """
        Transceiver in A2-B8
          Diagnostic support : DOM
        Status
          RX Power : -4.9dBm
        Transceiver in A9
          Diagnostic support : DOM
        Status
          TX Power : 0.3981 mW, -4.0 dBm
        """)
        self.assertEqual(first.readings["rx"].value, -20)
        self.assertEqual(second.readings, {"tx": Metric(-4, "dBm")})
        self.assertEqual(second.model, "")

    def test_conflicts_unrecognised_channels_and_truncation(self):
        for reply in (
            SINGLE + "RX Power : -10dBm",
            SINGLE + "No transceiver found on interface 2/a5",
            CHANNELS.replace("2          6.10", "1          6.10"),
            CHANNELS.replace("Rx Power        Tx Power", "Tx Power        Rx Power"),
            CHANNELS.replace("0.2512, -6.0", "0.2512,"),
            CHANNELS.split("Channel#")[0],
        ):
            with self.subTest(reply=reply[:25]):
                optic, = details(reply)
                self.assertEqual(optic.status, "unknown")
                self.assertFalse(optic.readings)
        self.assertFalse(details(SINGLE + "\n--More--"))
