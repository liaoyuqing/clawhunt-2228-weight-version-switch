"""S2-IAM adapter seam.

The service does not own identities. Until the real identity service is wired in,
the caller is described by trusted gateway headers and the member-manager
directory is read from the local iam_mock_user table. Replacing this module is
the single integration point for S2-IAM.
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ProblemError
from app.models import MockIamUser

READ_PERMISSION = "calibration.version.read"
WRITE_PERMISSION = "calibration.version.write"
APPROVE_PERMISSION = "calibration.version.approve"
ALL_PERMISSIONS = (READ_PERMISSION, WRITE_PERMISSION, APPROVE_PERMISSION)

MEMBER_MANAGER_ROLE = "member_manager"


@dataclass(frozen=True)
class Principal:
    user_id: str
    org_id: str
    site_id: str
    roles: tuple[str, ...]
    permissions: frozenset[str]

    def has(self, permission: str) -> bool:
        return permission in self.permissions or "*" in self.permissions


def split_csv(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def principal_from_headers(
    actor_id: str | None,
    org_id: str | None,
    site_id: str | None,
    roles: str | None,
    permissions: str | None,
) -> Principal:
    if not actor_id:
        raise ProblemError(401, "unauthenticated", "未认证", "X-Actor-Id header is required")
    if not org_id or not site_id:
        raise ProblemError(
            400,
            "tenant_context_missing",
            "缺少租户上下文",
            "X-Org-Id and X-Site-Id headers are required",
        )
    return Principal(
        user_id=actor_id.strip(),
        org_id=org_id.strip(),
        site_id=site_id.strip(),
        roles=split_csv(roles),
        permissions=frozenset(split_csv(permissions)),
    )


def require(principal: Principal, permission: str) -> None:
    if not principal.has(permission):
        raise ProblemError(
            403,
            "permission_denied",
            "权限不足",
            "missing permission: " + permission,
            {"required_permission": permission},
        )


def member_managers(db: Session, org_id: str) -> list[MockIamUser]:
    """Directory lookup that the real S2-IAM member-manager query replaces."""
    stmt = (
        select(MockIamUser)
        .where(MockIamUser.org_id == org_id)
        .where(MockIamUser.is_member_manager.is_(True))
        .order_by(MockIamUser.user_id)
    )
    return list(db.scalars(stmt).all())