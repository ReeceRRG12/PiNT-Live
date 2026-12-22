"""
PiNT Live — results table widget.

A scrollable grid that displays polled switch data.
Each switch gets a coloured section header, followed by one row
per interface with link-state colour coding.
"""

from pint_live.arp    import ArpTable
from pint_live.models import ParsedSwitchData
from pint_live.ui.tree_table import TreeTable


# Column definitions — label and pixel width
_COLUMNS_BASE = [
    ("Switch / interface", 250),
    ("Link",          85),
    ("Speed",         85),
    ("Duplex",        85),
    ("Untagged VLAN", 130),
    ("Tagged VLANs",  200),
    ("MAC(s)",        160),
    ("Description",   180),
]
_COLUMNS_ARP = [
    ("IP address",    120),
    ("Hostname",      150),
    ("IP assignment", 150),
]
# Imported address fields are inserted directly after MAC(s).
_MAC_COL_IDX = next(i for i, (label, _) in enumerate(_COLUMNS_BASE) if label == "MAC(s)")


class ResultsTable(TreeTable):
    """
    Efficient scrollable results table.

    A single ttk.Treeview stores every row. The previous implementation made
    one CTkLabel per cell, which became thousands of heavyweight Tk widgets
    and could block the UI for many minutes on site-sized polls.

    Usage:
        table = ResultsTable(parent)
        table.populate(list_of_ParsedSwitchData)
        table.clear()
    """

    def __init__(self, master, **kwargs):
        self._arp_table: ArpTable | None = None    # decides the columns built below
        super().__init__(master, **kwargs)

    # ── Public interface ───────────────────────────────────────────────────

    def set_arp_table(self, arp_table: ArpTable | None) -> None:
        """Set/clear imported address data and update the table columns."""
        self._arp_table = arp_table
        self._configure_columns()

    def populate(
        self, all_data: list[ParsedSwitchData], query: str = "", link_filter: str = "All ports",
    ) -> int:
        """Replace the current contents with rows from all_data."""
        self.clear()

        arp       = self._arp_table

        shown = 0
        for switch in all_data:
            # A host can appear more than once when it was polled repeatedly.
            # Keep each snapshot's MACs with that snapshot's interfaces.
            port_macs = _build_port_mac_index(switch)
            parent = None

            for intf in switch.interfaces:
                macs_list = port_macs.get(intf.port, [])
                macs      = ", ".join(macs_list)
                row_values = [
                    intf.port,
                    intf.link,
                    intf.speed,
                    intf.duplex,
                    intf.untagged_vlan,
                    intf.tagged_vlans,
                    macs,
                ]
                if arp is not None:
                    ips       = arp.resolve_ips(macs_list)
                    hostnames = arp.resolve_hostnames(macs_list)
                    row_values.append(", ".join(ips))
                    row_values.append(", ".join(hostnames))
                    row_values.append(", ".join(arp.resolve_assignments(macs_list)))
                row_values.append(intf.description)
                if not _matches_row(switch, row_values, query, link_filter):
                    continue
                if parent is None:
                    # The mark goes first because long headings are clipped.
                    name = ("⚠ " if switch.warnings else "") + (switch.hostname or switch.host)
                    details = " · ".join(
                        value for value in (switch.host if switch.hostname else "", switch.model) if value
                    )
                    parent = self._tree.insert(
                        "", "end", text=f"{name}  {details}".strip(),
                        open=True, tags=("switch",),
                    )
                self._tree.insert(
                    parent,
                    "end",
                    text=row_values[0],
                    values=row_values[1:],
                    tags=(_link_tag(intf.link),),
                )
                shown += 1
        return shown

    # ── Private drawing helpers ────────────────────────────────────────────

    def _columns(self) -> list[tuple[str, int]]:
        if self._arp_table is None:
            return _COLUMNS_BASE
        return (
            _COLUMNS_BASE[:_MAC_COL_IDX + 1]
            + _COLUMNS_ARP
            + _COLUMNS_BASE[_MAC_COL_IDX + 1:]
        )


# ── Module-level helpers ───────────────────────────────────────────────────

def _matches_row(switch, values: list, query: str, link_filter: str) -> bool:
    """Match visible port fields and switch identity, including address data."""
    if link_filter != "All ports" and str(values[1]).casefold() != link_filter.casefold():
        return False
    terms = query.casefold().split()
    haystack = " ".join(str(value) for value in (
        switch.hostname, switch.host, switch.model, switch.firmware, *values,
    )).casefold()
    return all(term in haystack for term in terms)

def _link_tag(link: str) -> str:
    """Return the Treeview tag that corresponds to a link state."""
    key = link.lower()
    if key == "up":
        return "up"
    if key == "disabled":
        return "disabled"
    return "down"


def _build_port_mac_index(
    switch: ParsedSwitchData,
) -> dict[str, list[str]]:
    """Index port → MACs for one switch snapshot."""
    port_map: dict[str, list[str]] = {}
    for entry in switch.mac_table:
        port_map.setdefault(entry.port, []).append(entry.mac)
    return port_map
