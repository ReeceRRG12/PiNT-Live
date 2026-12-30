"""The switch list, what a poll is given, and how its results are kept."""

import unittest
from datetime import datetime

from pint_live import __version__
from pint_live.arp import ArpEntry, ArpTable
from pint_live.core.workspace import Workspace, parse_hosts
from pint_live.models import ParsedSwitchData, Poll, UnpolledSwitch


def _switch(host, name="SW"):
    return ParsedSwitchData(host=host, hostname=name, polled_at=datetime(2026, 12, 24, 9, 0))


def _workspace(*hosts):
    space = Workspace()
    space.username, space.password = "admin", "secret"
    space.add("\n".join(hosts))
    return space


def _outcomes(space, *results):
    """Pair a result, an error or nothing (not reached) with each row in turn."""
    return {
        switch.row_id: (None, result) if isinstance(result, str) else (result, None)
        for switch, result in zip(space.switches, results) if result is not None
    }


class SwitchListTests(unittest.TestCase):
    def test_pasted_addresses_are_split_and_repeats_dropped(self):
        self.assertEqual(
            parse_hosts("10.0.0.1, 10.0.0.2;CORE-01\n\n fd00::1\tcore-01 10.0.0.1", ["10.0.0.2"]),
            ["10.0.0.1", "CORE-01", "fd00::1"],
        )

    def test_adding_returns_only_the_new_switches(self):
        space = _workspace("10.0.0.1")
        added = space.add("10.0.0.1 10.0.0.2", "Cisco IOS")
        self.assertEqual([(switch.host, switch.vendor) for switch in added], [("10.0.0.2", "Cisco IOS")])
        self.assertEqual([switch.host for switch in space.switches], ["10.0.0.1", "10.0.0.2"])

    def test_an_address_can_keep_its_own_spelling_but_not_match_another(self):
        space = _workspace("core-01", "core-02")
        first = space.switches[0]
        self.assertFalse(space.is_listed("CORE-01", besides=first))
        self.assertTrue(space.is_listed("CORE-02", besides=first))

    def test_a_blank_username_or_password_uses_the_shared_one(self):
        space = _workspace("10.0.0.1")
        switch = space.switches[0]
        switch.username = "local"
        login = space.login(switch)
        self.assertEqual((login.username, login.password), ("local", "secret"))
        self.assertTrue(space.has_login(switch))
        space.password = ""
        self.assertFalse(space.has_login(switch))

    def test_passwords_stay_out_of_anything_printed(self):
        space = _workspace("10.0.0.1")
        space.switches[0].password = "hunter2"
        self.assertNotIn("hunter2", repr(space.switches))


class PollTests(unittest.TestCase):
    def test_jobs_are_a_snapshot_of_the_list(self):
        space = _workspace("10.0.0.1")
        space.protocol = "Telnet"
        job, = space.start()
        switch = space.switches[0]
        switch.host, switch.username, space.password = "10.0.0.9", "other", "changed"
        self.assertEqual((job["host"], job["device_type"]), ("10.0.0.1", "ruckus_fastiron_telnet"))
        self.assertEqual((job["credentials"].username, job["credentials"].password), ("admin", "secret"))

    def test_results_keep_the_order_of_the_list(self):
        space = _workspace("10.0.0.1", "10.0.0.2", "10.0.0.3")
        space.start()
        first, last = _switch("10.0.0.1"), _switch("10.0.0.3")
        outcomes = _outcomes(space, first, "Authentication failed", last)
        space.finish(dict(reversed(outcomes.items())))
        self.assertEqual(space.results, [first, last])
        self.assertEqual(space.unpolled, [UnpolledSwitch("10.0.0.2", "Authentication failed")])
        self.assertEqual(space.failed, {space.switches[1].row_id})
        self.assertTrue(space.unsaved)

    def test_retry_polls_only_failures_with_their_corrected_settings(self):
        space = _workspace("10.0.0.1", "10.0.0.2")
        space.start()
        good = _switch("10.0.0.1")
        space.finish(_outcomes(space, good, "Authentication failed"))
        space.switches[1].host, space.switches[1].password = "10.0.0.22", "right"
        job, = space.start(retry=True)
        self.assertEqual((job["host"], job["credentials"].password), ("10.0.0.22", "right"))
        fixed = _switch("10.0.0.22")
        space.finish({job["row_id"]: (fixed, None)})
        self.assertEqual((space.results, space.unpolled, space.failed), ([good, fixed], [], set()))

    def test_a_retry_that_never_reached_a_switch_keeps_its_failure(self):
        space = _workspace("10.0.0.1", "10.0.0.2")
        space.start()
        space.finish(_outcomes(space, "Timed out", "Refused"))
        space.start(retry=True)
        space.finish(_outcomes(space, None, "Connection failed"))
        self.assertEqual([item.reason for item in space.unpolled], ["Timed out", "Connection failed"])
        self.assertEqual(space.failed, {switch.row_id for switch in space.switches})
        self.assertFalse(space.unsaved, "nothing was collected")

    def test_a_changed_failure_is_part_of_the_poll_to_save(self):
        for host, reason in [("10.0.0.22", "Timed out"), ("10.0.0.2", "Refused")]:
            with self.subTest(host=host, reason=reason):
                space = _workspace("10.0.0.1", "10.0.0.2")
                space.start()
                space.finish(_outcomes(space, _switch("10.0.0.1"), "Timed out"))
                saved = space.poll
                space.unsaved = space.at_risk = False
                space.switches[1].host = host
                space.start(retry=True)
                space.finish(_outcomes(space, None, reason))
                self.assertEqual(saved.unpolled, [UnpolledSwitch("10.0.0.2", "Timed out")])
                self.assertEqual(space.poll.unpolled, [UnpolledSwitch(host, reason)])
                self.assertTrue(space.unsaved and space.at_risk)

    def test_identical_or_unreached_retries_leave_a_saved_poll_alone(self):
        space = _workspace("10.0.0.1", "10.0.0.2")
        space.start()
        space.finish(_outcomes(space, _switch("10.0.0.1"), "Timed out"))
        saved = space.poll
        space.unsaved = space.at_risk = False
        for host, reason in [("10.0.0.2", "Timed out"), ("10.0.0.22", None)]:
            space.switches[1].host = host
            space.start(retry=True)
            space.finish(_outcomes(space, None, reason))
            self.assertEqual(space.poll, saved)
            self.assertFalse(space.unsaved or space.at_risk)

    def test_a_stopped_poll_says_which_switches_it_never_reached(self):
        space = _workspace("10.0.0.1", "10.0.0.2")
        space.start()
        space.finish(_outcomes(space, _switch("10.0.0.1"), None))
        self.assertEqual(space.unpolled, [UnpolledSwitch("10.0.0.2", "The poll was stopped first")])
        self.assertEqual(space.failed, set(), "Retry is for failures")

    def test_two_rows_with_the_same_address_keep_both_results(self):
        space = _workspace("10.0.0.1", "10.0.0.2")
        space.switches[1].host = "10.0.0.1"
        space.start()
        one, two = _switch("10.0.0.1", "ONE"), _switch("10.0.0.1", "TWO")
        space.finish(_outcomes(space, one, two))
        self.assertEqual(space.results, [one, two])

    def test_a_new_poll_replaces_the_last_one(self):
        space = _workspace("10.0.0.1")
        space.start()
        space.finish(_outcomes(space, _switch("10.0.0.1")))
        space.start()
        self.assertEqual((space.results, space.unsaved, space.failed), ([], False, set()))

    def test_removing_a_failed_switch_leaves_nothing_to_retry(self):
        space = _workspace("10.0.0.1")
        space.start()
        space.finish(_outcomes(space, "Timed out"))
        space.remove(list(space.switches))
        self.assertEqual((space.failed, space.start(retry=True)), (set(), []))
        self.assertEqual([item.host for item in space.unpolled], ["10.0.0.1"], "the poll still lists it")

    def test_a_failed_switch_put_back_on_the_list_can_be_retried(self):
        space = _workspace("10.0.0.1", "10.0.0.2")
        space.start()
        space.finish(_outcomes(space, "Timed out", _switch("10.0.0.2")))
        failed = space.switches[0]
        space.remove([failed])
        space.switches.insert(0, failed)
        self.assertEqual([job["host"] for job in space.start(retry=True)], ["10.0.0.1"])

    def test_results_are_at_risk_until_they_are_kept_or_replaced(self):
        space = _workspace("10.0.0.1", "10.0.0.2")
        space.start()
        space.finish(_outcomes(space, _switch("10.0.0.1"), "Timed out"))
        self.assertTrue(space.at_risk)
        space.at_risk = False       # exported
        results = space.results
        space.start(retry=True)
        space.finish(_outcomes(space, None, "Timed out"))
        self.assertFalse(space.at_risk, "the retry added nothing")
        self.assertIs(space.results, results, "which an export may be writing")
        space.start(retry=True)
        space.finish(_outcomes(space, None, _switch("10.0.0.2")))
        self.assertTrue(space.at_risk)
        space.open(Poll([_switch("10.0.0.5")]))
        self.assertFalse(space.at_risk)

    def test_a_switch_removed_while_it_was_polled_cannot_be_retried(self):
        space = _workspace("10.0.0.1")
        space.start()
        outcomes = _outcomes(space, "Timed out")
        space.remove(list(space.switches))
        space.finish(outcomes)
        self.assertEqual(space.failed, set())


class SavedPollTests(unittest.TestCase):
    def test_opening_a_poll_keeps_its_version_and_ends_retries(self):
        space = _workspace("10.0.0.1")
        space.start()
        space.finish(_outcomes(space, "Timed out"))
        saved = Poll([_switch("10.0.0.5")], [UnpolledSwitch("10.0.0.6", "Refused")], "0.9.1")
        space.open(saved)
        self.assertEqual(space.poll, saved)
        self.assertEqual((space.opened, space.unsaved, space.failed), (True, False, set()))
        space.start()
        self.assertEqual((space.opened, space.app_version), (False, __version__))


class AddressTests(unittest.TestCase):
    def test_files_add_up_and_empty_ones_change_nothing(self):
        space = Workspace()
        space.add_addresses(ArpTable())
        self.assertIsNone(space.addresses)
        space.add_addresses(ArpTable(entries=[ArpEntry("10.0.0.5", "001122334455")]))
        space.add_addresses(ArpTable(entries=[ArpEntry("10.0.0.6", "001122334466")]))
        self.assertEqual(len(space.addresses), 2)


if __name__ == "__main__":
    unittest.main()
