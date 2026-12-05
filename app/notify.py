"""S2-NOTIFY adapter seam: in-app notifications to member managers."""

from sqlalchemy.orm import Session

from app.config import settings
from app.iam import MEMBER_MANAGER_ROLE, member_managers
from app.models import Notification, WeightVersion

WEIGHT_CHANGE_NOTICE = "健康分权重已调整，部分会员状态可能变化"
NOTICE_TITLE = "健康分权重调整通知"


def notify_member_managers(db: Session, version: WeightVersion) -> int:
    """Write one notification per member manager of the organisation."""
    managers = member_managers(db, version.org_id)
    for manager in managers:
        db.add(
            Notification(
                org_id=version.org_id,
                site_id=version.site_id,
                created_by="system:calibration",
                version_id=version.id,
                recipient_id=manager.user_id,
                recipient_role=MEMBER_MANAGER_ROLE,
                channel=settings.notification_channel,
                title=NOTICE_TITLE,
                body=WEIGHT_CHANGE_NOTICE,
                status="queued",
            )
        )
    db.flush()
    return len(managers)