"""Weight constraint validation for candidate creation."""

import pytest

from app.errors import ProblemError
from app.services.weights import validate_health, validate_match
from helpers import create_candidate


def _violations(response):
    body = response.json()
    assert body["code"] == "weights_invalid"
    return body["context"]["violations"]


def test_tweak_keeps_remaining_weights_from_run(client, demo):
    response = create_candidate(client, demo.run_id, health={"activity": 26, "growth": 18})
    assert response.status_code == 201
    body = response.json()
    assert body["health_weights"]["activity"] == 26
    assert body["health_weights"]["growth"] == 18
    assert body["health_weights"]["collaboration"] == 15
    assert sum(body["health_weights"].values()) == 100
    assert body["match_weights"] == demo.match
    assert body["source_run_no"] == demo.run_no


def test_health_sum_must_be_100(client, demo):
    response = create_candidate(client, demo.run_id, health={"activity": 25})
    assert response.status_code == 422
    messages = " ".join(item["message"] for item in _violations(response))
    assert "total 100" in messages


def test_health_item_below_minimum(client, demo):
    response = create_candidate(client, demo.run_id, health={"activity": 4, "collaboration": 33})
    assert response.status_code == 422
    fields = {item["field"] for item in _violations(response)}
    assert "health.activity" in fields


def test_health_item_above_maximum(client, demo):
    response = create_candidate(client, demo.run_id, health={"activity": 51})
    assert response.status_code == 422
    fields = {item["field"] for item in _violations(response)}
    assert "health.activity" in fields


def test_unknown_health_key(client, demo):
    response = create_candidate(client, demo.run_id, health={"bonus": 10})
    assert response.status_code == 422
    messages = " ".join(item["message"] for item in _violations(response))
    assert "unknown keys: bonus" in messages


def test_match_item_above_half(client, demo):
    response = create_candidate(
        client,
        demo.run_id,
        match={"resource": 0.6, "demand": 0.1, "industry": 0.1, "region": 0.1, "capability": 0.1},
    )
    assert response.status_code == 422
    fields = {item["field"] for item in _violations(response)}
    assert "match.resource" in fields


def test_match_sum_must_be_one(client, demo):
    response = create_candidate(
        client, demo.run_id, match={"resource": 0.30, "demand": 0.30}
    )
    assert response.status_code == 422
    messages = " ".join(item["message"] for item in _violations(response))
    assert "total 1" in messages


def test_boundary_values_are_accepted(client, demo):
    response = create_candidate(
        client,
        demo.run_id,
        health={"activity": 20, "contribution": 20, "compliance": 20, "growth": 20, "collaboration": 20},
        match={"resource": 0.5, "demand": 0.2, "industry": 0.1, "region": 0.1, "capability": 0.1},
    )
    assert response.status_code == 201
    assert response.json()["health_weights"]["activity"] == 20
    assert response.json()["match_weights"]["resource"] == pytest.approx(0.5)


def test_float_tolerance_accepts_rounding_noise(client, demo):
    response = create_candidate(
        client,
        demo.run_id,
        match={
            "resource": 0.25,
            "demand": 0.25,
            "industry": 0.2,
            "region": 0.15,
            "capability": 0.149999999,
        },
    )
    assert response.status_code == 201
    assert sum(response.json()["match_weights"].values()) == pytest.approx(1.0)


def test_weights_error_uses_problem_json(client, demo):
    response = create_candidate(client, demo.run_id, health={"activity": 100})
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["type"] == "urn:calibration:problem:weights_invalid"


def test_unknown_calibration_run_returns_404(client, demo):
    response = create_candidate(client, "11111111-1111-4111-8111-111111111111")
    assert response.status_code == 404
    assert response.json()["code"] == "calibration_run_not_found"


def test_incomplete_calibration_run_returns_409(client, demo, db):
    from app.models import CalibrationRun

    run = CalibrationRun(
        org_id="org-demo",
        site_id="site-east",
        created_by="user-ops-01",
        run_no=13,
        status="running",
        recommended_health_weights=demo.health,
        recommended_match_weights=demo.match,
        sample_size=64,
    )
    db.add(run)
    db.commit()
    response = create_candidate(client, run.id)
    assert response.status_code == 409
    assert response.json()["code"] == "calibration_run_not_ready"


def test_validate_health_reports_missing_keys():
    with pytest.raises(ProblemError) as exc:
        validate_health({"activity": 20})
    assert exc.value.code == "weights_invalid"
    messages = " ".join(item["message"] for item in exc.value.context["violations"])
    assert "missing keys" in messages


def test_validate_match_reports_missing_keys():
    with pytest.raises(ProblemError) as exc:
        validate_match({"resource": 0.5})
    assert exc.value.code == "weights_invalid"
    messages = " ".join(item["message"] for item in exc.value.context["violations"])
    assert "missing keys" in messages
