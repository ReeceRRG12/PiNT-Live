import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from openpyxl import load_workbook

from pint_live import workspace_schema
from pint_live.av import ruckus as ruckus_av
from pint_live.av.topology import port_key
from pint_live.exporters.excel import export
from pint_live.models import NeighborEntry
from pint_live.parsers.ruckus import parse
from pint_live.port_rows import port_rows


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


class RuckusVersionTests(unittest.TestCase):
    def test_stackable_and_existing_hardware_labels_keep_the_full_model(self):
        for model in ("Stackable ICX7150-24P", "ICX7450-48", "Ruckus ICX 8200"):
            with self.subTest(model=model):
                raw = _raw("")
                raw.version_output = f"System Name: EDGE\n  HW: {model}\n SW: Version 09.0.10h"
                switch = parse(raw)
                self.assertEqual((switch.hostname, switch.model, switch.firmware),
                                 ("EDGE", model, "09.0.10h"))


class RuckusMacTableTests(unittest.TestCase):
    def test_macs_in_an_unknown_layout_are_reported(self):
        raw = _raw("")
        raw.mac_table_output = (
            "MAC-Address     Port  Type    VLAN\n0000.0000.0001  1/1/1 Dynamic 10\n"
            "10  0000.0000.0002  1/1/20  Dynamic\n"
        )
        data = parse(raw)
        self.assertEqual([entry.mac for entry in data.mac_table], ["0000.0000.0001"])
        self.assertEqual(data.warnings, ["show mac-address had 1 entry that could not be read"])


class RuckusLldpTests(unittest.TestCase):
    def _neighbours(self, output):
        raw = _raw("")
        raw.lldp_neighbors_output = output
        return parse(raw).neighbors

    def test_typed_ids_fill_in_for_missing_names_and_descriptions(self):
        self.assertEqual(self._neighbours("""
Local port: 1/1/1
  Neighbor: 0200.0000.0002, TTL 90 seconds
  + Chassis ID (MAC address): 0200.0000.0001
  + Port ID (MAC address): 0200.0000.0002
  + System name: Not advertised
  + Port description: ""
Local port: 1/1/20
  + Chassis ID (locally assigned): "core-2"
  + Port ID (interface name): "Gi1/0/2"
"""), [
            NeighborEntry("LLDP", "1/1/1", "0200.0000.0001", remote_port="0200.0000.0002",
                          port_id="0200.0000.0002", port_source="Port ID (MAC address)"),
            NeighborEntry("LLDP", "1/1/20", "core-2", remote_port="Gi1/0/2",
                          port_id="Gi1/0/2", port_source="Port ID (interface name)"),
        ])

    def test_long_text_wrapped_with_backslashes_is_joined(self):
        """Layout from an older Brocade in the public ntc-templates captures."""
        first, second = self._neighbours("""
Local port: 1/1/1
  Neighbor: 0200.0000.0002, TTL 90 seconds
    + Port description    : "A label that is far too long to fit on one line\\
                             of the reply"
    + System name         : "EDGE"
    + System description  : "Example 24G Switch, revision W.14.\\
                             72, ROM W.14.06 (/ws/build/qaof\\
                             f/code)"
    + System capabilities : bridge, router
Local port: 1/1/20
  Neighbor: 0200.0000.0003, TTL 90 seconds
    + System description  : "Cut off at the end\\
    + System name         : "OTHER"
""")
        self.assertEqual(first.platform, "Example 24G Switch, revision W.14.72, ROM W.14.06 (/ws/build/qaoff/code)")
        self.assertEqual(first.port_description, "A label that is far too long to fit on one lineof the reply")
        self.assertEqual((first.device_id, first.capabilities), ("EDGE", "bridge, router"))
        self.assertEqual(second.device_id, "OTHER")

    def test_neighbours_sharing_a_local_port_keep_their_own_details(self):
        self.assertEqual(self._neighbours("""
Local port: 1/1/1
  Neighbor: 0200.0000.0002, TTL 90 seconds
  + Chassis ID (MAC address): 0200.0000.0001
  + Port ID (MAC address): 0200.0000.0002
  + System name: "phone"
  + Port description: "uplink"
  + System capabilities: Telephone
  - Management address (IPv4): 192.0.2.10
  Neighbor: 0200.0000.0004, TTL 60 seconds
  + Chassis ID (MAC address): 0200.0000.0003
  + Port ID (MAC address): 0200.0000.0004
  + System description: "workstation"
"""), [
            NeighborEntry("LLDP", "1/1/1", "phone", "192.0.2.10", "uplink", capabilities="Telephone",
                          port_id="0200.0000.0002", port_source="Port ID (MAC address)",
                          port_description="uplink", issue="Unverified port description"),
            NeighborEntry("LLDP", "1/1/1", "0200.0000.0003", remote_port="0200.0000.0004",
                          port_id="0200.0000.0004", port_source="Port ID (MAC address)",
                          platform="workstation"),
        ])

    def test_repeated_chassis_ids_start_new_neighbours_even_without_a_neighbor_line(self):
        for label in ("Chassis ID", "Chassis ID (MAC address)"):
            with self.subTest(label=label):
                self.assertEqual(self._neighbours(f"""
Local port: 1/1/1
  {label}: 0200.0000.0021
  System name: ONE
  Port ID (MAC address): 0200.0000.0011
  {label}: 0200.0000.0022
  System name: TWO
  Port ID (MAC address): 0200.0000.0012
"""), [
                    NeighborEntry("LLDP", "1/1/1", "ONE", remote_port="0200.0000.0011",
                                  port_id="0200.0000.0011", port_source="Port ID (MAC address)"),
                    NeighborEntry("LLDP", "1/1/1", "TWO", remote_port="0200.0000.0012",
                                  port_id="0200.0000.0012", port_source="Port ID (MAC address)"),
                ])

    def test_blank_line_before_management_address_does_not_create_a_neighbour(self):
        self.assertEqual(self._neighbours("""
Local port: 1/1/1
  Neighbor: 0200.0000.0002, TTL 90 seconds
  + System name: "phone"

  - Management address (IPv4): 192.0.2.10
"""), [NeighborEntry("LLDP", "1/1/1", "phone", "192.0.2.10")])

    def test_separators_keep_the_port_until_the_next_local_heading(self):
        self.assertEqual(self._neighbours("""
Local port: 1/1/1
  Neighbor: 0200.0000.0001, TTL 90 seconds
  + System name: "first"

  ----------------------
  Neighbor: 0200.0000.0002, TTL 60 seconds
  + System name: "second"
Local port: 1/1/20
Local port: 1/1/21
  Chassis ID: third
  Port ID: eth0
"""), [
            NeighborEntry("LLDP", "1/1/1", "first"),
            NeighborEntry("LLDP", "1/1/1", "second"),
            NeighborEntry("LLDP", "1/1/21", "third", remote_port="eth0", port_source="Remote port"),
        ])

    def test_fields_without_a_valid_local_port_are_not_assigned_to_the_next_port(self):
        self.assertEqual(self._neighbours("""
Neighbor: 0200.0000.0001, TTL 90 seconds
  + System name: "orphan"
Local port: 1/1/1
  + Chassis ID: "first"
Local port:
  + System name: "orphan"
Local port: 1/1/20
  + Chassis ID: "second"
"""), [
            NeighborEntry("LLDP", "1/1/1", "first"),
            NeighborEntry("LLDP", "1/1/20", "second"),
        ])


class RuckusNeighbourTests(unittest.TestCase):
    """Layouts from the FastIron command references for 08.0.30 and 08.0.60."""

    def _neighbours(self, output):
        raw = _raw("")
        raw.cdp_neighbors_output = output
        return [
            (item.local_port, item.device_id, item.management_ip, item.remote_port, item.platform, item.capabilities)
            for item in parse(raw).neighbors
        ]

    def test_cisco_neighbour(self):
        self.assertEqual(self._neighbours("""Device ID: Router
Entry address(es):
  IP address: 192.0.2.143
Platform: cisco RSP4, Capabilities: Router
Interface: Eth 1/1/1, Port ID (outgoing port): FastEthernet5/0/0
Holdtime : 150 seconds
Version :
Cisco Internetwork Operating System Software
IOS (tm) RSP Software (RSP-JSV-M), Version 12.0(5)T1, RELEASE SOFTWARE (fc1)
Interface: Eth 9/9/9, printed by nobody
"""), [("1/1/1", "Router", "192.0.2.143", "FastEthernet5/0/0", "cisco RSP4", "Router")])

    def test_fastiron_neighbour(self):
        self.assertEqual(self._neighbours("""Device ID: FastIronB configured as default VLAN1, tag-type8100
Entry address(es):
  IP address: 192.0.2.13
Platform: FastIron Router, Capabilities: Router
Interface: Eth 2/9
Port ID (outgoing port): Eth 2/9 is TAGGED in following VLAN(s):
9 10 11
Holdtime : 176 seconds
Version :
Foundry, Inc. Router, IronWare Version 07.6.01b1T53
"""), [("2/9", "FastIronB", "192.0.2.13", "Eth 2/9", "FastIron Router", "Router")])

    def test_nothing_heard_is_not_a_warning(self):
        raw = _raw("")
        raw.cdp_neighbors_output = "No entries found."
        self.assertEqual((parse(raw).neighbors, parse(raw).warnings), ([], []))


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

    def test_reported_pvid_fills_only_missing_untagged_memberships(self):
        ports = {i.port: (i.untagged_vlan, i.tagged_vlans) for i in parse(_raw(self.CONFIG)).interfaces}
        self.assertEqual(ports, {
            "1/1/1": ("1 (DEFAULT-VLAN)", ""),
            "1/1/20": ("10 (USERS)", ""),
            "1/1/21": ("1 (DEFAULT-VLAN)", "20 (SERVERS)"),
        })

    def test_tagged_port_keeps_its_reported_pvid_even_without_a_configuration(self):
        raw = _raw("", ports=("1/1/1",))
        raw.interfaces_output = raw.interfaces_output.replace("No  1 ", "Yes  35 ")
        self.assertEqual(parse(raw).interfaces[0].untagged_vlan, "35")

    def test_invalid_or_missing_pvid_is_not_reported_as_an_untagged_vlan(self):
        for tag, pvid in [("No", "N/A"), ("No", "None"), ("Yes", "N/A"), ("Yes", "0"),
                          ("No", "4095"), ("Yes", "65535"), ("Yes", "10x")]:
            with self.subTest(tag=tag, pvid=pvid):
                raw = _raw(self.CONFIG, ports=("1/1/1",))
                raw.interfaces_output = raw.interfaces_output.replace("No  1 ", f"{tag}  {pvid} ")
                interface = parse(raw).interfaces[0]
                self.assertEqual((interface.tag, interface.pvid), (tag, pvid))
                self.assertEqual(interface.untagged_vlan, "")

    def test_special_default_vlan_requires_an_explicit_vlan_definition(self):
        raw = _raw("vlan 4095 name DEFAULT-VLAN by port\n!\n", ports=("1/1/1",))
        raw.interfaces_output = raw.interfaces_output.replace("No  1 ", "Yes 4095 ")
        self.assertEqual(parse(raw).interfaces[0].untagged_vlan, "4095 (DEFAULT-VLAN)")

    def test_impossible_exclusion_ranges_do_not_hide_a_reported_pvid(self):
        raw = _raw("vlan 1 by port\n no untagged ethe 1/1/1 to 1/1/5000 lag 1 to 5000\n!\n",
                   ports=("1/1/20",))
        raw.interfaces_output += "lg6 Up Forward Full 2G 6 Yes 10 0 0200.0000.0001\n"
        self.assertEqual([i.untagged_vlan for i in parse(raw).ports_and_lags], ["1", "10"])

    def test_purely_tagged_ports_stay_blank_despite_a_numeric_pvid(self):
        raw = _raw(
            "vlan 1 name DEFAULT-VLAN by port\n no untagged ethernet 1/1/2 to 1/1/3\n!\n"
            "vlan 20 by port\n tagged ethe 1/1/1 to 1/1/4\n!\n",
            ports=("1/1/1", "1/1/2", "1/1/3", "1/1/4"),
        )
        raw.interfaces_output = raw.interfaces_output.replace("No  1 ", "Yes  1 ")
        # A VLAN already listed as tagged cannot also be the untagged fallback.
        raw.interfaces_output = raw.interfaces_output.replace("Yes  1 ", "Yes  20 ", 1)
        rows = parse(raw).interfaces
        self.assertEqual([i.untagged_vlan for i in rows], ["", "", "", "1 (DEFAULT-VLAN)"])
        self.assertEqual([i.tagged_vlans for i in rows], ["20"] * 4)


_LAG = "lag UPLINK dynamic id 6\n ports ethe 1/1/20 to 1/1/21\n!\n"


class RuckusLagInterfaceTests(unittest.TestCase):
    def test_lag_and_members_keep_reported_pvid_and_respect_explicit_configuration(self):
        for command, expected in [
            ("", "10 (USERS)"),
            (" no untagged lag 5 to 7", ""),
            (" untagged lag 6", "1 (DEFAULT-VLAN)"),
        ]:
            with self.subTest(command=command):
                raw = _raw(
                    _LAG + f"vlan 1 name DEFAULT-VLAN by port\n{command}\n!\n"
                    "vlan 10 name USERS by port\n!\nvlan 20 name VOICE by port\n tagged lag 6\n!\n",
                    ports=("1/1/20", "1/1/21"),
                )
                raw.interfaces_output = raw.interfaces_output.replace("None  No  1 ", "6     Yes 10 ")
                raw.interfaces_output += "lg6 Up Forward Full 2G 6 Yes 10 0 0200.0000.0001\n"
                rows = parse(raw).ports_and_lags
                self.assertEqual([i.port for i in rows], ["1/1/20", "1/1/21", "lg6"])
                self.assertEqual([(i.pvid, i.untagged_vlan, i.tagged_vlans) for i in rows],
                                 [("10", expected, "20 (VOICE)")] * 3)

    def test_lag_does_not_invent_a_pvid_from_its_members_or_macs(self):
        data = self._parse(_LAG)
        self.assertEqual(data.ports_and_lags[3].untagged_vlan, "")

    def _parse(self, config):
        raw = _raw(config)
        raw.interfaces_output += (
            "lg6     Up      Forward Full 2G    6     Yes N/A  0   cc4e.24ab.cdef\n"
            "lg10    Down    None    None None  10    Yes N/A  0   cc4e.24ab.cdef\n"
        )
        raw.mac_table_output = "0000.0000.0001  lg6     Dynamic   20\n"
        return parse(raw)

    def test_lag_keeps_its_macs_when_show_lag_is_empty(self):
        data = self._parse(_LAG + "vlan 20 name SERVERS by port\n tagged lag 6\n!\n")
        lag = data.lags[0]
        self.assertEqual((lag.lag_id, lag.name, lag.members), ("6", "UPLINK", ["1/1/20", "1/1/21"]))
        row = data.ports_and_lags[3]
        self.assertEqual(row.port, data.mac_table[0].port)
        self.assertEqual(
            (row.port, row.link, row.state, row.duplex, row.speed, row.tagged_vlans, row.description),
            ("lg6", "Up", "Forward", "Full", "2G", "20 (SERVERS)", "UPLINK"),
        )

    def test_lag_known_only_from_the_interface_list_still_has_a_row(self):
        data = self._parse("")
        self.assertEqual(
            [(row.port, row.link, row.description) for row in data.ports_and_lags[3:]],
            [("lg6", "Up", ""), ("lg10", "Down", "")],
        )

    def test_lags_are_not_counted_as_ports(self):
        self.assertEqual([port.port for port in self._parse(_LAG).interfaces], ["1/1/1", "1/1/20", "1/1/21"])

    def test_lag_the_switch_does_not_name_as_an_interface_has_no_row(self):
        # Older FastIron lists the MACs against the LAG's first port instead.
        data = parse(_raw(_LAG))
        self.assertEqual(len(data.lags), 1)
        self.assertEqual(data.ports_and_lags, data.interfaces)


class RuckusBreakoutTests(unittest.TestCase):
    """A breakout cable splits port 1/2/4 into 1/2/4:1 to 1/2/4:4."""

    def setUp(self):
        config = """
vlan 20 name AUDIO by port
 tagged ethe 1/1/1 to 1/1/2 ethe 1/2/4:1 to 1/2/4:3
 untagged ethe 1/2/4:4
!
vlan 30 name VIDEO by port
 tagged ethe 1/2/3:3 to 1/2/4:2 lag 6
!
lag EDGE dynamic id 6
 ports ethe 1/2/5:1 to 1/2/5:2
!
"""
        self.raw = _raw(config, ("1/1/1", *(f"1/2/{port}:{part}" for port in (3, 4, 5) for part in range(1, 5))))
        self.raw.mac_table_output = "0200.0000.0009  1/2/4:4  Dynamic  20"
        self.raw.lldp_neighbors_output = 'Local port: 1/2/4:1\n  + System name : "EDGE"\n  + Port ID (interface name): "Gi1/0/1"'
        self.raw.cdp_neighbors_output = """Device ID: PHONE
Entry address(es):
  IP address: 192.0.2.9
Platform: example,  Capabilities: Host
Interface: ethernet1/2/4:2,  Port ID (outgoing port): Port 1
Holdtime : 120 seconds
"""

    def test_split_ports_keep_their_vlans_macs_and_neighbours(self):
        switch = parse(self.raw)
        self.assertEqual(switch.warnings, [])
        vlans = {i.port: (i.tagged_vlans, i.untagged_vlan) for i in switch.interfaces if i.port.startswith("1/2/")}
        self.assertEqual(vlans["1/2/3:2"], ("", "1"))
        self.assertEqual(vlans["1/2/3:3"], ("30 (VIDEO)", "1"))
        self.assertEqual(vlans["1/2/4:1"], ("20 (AUDIO), 30 (VIDEO)", "1"))
        self.assertEqual(vlans["1/2/4:3"], ("20 (AUDIO)", "1"))
        self.assertEqual(vlans["1/2/4:4"], ("", "20 (AUDIO)"))
        self.assertEqual(vlans["1/2/5:2"], ("30 (VIDEO)", "1"))
        self.assertEqual(switch.lags[0].members, ["1/2/5:1", "1/2/5:2"])
        self.assertEqual([(n.local_port, n.device_id) for n in switch.neighbors],
                         [("1/2/4:1", "EDGE"), ("1/2/4:2", "PHONE")])
        row, = [r for r in port_rows(switch) if r.entry.port == "1/2/4:4"]
        self.assertEqual([m.mac for m in row.macs], ["0200.0000.0009"])
        for name in ("ethernet1/2/4:1", "10GigabitEthernet1/2/4:1"):
            self.assertEqual(port_key(name, switch), "1/2/4:1")

    def test_a_split_port_in_a_lag_survives_an_encrypted_workspace(self):
        self.raw.lag_output = """=== LAG "EDGE" ID 6 (dynamic Deployed) ===
   Ports:         e 1/2/5:1 to 1/2/5:2
 Port       Link    State   Dupl Speed Trunk Tag Pvid Pri MAC             Name
 1/2/5:1    Up      Forward Full 10G   6     Yes N/A  0   0200.0000.0001
 1/2/5:2    Down    None    None None  6     Yes N/A  0   0200.0000.0001
"""
        switch = parse(self.raw)
        self.assertEqual(switch.lags[0].member_states, {"1/2/5:1": "Up", "1/2/5:2": "Down"})
        switch.av = ruckus_av.parse(switch, "interface ethernet 1/2/4:1\n trust dscp\n!", {})
        self.assertEqual(switch.av.qos["1/2/4:1"].trust, "DSCP")
        self.assertTrue(all(map(workspace_schema.port, (*switch.lags[0].member_states, *switch.av.qos))))

    def test_a_port_name_in_an_unknown_form_is_reported(self):
        self.raw.interfaces_output += "1/2/6:1:2  Up  Forward Full 10G  None  No  1  0  cc4e.24ab.cdef\n"
        self.assertEqual(parse(self.raw).warnings, ["show interfaces brief had an unreadable port row"])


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
        self.assertEqual(self._vlans(data)["1/1/21"], ("1", "20 (SERVERS)"))
        # Not listed under any VLAN, so the PVID the switch reported is used.
        self.assertEqual(self._vlans(data)["1/1/1"], ("1", ""))

    def test_vlan_listing_both_the_lag_and_its_ports_is_reported_once(self):
        data = parse(_raw(
            _LAG + "vlan 20 name SERVERS by port\n tagged ethe 1/1/20 to 1/1/21 lag 6\n!\n"
        ))
        self.assertEqual(self._vlans(data)["1/1/20"], ("1", "20 (SERVERS)"))

    def test_member_vlans_reach_the_exported_port_sheet(self):
        data = parse(_raw(_LAG + 'vlan 20 name "Guest WiFi" by port\n tagged lag 6\n!\n'))
        with tempfile.TemporaryDirectory() as folder:
            path = export([data], Path(folder) / "out.xlsx")
            workbook = load_workbook(path)
            sheet = workbook["CORE-01"]
            headers = [cell.value for cell in sheet[4]]
            untagged = headers.index("Untagged VLAN")
            tagged = headers.index("Tagged VLANs")
            rows = {row[0]: (row[untagged], row[tagged]) for row in sheet.iter_rows(min_row=5, values_only=True)}
            workbook.close()
        self.assertEqual(rows["1/1/20"], ("1", "20 (Guest WiFi)"))
        self.assertEqual(rows["1/1/21"], ("1", "20 (Guest WiFi)"))


if __name__ == "__main__":
    unittest.main()
