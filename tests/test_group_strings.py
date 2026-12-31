"""Examples of the group evidence carried by saved AV polls."""

import unittest

from pint_live.av.group_strings import Group, decode_group, port_list


class GroupStringTests(unittest.TestCase):
    def test_legacy_vendor_formats(self):
        for text, ports in (
            ("239.1.2.3 (Gi1/0/1, Po2)", ("Gi1/0/1", "Po2")),
            ("239.1.2.3 (Fif1/0/1, FourHundredGigE1/0/2)", ("Fif1/0/1", "FourHundredGigE1/0/2")),
            ("239.1.2.3 on 1/2/4:1", ("1/2/4:1",)),
            ("239.1.2.3 on 1/1/2", ("1/1/2",)),
            ("239.1.2.3 on lg6", ("lg6",)),
            ("239.1.2.3 on Trk1,A2", ("Trk1", "A2")),
            ("239.1.2.3 (ports unknown)", ()),
            ("239.1.2.3", ()),
        ):
            with self.subTest(text=text):
                self.assertEqual(decode_group(text), Group("239.1.2.3", ports=ports))

    def test_source_is_separate_from_the_group_and_survives_unknown_ports(self):
        self.assertEqual(decode_group("(*, 239.20.0.1) on Po5"), Group("239.20.0.1", "*", ("Po5",)))
        self.assertEqual(decode_group("239.20.0.1 excluding 192.0.2.8 on lg6"),
                         Group("239.20.0.1", "Exclude 192.0.2.8", ("lg6",)))
        self.assertIsNone(decode_group("239.20.0.1 excluding 239.20.0.2 on lg6"))
        pair = "(192.0.2.7, 232.1.2.3)"
        self.assertEqual(decode_group(pair), Group("232.1.2.3", "192.0.2.7"))
        self.assertEqual(decode_group(pair + " on Gi1/0/1,\n  Po2, Gi1/0/1"),
                         Group("232.1.2.3", "192.0.2.7", ("Gi1/0/1", "Po2")))

    def test_keep_switch_spelling_for_inventory_resolution(self):
        ports = ("GigabitEthernet1/0/1", "Port-channel7", "Te3/1", "e1/1/4", "Ethernet 1/1/1", "1/A4")
        self.assertEqual(port_list(", ".join(ports)), ports)

    def test_expand_only_same_prefix_hp_ranges(self):
        self.assertEqual(port_list("A1-A3,1/4-1/5,Trk2-Trk3,8-9,A3"),
                         ("A1", "A2", "A3", "1/4", "1/5", "Trk2", "Trk3", "8", "9"))
        for text in ("A1-B2", "A1-2", "1/1-2/3", "A4-A2", "Gi1-Gi3", "1-4097", "1-4096,7"):
            with self.subTest(text=text):
                self.assertIsNone(port_list(text))

    def test_router_keyword_is_never_a_member(self):
        self.assertEqual(port_list("Po6, Router"), ("Po6", "Router"))
        self.assertEqual(port_list("router"), ("Router",))
        self.assertIsNone(decode_group("239.1.2.3 (Po6, Router)"))

    def test_ambiguous_or_partial_strings_stay_unclassified(self):
        for text in (
            "", "None", "192.0.2.4 on Po6", "239.1.2.256", "239.01.2.3",
            "(0.0.0.0, 232.1.2.3)", "(239.1.2.3, 232.1.2.3)", "(192.0.2.1, 192.0.2.2)",
            "239.1.2.3 on", "239.1.2.3 (Gi1, )", "239.1.2.3 (Gi1, note2)",
            "239.1.2.3 on A1-B4", "239.1.2.3 (Gi1) trailing text",
            "239.1.2.3 on Gi1\n239.1.2.4 on Gi2", "239.1.2.3 on 192.0.2.4",
        ):
            with self.subTest(text=text):
                self.assertIsNone(decode_group(text))
