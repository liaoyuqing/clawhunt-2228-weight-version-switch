"""S2-AUDIT adapter seam.

Every state change writes exactly one audit entry in the same database
transaction as the change itself, so a rolled back business transaction cannot
leave an orphan audit row. The row doubles as the outbox record for S2-AUDIT;
swapping this module for an HTTP client that posts the same payload is the only
change needed when the audit service is available.
"""

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app import clock
from app.models import AuditLog

AUDIT_SOURCE = "s2-audit-mock"
AUDIT_OBJECT_TYPE = "calibration.weight_version"


def record(
    db: Session,
    *,
    org_id: str,
    site_id: str,
    action: str,
    actor_id: str,
    object_id: uuid.UUID | None,
    payload: dict[str, Any] | None = None,
) -> AuditLog:
    entry = AuditLog(
        org_id=org_id,
        site_id=site_id,
        action=action,
        actor_id=actor_id,
        object_type=AUDIT_OBJECT_TYPE,
        object_id=object_id,
        payload=payload or {},
        source=AUDIT_SOURCE,
        occurred_at=clock.now(),
    )
    db.add(entry)
    db.flush()
    return entry