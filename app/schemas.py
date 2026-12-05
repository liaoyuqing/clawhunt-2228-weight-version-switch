"""Request and response models."""

import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app import clock


def _utc(value: Any) -> Any:
    if isinstance(value, datetime):
        return clock.as_utc(value)
    return value


class WeightVersionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_run_id: uuid.UUID
    health: dict[str, int] | None = None
    match: dict[str, float] | None = None
    effective_at: datetime | None = None
    note: str | None = Field(default=None, max_length=500)


class SubmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comparison_report: str = Field(default="", max_length=255)
    comparison_notes: str | None = Field(default=None, max_length=2000)


class RejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=2, max_length=500)


class ActivateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effective_at: datetime | None = None
    note: str | None = Field(default=None, max_length=500)


class WeightVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: str
    site_id: str
    version_no: int
    status: str
    health_weights: dict[str, Any]
    match_weights: dict[str, Any]
    source_run_id: uuid.UUID | None
    source_run_no: int | None
    shadow_started_at: datetime | None
    submitted_at: datetime | None
    submitter_id: str | None
    comparison_report: str | None
    comparison_notes: str | None
    approved_at: datetime | None
    approver_id: str | None
    rejected_at: datetime | None
    reject_reason: str | None
    effective_at: datetime | None
    activated_at: datetime | None
    retired_at: datetime | None
    rollback_of: uuid.UUID | None
    note: str | None
    created_at: datetime
    created_by: str
    updated_at: datetime

    @field_validator(
        "shadow_started_at",
        "submitted_at",
        "approved_at",
        "rejected_at",
        "effective_at",
        "activated_at",
        "retired_at",
        "created_at",
        "updated_at",
        mode="before",
    )
    @classmethod
    def _normalise_datetimes(cls, value: Any) -> Any:
        return _utc(value)


class WeightVersionPage(BaseModel):
    items: list[WeightVersionOut]
    total: int
    page: int
    page_size: int


class ActiveWeightsOut(BaseModel):
    version_id: uuid.UUID | None
    version_no: int | None
    health_weights: dict[str, Any]
    match_weights: dict[str, Any]
    effective_at: datetime | None
    activated_at: datetime | None
    source: str = "active"

    @field_validator("effective_at", "activated_at", mode="before")
    @classmethod
    def _normalise_datetimes(cls, value: Any) -> Any:
        return _utc(value)


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    action: str
    actor_id: str
    object_type: str
    object_id: uuid.UUID | None
    payload: dict[str, Any]
    source: str
    occurred_at: datetime

    @field_validator("occurred_at", mode="before")
    @classmethod
    def _normalise_occurred_at(cls, value: Any) -> Any:
        return _utc(value)


class AuditLogPage(BaseModel):
    items: list[AuditLogOut]
    total: int


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version_id: uuid.UUID | None
    recipient_id: str
    recipient_role: str
    channel: str
    title: str
    body: str
    status: str
    created_at: datetime

    @field_validator("created_at", mode="before")
    @classmethod
    def _normalise_created_at(cls, value: Any) -> Any:
        return _utc(value)


class NotificationPage(BaseModel):
    items: list[NotificationOut]
    total: int


class RecalcJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_date: date
    reason: str
    status: str
    scope: str
    triggered_by_version_id: uuid.UUID | None
    created_at: datetime

    @field_validator("created_at", mode="before")
    @classmethod
    def _normalise_created_at(cls, value: Any) -> Any:
        return _utc(value)


class RecalcJobPage(BaseModel):
    items: list[RecalcJobOut]
    total: int