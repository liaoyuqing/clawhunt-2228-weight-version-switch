"""Shared fixtures: file-backed SQLite, frozen clock, seeded demo tenant."""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import clock  # noqa: E402
from app.db import Base, get_db  # noqa: E402
from app.iam import ALL_PERMISSIONS, READ_PERMISSION  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import CalibrationRun, MockIamUser  # noqa: E402

FROZEN_NOW = datetime(2026, 11, 18, 9, 0, tzinfo=timezone.utc)
ORG = "org-demo"
SITE = "site-east"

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


@pytest.fixture(autouse=True)
def frozen_clock():
    clock.set_now(FROZEN_NOW)
    yield
    clock.reset()


@pytest.fixture()
def engine(tmp_path):
    url = "sqlite+pysqlite:///" + (tmp_path / "test.db").as_posix()
    test_engine = create_engine(url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(test_engine)
    yield test_engine
    test_engine.dispose()


@pytest.fixture()
def session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def db(session_factory):
    session = session_factory()
    yield session
    session.close()


@pytest.fixture()
def client(session_factory):
    application = create_app()

    def _session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    application.dependency_overrides[get_db] = _session
    with TestClient(application) as test_client:
        yield test_client


@pytest.fixture()
def demo(db):
    """One completed calibration run and the fictional directory of the tenant."""
    run = CalibrationRun(
        org_id=ORG,
        site_id=SITE,
        created_by="user-ops-01",
        run_no=12,
        status="completed",
        completed_at=FROZEN_NOW - timedelta(days=3),
        sample_size=1280,
        recommended_health_weights=dict(HEALTH),
        recommended_match_weights=dict(MATCH),
        metrics={"coverage": 0.92, "auc": 0.81},
    )
    db.add(run)
    db.add_all(
        [
            MockIamUser(
                org_id=ORG,
                site_id=SITE,
                user_id="user-ops-01",
                display_name="运营专员一号",
                roles=["ops_specialist"],
                permissions=list(ALL_PERMISSIONS),
                is_member_manager=False,
            ),
            MockIamUser(
                org_id=ORG,
                site_id=SITE,
                user_id="user-ops-02",
                display_name="运营主管二号",
                roles=["ops_supervisor"],
                permissions=list(ALL_PERMISSIONS),
                is_member_manager=False,
            ),
            MockIamUser(
                org_id=ORG,
                site_id=SITE,
                user_id="user-auditor-01",
                display_name="审计员一号",
                roles=["auditor"],
                permissions=[READ_PERMISSION],
                is_member_manager=False,
            ),
            MockIamUser(
                org_id=ORG,
                site_id=SITE,
                user_id="user-mm-01",
                display_name="会员经理一号",
                roles=["member_manager"],
                permissions=[READ_PERMISSION],
                is_member_manager=True,
            ),
            MockIamUser(
                org_id=ORG,
                site_id=SITE,
                user_id="user-mm-02",
                display_name="会员经理二号",
                roles=["member_manager"],
                permissions=[READ_PERMISSION],
                is_member_manager=True,
            ),
            MockIamUser(
                org_id=ORG,
                site_id=SITE,
                user_id="user-mm-03",
                display_name="会员经理三号",
                roles=["member_manager"],
                permissions=[READ_PERMISSION],
                is_member_manager=True,
            ),
        ]
    )
    db.commit()
    return SimpleNamespace(run_id=run.id, run_no=run.run_no, health=dict(HEALTH), match=dict(MATCH))
