"""AC3: rollback restores the previous weights and triggers the daily recalculation."""

from datetime import datetime

import pytest

from app import clock
from helpers import (
    active_weights,
    advance,
    full_flow,
    get_version,
    recalc_jobs,
    rollback,
)


def _second_version(client, demo):
    v1 = full_flow(client, demo.run_id)
    advance(days=1)
    v2 = full_flow(
        client,
        demo.run_id,
        health={"activity": 30, "growth": 14},
        match={"resource": 0.30, "demand": 0.20},
    )
    return v1, v2


def test_rollback_restores_previous_weights(client, demo):
    v1, v2 = _second_version(client, demo)
    before = active_weights(client).json()
    assert before["version_id"] == v2
    assert before["health_weights"]["activity"] == 30

    response = rollback(client, v2)
    assert response.status_code == 201
    restored = response.json()
    assert restored["status"] == "active"
    assert restored["rollback_of"] == v2
    assert restored["health_weights"]["activity"] == 22
    assert restored["match_weights"]["resource"] == pytest.approx(0.24)

    current = active_weights(client).json()
    assert current["version_id"] == restored["id"]
    assert current["version_no"] == 3
    assert current["source"] == "active"
    assert current["health_weights"] == demo.health
    assert current["match_weights"] == demo.match

    retired = get_version(client, v2).json()
    assert retired["status"] == "retired"
    assert retired["retired_at"] is not None
    assert get_version(client, v1).json()["status"] == "retired"


def test_rollback_triggers_daily_recalc(client, demo):
    v1, v2 = _second_version(client, demo)
    today = clock.now().date()
    rolled = rollback(client, v2).json()

    jobs = recalc_jobs(client).json()
    matching = [job for job in jobs["items"] if job["reason"] == "weight_version.rollback"]
    assert len(matching) == 1
    job = matching[0]
    assert job["job_date"] == today.isoformat()
    assert job["triggered_by_version_id"] == rolled["id"]
    assert job["status"] == "queued"
    assert job["scope"] == "site"


def test_rollback_takes_effect_within_one_minute(client, demo):
    v1, v2 = _second_version(client, demo)
    response = rollback(client, v2)
    body = response.json()
    effective_at = datetime.fromisoformat(body["effective_at"])
    delta = abs((effective_at - clock.now()).total_seconds())
    assert delta <= 60
    assert body["activated_at"] is not None


def test_rollback_without_history_returns_409(client, demo):
    version_id = full_flow(client, demo.run_id)
    response = rollback(client, version_id)
    assert response.status_code == 409
    assert response.json()["code"] == "no_retired_version"


def test_rollback_of_retired_version_returns_409(client, demo):
    v1, v2 = _second_version(client, demo)
    response = rollback(client, v1)
    assert response.status_code == 409
    assert response.json()["code"] == "not_active_version"
    assert response.json()["context"]["status"] == "retired"


def test_active_weights_fall_back_to_defaults(client, demo):
    body = active_weights(client).json()
    assert body["source"] == "default"
    assert body["version_id"] is None
    assert body["health_weights"]["activity"] == 25
    assert body["match_weights"]["resource"] == pytest.approx(0.25)
