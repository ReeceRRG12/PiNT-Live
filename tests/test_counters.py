"""Offline counter parser checks with synthetic physical ports only."""

import unittest
from dataclasses import asdict
from unittest.mock import Mock, patch

from pint_live.collectors.fibre import _problem
from pint_live.collectors.power import collect_power
from pint_live.counters import COUNTERS, CounterSample, counter_command, counter_identity, parse_counters

STAMP = "2026-12-29T10:11:12.345+01:00"
IOS = "GigabitEthernet2/0/7 is up, line protocol is up (connected)"
INPUT = "    17 input errors, 12 CRC, 1 frame, 0 overrun, 0 ignored"
OUTPUT = "   5 output errors, 2 collisions, 6 interface resets"
HP = "Status and Counters - Port Counters for port B9"


def ios(*lines):
    return parse_counters("cisco_ios", "Gi2/0/7", "\n".join((IOS, *lines)), STAMP)


class CounterTests(unittest.TestCase):
    def assert_missing(self, sample, status="unavailable"):
        self.assertEqual(sample.status, status)
        self.assertTrue(all(getattr(sample, key) is None for key in COUNTERS))
        self.assertEqual(sample.timestamp, STAMP)

    def test_read_commands_are_scoped_to_one_port(self):
        for driver, port, command in (
            ("cisco_ios", "Gi2/0/7", "show interfaces Gi2/0/7"),
            ("cisco_xe", "TenGigabitEthernet1/1/2", "show interfaces TenGigabitEthernet1/1/2"),
            ("cisco_ios", "Fa0/9", "show interfaces Fa0/9"),
            ("cisco_ios", "Fif1/0/3", "show interfaces Fif1/0/3"),
            ("cisco_xe", "FourHundredGigE1/0/31", "show interfaces FourHundredGigE1/0/31"),
            ("ruckus_fastiron", "1/2/3", "show interfaces ethernet 1/2/3"),
            ("ruckus_fastiron", "1/2/3:4", "show interfaces ethernet 1/2/3:4"),
            ("hp_procurve", "2/A12", "show interfaces 2/A12"),
            ("hp_procurve", "B7", "show interfaces B7"),
            ("hp_procurve", "22", "show interfaces 22"),
        ):
            with self.subTest(driver=driver, port=port):
                self.assertEqual(counter_command(driver, port), command)
                self.assertEqual(counter_command(driver + "_telnet", port), command)

    def test_port_aliases_have_one_identity_for_a_watch(self):
        self.assertEqual(counter_identity("cisco_ios", "Gi1/0/1"),
                         counter_identity("cisco_ios", "GigabitEthernet1/0/1"))
        self.assertEqual(counter_identity("hp_procurve", "a1"), counter_identity("hp_procurve", "A1"))
        self.assertIsNone(counter_identity("cisco_ios", "Gi1/0/01"))

    def test_never_generate_a_grouped_or_modified_read(self):
        for driver, port in (("cisco_ios", "Gi1/0/2"), ("ruckus_fastiron", "1/2/4"), ("hp_procurve", "A2")):
            for bad in ("", "all", "1-4", "Port-channel1", "Po2", "lg2", "Trk3", "Vlan12", "Loopback0",
                        "1/2/３", "Gi1/0/2.20", "Gi1/0/22/2", " " + port, port + "\n", port + "\t",
                        port + " | include CRC", port + ",8", port + "-11", port + "\nshow version",
                        port + ":5", port + ":12", port + ":1 to " + port + ":4"):
                with self.subTest(driver=driver, port=bad):
                    self.assertIsNone(counter_command(driver, bad))
        self.assertIsNone(counter_command("unlisted", "1/2/3"))
        sample = parse_counters("hp_procurve", "Trk1", "unused", STAMP)
        self.assert_missing(sample, "unsupported")
        self.assertEqual(sample.command, "")

    def test_a_port_the_switch_shut_down_can_still_be_read(self):
        body = "\n  61 input errors, 4 CRC, 2 frame, 1 ignored\n  7 output errors, 9 collisions"
        for driver, port, heading in (
            ("ruckus_fastiron", "1/2/3", "GigabitEthernet1/2/3 is ERR-DISABLED (bpduguard), line protocol is down"),
            ("ruckus_fastiron", "1/2/3", "GigabitEthernet1/2/3 is ERR-DISABLED, line protocol is down"),
            ("ruckus_fastiron", "1/2/3:4", "10GigabitEthernet1/2/3:4 is up, line protocol is up"),
            ("cisco_ios", "Fif1/0/3", "FiftyGigE1/0/3 is down, line protocol is down (err-disabled)"),
        ):
            with self.subTest(heading=heading):
                sample = parse_counters(driver, port, heading + body, STAMP)
                self.assertEqual((sample.status, sample.crc, sample.input_errors), ("ok", 4, 61))
        self.assert_missing(parse_counters("ruckus_fastiron", "1/2/3:4", "GigabitEthernet1/2/3 is up, line protocol is up" + body, STAMP))

    def test_cisco_totals_and_named_input_queue_drops(self):
        with patch("socket.socket", side_effect=AssertionError):
            sample = ios(
                "  Description: synthetic detail for privacy check",
                "  Input queue: 2/400/36/7 (size/max/drops/flushes); Total output drops: 12345",
                INPUT, OUTPUT, "  13 unknown protocol drops",
            )
        self.assertEqual(sample, CounterSample("Gi2/0/7", STAMP, "show interfaces Gi2/0/7",
                                               crc=12, input_errors=17, output_errors=5, input_discards=36))
        self.assertNotIn("privacy check", str(asdict(sample)))
        self.assertIsNone(sample.transitions)
        self.assertIsNone(sample.output_discards)
        self.assertIsNone(ios(INPUT, "Input queue: 1/2/3/4 (size/max/flushes/drops)").input_discards)

    def test_fastiron_matches_ethernet_prefix_and_ignores_queues_and_microflaps(self):
        for heading in ("GigabitEthernet", "GigabitEthernet ", "10GigabitEthernet", "2.5GigabitEthernet"):
            with self.subTest(heading=heading):
                sample = parse_counters("ruckus_fastiron", "1/2/3", f"""
                    lab# show interfaces ethernet 1/2/3
                    {heading}1/2/3 is ERR-DISABLED, line protocol is down
                      Damping Interval:250 msecs   Total Microflaps:88
                      61 input errors, 0 CRC, 2 frame, 1 ignored
                      7 output errors, 9 collisions
                      Queue counters    Queued packets   Dropped Packets
                           1                 90                8
                    """, STAMP)
                self.assertEqual(sample, CounterSample("1/2/3", STAMP, "show interfaces ethernet 1/2/3",
                                                       crc=0, input_errors=61, output_errors=7))

    def test_procurve_reads_only_named_columns(self):
        sample = parse_counters("hp_procurve", "b9", f"""{HP}
            Name : 891 input errors
            Errors (Since boot or last clear) :
              FCS Rx         : 1,204         Drops Tx       : 0
              Alignment Rx   : 1             Collisions Tx  : 15
              Total Rx Errors: 1,211         Deferred Tx    : 391
            Others (Since boot or last clear) :
              Discard Rx     : 25            Out Queue Len  : 202
            Rates (5 minute weighted average) :
              Unicast Rx (Pkts/sec) : 10     Unicast Tx (Pkts/sec) : 5""", STAMP)
        self.assertEqual(sample, CounterSample("b9", STAMP, "show interfaces b9", crc=1204,
                                               input_errors=1211, input_discards=25, output_discards=0))
        self.assertIsNone(sample.output_errors)

    def test_exact_target_and_singular_reply_required(self):
        for heading in (IOS.replace("2/0/7", "2/0/70"), IOS.replace("Gigabit", "TenGigabit"),
                        "Vlan1 is up, line protocol is up"):
            self.assert_missing(parse_counters("cisco_ios", "Gi2/0/7", f"{heading}\n{INPUT}", STAMP))
            self.assert_missing(ios(INPUT, heading, OUTPUT))
        self.assert_missing(ios(INPUT, IOS, OUTPUT))
        self.assert_missing(parse_counters("hp_procurve", "B9", f"{HP}0\nFCS Rx : 7", STAMP))
        self.assert_missing(parse_counters("ruckus_fastiron", "1/2/7", f"{IOS}\n{OUTPUT}", STAMP))

    def test_refused_unsupported_paged_or_empty_replies_hide_counts(self):
        for refusal in ("% Authorization failed.", "Permission denied", "Access denied",
                        "% Command authorization failed", "Insufficient privileges"):
            self.assert_missing(ios(INPUT, refusal), "refused")
        for unsupported in ("Invalid input: 1", "Unknown port", "% Invalid input detected", "% Unknown command"):
            self.assert_missing(ios(INPUT, unsupported), "unsupported")
        for reply in ("", "   ", IOS, f"{IOS}\n{INPUT}\n--More--", f"{IOS}\n{INPUT}\nPress any key to continue"):
            self.assert_missing(parse_counters("cisco_ios", "Gi2/0/7", reply, STAMP))

    def test_denial_wins_over_numbers_and_unsupported_messages(self):
        for denial in ("Command not permitted", "% Command not authorized", "Access is denied",
                       "Privilege level too low", "No access to this command", "Error: Permission denied"):
            with self.subTest(denial=denial):
                self.assert_missing(parse_counters("cisco_ios", "Gi2/0/7", denial, STAMP), "refused")
                self.assert_missing(ios(INPUT, denial), "refused")
                self.assert_missing(ios(INPUT, "Invalid command", denial), "refused")
                self.assertEqual(_problem("show optic", "Partial data\r" + denial), "Access refused")

    def test_names_and_descriptions_cannot_refuse_a_read(self):
        for name in ("Not Permitted", "Permission denied", "Not authorized", "Authorization failed"):
            with self.subTest(name=name):
                self.assertEqual(ios("Description: " + name, INPUT).crc, 12)
                self.assertEqual(_problem("show optic", "Description: " + name), "")
                switch = Mock()
                switch.send_command.side_effect = [
                    "Available:370.0(w) Used:166.2(w) Remaining:203.8(w)\n"
                    "Interface Admin Oper Power Device Class Max\n"
                    "                     (Watts)\n"
                    "--------- ------ ----------- ------- ------------------- ----- ----\n"
                    f"Gi1/0/1 auto on 15.4 {name} 3 30.0", "Invalid command"]
                power = collect_power("Cisco IOS", switch, lambda: False)
                self.assertEqual(power.samples[0].outcome, "Read")
                self.assertEqual(power.pools[0].budget, 370000)

    def test_only_recognised_ios_clear_ages_are_retained(self):
        label = 'Last clearing of "show interface" counters '
        for text, age in (("never", "never"), ("00:00:00", 0), ("01:02:03", 3723),
                          ("00:60:00", None), ("unavailable", None)):
            self.assertEqual(ios(label + text, INPUT).clear_age_seconds, age)
        self.assert_missing(ios(label + "never", label + "00:00:01", INPUT))
        self.assertIsNone(ios("Description: " + label + "00:00:01", INPUT).clear_age_seconds)

    def test_truncated_conflicting_or_unusable_counts_do_not_become_zero(self):
        self.assert_missing(ios("0 input errors, 1 C", "0 output errors,"))
        self.assert_missing(ios("Description: 12 input errors, 8 CRC", "1 CRC", "0 collisions"))
        self.assert_missing(ios("18446744073709551616 input errors, 1.5 CRC", "-8 output errors"))
        self.assert_missing(parse_counters("hp_procurve", "B9", f"{HP}\nFCS Rx : 1,2", STAMP))
        sample = ios(INPUT, INPUT.replace("12 CRC", "17 CRC"), "0 output errors, 0 collisions")
        self.assertIsNone(sample.crc)
        self.assertEqual((sample.status, sample.input_errors, sample.output_errors), ("ok", 17, 0))
        self.assertIsNone(ios("N/A input errors, 9 CRC").input_errors)
        self.assertEqual(ios("N/A input errors, 9 CRC").crc, 9)

    def test_reply_limits_are_applied_before_extracting_values(self):
        for tail in ("x" * 2049, "x\n" * 512, ("y" * 1024 + "\n") * 64):
            self.assert_missing(ios(INPUT, tail))

    def test_storage_requires_an_aware_time_and_valid_event_counts(self):
        with self.assertRaises(ValueError):
            CounterSample("B9", "2026-12-29T10:11:12", "show interfaces B9")
        for invalid in ({"clear_age_seconds": -1}, {"clear_age_seconds": True}, {"clear_age_seconds": "private"},
                        {"crc": True}, {"crc": -1}, {"input_errors": 3.2}, {"transitions": 1 << 64},
                        {"unit": "bytes"}, {"status": "unknown"}, {"status": "refused", "output_errors": 0}):
            with self.assertRaises(ValueError):
                CounterSample("B9", STAMP, "show interfaces B9", **invalid)
