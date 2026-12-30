"""Read only advertised LLDP-MED class, voice policies and power for one LLDP peer."""

import re
from collections.abc import Iterable

_APPS = {"voice": "Voice", "voice signal": "Voice Signal", "voice signaling": "Voice Signal"}
_DEVICES = {name.lower(): name for name in (
    "Endpoint Class I", "Endpoint Class II", "Endpoint Class III", "Network Connectivity",
)}
_POLICY = re.compile(r"vlan ([0-9]{1,4}), (tagged|untagged), layer-2 priority: ([0-7]), dscp: ([0-9]{1,2})")
# Accept positive, one- or two-digit watt readings with optional tenths from the documented layouts.
_WATTS = r"([0-9]{1,2}(?:\.[0-9])?)"
_MDI = re.compile(rf"{_WATTS} watts(?: \(pse equivalent: [0-9]{{1,6}} mwatts\))?")
_CISCO_POWER = re.compile(rf"(pd|pse) device, power source: [a-z -]+, power priority: [a-z -]+, wattage: {_WATTS}")


def _remember(values: dict[str, str], key: str, value: str) -> None:
    if values.setdefault(key, value) != value:
        values[key] = "Conflicting"


def _policy(vlan: str, tag: str, priority: str, dscp: str) -> str:
    if not (re.fullmatch("[0-9]{1,4}", vlan) and 1 <= int(vlan) <= 4094
            and re.fullmatch("[0-7]", priority) and re.fullmatch("[0-9]{1,2}", dscp) and int(dscp) <= 63):
        return "Unknown"
    return f"VLAN {int(vlan)} {tag}, L2 {priority}, DSCP {int(dscp)}"


def _power(role: str, watts: str) -> str:
    level = float(watts)
    return f"{role.upper()} {level:g} W" if level > 0 else "Unknown"


def _cisco(lines: Iterable[str], values: dict[str, str]) -> None:
    active = False
    for line in lines:
        if line in {"med information:", "med information :"}:
            active = True
        elif line.startswith(("location", "local intf", "local interface", "----", "+", "med information")):
            active = False
        elif active:
            label, _, value = line.partition(":")
            if label.strip() == "device type":
                _remember(values, "med_device", _DEVICES.get(value.strip(), "Unknown"))
            elif app := re.fullmatch(r"network policy *\((voice|voice signal)\)", label.strip()):
                policy = _POLICY.fullmatch(value.strip())
                _remember(values, _APPS[app[1]], _policy(*policy.groups()) if policy else "Unknown")
            elif line.startswith(("pd device,", "pse device,")):
                power = _CISCO_POWER.fullmatch(line)
                _remember(values, "med_power", _power(*power.groups()) if power else "Unknown")


def _fastiron(lines: Iterable[str], values: dict[str, str]) -> None:
    section = ""
    fields: dict[str, str] = {}

    def finish() -> None:
        if section == "med network policy":
            app = _APPS.get(fields.get("application type", ""))
            if app:
                flags = re.fullmatch(r"known policy, (tagged|untagged)", fields.get("policy flags", ""))
                policy = _policy(fields.get("vlan id", ""), flags[1], fields.get("l2 priority", ""),
                                 fields.get("dscp value", "")) if flags else "Unknown"
                _remember(values, app, "Conflicting" if "Conflicting" in fields.values() else policy)
        elif section == "med extended power via mdi":
            role = re.fullmatch(r"(pd|pse) device", fields.get("power type", ""))
            # The parenthesised PSE equivalent is a different quantity, in milliwatts.
            power = _MDI.fullmatch(fields.get("power value", ""))
            watts = _power(role[1], power[1]) if role and power else "Unknown"
            _remember(values, "med_power", "Conflicting" if "Conflicting" in fields.values() else watts)
        fields.clear()

    for line in lines:
        label, _, value = line.partition(":")
        label, value = label.strip(), value.strip()
        if line.startswith(("+", "-")) or label in {"local port", "neighbor", "neighbour"}:
            finish()
            section = label.removeprefix("+").strip() if line.startswith("+") else ""
            if value and section != "med capabilities":
                section = ""
        elif section == "med capabilities" and label == "med device type":
            _remember(values, "med_device", _DEVICES.get(value, "Unknown"))
        elif label.startswith("med "):
            finish()
            section = ""
        elif section == "med network policy" and label in {
                "application type", "policy flags", "vlan id", "l2 priority", "dscp value"}:
            _remember(fields, label, value)
        elif section == "med extended power via mdi" and label in {"power type", "power value"}:
            _remember(fields, label, value)
    finish()


def parse_med(lines: Iterable[str], *, cisco: bool = False) -> dict[str, str]:
    """Return bounded display fields. Call separately for each LLDP neighbour."""
    values: dict[str, str] = {}
    # A damaged or unusually long line ends the current section. Never parse a clipped value.
    normalised = (" ".join(line.lower().split()) if len(line) <= 384 else "----" for line in lines)
    (_cisco if cisco else _fastiron)(normalised, values)
    policies = [f"{app} {values.pop(app)}" for app in ("Voice", "Voice Signal") if app in values]
    if policies:
        values["med_policy"] = " · ".join(policies)
    return values
