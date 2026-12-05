"""Explicit lifecycle state machine for weight versions."""

from enum import Enum

from app.errors import ProblemError


class VersionStatus(str, Enum):
    CANDIDATE = "candidate"
    SHADOW = "shadow"
    SUBMITTED = "submitted"
    APPROVED = "approved"
    SCHEDULED = "scheduled"
    ACTIVE = "active"
    RETIRED = "retired"
    REJECTED = "rejected"


TRANSITIONS: dict[str, set[str]] = {
    VersionStatus.CANDIDATE.value: {VersionStatus.SHADOW.value},
    VersionStatus.SHADOW.value: {VersionStatus.SUBMITTED.value},
    VersionStatus.SUBMITTED.value: {VersionStatus.APPROVED.value, VersionStatus.REJECTED.value},
    VersionStatus.APPROVED.value: {VersionStatus.ACTIVE.value, VersionStatus.SCHEDULED.value},
    VersionStatus.SCHEDULED.value: {VersionStatus.ACTIVE.value},
    VersionStatus.ACTIVE.value: {VersionStatus.RETIRED.value},
    VersionStatus.RETIRED.value: set(),
    VersionStatus.REJECTED.value: set(),
}


def allowed_from(current: str) -> list[str]:
    return sorted(TRANSITIONS.get(current, set()))


def assert_transition(current: str, target: VersionStatus) -> None:
    if target.value not in TRANSITIONS.get(current, set()):
        raise ProblemError(
            409,
            "invalid_transition",
            "状态流转不允许",
            "cannot move from " + current + " to " + target.value,
            {"from_status": current, "to_status": target.value, "allowed": allowed_from(current)},
        )