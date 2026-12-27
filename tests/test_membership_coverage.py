import unittest


class DataChecks(unittest.TestCase):
    def test_missing_vlan_list_cannot_create_a_no_querier_fault(self):
        from scripts.av_example import STAGE, BOOTH, sample, stage, booth
        from pint_live.av.report import analyse, FAULT
        replies = stage(True)
        for cmd in replies:
            if cmd.startswith("show ip igmp") or cmd == "show vlan brief":
                replies[cmd] = "% Authorization failed"
        replies["show running-config"] = ("Current configuration\nhostname STAGE\nvlan 20\n!\n"
                                          "interface GigabitEthernet1/0/3\n switchport mode trunk\n!\nend")
        poll = sample(replies={STAGE:replies, BOOTH:booth(False)}, selected=[STAGE,BOOTH])
        self.assertNotIn("No active querier seen", [f.check for f in analyse(poll).findings
                                                  if f.vlan == "30" and f.level == FAULT])
