"""Round-trip saved polls and refuse files that cannot be trusted."""

import json
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from pint_live.models import (
    InterfaceEntry, LagEntry, MacEntry, NeighborEntry, ParsedSwitchData, Poll,
    UnpolledSwitch, VlanEntry,
)
from pint_live.saved_poll import SavedPollError, load_poll, save_poll


def _poll():
    return Poll(
        switches=[ParsedSwitchData(
            host="192.0.2.1", hostname="Büro-SW", model="ICX", firmware="09.0.10",
            interfaces=[InterfaceEntry("1/1/1", "Up", "Forward", "Full", "1G", "No", "1", "=1+1", "10 (USERS)", "20")],
            mac_table=[MacEntry("0000.0000.0001", "1/1/1", "10", "Dynamic")],
            vlans=[VlanEntry("10", "USERS", ["1/1/2"], ["1/1/1"], ["1"], [])],
            lags=[LagEntry(
                "1", "UPLINK", "Dynamic", True, "lg1", members=["1/1/1"], member_states={"1/1/1": "Up"},
                link="Up", state="Forward", duplex="Full", speed="1G",
            )],
            neighbors=[NeighborEntry("LLDP", "1/1/1", "CORE", "192.0.2.250", "1/1/48")],
            raw_outputs={"show running-config": "enable super-user-password SECRET-HASH"},
            polled_at=datetime(2026, 10, 13, 14, 12, 18, 5), warnings=["show lag was refused"],
        )],
        unpolled=[UnpolledSwitch("192.0.2.2", "Authentication failed")],
        app_version="1.2.3",
    )


class SavedPollTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.folder / "poll.json"

    def _document(self, **changes):
        save_poll(_poll(), self.path)
        document = json.loads(self.path.read_text(encoding="utf-8"))
        document.update(changes)
        self.path.write_text(json.dumps(document), encoding="utf-8")
        return document

    def test_everything_except_raw_output_survives(self):
        poll = _poll()
        self.assertEqual(save_poll(poll, self.path), self.path)
        self.assertNotIn("SECRET-HASH", self.path.read_text(encoding="utf-8"))
        loaded = load_poll(self.path)
        switch = poll.switches[0]
        # The time gains its UTC offset but stays the same moment.
        expected = replace(switch, raw_outputs={}, polled_at=switch.polled_at.astimezone())
        self.assertEqual(loaded, replace(poll, switches=[expected]))
        self.assertEqual(loaded.taken_at, poll.taken_at)
        self.assertTrue(switch.raw_outputs, "saving must not alter the results on screen")
        self.assertEqual([item.name for item in self.folder.iterdir()], ["poll.json"])

    def test_time_from_another_timezone_is_shown_in_local_time(self):
        document = self._document()
        document["switches"][0]["polled_at"] = "2026-10-13T14:12:18+09:00"
        self.path.write_text(json.dumps(document), encoding="utf-8")
        moment = datetime(2026, 10, 13, 14, 12, 18, tzinfo=timezone(timedelta(hours=9)))
        taken = load_poll(self.path).taken_at
        self.assertEqual(taken, moment)
        self.assertEqual(taken.utcoffset(), moment.astimezone().utcoffset())

    def test_failed_save_leaves_the_previous_file_untouched(self):
        self.path.write_text("earlier baseline", encoding="utf-8")
        with patch.object(Path, "replace", side_effect=PermissionError("in use")):
            with self.assertRaises(PermissionError):
                save_poll(_poll(), self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "earlier baseline")
        self.assertEqual([item.name for item in self.folder.iterdir()], ["poll.json"])

    def test_voice_setting_and_lag_pvid_round_trip_and_older_polls_can_omit_them(self):
        poll = _poll()
        switch = poll.switches[0]
        switch.lags[0].pvid = "10"
        for setting in ("30 (Voice)", "", None):
            with self.subTest(setting=setting):
                switch.interfaces[0].voice_vlan = setting
                loaded = load_poll(save_poll(poll, self.path)).switches[0]
                self.assertEqual(loaded.interfaces[0].voice_vlan, setting)
                self.assertEqual(loaded.ports_and_lags[-1].pvid, "10")

        document = self._document(app_version="1.0.1")
        port = document["switches"][0]["interfaces"][0]
        del port["voice_vlan"], document["switches"][0]["lags"][0]["pvid"]
        self.path.write_text(json.dumps(document), encoding="utf-8")
        loaded = load_poll(self.path).switches[0]
        self.assertIsNone(loaded.interfaces[0].voice_vlan)
        self.assertEqual(loaded.lags[0].pvid, "")

        port["voice_vlan"] = 30
        self.path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaises(SavedPollError):
            load_poll(self.path)

    def test_older_and_newer_fields_are_tolerated(self):
        document = self._document()
        del document["unpolled"], document["switches"][0]["lags"]
        document["switches"][0]["added_later"] = {"any": "thing"}
        self.path.write_text(json.dumps(document), encoding="utf-8-sig")
        loaded = load_poll(self.path)
        self.assertEqual((loaded.unpolled, loaded.switches[0].lags), ([], []))

    def test_lag_in_an_older_poll_takes_its_link_from_its_ports(self):
        document = self._document()
        switch = document["switches"][0]
        for name in ("link", "state", "duplex", "speed"):
            del switch["lags"][0][name]
        for link, expected in (("Up", "Up"), ("Down", "Down"), ("Disabled", "Down"), ("", ""), ("Unknown", "")):
            with self.subTest(link=link):
                switch["interfaces"][0]["link"] = link
                self.path.write_text(json.dumps(document), encoding="utf-8")
                row = load_poll(self.path).switches[0].ports_and_lags[-1]
                self.assertEqual((row.port, row.link, row.speed, row.description), ("lg1", expected, "", "UPLINK"))

    def test_lag_an_older_poll_left_unnamed_is_matched_to_its_macs(self):
        document = self._document()
        switch = document["switches"][0]
        switch["lags"][0]["interface"] = ""
        # Older FastIron lists the MACs against a port, so that LAG has no row.
        for port, expected in (("lg1", ["1/1/1", "lg1"]), ("1/1/1", ["1/1/1"])):
            with self.subTest(port=port):
                switch["mac_table"][0]["port"] = port
                self.path.write_text(json.dumps(document), encoding="utf-8")
                rows = load_poll(self.path).switches[0].ports_and_lags
                self.assertEqual([row.port for row in rows], expected)

    def test_newer_format_asks_for_an_update(self):
        self._document(format_version=2)
        with self.assertRaisesRegex(SavedPollError, "newer version of PiNT Live"):
            load_poll(self.path)

    def test_other_files_are_not_mistaken_for_polls(self):
        for content in (b"", b"not json", b"[]", b'"text"', b'{"switches": []}', b"PK\x03\x04\xff\xfe", b"[" * 200_000):
            with self.subTest(content=content[:20]):
                self.path.write_bytes(content)
                with self.assertRaisesRegex(SavedPollError, "not a saved PiNT Live poll"):
                    load_poll(self.path)
        with self.assertRaisesRegex(SavedPollError, "Could not open the file"):
            load_poll(self.folder / "missing.json")

    def test_damaged_polls_are_refused_rather_than_partly_loaded(self):
        switch = self._document()["switches"][0]
        for name, switches in [
            ("no switches", []), ("not a list", {}), ("not a switch", ["SW-01"]), ("no host", [{}]),
            ("no time", [{**switch, "polled_at": None}]), ("bad time", [{**switch, "polled_at": "yesterday"}]),
            ("missing time", [{key: value for key, value in switch.items() if key != "polled_at"}]),
            ("wrong type", [{**switch, "hostname": 7}]), ("bad port", [{**switch, "interfaces": [{"port": "1/1/1"}]}]),
            ("bad list", [{**switch, "warnings": "text"}]),
            ("bad LAG", [{**switch, "lags": [{"lag_id": "one"}]}]),
        ]:
            with self.subTest(name):
                self._document(switches=switches)
                with self.assertRaisesRegex(SavedPollError, "damaged"):
                    load_poll(self.path)


if __name__ == "__main__":
    unittest.main()
