"""Optional final reads on the existing connection. Never retain raw CLI output."""

from datetime import datetime
import re

from netmiko.exceptions import ReadTimeout

from pint_live.av.topology import port_key
from pint_live.core.polling import PollCancelled, collection_warnings
from pint_live.fibre import FibreData, FibreSample
from pint_live.parsers import fibre_cisco, fibre_hp, fibre_ruckus
from pint_live.parsers.common import paged, read_refusal


_DRIVERS = {"Cisco IOS": fibre_cisco, "HP/Aruba": fibre_hp, "Ruckus": fibre_ruckus}


def _now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def skipped(reason):
    return FibreData(samples=[FibreSample("Fibre health", _now(), reason)])


def _problem(command, reply):
    if len(reply) > 1_000_000 or any(len(line) > 4096 for line in reply.splitlines()):
        return "Read limit exceeded"
    if not reply.strip():
        return "Empty reply"
    if paged(reply):
        return "Incomplete reply"
    if refusal := read_refusal(reply):
        return refusal
    if collection_warnings({command: reply}):
        return "Incomplete reply"
    return ""


def _attach_models(data, models, command, timestamp):
    # Keep inventory identities separate. A second possible port makes the join unsafe.
    names = {}
    for key, label in models.items():
        k = port_key(key)
        names[k] = label if k not in names else ""
    matched = False
    for optic in data.optics:
        model = names.get(port_key(optic.port))
        if model and not optic.model and optic.status not in ("absent", "non-optical"):
            optic.model = model
            optic.model_command, optic.model_time = command, timestamp
            matched = True
    return "Read" if matched else "No matching model"


def collect_fibre(vendor, connection, stop_requested, *, data=None):
    driver = _DRIVERS.get(vendor)
    if not driver:
        if data is None:
            return skipped("Unsupported")
        data.samples.extend(skipped("Unsupported").samples)
        return data
    if data is None:
        data = FibreData()
    for command in (driver.COMMAND, getattr(driver, "MODEL_COMMAND", None)):
        if not command:
            break
        if stop_requested():
            data.samples.append(FibreSample(command, _now(), "Cancelled"))
            raise PollCancelled()
        timestamp = _now()
        try:
            if driver is fibre_ruckus:
                reply = connection.send_command_timing(command, last_read=3, read_timeout=30, strip_prompt=False)
                if not re.search(r"(?m)^[ \t]*" + re.escape(connection.base_prompt) + r"[#>]\s*\Z", reply):
                    raise ReadTimeout()
                reply = connection.strip_prompt(reply)
            else:
                reply = connection.send_command(command, read_timeout=30)
            timestamp = _now()
            if stop_requested():
                data.samples.append(FibreSample(command, _now(), "Cancelled"))
                raise PollCancelled()
            outcome = _problem(command, reply)
            if not outcome and command == driver.COMMAND:
                optics = driver.parse(command, reply, timestamp)
                if len(optics) > 4096:
                    outcome = "Read limit exceeded"
                elif optics:
                    for optic in optics:
                        optic.inline_model = bool(optic.model)
                    data.optics, outcome = optics, "Read"
                else:
                    outcome = "Unrecognised reply"
            elif not outcome:
                outcome = _attach_models(data, driver.models(reply), command, timestamp)
        except PollCancelled:
            raise
        except (ReadTimeout, TimeoutError):
            outcome = "Timed out"
        except Exception:
            # Preserve the inventory even if the optional command or parser fails.
            outcome = "Read failed"
        data.samples.append(FibreSample(command, timestamp, outcome))
        if outcome != "Read" or all(o.model or o.status in ("absent", "non-optical") for o in data.optics):
            break
    return data
