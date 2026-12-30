import unittest


class DataChecks(unittest.TestCase):
    def test_vlan_override_beats_a_global_fast_leave_observation(self):
        from pint_live.av.models import Igmp
        from pint_live.av.report import Report, _fast_leave
        from types import SimpleNamespace
        end = SimpleNamespace(switch=None, up=True, port="Gi1", rows=[], peers=[], label="lab", carries=lambda _: True,
                              shared=lambda _: "Switch", role="Switch")
        report = Report()
        _fast_leave(report, "20", [end], Igmp(fast_leave="Disabled"), Igmp(observed_fast_leave="Enabled"))
        self.assertFalse(report.findings)
