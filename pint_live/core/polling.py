"""Polling with bounded concurrency and cooperative cancellation."""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from datetime import datetime
from enum import Enum

from netmiko.exceptions import ReadTimeout

from pint_live.core.enable import EnableError
from pint_live.core.host_keys import HostKeyError, KeyReview
from pint_live.core.session import SwitchTarget
from pint_live.models import ParsedSwitchData
from pint_live.parsers.common import paged, read_refusal


class PollCancelled(Exception):
    """Raised when the user requests that an in-progress poll stop."""


class Stage(Enum):
    """Where one switch has got to."""
    CONNECTING = "Connecting"
    COLLECTING = "Collecting"
    COLLECTED = "Collected"
    INCOMPLETE = "Incomplete"
    FAILED = "Failed"


def friendly_poll_error(exc: Exception) -> str:
    if isinstance(exc, ReadTimeout):
        return "Timed out waiting for the switch response"
    message = next((line.strip() for line in str(exc).splitlines() if line.strip()), "")
    return message or type(exc).__name__


_REFUSED_RE = re.compile(
    r"^%\s*(invalid|incomplete|ambiguous|unknown|unrecognized|bad|authorization|permission)\b"
    r"|^(invalid|incomplete|ambiguous)\s+(input|command)\b",
    re.IGNORECASE,
)


def collection_warnings(raw_outputs: dict[str, str]) -> list[str]:
    """Describe commands that were refused or cut short, which would otherwise look blank.

    A refusal is only a few lines long. Longer output is real data, even if a
    banner or description within it happens to resemble an error.
    """
    warnings = []
    for command, output in raw_outputs.items():
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        if paged(output):
            warnings.append(f"{command} stopped at a page break")
        elif len(lines) <= 6 and any(_REFUSED_RE.match(line) or read_refusal(line) for line in lines):
            warnings.append(f"{command} was refused")
        elif not lines and command in {
            "show running-config", "show version", "show system", "show vlan brief",
            "show mac address-table", "show mac-address",
        }:
            warnings.append(f"{command} returned nothing")
        elif (command == "show running-config" and "end" not in lines
                and any(line.startswith("Current configuration") for line in lines)):
            # Cisco and Ruckus begin with that heading and finish with "end".
            warnings.append(f"{command} was cut short")
    return warnings


def _collect_optional(parsed, job, connection, stop_requested):
    if job.get("av"):
        from pint_live.av.collect import collect_av
        try:
            collect_av(parsed, job["vendor"], connection, stop_requested)
        except PollCancelled:
            parsed.av.gaps.append("AV collection cancelled.")
            raise
    av_interrupted = any(gap.endswith((" timed out", " failed", " not read")) for gap in parsed.av.gaps)
    if job.get("power"):
        from pint_live.collectors.power import collect_power
        if av_interrupted:
            parsed.power.notes.append("PoE skipped after an interrupted AV read.")
        else:
            collect_power(job["vendor"], connection, stop_requested, data=parsed.power)
    if job.get("fibre"):
        from pint_live.collectors.fibre import collect_fibre, skipped
        if av_interrupted:
            parsed.fibre = skipped("Skipped after interrupted AV read")
        elif any(s.outcome not in ("Read", "Unsupported") for s in parsed.power.samples):
            parsed.fibre = skipped("Skipped after incomplete PoE read")
        else:
            collect_fibre(job["vendor"], connection, stop_requested, data=parsed.fibre)


def run_poll(
    jobs: list[dict],
    stop_event: threading.Event,
    max_workers: int,
    open_session: Callable,
    on_stage: Callable[[object, Stage, str], None],
    on_progress: Callable[[float], None],
    on_key: Callable[[object, KeyReview], None] | None = None,
) -> tuple[
    list[ParsedSwitchData], list[tuple[str, str]], bool,
    dict[object, tuple[ParsedSwitchData | None, str | None]],
]:
    """Poll independent sessions, returning results in the supplied job order.

    Callbacks run on worker threads and must not access GUI widgets. ``on_stage``
    receives the job's row ID, its stage and any detail worth showing. Credentials
    are supplied in each job snapshot. Cancelled and unstarted jobs have no
    outcome, allowing callers to keep them distinct from failed connections.
    Key reviews travel separately from the failure text saved in a poll.
    """
    if isinstance(max_workers, bool) or not isinstance(max_workers, int) or not 1 <= max_workers <= 20:
        raise ValueError("Concurrent switches must be a whole number from 1 to 20")

    completed: dict[int, tuple[ParsedSwitchData | None, str | None]] = {}
    cancelled = threading.Event()
    lock = threading.Lock()
    next_index = 0

    def stop_requested() -> bool:
        return stop_event.is_set() or cancelled.is_set()

    def notify(callback: Callable, *args) -> None:
        # A reporting failure must not abandon sessions or lose their data.
        try:
            callback(*args)
        except Exception:
            pass

    def poll_one(job: dict, row_id) -> tuple[ParsedSwitchData | None, str | None] | None:
        host = job["host"]
        target = SwitchTarget(host=host, credentials=job["credentials"], port=job.get("port"))
        for attempt in range(1, 3):
            if stop_requested():
                return None
            connection = None
            try:
                retry = "Second attempt, after a timeout" if attempt == 2 else ""
                notify(on_stage, row_id, Stage.CONNECTING, retry)
                if stop_requested():
                    return None
                connection = open_session(target, device_type=job["device_type"])
                if stop_requested():
                    return None
                notify(on_stage, row_id, Stage.COLLECTING, retry)
                raw = job["collector"].collect(connection, host, stop_requested)
                parsed = job["parser"].parse(raw)
                warning = getattr(connection, "enable_warning", "")
                if isinstance(warning, str) and warning:
                    if not parsed.interfaces:
                        return None, warning
                    parsed.warnings.append(warning)
                if not parsed.interfaces:
                    raise ValueError("No interfaces were recognised in the switch output")
                try:
                    _collect_optional(parsed, job, connection, stop_requested)
                except PollCancelled:
                    # Keep completed inventory and earlier optional samples. Finalise
                    # normally so AV redaction and per-row progress still apply.
                    cancelled.set()
                    parsed.warnings.append("Optional collection cancelled.")
                    if job.get("power") and not parsed.power.requested:
                        parsed.power.gap("PoE collection cancelled.")
                    if job.get("fibre") and not parsed.fibre.requested:
                        from pint_live.collectors.fibre import skipped
                        parsed.fibre = skipped("Cancelled")
                parsed.polled_at = datetime.now().astimezone()
                parsed.warnings = collection_warnings(parsed.raw_outputs) + parsed.warnings
                if job.get("av"):
                    parsed.raw_outputs.clear()  # no raw workbook for an AV poll
                up = sum(interface.link.lower() == "up" for interface in parsed.interfaces)
                name = parsed.hostname if parsed.hostname.casefold() != host.casefold() else ""
                found = [name, f"{up} of {len(parsed.interfaces)} ports up", *parsed.warnings]
                if parsed.av.gaps:
                    found.append("AV evidence incomplete. See AV findings.")
                if parsed.power.incomplete:
                    found.append("PoE evidence incomplete. See PoE headroom.")
                if parsed.fibre.incomplete:
                    found.append("Optical evidence incomplete. See Fibre health.")
                incomplete = parsed.warnings or parsed.av.gaps or parsed.power.incomplete or parsed.fibre.incomplete
                stage = Stage.INCOMPLETE if incomplete else Stage.COLLECTED
                notify(on_stage, row_id, stage, " · ".join(filter(None, found)))
                return parsed, None
            except HostKeyError as exc:
                if exc.review is not None and on_key is not None:
                    with lock:
                        notify(on_key, row_id, exc.review)
                return None, str(exc)
            except EnableError as exc:
                return None, str(exc)
            except PollCancelled:
                cancelled.set()
                return None
            except ReadTimeout as exc:
                if stop_requested():
                    return None
                if attempt == 1:
                    continue
                return None, friendly_poll_error(exc)
            except Exception as exc:
                # Driver exceptions can contain session or credential text.
                if job.get("av"):
                    return None, "AV poll failed. Check connectivity, login and read permissions."
                login = target.credentials
                for secret in (login.password, getattr(login, "enable_password", "")):
                    # Some drivers strip whitespace when formatting a failure.
                    if secret.strip() and secret.strip() in str(exc):
                        return None, "Poll failed. Check connectivity, login and read permissions."
                return None, friendly_poll_error(exc)
            finally:
                if connection is not None:
                    try:
                        connection.disconnect()
                    except Exception:
                        pass
        return None

    def worker() -> None:
        nonlocal next_index
        while True:
            with lock:
                if stop_requested() or next_index >= len(jobs):
                    return
                index = next_index
                next_index += 1
            row_id = jobs[index].get("row_id", index)
            try:
                outcome = poll_one(jobs[index], row_id)
            except Exception as exc:
                outcome = None, ("AV poll failed" if jobs[index].get("av") else friendly_poll_error(exc))
            if outcome is not None:
                if outcome[1] is not None:
                    notify(on_stage, row_id, Stage.FAILED, outcome[1])
                with lock:
                    completed[index] = outcome
                    # Serialise progress notifications so completion races
                    # cannot make the displayed progress move backwards.
                    notify(on_progress, len(completed) / len(jobs))

    workers = [
        threading.Thread(target=worker, daemon=True, name=f"pint-poll-{index + 1}")
        for index in range(min(max_workers, len(jobs)))
    ]
    started = []
    try:
        for thread in workers:
            try:
                thread.start()
            except RuntimeError:
                # The coordinator is already off the UI thread. Keep any
                # started workers and their results, even at reduced capacity.
                if not started:
                    worker()
                break
            started.append(thread)
    finally:
        for thread in started:
            thread.join()

    results: list[ParsedSwitchData] = []
    errors: list[tuple[str, str]] = []
    outcomes = {}
    for index, job in enumerate(jobs):
        if index not in completed:
            continue
        parsed, error = completed[index]
        outcomes[job.get("row_id", index)] = parsed, error
        if parsed is not None:
            results.append(parsed)
        elif error is not None:
            errors.append((job["host"], error))
    return results, errors, stop_requested(), outcomes
