"""AC1: submit before the 14-day shadow window returns 409."""

from app import clock
from helpers import advance, audit_logs, create_candidate, get_version, start_shadow, submit


def _shadowing(client, demo):
    created = create_candidate(client, demo.run_id)
    assert created.status_code == 201, created.text
    version_id = created.json()["id"]
    assert start_shadow(client, version_id).status_code == 200
    return version_id


def test_submit_on_day_13_returns_409(client, demo):
    version_id = _shadowing(client, demo)
    advance(days=13, hours=23)
    response = submit(client, version_id)
    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "shadow_window_not_met"
    assert body["context"]["days_required"] == 14
    assert body["context"]["days_elapsed"] == 13.958
    assert body["context"]["version_id"] == version_id
    assert body["status"] == 409
    assert get_version(client, version_id).json()["status"] == "shadow"


def test_rejected_submit_writes_no_submit_audit(client, demo):
    version_id = _shadowing(client, demo)
    advance(days=10)
    assert submit(client, version_id).status_code == 409
    items = audit_logs(client, version_id=version_id).json()["items"]
    assert [item["action"] for item in items] == [
        "weight_version.create",
        "weight_version.start_shadow",
    ]


def test_submit_on_day_14_succeeds(client, demo):
    version_id = _shadowing(client, demo)
    advance(days=14)
    response = submit(client, version_id)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "submitted"
    assert body["submitter_id"] == "user-ops-01"
    assert body["submitted_at"] is not None
    assert body["comparison_report"] == "docs/shadow/compare-2026-11.md"


def test_missing_report_returns_409_after_window(client, demo):
    version_id = _shadowing(client, demo)
    advance(days=20)
    response = submit(client, version_id, report="")
    assert response.status_code == 409
    assert response.json()["code"] == "comparison_report_missing"
    assert get_version(client, version_id).json()["status"] == "shadow"


def test_submit_before_shadow_returns_409(client, demo):
    created = create_candidate(client, demo.run_id)
    version_id = created.json()["id"]
    response = submit(client, version_id)
    assert response.status_code == 409
    assert response.json()["code"] == "invalid_transition"
    assert response.json()["context"]["from_status"] == "candidate"
    assert response.json()["context"]["allowed"] == ["shadow"]
