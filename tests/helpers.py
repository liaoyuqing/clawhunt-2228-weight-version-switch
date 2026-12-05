"""HTTP helpers shared by the acceptance tests."""

from datetime import timedelta

from app import clock
from app.iam import ALL_PERMISSIONS

BASE_URL = "/api/admin/calibration/weight-versions"
ORG = "org-demo"
SITE = "site-east"


def headers(user_id="user-ops-01", permissions=None, org=ORG, site=SITE, roles="ops_specialist"):
    perms = tuple(permissions) if permissions is not None else ALL_PERMISSIONS
    return {
        "X-Actor-Id": user_id,
        "X-Org-Id": org,
        "X-Site-Id": site,
        "X-Actor-Roles": roles,
        "X-Actor-Permissions": ",".join(perms),
    }


def create_candidate(client, run_id, *, actor="user-ops-01", **overrides):
    payload = {"source_run_id": str(run_id)}
    payload.update(overrides)
    return client.post(BASE_URL, json=payload, headers=headers(actor))


def start_shadow(client, version_id, *, actor="user-ops-01"):
    return client.post(BASE_URL + "/" + str(version_id) + "/start-shadow", headers=headers(actor))


def submit(client, version_id, *, actor="user-ops-01", report="docs/shadow/compare-2026-11.md"):
    return client.post(
        BASE_URL + "/" + str(version_id) + "/submit",
        json={"comparison_report": report},
        headers=headers(actor),
    )


def approve(client, version_id, *, actor="user-ops-02"):
    return client.post(BASE_URL + "/" + str(version_id) + "/approve", headers=headers(actor))


def reject(client, version_id, *, actor="user-ops-02", reason="影子指标未达预期"):
    return client.post(
        BASE_URL + "/" + str(version_id) + "/reject",
        json={"reason": reason},
        headers=headers(actor),
    )


def activate(client, version_id, *, actor="user-ops-02", **body):
    return client.post(
        BASE_URL + "/" + str(version_id) + "/activate", json=body or {}, headers=headers(actor)
    )


def rollback(client, version_id, *, actor="user-ops-02"):
    return client.post(BASE_URL + "/" + str(version_id) + "/rollback", headers=headers(actor))


def get_version(client, version_id, *, actor="user-ops-01"):
    return client.get(BASE_URL + "/" + str(version_id), headers=headers(actor))


def list_versions(client, *, status=None, page=1, page_size=20, actor="user-ops-01"):
    params = {"page": page, "page_size": page_size}
    if status:
        params["status"] = status
    return client.get(BASE_URL, params=params, headers=headers(actor))


def active_weights(client, *, actor="user-ops-01"):
    return client.get(BASE_URL + "/active", headers=headers(actor))


def audit_logs(client, *, version_id=None, actor="user-ops-01"):
    params = {"version_id": str(version_id)} if version_id else {}
    return client.get(BASE_URL + "/audit-logs", params=params, headers=headers(actor))


def recalc_jobs(client, *, actor="user-ops-01"):
    return client.get(BASE_URL + "/recalc-jobs", headers=headers(actor))


def notifications(client, version_id, *, actor="user-ops-01"):
    return client.get(BASE_URL + "/" + str(version_id) + "/notifications", headers=headers(actor))


def advance(days=0, hours=0, minutes=0, seconds=0):
    clock.set_now(clock.now() + timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds))
    return clock.now()


def full_flow(
    client,
    run_id,
    *,
    submitter="user-ops-01",
    approver="user-ops-02",
    report="docs/shadow/compare-2026-11.md",
    **weights,
):
    """create -> shadow -> 14 days -> submit -> approve -> activate; returns the version id."""
    created = create_candidate(client, run_id, actor=submitter, **weights)
    assert created.status_code == 201, created.text
    version_id = created.json()["id"]
    advance(seconds=1)
    assert start_shadow(client, version_id, actor=submitter).status_code == 200
    advance(days=14)
    submitted = submit(client, version_id, actor=submitter, report=report)
    assert submitted.status_code == 200, submitted.text
    advance(seconds=1)
    approved = approve(client, version_id, actor=approver)
    assert approved.status_code == 200, approved.text
    advance(seconds=1)
    activated = activate(client, version_id, actor=approver)
    assert activated.status_code == 200, activated.text
    return version_id
