"""Save a poll to a file and read it back, so it can be compared later.

The file is JSON with the same details as an ordinary Excel export: switch names,
addresses, ports, VLANs, MACs, LAGs and neighbours. Raw command output is left
out because it includes whole running configurations. Credentials are never part
of a poll.
"""

from __future__ import annotations

import json
from dataclasses import asdict, fields, is_dataclass, replace
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Optional, get_args, get_origin, get_type_hints

from pint_live import __version__, bounded_json, workspace_schema
from pint_live.models import Poll
from pint_live.output import pending_output
from pint_live.poll_errors import reviewed_reason
from pint_live.port_history import MAX_RUNS
from pint_live.parsers.hp_aruba import add_trunks

_FORMAT = "pint-live-poll"
_FORMAT_VERSION = 1     # raise only when older versions could misread the file


class SavedPollError(Exception):
    """Raised when a file cannot be opened as a saved poll."""


def poll_document(poll: Poll, *, preserve_offset: bool = False) -> dict:
    """Produce the v1 record in memory without copying raw command buffers."""
    switches = []
    for switch in poll.switches:
        record = asdict(replace(switch, raw_outputs={}))
        del record["raw_outputs"]
        for neighbour in record["neighbors"]:
            for key in ("med_device", "med_policy", "med_power"):
                if not neighbour[key]:
                    del neighbour[key]
        for key in ("expectations", "counter_runs"):
            if not record[key]:
                del record[key]
        if not switch.power.requested:
            del record["power"]
        if not switch.fibre.requested:
            del record["fibre"]
        stamp = switch.polled_at.astimezone()
        if preserve_offset:
            source = getattr(switch, "_source_time", switch.polled_at)
            if source.tzinfo is not None and source == stamp:
                stamp = source
        record["polled_at"] = stamp.isoformat()
        switches.append(record)
    return {
        "format": _FORMAT,
        "format_version": _FORMAT_VERSION,
        "app_version": poll.app_version,
        "switches": switches,
        "av_vlans": poll.av_vlans,
        "expect_querier": poll.expect_querier,
        "unpolled": [
            {"host": switch.host, "reason": reviewed_reason(switch.reason)} for switch in poll.unpolled
        ],
    }


def save_poll(poll: Poll, path: Path) -> Path:
    """Write the poll, leaving any existing file untouched if that fails."""
    path = Path(path)
    text = json.dumps(poll_document(poll))
    # A baseline cannot be collected again after a cutover, so never leave a
    # half-written file where a good one was.
    with pending_output(path) as stream:
        stream.write(text.encode("utf-8"))
    return path


def load_poll(path: Path) -> Poll:
    """Read a saved poll, or raise SavedPollError with a message for the user."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
        document = json.loads(text)
    except OSError as exc:
        raise SavedPollError(f"Could not open the file: {exc.strerror or exc}") from exc
    except (ValueError, RecursionError) as exc:
        raise SavedPollError("This is not a saved PiNT Live poll.") from exc
    # Legacy JSON intentionally tolerates additions and duplicate keys. Check the
    # original separately before the compatibility decoder can discard evidence.
    eligible = False
    if len(text) <= bounded_json.MAX_BYTES:
        try:
            original = bounded_json.decode(text.encode("utf-8"))
            workspace_schema.validate({"schema": 1, "writer": __version__, "poll": original, "targets": []})
            eligible = True
        except (TypeError, ValueError, KeyError, OverflowError, RecursionError):
            pass
    poll = poll_from_document(document)
    poll.workspace_eligible = eligible
    return poll


def poll_from_document(document: dict) -> Poll:
    """Reconstruct a historical snapshot after reading JSON or authenticating a workspace."""
    if not isinstance(document, dict) or document.get("format") != _FORMAT:
        raise SavedPollError("This is not a saved PiNT Live poll.")
    version = document.get("format_version")
    if type(version) is not int or version < 1:
        raise SavedPollError("This saved poll has a damaged format version.")
    if version > _FORMAT_VERSION:
        raise SavedPollError(
            "This poll was saved by a newer version of PiNT Live. Update PiNT Live to open it."
        )
    try:
        poll = _decode(Poll, document)
        if not poll.switches or any(switch.polled_at is None for switch in poll.switches):
            raise ValueError("A poll needs at least one switch, each with a time")
        if (any(not (1 <= len(v) <= 4 and v.isascii() and v.isdecimal() and 1 <= int(v) <= 4094)
                for v in poll.av_vlans) or not set(poll.expect_querier).issubset(poll.av_vlans)):
            raise ValueError("Invalid AV VLAN scope")
        if any(len(switch.counter_runs) > MAX_RUNS for switch in poll.switches):
            raise ValueError("Too many counter runs")
        if not all(lag.lag_id.isdecimal() for switch in poll.switches for lag in switch.lags):
            raise ValueError("LAGs are numbered")
    except (TypeError, ValueError) as exc:
        raise SavedPollError("This saved poll is damaged and cannot be opened.") from exc
    for switch, original in zip(poll.switches, document["switches"]):
        # Keep the original offset for encrypted copies while showing local time.
        switch._source_time = datetime.fromisoformat(original["polled_at"])
        learned_on = {entry.port for entry in switch.mac_table}
        for lag in switch.lags:
            # v0.9.1 and earlier left this blank when ``show lag`` was empty.
            if not lag.interface and f"lg{lag.lag_id}" in learned_on:
                lag.interface = f"lg{lag.lag_id}"
        add_trunks(switch)      # HP only
    return poll


@lru_cache(maxsize=None)
def _field_types(kind) -> dict:
    hints = get_type_hints(kind)
    return {item.name: hints[item.name] for item in fields(kind)}


def _decode(kind, value):
    """Rebuild a value of the given type, refusing anything that does not match.

    Fields missing from an older file take their defaults, and fields added by
    a later version are ignored.
    """
    if is_dataclass(kind):
        if not isinstance(value, dict):
            raise ValueError(f"Expected details of a {kind.__name__}")
        return kind(**{
            name: _decode(field_type, value[name])
            for name, field_type in _field_types(kind).items() if name in value
        })
    if get_origin(kind) is list:
        if not isinstance(value, list):
            raise ValueError("Expected a list")
        return [_decode(get_args(kind)[0], item) for item in value]
    if get_origin(kind) is dict:
        if not isinstance(value, dict):
            raise ValueError("Expected named values")
        return {key: _decode(get_args(kind)[1], item) for key, item in value.items()}
    if kind == Optional[datetime]:
        return datetime.fromisoformat(value).astimezone()
    if not isinstance(value, kind):
        # Optional readings use a union, which has no __name__ on Python 3.12.
        raise ValueError(f"Expected {kind!s}")
    return value
