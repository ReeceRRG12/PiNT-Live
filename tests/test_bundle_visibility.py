import unittest


class DataChecks(unittest.TestCase):
    def test_unknown_aggregate_cannot_establish_member_carriage(self):
        from scripts.av_example import STAGE, sample, stage
        from pint_live.av.report import analyse, FAULT
        replies = stage(False)
        replies["show etherchannel summary"] = "% Authorization failed"
        poll = sample(replies={STAGE: replies}, selected=[STAGE])
        faults = [f for f in analyse(poll).findings if f.level == FAULT and f.sheet == "QoS"]
        self.assertFalse(any(f.vlan == "30" for f in faults))

    def test_member_modifier_cannot_supply_a_missing_base_list(self):
        from pint_live.collectors.cisco_ios import RawSwitchData
        from pint_live.parsers.cisco_ios import parse

        member = " channel-group 2 mode active"
        add = " switchport trunk allowed vlan add 20"
        for lines in ([member, add], [add, member]):
            raw = RawSwitchData("lab", interfaces_output="Gi1 connected trunk full 1000",
                                privilege_output="Current privilege level is 15",
                                running_config_output="\n".join(["interface Gi1", *lines, "!", "end"]))
            self.assertEqual(parse(raw).interfaces[0].tagged_vlans, "")
