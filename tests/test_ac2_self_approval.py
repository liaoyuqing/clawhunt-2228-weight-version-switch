"""AC2: the submitter can neither approve nor reject their own version."""

import pytest

from app.iam import READ_PERMISSION, WRITE_PERMISSION
from helpers import (
    advance,
    approve,
    audit_logs,
    create_candidate,
    get_version,
    headers,
    reject,
    start_shadow,
    submit,
)

BASE = "/api/admin/calibration/weight-versions"


def _submitted(client, demo, submitter="user-ops-01"):
    created = create_candidate(client, demo.run_id, actor=submitter)
    version_id = created.json()["id"]
    assert start_shadow(client, version_id, actor=submitter).status_code == 200
    advance(days=14)
    assert submit(client, version_id, actor=submitter).status_code == 200
    return version_id


def test_submitter_cannot_approve_own_version(client, demo):
    version_id = _submitted(client, demo)
    response = approve(client, version_id, actor="user-ops-01")
    assert response.status_code == 403
    body = response.json()
    assert body["code"] == "self_approval_forbidden"
    assert body["context"]["submitter_id"] == "user-ops-01"
    version = get_version(client, version_id).json()
    assert version["status"] == "submitted"
    assert version["approver_id"] is None
    actions = [item["action"] for item in audit_logs(client, version_id=version_id).json()["items"]]
    assert "weight_version.approve" not in actions


def test_submitter_cannot_reject_own_version(client, demo):
    version_id = _submitted(client, demo)
    response = reject(client, version_id, actor="user-ops-01")
    assert response.status_code == 403
    assert response.json()["code"] == "self_approval_forbidden"
    assert get_version(client, version_id).json()["status"] == "submitted"


def test_approver_without_permission_gets_403(client, demo):
    version_id = _submitted(client, demo)
    response = client.post(
        BASE + "/" + version_id + "/approve",
        headers=headers("user-auditor-01", permissions=[READ_PERMISSION]),
    )
    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"
    assert response.json()["context"]["required_permission"] == "calibration.version.approve"


def test_writer_without_approve_permission_gets_403(client, demo):
    version_id = _submitted(client, demo)
    response = client.post(
        BASE + "/" + version_id + "/approve",
        headers=headers("user-ops-03", permissions=[READ_PERMISSION, WRITE_PERMISSION]),
    )
    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"


def test_other_approver_can_approve(client, demo):
    version_id = _submitted(client, demo)
    response = approve(client, version_id, actor="user-ops-02")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "approved"
    assert body["approver_id"] == "user-ops-02"
    assert body["approved_at"] is not None
    assert body["submitter_id"] == "user-ops-01"


def test_second_approval_returns_409(client, demo):
    version_id = _submitted(client, demo)
    assert approve(client, version_id, actor="user-ops-02").status_code == 200
    response = approve(client, version_id, actor="user-ops-02")
    assert response.status_code == 409
    assert response.json()["code"] == "invalid_transition"
