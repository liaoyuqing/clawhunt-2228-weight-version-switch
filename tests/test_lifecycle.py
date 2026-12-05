"""Full lifecycle, notifications, scheduling, filtering and tenant isolation."""

from datetime import timedelta

from app import clock
from app.services.version_service import apply_due_activations
from helpers import (
    active_weights,
    activate,
    advance,
    approve,
    audit_logs,
    create_candidate,
    full_flow,
    get_version,
    list_versions,
    notifications,
    reject,
    rollback,
    start_shadow,
    submit,
)

NOTICE = "健康分权重已调整，部分会员状态可能变化"


def test_lifecycle_statuses_in_order(client, demo):
    created = create_candidate(client, demo.run_id)
    assert created.status_code == 201
    version_id = created.json()["id"]
    assert created.json()["status"] == "candidate"
    assert created.json()["version_no"] == 1

    shadowed = start_shadow(client, version_id)
    assert shadowed.json()["status"] == "shadow"
    assert shadowed.json()["shadow_started_at"] is not None

    advance(days=14)
    submitted = submit(client, version_id)
    assert submitted.json()["status"] == "submitted"
    assert submitted.json()["comparison_report"].endswith("compare-2026-11.md")

    approved = approve(client, version_id)
    assert approved.json()["status"] == "approved"

    activated = activate(client, version_id)
    assert activated.json()["status"] == "active"
    assert activated.json()["activated_at"] is not None
    assert activated.json()["effective_at"] is not None


def test_activation_retires_previous_version(client, demo):
    v1 = full_flow(client, demo.run_id)
    advance(days=1)
    v2 = full_flow(client, demo.run_id)

    retired = get_version(client, v1).json()
    assert retired["status"] == "retired"
    assert retired["retired_at"] is not None
    assert get_version(client, v2).json()["status"] == "active"
    assert active_weights(client).json()["version_id"] == v2


def test_activation_notifies_all_member_managers(client, demo):
    version_id = full_flow(client, demo.run_id)
    body = notifications(client, version_id).json()
    assert body["total"] == 3
    recipients = sorted(item["recipient_id"] for item in body["items"])
    assert recipients == ["user-mm-01", "user-mm-02", "user-mm-03"]
    for item in body["items"]:
        assert item["body"] == NOTICE
        assert item["title"] == "健康分权重调整通知"
        assert item["channel"] == "inbox"
        assert item["recipient_role"] == "member_manager"
        assert item["status"] == "queued"


def test_rollback_notifies_all_member_managers(client, demo):
    v1 = full_flow(client, demo.run_id)
    advance(days=1)
    v2 = full_flow(client, demo.run_id)
    rolled = rollback(client, v2).json()
    body = notifications(client, rolled["id"]).json()
    assert body["total"] == 3
    assert {item["body"] for item in body["items"]} == {NOTICE}


def test_scheduled_activation_applies_later(client, demo, db):
    created = create_candidate(client, demo.run_id)
    version_id = created.json()["id"]
    start_shadow(client, version_id)
    advance(days=14)
    assert submit(client, version_id).status_code == 200
    assert approve(client, version_id).status_code == 200

    effective_at = clock.now() + timedelta(hours=2)
    response = activate(client, version_id, effective_at=effective_at.isoformat())
    assert response.status_code == 200
    assert response.json()["status"] == "scheduled"
    actions = [item["action"] for item in audit_logs(client, version_id=version_id).json()["items"]]
    assert "weight_version.schedule" in actions
    assert "weight_version.activate" not in actions

    db.expire_all()
    promoted = apply_due_activations(db, now=effective_at + timedelta(minutes=5))
    assert promoted == 1
    db.commit()

    assert get_version(client, version_id).json()["status"] == "active"
    actions = [item["action"] for item in audit_logs(client, version_id=version_id).json()["items"]]
    assert actions.count("weight_version.activate") == 1


def test_reject_records_reason_and_blocks_activation(client, demo):
    created = create_candidate(client, demo.run_id)
    version_id = created.json()["id"]
    start_shadow(client, version_id)
    advance(days=14)
    assert submit(client, version_id).status_code == 200
    rejected = reject(client, version_id, reason="样本量不足，退回补充影子数据")
    assert rejected.status_code == 200
    body = rejected.json()
    assert body["status"] == "rejected"
    assert body["reject_reason"] == "样本量不足，退回补充影子数据"
    assert body["approver_id"] == "user-ops-02"
    response = activate(client, version_id)
    assert response.status_code == 409
    assert response.json()["code"] == "invalid_transition"


def test_list_filters_and_paginates(client, demo):
    first = create_candidate(client, demo.run_id).json()["id"]
    second = create_candidate(client, demo.run_id).json()["id"]
    third = create_candidate(client, demo.run_id).json()["id"]

    page = list_versions(client, page=1, page_size=2).json()
    assert page["total"] == 3
    assert page["page"] == 1
    assert page["page_size"] == 2
    assert [item["id"] for item in page["items"]] == [third, second]

    page2 = list_versions(client, page=2, page_size=2).json()
    assert [item["id"] for item in page2["items"]] == [first]

    filtered = list_versions(client, status="candidate").json()
    assert filtered["total"] == 3
    assert {item["status"] for item in filtered["items"]} == {"candidate"}

    empty = list_versions(client, status="active").json()
    assert empty["total"] == 0


def test_start_shadow_twice_returns_409(client, demo):
    version_id = create_candidate(client, demo.run_id).json()["id"]
    assert start_shadow(client, version_id).status_code == 200
    response = start_shadow(client, version_id)
    assert response.status_code == 409
    assert response.json()["code"] == "invalid_transition"


def test_other_tenant_cannot_see_version(client, demo):
    version_id = create_candidate(client, demo.run_id).json()["id"]
    response = client.get(
        "/api/admin/calibration/weight-versions/" + version_id,
        headers={
            "X-Actor-Id": "user-ops-01",
            "X-Org-Id": "org-other",
            "X-Site-Id": "site-east",
            "X-Actor-Permissions": "calibration.version.read",
        },
    )
    assert response.status_code == 404
    assert response.json()["code"] == "version_not_found"


def test_unknown_version_returns_404(client, demo):
    response = get_version(client, "00000000-0000-4000-8000-000000000000")
    assert response.status_code == 404
    assert response.json()["code"] == "version_not_found"
