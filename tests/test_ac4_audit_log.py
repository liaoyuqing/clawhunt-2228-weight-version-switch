"""AC4: activation and rollback each write exactly one audit entry."""

from helpers import advance, audit_logs, full_flow, rollback


def test_activation_writes_exactly_one_audit_entry(client, demo):
    version_id = full_flow(client, demo.run_id)
    items = audit_logs(client, version_id=version_id).json()["items"]
    entries = [item for item in items if item["action"] == "weight_version.activate"]
    assert len(entries) == 1
    entry = entries[0]
    assert entry["actor_id"] == "user-ops-02"
    assert entry["object_id"] == version_id
    assert entry["object_type"] == "calibration.weight_version"
    assert entry["source"] == "s2-audit-mock"
    assert entry["payload"]["from_status"] == "approved"
    assert entry["payload"]["to_status"] == "active"
    assert entry["payload"]["retired_version_id"] is None


def test_rollback_writes_exactly_one_audit_entry(client, demo):
    v1 = full_flow(client, demo.run_id)
    advance(days=1)
    v2 = full_flow(client, demo.run_id)
    rolled = rollback(client, v2).json()

    items = audit_logs(client, version_id=rolled["id"]).json()["items"]
    entries = [item for item in items if item["action"] == "weight_version.rollback"]
    assert len(entries) == 1
    payload = entries[0]["payload"]
    assert payload["rollback_of"] == v2
    assert payload["restored_from_version_no"] == 1
    assert payload["to_status"] == "active"
    assert entries[0]["actor_id"] == "user-ops-02"


def test_every_lifecycle_action_writes_one_entry(client, demo):
    version_id = full_flow(client, demo.run_id)
    # the collection endpoint defaults to newest-first
    items = audit_logs(client, version_id=version_id).json()["items"]
    assert [item["action"] for item in items] == [
        "weight_version.activate",
        "weight_version.approve",
        "weight_version.submit",
        "weight_version.start_shadow",
        "weight_version.create",
    ]
    assert [item["payload"]["to_status"] for item in items] == [
        "active",
        "approved",
        "submitted",
        "shadow",
        "candidate",
    ]
    assert {item["actor_id"] for item in items} == {"user-ops-01", "user-ops-02"}


def test_audit_logs_are_tenant_scoped(client, demo):
    version_id = full_flow(client, demo.run_id)
    other_tenant = audit_logs(client, actor="user-ops-01")
    assert other_tenant.status_code == 200
    assert other_tenant.json()["total"] >= 5
    filtered = audit_logs(client, version_id=version_id).json()
    assert filtered["total"] == 5
