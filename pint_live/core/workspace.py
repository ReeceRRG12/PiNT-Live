"""The switch list and the results on screen, kept apart from any interface."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import uuid4

from pint_live import __version__
from pint_live.arp import ArpTable
from pint_live.core.session import Credentials, SwitchTarget
from pint_live.models import ParsedSwitchData, Poll, UnpolledSwitch
from pint_live.poll_errors import STOPPED
from pint_live.vendors import REGISTRY as VENDORS

DEFAULT_VENDOR = "Ruckus"
PROTOCOLS = ("SSH", "Telnet")
MOST_AT_ONCE = 20

_LOGIN_FIELDS = ("username", "password", "enable_password")


class _LoginFields:
    """Mark edits at the source, including changes later undone before a read."""

    def __setattr__(self, name, value):
        if name in _LOGIN_FIELDS and value != getattr(self, name, ""):
            # The revision is unrelated to the field value. Never retain an old password.
            self.__dict__.setdefault("_revisions", {})[name] = object()
        super().__setattr__(name, value)

    def _revision(self, name):
        return getattr(self, "_revisions", {}).get(name)


@dataclass
class Switch(_LoginFields):
    """A switch to poll. Each blank login field uses the shared value."""
    host: str
    vendor: str = DEFAULT_VENDOR
    username: str = ""
    password: str = field(default="", repr=False)
    enable_password: str = field(default="", repr=False)
    row_id: str = field(default_factory=lambda: uuid4().hex)    # hosts can change or repeat


def parse_hosts(text: str, existing=()) -> list[str]:
    """Split pasted addresses, preserving IPv6 and the first spelling of each host."""
    seen = {host.casefold() for host in existing}
    hosts = []
    for host in re.split(r"[\s,;]+", text.strip()):
        if host and host.casefold() not in seen:
            hosts.append(host)
            seen.add(host.casefold())
    return hosts


class Workspace(_LoginFields):
    """What the user has set up, and the poll being shown. Used on one thread only.

    Results are kept by row rather than by address, so an address polled twice
    keeps both results, and a corrected switch replaces its own failure.
    """

    def __init__(self):
        self.switches: list[Switch] = []
        self.clear_session()

    def clear_session(self) -> None:
        """Retire an idle session, including overrides held by its individual rows."""
        for item in self.switches:
            item.username = item.password = item.enable_password = ""
        self.switches.clear()
        self.username = ""
        self.password = ""
        self.enable_password = ""
        self.protocol = PROTOCOLS[0]
        self.at_once = 1

        self.stop_counter_check: Callable[[], None] | None = None
        self.port_baseline: Poll | None = None
        self.baseline_name = ""
        self.results: list[ParsedSwitchData] = []
        self.unpolled: list[UnpolledSwitch] = []    # failed or never reached
        self.app_version = __version__              # a saved poll keeps its own
        self._ssh_rows: dict[str, tuple] = {}
        self._power_targets: set[tuple[str, str, str]] = set()
        self._fibre_targets: set[tuple[str, str, str]] = set()
        self.av_vlans: list[str] = []
        self.expect_querier: list[str] = []
        self.workspace_eligible = True
        self.opened = False                         # the results came from a file
        self.unsaved = False
        self.at_risk = False                        # neither saved nor exported, so easily lost
        self.addresses: ArpTable | None = None

        self._failed: set[str] = set()              # rows, including any since taken off the list
        self._order: list[str] = []
        self._by_row: dict[str, ParsedSwitchData] = {}
        self._unpolled_by_row: dict[str, UnpolledSwitch] = {}
        self._polled_hosts: dict[str, str] = {}

    # ── Switch list ────────────────────────────────────────────────────────

    def add(self, text: str, vendor: str = DEFAULT_VENDOR) -> list[Switch]:
        """Add every new address in the text and return the switches added."""
        added = [
            Switch(host, vendor)
            for host in parse_hosts(text, (switch.host for switch in self.switches))
        ]
        self.switches += added
        return added

    def remove(self, switches: list[Switch]) -> None:
        if self.stop_counter_check:
            self.stop_counter_check()
        gone = {switch.row_id for switch in switches}
        self.switches = [switch for switch in self.switches if switch.row_id not in gone]

    def is_listed(self, host: str, *, besides: Switch) -> bool:
        return any(
            other.host.casefold() == host.casefold() for other in self.switches if other is not besides
        )

    def login(self, switch: Switch) -> Credentials:
        return Credentials(
            switch.username or self.username, switch.password or self.password,
            switch.enable_password or self.enable_password,
        )

    def has_login(self, switch: Switch) -> bool:
        login = self.login(switch)
        return bool(login.username and login.password)

    # ── Polling ────────────────────────────────────────────────────────────

    def to_poll(self, *, retry: bool = False) -> list[Switch]:
        return [switch for switch in self.switches if not retry or switch.row_id in self._failed]

    @property
    def failed(self) -> set[str]:
        """The rows that Retry polls again."""
        return {switch.row_id for switch in self.to_poll(retry=True)}

    def needs_address_review(self, *, retry: bool, selected: set[str] | None = None) -> bool:
        """A new poll can be at another site even if the same addresses are used."""
        if self.addresses is None:
            return False
        if not retry:
            # Allow deliberate imports before the first poll, including in non-Qt callers.
            return self.opened or bool(self._order)
        # Retry can target an edited row. Check only the failures being retried.
        return any(
            switch.host.casefold() != self._unpolled_by_row[switch.row_id].host.casefold()
            for switch in self.to_poll(retry=True)
            if selected is None or switch.row_id in selected
        )

    def start(self, *, retry: bool = False, selected: set[str] | None = None,
              av_vlans: tuple[str, ...] = (), expect_querier: tuple[str, ...] = (),
              power: bool = False, fibre: bool = False, keep_addresses: bool = False) -> list[dict]:
        """Return a job for each switch, which later edits to the list do not change.

        A retry keeps the switches that worked. A new poll clears the last one.
        """
        if retry:
            av_vlans = tuple(self.av_vlans)
        if av_vlans and not selected:
            return []  # AV commands require an explicit selection, even outside Qt.
        jobs = []
        ssh_rows = {}
        for switch in self.to_poll(retry=retry):
            if selected is not None and switch.row_id not in selected:
                continue
            vendor = VENDORS[switch.vendor]
            if self.protocol == "SSH":
                ssh_rows[switch.row_id] = self._ssh_identity(switch)
            jobs.append({
                "row_id": switch.row_id,
                "host": switch.host,
                "vendor": switch.vendor,
                "av": bool(av_vlans),
                "power": (switch.row_id, switch.host, switch.vendor) in self._power_targets if retry else power,
                "fibre": (switch.row_id, switch.host, switch.vendor) in self._fibre_targets if retry else fibre,
                "device_type": vendor[f"device_type_{self.protocol.lower()}"],
                "collector": vendor["collector"],
                "parser": vendor["parser"],
                "credentials": self.login(switch),
            })
        if not jobs:
            return []
        if self.stop_counter_check:
            self.stop_counter_check()
        if not keep_addresses and self.needs_address_review(retry=retry, selected=selected):
            self.addresses = None
        self._polled_hosts = {job["row_id"]: job["host"] for job in jobs}
        if not retry:
            self._show([], [], __version__)
            self._power_targets = {
                (job["row_id"], job["host"], job["vendor"]) for job in jobs if job["power"]
            }
            self._fibre_targets = {
                (job["row_id"], job["host"], job["vendor"]) for job in jobs if job["fibre"]
            }
            self.av_vlans = list(av_vlans)
            self.expect_querier = list(expect_querier)
            self._order = list(self._polled_hosts)
            # Whatever Stop leaves unreached keeps this reason.
            self._unpolled_by_row = {
                row_id: UnpolledSwitch(host, STOPPED) for row_id, host in self._polled_hosts.items()
            }
        for row_id in self._polled_hosts:
            self._ssh_rows.pop(row_id, None)
        self._ssh_rows.update(ssh_rows)
        return jobs

    def _ssh_identity(self, row: Switch) -> tuple:
        # A shared edit only affects rows that use that particular fallback.
        revisions = tuple((row._revision(key), None if getattr(row, key) else self._revision(key))
                          for key in _LOGIN_FIELDS)
        return row.host, row.vendor, revisions

    def counter_target(self, result: ParsedSwitchData) -> tuple[SwitchTarget, str] | None:
        """Only reconnect to the matching live SSH row, never to an address from a file."""
        if self.opened or self.protocol != "SSH":
            return None
        matches = [s for s in self.switches if s.host.casefold() == result.host.casefold()]
        if len(matches) != 1 or sum(s.host.casefold() == result.host.casefold() for s in self.results) != 1:
            return None
        row = matches[0]
        login = self.login(row)
        if (self._by_row.get(row.row_id) is not result or not login.username or not login.password
                or self._ssh_rows.get(row.row_id) != self._ssh_identity(row)):
            return None
        return SwitchTarget(row.host, login), VENDORS[row.vendor]["device_type_ssh"]

    def failure_changes_poll(self, row_id: str, reason: str) -> bool:
        """Would closing mid-retry lose a change to a poll that can be saved?"""
        return bool(self.results) and self._unpolled_by_row.get(row_id) != UnpolledSwitch(
            self._polled_hosts[row_id], reason,
        )

    def finish(self, outcomes: dict) -> None:
        """Merge what a poll returned: ``{row_id: (parsed, error)}``, without unreached rows."""
        read = any(parsed is not None for parsed, _ in outcomes.values())
        for row_id, (parsed, error) in outcomes.items():
            if parsed is not None:
                self._by_row[row_id] = parsed
                self._unpolled_by_row.pop(row_id, None)
                self._failed.discard(row_id)
            elif error is not None:
                self._unpolled_by_row[row_id] = UnpolledSwitch(self._polled_hosts[row_id], error)
                self._failed.add(row_id)
        unpolled = [
            self._unpolled_by_row[row_id] for row_id in self._order if row_id in self._unpolled_by_row
        ]
        # Saved polls include failed addresses and reasons. Give any changed poll
        # a new results list so an earlier export cannot clear its warning.
        if read or (self.results and unpolled != self.unpolled):
            self.results = [self._by_row[row_id] for row_id in self._order if row_id in self._by_row]
            self.unsaved = self.at_risk = True
        self.unpolled = unpolled

    # ── Saved polls ────────────────────────────────────────────────────────

    @property
    def poll(self) -> Poll:
        return Poll(self.results, self.unpolled, self.app_version, self.av_vlans, self.expect_querier)

    def open(self, poll: Poll, *, keep_addresses: bool = False) -> None:
        """Show a saved poll. The switch list belongs to the last one, so nothing can be retried."""
        if self.stop_counter_check:
            self.stop_counter_check()
        if not keep_addresses:
            self.addresses = None
        self._show(poll.switches, poll.unpolled, poll.app_version)
        self._power_targets.clear()
        self._fibre_targets.clear()
        self.av_vlans = poll.av_vlans
        self.expect_querier = poll.expect_querier
        self.workspace_eligible = getattr(poll, "workspace_eligible", True)
        self.opened = True

    def _show(self, results, unpolled, app_version: str) -> None:
        self.port_baseline, self.baseline_name = None, ""
        self._ssh_rows.clear()
        self.results, self.unpolled, self.app_version = results, unpolled, app_version
        self.workspace_eligible = True
        self.opened = self.unsaved = self.at_risk = False
        self._failed = set()
        self._order, self._by_row, self._unpolled_by_row = [], {}, {}

    # ── Address files ──────────────────────────────────────────────────────

    def add_addresses(self, table: ArpTable) -> None:
        """Combine more ARP or DHCP entries with those already loaded."""
        if not table.entries:
            return
        if self.addresses is None:
            self.addresses = table
        else:
            self.addresses.extend(table)
