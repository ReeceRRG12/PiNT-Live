"""Changes and coverage are separate. An unavailable side is never a new value."""

from dataclasses import dataclass


CONFIG = "Configuration"
OBSERVED = "Observed"
MEMBERS = "Membership"
GAP = "Coverage"
CATEGORIES = (CONFIG, OBSERVED, MEMBERS, GAP)


@dataclass(frozen=True)
class Delta:
    kind: str
    scope: str
    field: str
    before: str
    after: str
    next_check: str
    detail: str = ""
