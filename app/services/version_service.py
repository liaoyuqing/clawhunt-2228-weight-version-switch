"""Weight version lifecycle: create, shadow, submit, approve, activate, rollback."""

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import clock
from app.audit import record
from app.config import settings
from app.errors import ProblemError
from app.iam import APPROVE_PERMISSION, WRITE_PERMISSION, Principal, require
from app.models import AuditLog, CalibrationRun, HealthRecalcJob, Notification, WeightVersion
from app.notify import notify_member_managers
from app.schemas import ActivateRequest, RejectRequest, SubmitRequest, WeightVersionCreate
from app.services import weights as weight_rules
from app.services.recalc import trigger_daily_recalc
from app.services.state_machine import VersionStatus, allowed_from, assert_transition

AUDIT_CREATE = "weight_version.create"
AUDIT_SHADOW = "weight_version.start_shadow"
AUDIT_SUBMIT = "weight_version.submit"
AUDIT_APPROVE = "weight_version.approve"
AUDIT_REJECT = "weight_version.reject"
AUDIT_SCHEDULE = "weight_version.schedule"
AUDIT_ACTIVATE = "weight_version.activate"
AUDIT_ROLLBACK = "weight_version.rollback"

ACTIVATION_GRACE = timedelta(seconds=1)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _get_version(db: Session, version_id: uuid.UUID, principal: Principal) -> WeightVersion:
    stmt = (
        select(WeightVersion)
        .where(WeightVersion.id == version_id)
        .where(WeightVersion.org_id == principal.org_id)
        .where(WeightVersion.site_id == principal.site_id)
        .where(WeightVersion.deleted_at.is_(None))
    )
    version = db.scalars(stmt).first()
    if version is None:
        raise ProblemError(
            404,
            "version_not_found",
            "版本不存在",
            "weight version not found in this organisation and site",
            {"version_id": str(version_id)},
        )
    return version


def _next_version_no(db: Session, org_id: str, site_id: str) -> int:
    current = db.scalar(
        select(func.max(WeightVersion.version_no))
        .where(WeightVersion.org_id == org_id)
        .where(WeightVersion.site_id == site_id)
    )
    return int(current or 0) + 1


def _active_version(
    db: Session, org_id: str, site_id: str, *, exclude_id: uuid.UUID | None = None, lock: bool = False
) -> WeightVersion | None:
    stmt = (
        select(WeightVersion)
        .where(WeightVersion.org_id == org_id)
        .where(WeightVersion.site_id == site_id)
        .where(WeightVersion.status == VersionStatus.ACTIVE.value)
        .where(WeightVersion.deleted_at.is_(None))
    )
    if exclude_id is not None:
        stmt = stmt.where(WeightVersion.id != exclude_id)
    stmt = stmt.order_by(
        WeightVersion.activated_at.desc(), WeightVersion.version_no.desc()
    ).limit(1)
    if lock:
        stmt = stmt.with_for_update()
    return db.scalars(stmt).first()


def create_candidate(
    db: Session, principal: Principal, payload: WeightVersionCreate
) -> WeightVersion:
    """Copy recommended weights from a completed calibration run, allow tweaks."""
    require(principal, WRITE_PERMISSION)
    run = db.get(CalibrationRun, payload.source_run_id)
    if (
        run is None
        or run.deleted_at is not None
        or run.org_id != principal.org_id
        or run.site_id != principal.site_id
    ):
        raise ProblemError(
            404,
            "calibration_run_not_found",
            "校准运行记录不存在",
            "calibration run not found in this organisation and site",
            {"source_run_id": str(payload.source_run_id)},
        )
    if run.status != "completed":
        raise ProblemError(
            409,
            "calibration_run_not_ready",
            "校准运行尚未完成",
            "calibration run must be completed before a candidate version is created",
            {"source_run_id": str(run.id), "status": run.status},
        )
    health_source = dict(run.recommended_health_weights or {})
    match_source = dict(run.recommended_match_weights or {})
    health_source.update(payload.health or {})
    match_source.update(payload.match or {})
    health = weight_rules.validate_health(health_source)
    match = weight_rules.validate_match(match_source)

    version = WeightVersion(
        org_id=principal.org_id,
        site_id=principal.site_id,
        created_by=principal.user_id,
        version_no=_next_version_no(db, principal.org_id, principal.site_id),
        status=VersionStatus.CANDIDATE.value,
        health_weights=health,
        match_weights=match,
        source_run_id=run.id,
        source_run_no=run.run_no,
        effective_at=clock.as_utc(payload.effective_at),
        note=payload.note,
    )
    db.add(version)
    db.flush()
    record(
        db,
        org_id=version.org_id,
        site_id=version.site_id,
        action=AUDIT_CREATE,
        actor_id=principal.user_id,
        object_id=version.id,
        payload={
            "version_no": version.version_no,
            "from_status": None,
            "to_status": version.status,
            "source_run_no": run.run_no,
            "weights_digest": weight_rules.weights_digest(health, match),
        },
    )
    return version


def start_shadow(db: Session, principal: Principal, version_id: uuid.UUID) -> WeightVersion:
    require(principal, WRITE_PERMISSION)
    version = _get_version(db, version_id, principal)
    assert_transition(version.status, VersionStatus.SHADOW)
    previous_status = version.status
    version.status = VersionStatus.SHADOW.value
    version.shadow_started_at = clock.now()
    db.flush()
    record(
        db,
        org_id=version.org_id,
        site_id=version.site_id,
        action=AUDIT_SHADOW,
        actor_id=principal.user_id,
        object_id=version.id,
        payload={
            "version_no": version.version_no,
            "from_status": previous_status,
            "to_status": version.status,
            "shadow_started_at": _iso(clock.as_utc(version.shadow_started_at)),
        },
    )
    return version


def submit(
    db: Session, principal: Principal, version_id: uuid.UUID, payload: SubmitRequest
) -> WeightVersion:
    require(principal, WRITE_PERMISSION)
    version = _get_version(db, version_id, principal)
    assert_transition(version.status, VersionStatus.SUBMITTED)
    if not payload.comparison_report.strip():
        raise ProblemError(
            409,
            "comparison_report_missing",
            "缺少影子对比报告",
            "attach the shadow comparison report before requesting approval",
            {"version_id": str(version.id), "status": version.status},
        )
    started = clock.as_utc(version.shadow_started_at)
    if started is None:
        raise ProblemError(
            409,
            "shadow_not_started",
            "影子运行尚未启动",
            "start the shadow run before submitting for approval",
            {"version_id": str(version.id)},
        )
    elapsed = clock.now() - started
    required = timedelta(days=settings.shadow_days_required)
    if elapsed < required:
        raise ProblemError(
            409,
            "shadow_window_not_met",
            "影子运行未满 14 天",
            "the shadow run must last at least 14 days before submission",
            {
                "version_id": str(version.id),
                "days_elapsed": round(elapsed.total_seconds() / 86400, 3),
                "days_required": settings.shadow_days_required,
                "shadow_started_at": _iso(started),
                "eligible_at": _iso(started + required),
            },
        )
    previous_status = version.status
    version.status = VersionStatus.SUBMITTED.value
    version.submitted_at = clock.now()
    version.submitter_id = principal.user_id
    version.comparison_report = payload.comparison_report.strip()
    version.comparison_notes = payload.comparison_notes
    db.flush()
    record(
        db,
        org_id=version.org_id,
        site_id=version.site_id,
        action=AUDIT_SUBMIT,
        actor_id=principal.user_id,
        object_id=version.id,
        payload={
            "version_no": version.version_no,
            "from_status": previous_status,
            "to_status": version.status,
            "shadow_days": round(elapsed.total_seconds() / 86400, 3),
            "comparison_report": version.comparison_report,
        },
    )
    return version


def _require_approver(principal: Principal, version: WeightVersion) -> None:
    require(principal, APPROVE_PERMISSION)
    if version.submitter_id == principal.user_id:
        raise ProblemError(
            403,
            "self_approval_forbidden",
            "不能审批自己提交的版本",
            "the submitter cannot approve or reject the same version",
            {"version_id": str(version.id), "submitter_id": version.submitter_id},
        )


def approve(
    db: Session, principal: Principal, version_id: uuid.UUID, note: str | None = None
) -> WeightVersion:
    require(principal, APPROVE_PERMISSION)
    version = _get_version(db, version_id, principal)
    if version.status != VersionStatus.SUBMITTED.value:
        assert_transition(version.status, VersionStatus.APPROVED)
    _require_approver(principal, version)
    previous_status = version.status
    version.status = VersionStatus.APPROVED.value
    version.approved_at = clock.now()
    version.approver_id = principal.user_id
    if note:
        version.comparison_notes = (version.comparison_notes or "") + " | approve: " + note
    db.flush()
    record(
        db,
        org_id=version.org_id,
        site_id=version.site_id,
        action=AUDIT_APPROVE,
        actor_id=principal.user_id,
        object_id=version.id,
        payload={
            "version_no": version.version_no,
            "from_status": previous_status,
            "to_status": version.status,
            "submitter_id": version.submitter_id,
            "approver_id": version.approver_id,
        },
    )
    return version


def reject(
    db: Session, principal: Principal, version_id: uuid.UUID, payload: RejectRequest
) -> WeightVersion:
    require(principal, APPROVE_PERMISSION)
    version = _get_version(db, version_id, principal)
    if version.status != VersionStatus.SUBMITTED.value:
        assert_transition(version.status, VersionStatus.REJECTED)
    _require_approver(principal, version)
    previous_status = version.status
    version.status = VersionStatus.REJECTED.value
    version.rejected_at = clock.now()
    version.reject_reason = payload.reason
    version.approver_id = principal.user_id
    db.flush()
    record(
        db,
        org_id=version.org_id,
        site_id=version.site_id,
        action=AUDIT_REJECT,
        actor_id=principal.user_id,
        object_id=version.id,
        payload={
            "version_no": version.version_no,
            "from_status": previous_status,
            "to_status": version.status,
            "reason": payload.reason,
        },
    )
    return version


def _promote(
    db: Session, *, actor_id: str, version: WeightVersion, effective_at: datetime, now: datetime
) -> WeightVersion:
    previous = _active_version(
        db, version.org_id, version.site_id, exclude_id=version.id, lock=True
    )
    retired_id = None
    if previous is not None:
        assert_transition(previous.status, VersionStatus.RETIRED)
        previous.status = VersionStatus.RETIRED.value
        previous.retired_at = now
        retired_id = previous.id
    previous_status = version.status
    assert_transition(previous_status, VersionStatus.ACTIVE)
    version.status = VersionStatus.ACTIVE.value
    version.activated_at = now
    version.effective_at = effective_at
    db.flush()
    record(
        db,
        org_id=version.org_id,
        site_id=version.site_id,
        action=AUDIT_ACTIVATE,
        actor_id=actor_id,
        object_id=version.id,
        payload={
            "version_no": version.version_no,
            "from_status": previous_status,
            "to_status": version.status,
            "effective_at": _iso(version.effective_at),
            "retired_version_id": str(retired_id) if retired_id else None,
            "weights_digest": weight_rules.weights_digest(
                version.health_weights, version.match_weights
            ),
        },
    )
    notify_member_managers(db, version)
    trigger_daily_recalc(db, version=version, reason=AUDIT_ACTIVATE)
    db.flush()
    return version


def activate(
    db: Session, principal: Principal, version_id: uuid.UUID, payload: ActivateRequest
) -> WeightVersion:
    require(principal, WRITE_PERMISSION)
    version = _get_version(db, version_id, principal)
    if version.status not in (VersionStatus.APPROVED.value, VersionStatus.SCHEDULED.value):
        raise ProblemError(
            409,
            "invalid_transition",
            "状态流转不允许",
            "cannot move from " + version.status + " to active",
            {
                "from_status": version.status,
                "to_status": VersionStatus.ACTIVE.value,
                "allowed": allowed_from(version.status),
            },
        )
    now = clock.now()
    requested = clock.as_utc(payload.effective_at) or clock.as_utc(version.effective_at) or now
    if requested > now + ACTIVATION_GRACE:
        previous_status = version.status
        assert_transition(previous_status, VersionStatus.SCHEDULED)
        version.status = VersionStatus.SCHEDULED.value
        version.effective_at = requested
        if payload.note:
            version.note = payload.note
        db.flush()
        record(
            db,
            org_id=version.org_id,
            site_id=version.site_id,
            action=AUDIT_SCHEDULE,
            actor_id=principal.user_id,
            object_id=version.id,
            payload={
                "version_no": version.version_no,
                "from_status": previous_status,
                "to_status": version.status,
                "effective_at": _iso(requested),
            },
        )
        return version
    if payload.note:
        version.note = payload.note
    return _promote(db, actor_id=principal.user_id, version=version, effective_at=requested, now=now)


def apply_due_activations(db: Session, now: datetime | None = None) -> int:
    """Scheduler seam: promote every scheduled version whose effective_at has passed."""
    moment = now or clock.now()
    stmt = (
        select(WeightVersion)
        .where(WeightVersion.status == VersionStatus.SCHEDULED.value)
        .where(WeightVersion.deleted_at.is_(None))
        .where(WeightVersion.effective_at <= moment)
    )
    promoted = 0
    for version in list(db.scalars(stmt).all()):
        _promote(
            db,
            actor_id="system:scheduler",
            version=version,
            effective_at=clock.as_utc(version.effective_at) or moment,
            now=moment,
        )
        promoted += 1
    return promoted


def rollback(db: Session, principal: Principal, version_id: uuid.UUID) -> WeightVersion:
    """Restore the newest retired version as a new active record."""
    require(principal, WRITE_PERMISSION)
    version = _get_version(db, version_id, principal)
    if version.status != VersionStatus.ACTIVE.value:
        raise ProblemError(
            409,
            "not_active_version",
            "只能回滚当前生效版本",
            "rollback target must be the currently active version",
            {"version_id": str(version.id), "status": version.status},
        )
    previous = db.scalars(
        select(WeightVersion)
        .where(WeightVersion.org_id == version.org_id)
        .where(WeightVersion.site_id == version.site_id)
        .where(WeightVersion.status == VersionStatus.RETIRED.value)
        .where(WeightVersion.deleted_at.is_(None))
        .order_by(WeightVersion.version_no.desc())
        .limit(1)
    ).first()
    if previous is None:
        raise ProblemError(
            409,
            "no_retired_version",
            "没有可回滚的历史版本",
            "no retired weight version is available for rollback",
            {"version_id": str(version.id)},
        )
    now = clock.now()
    assert_transition(version.status, VersionStatus.RETIRED)
    new_version = WeightVersion(
        org_id=version.org_id,
        site_id=version.site_id,
        created_by=principal.user_id,
        version_no=_next_version_no(db, version.org_id, version.site_id),
        status=VersionStatus.ACTIVE.value,
        health_weights=dict(previous.health_weights),
        match_weights=dict(previous.match_weights),
        source_run_id=previous.source_run_id,
        source_run_no=previous.source_run_no,
        rollback_of=version.id,
        effective_at=now,
        activated_at=now,
        note="rollback to version " + str(previous.version_no),
    )
    version.status = VersionStatus.RETIRED.value
    version.retired_at = now
    db.add(new_version)
    db.flush()
    record(
        db,
        org_id=new_version.org_id,
        site_id=new_version.site_id,
        action=AUDIT_ROLLBACK,
        actor_id=principal.user_id,
        object_id=new_version.id,
        payload={
            "version_no": new_version.version_no,
            "rollback_of": str(version.id),
            "rollback_of_version_no": version.version_no,
            "restored_from": str(previous.id),
            "restored_from_version_no": previous.version_no,
            "to_status": new_version.status,
            "effective_at": _iso(now),
            "weights_digest": weight_rules.weights_digest(
                new_version.health_weights, new_version.match_weights
            ),
        },
    )
    notify_member_managers(db, new_version)
    trigger_daily_recalc(db, version=new_version, reason=AUDIT_ROLLBACK)
    db.flush()
    return new_version


def get_version(db: Session, principal: Principal, version_id: uuid.UUID) -> WeightVersion:
    require(principal, "calibration.version.read")
    return _get_version(db, version_id, principal)


def get_active_weights(db: Session, principal: Principal) -> dict[str, Any]:
    require(principal, "calibration.version.read")
    version = _active_version(db, principal.org_id, principal.site_id)
    if version is None:
        return {
            "version_id": None,
            "version_no": None,
            "health_weights": dict(weight_rules.DEFAULT_HEALTH),
            "match_weights": dict(weight_rules.DEFAULT_MATCH),
            "effective_at": None,
            "activated_at": None,
            "source": "default",
        }
    return {
        "version_id": version.id,
        "version_no": version.version_no,
        "health_weights": dict(version.health_weights),
        "match_weights": dict(version.match_weights),
        "effective_at": clock.as_utc(version.effective_at),
        "activated_at": clock.as_utc(version.activated_at),
        "source": "active",
    }


def list_versions(
    db: Session,
    principal: Principal,
    *,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[WeightVersion], int, int, int]:
    require(principal, "calibration.version.read")
    if page < 1:
        raise ProblemError(422, "invalid_pagination", "分页参数不合法", "page must be at least 1")
    if page_size < 1 or page_size > settings.max_page_size:
        raise ProblemError(
            422,
            "invalid_pagination",
            "分页参数不合法",
            "page_size must be within 1..100",
        )
    if status is not None:
        valid = {item.value for item in VersionStatus}
        if status not in valid:
            raise ProblemError(
                422,
                "unknown_status",
                "未知状态",
                "unknown version status filter",
                {"status": status, "allowed": sorted(valid)},
            )
    base = (
        select(WeightVersion)
        .where(WeightVersion.org_id == principal.org_id)
        .where(WeightVersion.site_id == principal.site_id)
        .where(WeightVersion.deleted_at.is_(None))
    )
    if status is not None:
        base = base.where(WeightVersion.status == status)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    items = list(
        db.scalars(
            base.order_by(WeightVersion.version_no.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return items, int(total), page, page_size


def list_audit_logs(
    db: Session,
    principal: Principal,
    *,
    version_id: uuid.UUID | None = None,
    limit: int = 50,
    newest_first: bool = False,
) -> tuple[list[AuditLog], int]:
    require(principal, "calibration.version.read")
    stmt = (
        select(AuditLog)
        .where(AuditLog.org_id == principal.org_id)
        .where(AuditLog.site_id == principal.site_id)
    )
    if version_id is not None:
        stmt = stmt.where(AuditLog.object_id == version_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    order = AuditLog.occurred_at.desc() if newest_first else AuditLog.occurred_at.asc()
    items = list(db.scalars(stmt.order_by(order).limit(max(1, min(limit, 200)))).all())
    return items, int(total)


def list_notifications(
    db: Session, principal: Principal, version_id: uuid.UUID
) -> tuple[list[Notification], int]:
    require(principal, "calibration.version.read")
    _get_version(db, version_id, principal)
    stmt = select(Notification).where(Notification.version_id == version_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = list(db.scalars(stmt.order_by(Notification.recipient_id)).all())
    return items, int(total)


def list_recalc_jobs(
    db: Session, principal: Principal, *, limit: int = 50
) -> tuple[list[HealthRecalcJob], int]:
    require(principal, "calibration.version.read")
    stmt = (
        select(HealthRecalcJob)
        .where(HealthRecalcJob.org_id == principal.org_id)
        .where(HealthRecalcJob.site_id == principal.site_id)
    )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = list(
        db.scalars(stmt.order_by(HealthRecalcJob.created_at.desc()).limit(max(1, min(limit, 200)))).all()
    )
    return items, int(total)
