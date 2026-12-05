"""HTTP contract: routes, problem envelope, pagination shape."""

BASE = "/api/admin/calibration/weight-versions"

EXPECTED_PATHS = {
    BASE: {"get", "post"},
    BASE + "/active": {"get"},
    BASE + "/audit-logs": {"get"},
    BASE + "/recalc-jobs": {"get"},
    BASE + "/{version_id}": {"get"},
    BASE + "/{version_id}/start-shadow": {"post"},
    BASE + "/{version_id}/submit": {"post"},
    BASE + "/{version_id}/approve": {"post"},
    BASE + "/{version_id}/reject": {"post"},
    BASE + "/{version_id}/activate": {"post"},
    BASE + "/{version_id}/rollback": {"post"},
    BASE + "/{version_id}/audit-logs": {"get"},
    BASE + "/{version_id}/notifications": {"get"},
}


def test_openapi_contract(client):
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]
    for path, methods in EXPECTED_PATHS.items():
        assert path in paths, path
        assert methods <= set(paths[path]), path


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_missing_actor_header_returns_401(client, demo):
    response = client.get(BASE)
    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"
    assert response.headers["content-type"].startswith("application/problem+json")


def test_read_permission_required(client, demo):
    response = client.get(
        BASE,
        headers={
            "X-Actor-Id": "user-ops-01",
            "X-Org-Id": "org-demo",
            "X-Site-Id": "site-east",
        },
    )
    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"


def test_malformed_body_returns_422(client, demo):
    payload = {
        "source_run_id": str(demo.run_id),
        "health": {"activity": "high"},
    }
    response = client.post(
        BASE,
        json=payload,
        headers={
            "X-Actor-Id": "user-ops-01",
            "X-Org-Id": "org-demo",
            "X-Site-Id": "site-east",
            "X-Actor-Permissions": "calibration.version.read,calibration.version.write",
        },
    )
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["context"]["errors"]


def test_unknown_route_returns_404(client):
    response = client.get(BASE + "/no-such-sub-resource/x")
    assert response.status_code == 404
    assert response.json()["code"] == "route_not_found"


def test_create_response_has_contract_fields(client, demo):
    response = client.post(
        BASE,
        json={"source_run_id": str(demo.run_id)},
        headers={
            "X-Actor-Id": "user-ops-01",
            "X-Org-Id": "org-demo",
            "X-Site-Id": "site-east",
            "X-Actor-Permissions": "calibration.version.read,calibration.version.write",
        },
    )
    assert response.status_code == 201
    body = response.json()
    expected = {
        "id",
        "org_id",
        "site_id",
        "version_no",
        "status",
        "health_weights",
        "match_weights",
        "source_run_id",
        "source_run_no",
        "shadow_started_at",
        "submitted_at",
        "submitter_id",
        "comparison_report",
        "comparison_notes",
        "approved_at",
        "approver_id",
        "rejected_at",
        "reject_reason",
        "effective_at",
        "activated_at",
        "retired_at",
        "rollback_of",
        "note",
        "created_at",
        "created_by",
        "updated_at",
    }
    assert set(body) == expected
    assert body["org_id"] == "org-demo"
    assert body["site_id"] == "site-east"
    assert body["created_by"] == "user-ops-01"


def test_list_page_shape(client, demo):
    response = client.get(
        BASE,
        params={"page": 1, "page_size": 10},
        headers={
            "X-Actor-Id": "user-ops-01",
            "X-Org-Id": "org-demo",
            "X-Site-Id": "site-east",
            "X-Actor-Permissions": "calibration.version.read",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"items", "total", "page", "page_size"}
    assert body["items"] == []
    assert body["total"] == 0


def test_invalid_page_size_returns_422(client, demo):
    response = client.get(
        BASE,
        params={"page_size": 500},
        headers={
            "X-Actor-Id": "user-ops-01",
            "X-Org-Id": "org-demo",
            "X-Site-Id": "site-east",
            "X-Actor-Permissions": "calibration.version.read",
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
