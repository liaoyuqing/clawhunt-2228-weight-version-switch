"""FastAPI dependencies: database session, caller identity, permissions."""

from fastapi import Depends, Header

from app.iam import Principal, principal_from_headers, require


def get_principal(
    x_actor_id: str | None = Header(default=None, alias="X-Actor-Id"),
    x_org_id: str | None = Header(default=None, alias="X-Org-Id"),
    x_site_id: str | None = Header(default=None, alias="X-Site-Id"),
    x_actor_roles: str | None = Header(default=None, alias="X-Actor-Roles"),
    x_actor_permissions: str | None = Header(default=None, alias="X-Actor-Permissions"),
) -> Principal:
    return principal_from_headers(
        x_actor_id, x_org_id, x_site_id, x_actor_roles, x_actor_permissions
    )


def require_permission(permission: str):
    def _dependency(principal: Principal = Depends(get_principal)) -> Principal:
        require(principal, permission)
        return principal

    return _dependency
