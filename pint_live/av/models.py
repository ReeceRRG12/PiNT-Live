"""Normalised, shareable evidence. Empty strings mean unknown, never disabled."""

from dataclasses import dataclass, field

THIS_SWITCH = "This switch"      # won the election, with no address shown for the VLAN


@dataclass
class Igmp:
    snooping: str = ""           # configured "Enabled" / "Disabled"
    observed: str = ""           # operational "Enabled" / "Disabled"
    querier: str = ""            # configured, including address if known
    active: str = ""             # observed IPv4, THIS_SWITCH, or "None" only for explicit absence
    interval: str = ""           # configured query interval
    observed_interval: str = ""
    routers: str = ""            # configured router ports
    observed_routers: str = ""
    fast_leave: str = ""         # "Enabled" / "Disabled" for whole VLAN
    observed_fast_leave: str = ""
    fast_ports: list[str] = field(default_factory=list)  # configured, port scoped
    observed_fast_ports: list[str] = field(default_factory=list)
    groups: list[str] = field(default_factory=list)      # observed, include ports


@dataclass
class Qos:
    trust: str = ""              # configured
    observed: str = ""           # operational trust
    policy: str = ""             # configured class, direction, marking summary
    observed_policy: str = ""
    mapping: str = ""            # configured
    observed_mapping: str = ""
    scheduling: str = ""         # configured
    observed_scheduling: str = ""
    handling: str = ""           # preserve / reset / unknown (explicit ambiguity blocks inheritance)
    observed_handling: str = ""
    reason: str = ""             # short safe evidence for the handling decision
    platform_default: bool = False


@dataclass
class Evidence:
    vendor: str = ""
    igmp: dict[str, Igmp] = field(default_factory=dict)  # VLAN ID, "*" for global
    qos: dict[str, Qos] = field(default_factory=dict)    # port as in interfaces, "*" for global
    gaps: list[str] = field(default_factory=list)        # safe command/status only
