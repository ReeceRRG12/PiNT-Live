"""Synthetic IOS and IOS XE transceiver detail and inventory replies."""

import unittest

from pint_live.fibre import Metric
from pint_live.parsers.fibre_cisco import COMMAND, MODEL_COMMAND, models, parse


TIME = "2026-12-29T14:20:36+00:00"

TEMP = """                         High Alarm High Warn Low Warn Low Alarm
       Temperature       Threshold  Threshold Threshold Threshold
Port   (Celsius)         (Celsius)  (Celsius) (Celsius) (Celsius)
------ ----------------- ---------- --------- --------- ---------
"""
VOLTS = """                  High Alarm High Warn Low Warn Low Alarm
        Voltage           Threshold  Threshold Threshold Threshold
Port    (Volts)           (Volts)    (Volts)   (Volts)   (Volts)
------ ----------------- ---------- --------- --------- ---------
"""
BIAS = """                   High Alarm High Warn Low Warn Low Alarm
        Current              Threshold  Threshold Threshold Threshold
Port    (milliamperes)       (mA)       (mA)      (mA)     (mA)
------ ----------------- ---------- --------- --------- ---------
"""
RX = """        Optical           High Alarm High Warn Low Warn Low Alarm
        Receive Power     Threshold  Threshold Threshold Threshold
Port    (dBm)             (dBm)      (dBm)     (dBm)    (dBm)
------ ----------------- ---------- --------- --------- ---------
"""
TX = RX.replace("Receive", "Transmit")


def _read(reply):
    return parse(COMMAND, reply, TIME)


class CiscoFibreTests(unittest.TestCase):
    def test_complete_single_channel_measurements_and_provenance(self):
        reply = ("Transceiver monitoring is disabled for all interfaces.\n"
                 "The threshold values are calibrated.\n" +
                 TEMP + "Gi2/0/8   31.6    75 70 1 -4\n" +
                 VOLTS + "Gi2/0/8   3.32    3.6 3.54 3.11 2.95\n" +
                 BIAS + "Gi2/0/8   5.21    16 15 3 2\n" +
                 TX + "Gi2/0/8   -1.33   3.5 1.2 -7.3 -9.1\n" +
                 RX + "Gi2/0/8   -10.23  -2.0 -3.1 -13.1 -15.3")
        optic, = _read(reply)
        self.assertEqual(COMMAND, "show interfaces transceiver detail")
        self.assertEqual((optic.port, optic.lane, optic.command, optic.timestamp, optic.model),
                         ("Gi2/0/8", "", COMMAND, TIME, ""))
        self.assertEqual(optic.readings, {
            "temperature": Metric(31.6, "°C", -4, 1, 70, 75),
            "voltage": Metric(3.32, "V", 2.95, 3.11, 3.54, 3.6),
            "bias": Metric(5.21, "mA", 2, 3, 15, 16),
            "tx": Metric(-1.33, "dBm", -9.1, -7.3, 1.2, 3.5),
            "rx": Metric(-10.23, "dBm", -15.3, -13.1, -3.1, -2.0),
        })
        self.assertEqual(optic.readings["rx"].assessment, "Within limits")

    def test_four_part_port_names_on_a_stacked_chassis(self):
        optics = _read(RX + "Te1/1/0/1 -10.23 -2.0 -3.1 -13.1 -15.3\nHu2/6/0/15 -4.1 -2.0 -3.1 -13.1 -15.3\n")
        self.assertEqual([o.port for o in optics], ["Te1/1/0/1", "Hu2/6/0/15"])
        inventory = 'NAME: "Te1/1/0/1", DESCR: "SFP-10GBase-LR"\nPID: SFP-10G-LR , VID: V02 , SN: Private\n'
        self.assertEqual(models(inventory), {"Te1/1/0/1": "SFP-10G-LR"})

    def test_module_and_numbered_lanes_have_distinct_evidence(self):
        reply = (TEMP + "Fo6/0/3 33.9 80 70 5 0\n" +
                 BIAS.replace("Port ", "Port Lane ") + "Fo6/0/3 2 6.4 12 11 4 2\n" +
                 TX.replace("Port ", "Port Lane ") + "Fo6/0/3 1 -1.2 4 2 -9 -11\n" +
                 RX.replace("Port ", "Port Lane ") +
                 "Fo6/0/3 1 -16.9 -- 2 1 -12 -15\n"
                 "Fo6/0/3 2 -9.3 3 2 -14 -16\n"
                 "Fo6/0/4 1 -3.2 3 2 -13 -14\n"
                 "Te1/0/3 N/A -2.8 3 2 -13 -14\n")
        found = {(o.port, o.lane): o.readings for o in _read(reply)}
        self.assertEqual(len(found), 5)
        self.assertEqual(set(found["Fo6/0/3", ""]), {"temperature"})
        self.assertEqual(set(found["Fo6/0/3", "1"]), {"tx", "rx"})
        self.assertEqual(set(found["Fo6/0/3", "2"]), {"bias", "rx"})
        self.assertEqual(found["Fo6/0/3", "1"]["rx"].assessment, "Alarm")
        self.assertEqual(found["Fo6/0/3", "2"]["rx"].assessment, "Within limits")
        self.assertEqual(found["Fo6/0/4", "1"]["rx"].value, -3.2)
        self.assertEqual(found["Te1/0/3", ""]["rx"].value, -2.8)

    def test_raw_a2d_is_never_substituted_for_display_value(self):
        optic, = _read("Transceiver is externally calibrated.\n"
                       "The threshold values are uncalibrated.\n" +
                       TX + "Gi1/0/2 -6.3 ( -2.5) 2 1 -3 -4\n" +
                       RX + "Gi1/0/2 N/A ( -0.0) -- -0.0 -0.0 -0.0 -0.0")
        tx, rx = optic.readings["tx"], optic.readings["rx"]
        self.assertEqual(tx, Metric(-6.3, "dBm", -4, -3, 1, 2, comparable=False))
        self.assertEqual(tx.assessment, "Measured")
        self.assertIsNone(rx.value)
        self.assertEqual((rx.indicator, rx.assessment), ("alarm", "Alarm"))

    def test_explicit_status_and_signed_values_do_not_depend_on_limits(self):
        for value, symbol, indicator in (("-7", "-", "warning"), ("-21", "--", "alarm"),
                                         ("+3", "+", "warning"), ("+5", "++", "alarm")):
            with self.subTest(symbol=symbol):
                optic, = _read(RX + f"Te0/1 {value} {symbol} N/A NA N/A NA")
                self.assertEqual(optic.readings["rx"], Metric(float(value), "dBm", indicator=indicator))

    def test_missing_readings_and_degenerate_limits_are_not_a_verdict(self):
        a, b, c = _read(RX + "Gi0/1 NA 3.2 1.0 -10 -12\n"
                            "Gi0/2 -3.6 NA N/A NA N/A\n"
                            "Fif5/0/3 -40 -40 -40 -40 -40")
        self.assertEqual(a.readings["rx"].limits, (-12, -10, 1, 3.2))
        self.assertEqual(a.readings["rx"].assessment, "Unknown")
        self.assertEqual(b.readings["rx"], Metric(-3.6, "dBm"))
        self.assertEqual(b.readings["rx"].assessment, "Measured")
        self.assertEqual(c.readings["rx"].assessment, "Measured")

    def test_conflicts_only_remove_the_affected_metric(self):
        first, second = _read(TX + "Te1/0/1 -2 4 3 -8 -10\n" + RX +
                              "Te1/0/1 -6 4 3 -8 -10\nTe1/0/2 -6 4 3 -8 -10\n"
                              "TenGigabitEthernet1/0/1 -9 4 3 -8 -10\nTe1/0/2 -9 4 3 -8 -10\n"
                              "Te1/0/1 -6 4 3 -8 -10\n")
        self.assertEqual(set(first.readings), {"tx"})
        self.assertIn("Conflicting", first.note)
        self.assertEqual((second.status, second.readings), ("unknown", {}))

    def test_wrong_source_or_unverified_headers_produce_no_samples(self):
        row = "Te0/1 -5 5 4 -11 -15"
        self.assertEqual(parse("show interfaces transceiver", RX + row, TIME), [])
        for header in ("", RX.replace("High Warn", "Low Alarm"), RX.replace("dBm", "mW", 1),
                       RX.replace("Receive", "Other"), RX.replace("Port ", "Port Lane ")):
            with self.subTest(header=header):
                self.assertEqual(_read(header + row), [])

    def test_bad_rows_do_not_shift_values_or_fabricate_ports(self):
        rows = """Po1 -7 4 3 -10 -11
Gi0/2.4 -7 4 3 -10 -11
Gi0/1 Infinity 4 3 -10 -11
Te0/2 -7 4 3 -10
Gi0/3 -8 4 3 -10 -11 4
Gi0/6 -1 ? 4 3 -10 -11
Te0/4 -9 4 3 -10 -11"""
        optic, = _read(RX + rows)
        self.assertEqual((optic.port, optic.readings["rx"].value), ("Te0/4", -9))
        self.assertEqual(_read(RX.replace("Port ", "Port Lane ") + "Te0/2 X -7 4 3 -10 -11"), [])

    def test_inventory_only_exposes_physical_port_and_pid(self):
        self.assertEqual(MODEL_COMMAND, "show inventory")
        inventory = """NAME: "Switch 1", DESCR: "Switch"
PID: C9300-24T, VID: V01, SN: DEVICE
NAME: "TenGigabitEthernet2/1/2", DESCR: "SFP 10G"
PID: SFP-10G-LR    , VID: V02 , SN: PRIVATE
NAME: "Te2/1/3", DESCR: "Other"
PID: SFP-H10GB-CU2M, VID: V01, SN: PRIVATE
NAME: "Po5", DESCR: "SFP-10G"
PID: SFP-10G-SR, VID: V03, SN: PRIVATE
NAME: "Te2/1/4", DESCR: "SFP-10G"
PID:             , VID: V04, SN: PRIVATE
NAME: "Te2/1/7", DESCR: "SFP-10G"
Extra data
PID: SFP-10G-ER, VID: V02, SN: PRIVATE"""
        self.assertEqual(models(inventory), {"Te2/1/2": "SFP-10G-LR", "Te2/1/3": "SFP-H10GB-CU2M"})

    def test_conflicting_inventory_is_omitted(self):
        record = 'NAME: "Gi0/1", DESCR: "Optic"\nPID: GLC-LH-SMD, VID: V02, SN: PRIVATE\n'
        self.assertEqual(models(record * 2), {"Gi0/1": "GLC-LH-SMD"})
        self.assertEqual(models(record + record.replace("LH", "SX") + record), {})
