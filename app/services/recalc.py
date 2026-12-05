"""Health-score recalculation trigger (queue only; the scoring worker is out of scope)."""

from app import clock
from app.models import HealthRecalcJob, WeightVersion


def trigger_daily_recalc(
    db, *, version: WeightVersion, reason: str, scope: str = "site"
) -> HealthRecalcJob:
    job = HealthRecalcJob(
        org_id=version.org_id,
        site_id=version.site_id,
        created_by="system:recalc",
        job_date=clock.now().date(),
        reason=reason,
        status="queued",
        triggered_by_version_id=version.id,
        scope=scope,
    )
    db.add(job)
    db.flush()
    return job