"""Weight version endpoints under /api/admin/calibration/weight-versions."""

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import require_permission
from app.iam import APPROVE_PERMISSION, READ_PERMISSION, WRITE_PERMISSION, Principal
from app.schemas import (
    ActivateRequest,
    ActiveWeightsOut,
    AuditLogPage,
    NotificationPage,
    RecalcJobPage,
    RejectRequest,
    SubmitRequest,
    WeightVersionCreate,
    WeightVersionOut,
    WeightVersionPage,
)
from app.services import version_service

router = APIRouter(
    prefix="/api/admin/calibration/weight-versions",
    tags=["calibration-weight-versions"],
)


def _commit(db: Session, version):
    db.commit()
    db.refresh(version)
    return version


@router.post("", response_model=WeightVersionOut, status_code=status.HTTP_201_CREATED)
def create_weight_version(
    payload: WeightVersionCreate,
    principal: Principal = Depends(require_permission(WRITE_PERMISSION)),
    db: Session = Depends(get_db),
) -> WeightVersionOut:
    """Create a candidate version from a completed calibration run."""
    version = version_service.create_candidate(db, principal, payload)
    return _commit(db, version)


@router.get("", response_model=WeightVersionPage)
def list_weight_versions(
    version_status: str | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    principal: Principal = Depends(require_permission(READ_PERMISSION)),
    db: Session = Depends(get_db),
) -> WeightVersionPage:
    items, total, current_page, size = version_service.list_versions(
        db, principal, status=version_status, page=page, page_size=page_size
    )
    return WeightVersionPage(items=items, total=total, page=current_page, page_size=size)


@router.get("/active", response_model=ActiveWeightsOut)
def get_active_weights(
    principal: Principal = Depends(require_permission(READ_PERMISSION)),
    db: Session = Depends(get_db),
) -> ActiveWeightsOut:
    """Current effective weights for the caller's site."""
    return ActiveWeightsOut(**version_service.get_active_weights(db, principal))


@router.get("/audit-logs", response_model=AuditLogPage)
def list_audit_logs(
    version_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(require_permission(READ_PERMISSION)),
    db: Session = Depends(get_db),
) -> AuditLogPage:
    items, total = version_service.list_audit_logs(
        db, principal, version_id=version_id, limit=limit, newest_first=True
    )
    return AuditLogPage(items=items, total=total)


@router.get("/recalc-jobs", response_model=RecalcJobPage)
def list_recalc_jobs(
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(require_permission(READ_PERMISSION)),
    db: Session = Depends(get_db),
) -> RecalcJobPage:
    items, total = version_service.list_recalc_jobs(db, principal, limit=limit)
    return RecalcJobPage(items=items, total=total)


@router.get("/{version_id}", response_model=WeightVersionOut)
def get_weight_version(
    version_id: uuid.UUID,
    principal: Principal = Depends(require_permission(READ_PERMISSION)),
    db: Session = Depends(get_db),
) -> WeightVersionOut:
    return version_service.get_version(db, principal, version_id)


@router.post("/{version_id}/start-shadow", response_model=WeightVersionOut)
def start_shadow(
    version_id: uuid.UUID,
    principal: Principal = Depends(require_permission(WRITE_PERMISSION)),
    db: Session = Depends(get_db),
) -> WeightVersionOut:
    return _commit(db, version_service.start_shadow(db, principal, version_id))


@router.post("/{version_id}/submit", response_model=WeightVersionOut)
def submit_for_approval(
    version_id: uuid.UUID,
    payload: SubmitRequest,
    principal: Principal = Depends(require_permission(WRITE_PERMISSION)),
    db: Session = Depends(get_db),
) -> WeightVersionOut:
    return _commit(db, version_service.submit(db, principal, version_id, payload))


@router.post("/{version_id}/approve", response_model=WeightVersionOut)
def approve_version(
    version_id: uuid.UUID,
    principal: Principal = Depends(require_permission(APPROVE_PERMISSION)),
    db: Session = Depends(get_db),
) -> WeightVersionOut:
    return _commit(db, version_service.approve(db, principal, version_id))


@router.post("/{version_id}/reject", response_model=WeightVersionOut)
def reject_version(
    version_id: uuid.UUID,
    payload: RejectRequest,
    principal: Principal = Depends(require_permission(APPROVE_PERMISSION)),
    db: Session = Depends(get_db),
) -> WeightVersionOut:
    return _commit(db, version_service.reject(db, principal, version_id, payload))


@router.post("/{version_id}/activate", response_model=WeightVersionOut)
def activate_version(
    version_id: uuid.UUID,
    payload: ActivateRequest | None = None,
    principal: Principal = Depends(require_permission(WRITE_PERMISSION)),
    db: Session = Depends(get_db),
) -> WeightVersionOut:
    """Make the version effective and retire the previous active version."""
    request = payload or ActivateRequest()
    return _commit(db, version_service.activate(db, principal, version_id, request))


@router.post(
    "/{version_id}/rollback",
    response_model=WeightVersionOut,
    status_code=status.HTTP_201_CREATED,
)
def rollback_version(
    version_id: uuid.UUID,
    principal: Principal = Depends(require_permission(WRITE_PERMISSION)),
    db: Session = Depends(get_db),
) -> WeightVersionOut:
    """Restore the newest retired version as a fresh active record."""
    return _commit(db, version_service.rollback(db, principal, version_id))


@router.get("/{version_id}/audit-logs", response_model=AuditLogPage)
def list_version_audit_logs(
    version_id: uuid.UUID,
    principal: Principal = Depends(require_permission(READ_PERMISSION)),
    db: Session = Depends(get_db),
) -> AuditLogPage:
    version_service.get_version(db, principal, version_id)
    items, total = version_service.list_audit_logs(
        db, principal, version_id=version_id, limit=200
    )
    return AuditLogPage(items=items, total=total)


@router.get("/{version_id}/notifications", response_model=NotificationPage)
def list_version_notifications(
    version_id: uuid.UUID,
    principal: Principal = Depends(require_permission(READ_PERMISSION)),
    db: Session = Depends(get_db),
) -> NotificationPage:
    items, total = version_service.list_notifications(db, principal, version_id)
    return NotificationPage(items=items, total=total)
