"""Unit tests for the version lifecycle state machine."""

import pytest

from app.errors import ProblemError
from app.services.state_machine import VersionStatus, allowed_from, assert_transition


def test_candidate_can_only_start_shadow():
    assert allowed_from("candidate") == ["shadow"]


def test_illegal_transition_raises_problem_409():
    with pytest.raises(ProblemError) as exc:
        assert_transition("candidate", VersionStatus.ACTIVE)
    assert exc.value.status_code == 409
    assert exc.value.code == "invalid_transition"
    assert exc.value.context["from_status"] == "candidate"
    assert exc.value.context["to_status"] == "active"
    assert exc.value.context["allowed"] == ["shadow"]


def test_terminal_states_have_no_exit():
    assert allowed_from("retired") == []
    assert allowed_from("rejected") == []


def test_active_can_only_be_retired():
    assert allowed_from("active") == ["retired"]


def test_submitted_can_be_approved_or_rejected():
    assert allowed_from("submitted") == ["approved", "rejected"]


def test_happy_path_transitions_are_allowed():
    path = ["candidate", "shadow", "submitted", "approved", "active", "retired"]
    for current, target in zip(path, path[1:]):
        assert_transition(current, VersionStatus(target))
