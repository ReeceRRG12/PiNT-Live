import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from openpyxl import load_workbook

from pint_live.exporters.excel import export
from pint_live.parsers.ruckus import parse


def _raw(config, ports=("1/1/1", "1/1/20", "1/1/21"), lag_output=""):
    return SimpleNamespace(
        host="192.0.2.2",
        version_output="System Name: CORE-01",
        interfaces_output="".join(
            f"{port:<8}Up      Forward Full 1G    None  No  1    0   cc4e.24ab.cdef\n"
            for port in ports
        ),
        mac_table_output="",
        lag_output=lag_output,
        running_config_output=config,
    )


class RuckusVlanNameTests(unittest.TestCase):
    def test_vlan_names_are_read_in_full(self):
        for header, expected in [
            ("vlan 10 name USERS by port", "USERS"),
            ('vlan 10 name "Guest WiFi" by port', "Guest WiFi"),
            ('vlan 10 name "USERS" by port', "USERS"),
            ('vlan 10 name "Desk by port 4" by port', "Desk by port 4"),
            ("vlan 10 name Guest WiFi by port", "Guest WiFi"),
            ("vlan 10 name USERS", "USERS"),
            ("vlan 10 by port", ""),
            ("vlan 10", ""),
        ]:
            with self.subTest(header=header):
                data = parse(_raw(f"{header}\n untagged ethe 1/1/1\n!\n"))
                self.assertEqual([(v.vlan_id, v.name) for v in data.vlans], [("10", expected)])
                self.assertEqual(
                    data.interfaces[0].untagged_vlan, f"10 ({expected})" if expected else "10",
                )


class RuckusReportedPvidTests(unittest.TestCase):
    CONFIG = (
        "vlan 1 name DEFAULT-VLAN by port\n!\n"
        "vlan 10 name USERS by port\n untagged ethe 1/1/20\n!\n"
        "vlan 20 name SERVERS by port\n tagged ethe 1/1/21\n!\n"
    )

    def test_unlisted_port_uses_the_pvid_the_switch_reported(self):
        ports = {i.port: (i.untagged_vlan, i.tagged_vlans) for i in parse(_raw(self.CONFIG)).interfaces}
        self.assertEqual(ports, {
            "1/1/1": ("1 (DEFAULT-VLAN)", ""),
            "1/1/20": ("10 (USERS)", ""),
            "1/1/21": ("", "20 (SERVERS)"),
        })

    def test_tagged_or_missing_pvid_is_not_reported_as_an_untagged_vlan(self):
        for tag, pvid in [("Yes", "1"), ("No", "N/A"), ("No", "None")]:
            with self.subTest(tag=tag, pvid=pvid):
                raw = _raw(self.CONFIG, ports=("1/1/1",))
                raw.interfaces_output = raw.interfaces_output.replace("No  1 ", f"{tag}  {pvid} ")
                interface = parse(raw).interfaces[0]
                self.assertEqual((interface.tag, interface.pvid), (tag, pvid))
                self.assertEqual(interface.untagged_vlan, "")


_LAG = "lag UPLINK dynamic id 6\n ports ethe 1/1/20 to 1/1/21\n!\n"


class RuckusLagMemberVlanTests(unittest.TestCase):
    def _vlans(self, data):
        return {i.port: (i.untagged_vlan, i.tagged_vlans) for i in data.interfaces}

    def test_member_ports_receive_their_lags_vlans(self):
        data = parse(_raw(
            _LAG
            + "vlan 1 name DEFAULT-VLAN by port\n untagged ethe 1/1/1 lag 6\n!\n"
            + "vlan 20 name SERVERS by port\n tagged lag 6\n!\n"
            + "vlan 36 name Dante by port\n tagged ethe 1/1/1 lag 5 to 7\n!\n"
        ))
        member = ("1 (DEFAULT-VLAN)", "20 (SERVERS), 36 (Dante)")
        self.assertEqual(self._vlans(data), {
            "1/1/1": ("1 (DEFAULT-VLAN)", "36 (Dante)"),
            "1/1/20": member,
            "1/1/21": member,
        })
        self.assertEqual((data.lags[0].untagged_vlan, data.lags[0].tagged_vlans), member)

    def test_members_known_only_from_show_lag_are_included(self):
        data = parse(_raw(
            "vlan 20 name SERVERS by port\n tagged lag 6\n!\n",
            lag_output='=== LAG "UPLINK" ID 6 (dynamic Deployed) ===\n   Ports: e 1/1/20 to 1/1/21\n',
        ))
        self.assertEqual(self._vlans(data)["1/1/21"], ("", "20 (SERVERS)"))
        # Not listed under any VLAN, so the PVID the switch reported is used.
        self.assertEqual(self._vlans(data)["1/1/1"], ("1", ""))

    def test_vlan_listing_both_the_lag_and_its_ports_is_reported_once(self):
        data = parse(_raw(
            _LAG + "vlan 20 name SERVERS by port\n tagged ethe 1/1/20 to 1/1/21 lag 6\n!\n"
        ))
        self.assertEqual(self._vlans(data)["1/1/20"], ("", "20 (SERVERS)"))

    def test_member_vlans_reach_the_exported_port_sheet(self):
        data = parse(_raw(_LAG + 'vlan 20 name "Guest WiFi" by port\n tagged lag 6\n!\n'))
        with tempfile.TemporaryDirectory() as folder:
            path = export([data], Path(folder) / "out.xlsx")
            workbook = load_workbook(path)
            sheet = workbook["CORE-01"]
            column = [cell.value for cell in sheet[4]].index("Tagged VLANs")
            rows = {row[0]: row[column] for row in sheet.iter_rows(min_row=5, values_only=True)}
            workbook.close()
        self.assertEqual(rows["1/1/20"], "20 (Guest WiFi)")
        self.assertEqual(rows["1/1/21"], "20 (Guest WiFi)")


if __name__ == "__main__":
    unittest.main()
