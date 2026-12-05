"""Seed one fictional tenant so the API can be exercised by hand.

Usage: python scripts/seed.py

The script is idempotent: running it twice does not duplicate rows. It uses the
same CAL_DATABASE_URL as the application and only fictional identifiers
(org-demo, site-east, member-001 style users).
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.iam import ALL_PERMISSIONS, READ_PERMISSION  # noqa: E402
from app.models import CalibrationRun, MockIamUser  # noqa: E402

ORG = "org-demo"
SITE = "site-east"
BASE_NOW = datetime(2026, 11, 18, 9, 0, tzinfo=timezone.utc)

HEALTH = {
    "activity": 22,
    "contribution": 21,
    "compliance": 20,
    "growth": 22,
    "collaboration": 15,
}
MATCH = {
    "resource": 0.24,
    "demand": 0.26,
    "industry": 0.20,
    "region": 0.15,
    "capability": 0.15,
}

USERS = [
    ("user-ops-01", "运营专员一号", ["ops_specialist"], list(ALL_PERMISSIONS), False),
    ("user-ops-02", "运营主管二号", ["ops_supervisor"], list(ALL_PERMISSIONS), False),
    ("user-auditor-01", "审计员一号", ["auditor"], [READ_PERMISSION], False),
    ("user-mm-01", "会员经理一号", ["member_manager"], [READ_PERMISSION], True),
    ("user-mm-02", "会员经理二号", ["member_manager"], [READ_PERMISSION], True),
    ("user-mm-03", "会员经理三号", ["member_manager"], [READ_PERMISSION], True),
]


def ensure_schema() -> None:
    Base.metadata.create_all(engine)


def ensure_demo_dataset() -> dict:
    """Create the demo calibration run and the fictional directory; return ids."""
    session = SessionLocal()
    try:
        run = (
            session.query(CalibrationRun)
            .filter_by(org_id=ORG, site_id=SITE, run_no=12)
            .one_or_none()
        )
        if run is None:
            run = CalibrationRun(
                org_id=ORG,
                site_id=SITE,
                created_by="user-ops-01",
                run_no=12,
                status="completed",
                completed_at=BASE_NOW - timedelta(days=3),
                sample_size=1280,
                recommended_health_weights=dict(HEALTH),
                recommended_match_weights=dict(MATCH),
                metrics={"coverage": 0.92, "auc": 0.81},
            )
            session.add(run)
            session.flush()

        created_users = 0
        for user_id, display_name, roles, permissions, is_manager in USERS:
            exists = (
                session.query(MockIamUser)
                .filter_by(org_id=ORG, site_id=SITE, user_id=user_id)
                .one_or_none()
            )
            if exists is None:
                session.add(
                    MockIamUser(
                        org_id=ORG,
                        site_id=SITE,
                        user_id=user_id,
                        display_name=display_name,
                        roles=list(roles),
                        permissions=list(permissions),
                        is_member_manager=is_manager,
                    )
                )
                created_users += 1
        session.commit()
        return {"run_id": str(run.id), "run_no": run.run_no, "users_created": created_users}
    finally:
        session.close()


def main() -> int:
    ensure_schema()
    info = ensure_demo_dataset()
    print("seeded org=" + ORG + " site=" + SITE)
    print("calibration run: run_no=" + str(info["run_no"]) + " id=" + info["run_id"])
    print("directory users created this run: " + str(info["users_created"]))
    print("member managers available: 3")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
