# Deterministic offline self-check for the weight version lifecycle.
# Runs the real routes and the real apply_due_activations() on a file-backed SQLite
# database with a pinned clock. No PostgreSQL, Redis or network access needed.
# Run from the repository root: python docs/checks/selfcheck.py

import tempfile, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import clock
from app.db import Base, get_db
from app.main import create_app
from app.models import CalibrationRun, MockIamUser
from app.iam import ALL_PERMISSIONS, READ_PERMISSION
from app.services.version_service import apply_due_activations

T0 = datetime(2026, 11, 18, 9, 0, tzinfo=timezone.utc)
ORG, SITE = 'org-demo', 'site-east'
HEALTH = {'activity': 22, 'contribution': 21, 'compliance': 20, 'growth': 22, 'collaboration': 15}
MATCH = {'resource': 0.24, 'demand': 0.26, 'industry': 0.20, 'region': 0.15, 'capability': 0.15}
V1_HEALTH = {'activity': 25, 'contribution': 20, 'compliance': 20, 'growth': 20, 'collaboration': 15}

tmp = Path(tempfile.mkdtemp())
engine = create_engine('sqlite+pysqlite:///' + (tmp / 'selfcheck.db').as_posix())
Base.metadata.create_all(engine)
Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
db = Session()
run = CalibrationRun(org_id=ORG, site_id=SITE, created_by='user-ops-01', run_no=12, status='completed',
                     completed_at=T0 - timedelta(days=3), sample_size=1280,
                     recommended_health_weights=dict(HEALTH), recommended_match_weights=dict(MATCH),
                     metrics={'coverage': 0.92})
db.add(run)
for uid, perms, mm in [('user-ops-01', ALL_PERMISSIONS, False), ('user-ops-02', ALL_PERMISSIONS, False),
                       ('user-mm-01', [READ_PERMISSION], True), ('user-mm-02', [READ_PERMISSION], True)]:
    db.add(MockIamUser(org_id=ORG, site_id=SITE, user_id=uid, display_name=uid,
                       roles=['ops_specialist'], permissions=list(perms), is_member_manager=mm))
db.commit()
run_id = str(run.id)

def hdr(actor, perms=ALL_PERMISSIONS):
    return {'X-Actor-Id': actor, 'X-Org-Id': ORG, 'X-Site-Id': SITE,
            'X-Actor-Roles': 'ops', 'X-Actor-Permissions': ','.join(perms)}

app = create_app()
def _db():
    s = Session()
    try:
        yield s
    finally:
        s.close()
app.dependency_overrides[get_db] = _db
c = TestClient(app)
clock.set_now(T0)
base = '/api/admin/calibration/weight-versions'

def create(actor='user-ops-01', health=None):
    body = {'source_run_id': run_id}
    if health is not None:
        body['health'] = health
    r = c.post(base, json=body, headers=hdr(actor))
    assert r.status_code == 201, r.text
    return r.json()['id']

def advance(days):
    clock.set_now(T0 + timedelta(days=days))

v1 = create()
r = c.post(base + '/' + v1 + '/start-shadow', headers=hdr('user-ops-01'))
assert r.status_code == 200 and r.json()['status'] == 'shadow', r.text
advance(13)
r = c.post(base + '/' + v1 + '/submit', json={'comparison_report': 'shadow-report.pdf'}, headers=hdr('user-ops-01'))
print('selfcheck 1 submit at day 13 ->', r.status_code, r.json()['code'])
assert r.status_code == 409 and r.json()['code'] == 'shadow_window_not_met'
advance(14)
r = c.post(base + '/' + v1 + '/submit', json={'comparison_report': 'shadow-report.pdf'}, headers=hdr('user-ops-01'))
assert r.status_code == 200 and r.json()['status'] == 'submitted', r.text
r = c.post(base + '/' + v1 + '/approve', json={}, headers=hdr('user-ops-01'))
print('selfcheck 2 self approve ->', r.status_code, r.json()['code'])
assert r.status_code == 403 and r.json()['code'] == 'self_approval_forbidden'
r = c.post(base + '/' + v1 + '/approve', json={}, headers=hdr('user-ops-02'))
assert r.status_code == 200 and r.json()['status'] == 'approved', r.text
later = (T0 + timedelta(days=15, hours=1)).isoformat()
r = c.post(base + '/' + v1 + '/activate', json={'effective_at': later}, headers=hdr('user-ops-01'))
print('selfcheck 3 activate with future effective_at ->', r.status_code, r.json()['status'])
assert r.json()['status'] == 'scheduled'
clock.set_now(T0 + timedelta(days=15, hours=2))
s = Session()
promoted = apply_due_activations(s)
s.commit()
print('selfcheck 4 apply_due_activations promoted ->', promoted)
assert promoted == 1
r = c.get(base + '/active', headers=hdr('user-ops-01', [READ_PERMISSION]))
assert r.status_code == 200

v2 = create(actor='user-ops-01', health=V1_HEALTH)
c.post(base + '/' + v2 + '/start-shadow', headers=hdr('user-ops-01'))
advance(30)
c.post(base + '/' + v2 + '/submit', json={'comparison_report': 'r2.pdf'}, headers=hdr('user-ops-01'))
r = c.post(base + '/' + v2 + '/approve', json={}, headers=hdr('user-ops-02'))
assert r.status_code == 200, r.text
r = c.post(base + '/' + v2 + '/activate', json={}, headers=hdr('user-ops-01'))
assert r.status_code == 200 and r.json()['status'] == 'active', r.text
r = c.post(base + '/' + v2 + '/rollback', headers=hdr('user-ops-01'))
rolled = r.json()
print('selfcheck 5 rollback ->', r.status_code, rolled['status'], 'rollback_of=' + str(rolled['rollback_of'] == v2))
assert r.status_code in (200, 201) and rolled['rollback_of'] == v2
r = c.get(base + '/active', headers=hdr('user-ops-01', [READ_PERMISSION]))
active = r.json()
print('selfcheck 6 active weights restored ->', active['health_weights']['activity'] == 22, active['match_weights']['resource'] == 0.24)
assert active['health_weights']['activity'] == 22
r = c.get(base + '/' + v1 + '/audit-logs', headers=hdr('user-ops-01', [READ_PERMISSION]))
rows = r.json()['items']
print('selfcheck 7 v1 audit actions ->', [x['action'] for x in rows][:3])
r = c.get(base + '/' + rolled['id'] + '/audit-logs', headers=hdr('user-ops-01', [READ_PERMISSION]))
acts = [x['action'] for x in r.json()['items']]
print('selfcheck 8 rollback audit entries ->', acts)
assert acts == ['weight_version.rollback']
r = c.get(base + '/recalc-jobs', headers=hdr('user-ops-01', [READ_PERMISSION]))
reasons = [x['reason'] for x in r.json()['items']]
print('selfcheck 9 recalc job reasons ->', sorted(set(reasons)))
assert 'weight_version.rollback' in reasons
print('SELFCHECK: all deterministic checks passed')
clock.reset()


