"""SQLAlchemy 2.0 models. Every business table carries the platform audit columns."""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app import clock
from app.db import Base


class AuditColumns:
    """id / org_id / site_id / created_at / created_by / updated_at / deleted_at."""

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    site_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=clock.now
    )
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=clock.now, onupdate=clock.now
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CalibrationRun(AuditColumns, Base):
    """Completed health-score calibration run; the source of recommended weights."""

    __tablename__ = "calibration_run"

    run_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="completed")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    recommended_health_weights: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    recommended_match_weights: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class WeightVersion(AuditColumns, Base):
    """One candidate / shadowing / approved / active / retired weight version."""

    __tablename__ = "weight_version"
    __table_args__ = (
        UniqueConstraint("org_id", "site_id", "version_no", name="uq_weight_version_no"),
        Index("ix_weight_version_status", "org_id", "site_id", "status"),
    )

    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="candidate")
    health_weights: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    match_weights: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    source_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    source_run_no: Mapped[int | None] = mapped_column(Integer, nullable=True)

    shadow_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitter_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    comparison_report: Mapped[str | None] = mapped_column(String(255), nullable=True)
    comparison_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approver_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    effective_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    rollback_of: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("weight_version.id"), nullable=True
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class AuditLog(Base):
    """Local write-through of the S2-AUDIT event contract (same transaction)."""

    __tablename__ = "audit_log"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    site_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    object_type: Mapped[str] = mapped_column(String(32), nullable=False)
    object_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="s2-audit-mock")
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=clock.now
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=clock.now
    )


class Notification(AuditColumns, Base):
    """In-app notification rows produced by the notify adapter."""

    __tablename__ = "notification"

    version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("weight_version.id"), nullable=True
    )
    recipient_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    recipient_role: Mapped[str] = mapped_column(String(32), nullable=False)
    channel: Mapped[str] = mapped_column(String(16), nullable=False, default="inbox")
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    body: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")


class HealthRecalcJob(AuditColumns, Base):
    """Queued daily health-score recalculation for one site and one day."""

    __tablename__ = "health_recalc_job"

    job_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(String(48), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    triggered_by_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("weight_version.id"), nullable=True
    )
    scope: Mapped[str] = mapped_column(String(32), nullable=False, default="site")


class MockIamUser(Base):
    """Stand-in for S2-IAM until the identity service is wired in."""

    __tablename__ = "iam_mock_user"
    __table_args__ = (Index("ix_iam_mock_user_org_user", "org_id", "user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[str] = mapped_column(String(64), nullable=False)
    site_id: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    roles: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    permissions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    is_member_manager: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=clock.now
    )