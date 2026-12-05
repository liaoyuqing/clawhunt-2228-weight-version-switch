"""End-to-end acceptance evidence for the four acceptance criteria.

Usage: python scripts/ac_evidence.py

The script drives the real FastAPI application through Starlette's test client
against a throwaway SQLite database, prints the observed request/response data
for every criterion and exits non-zero if any assertion fails. Its console
output is archived as docs/checks/ac-evidence.log.
"""

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DB_PATH = ROOT / "evidence.db"
if DB_PATH.exists():
    DB_PATH.unlink()
os.environ["CAL_DATABASE_URL"] = "sqlite+pysqlite:///" + DB_PATH.as_posix()

from fastapi.testclient import TestClient  # noqa: E402

from app import clock  # noqa: E402
from app.iam import ALL_PERMISSIONS  # noqa: E402
from app.main import create_app  # noqa: E402
from scripts.seed import HEALTH, MATCH, ensure_demo_dataset, ensure_schema  # noqa: E402

BASE = "/api/admin/calibration/weight-versions"
FROZEN_NOW = datetime(2026, 11, 18, 9, 0, tzinfo=timezone.utc)
FAILURES: list[str] = []


def headers(user_id: str) -> dict[str, str]:
    return {
        "X-Actor-Id": user_id,
        "X-Org-Id": "org-demo",
        "X-Site-Id": "site-east",
        "X-Actor-Permissions": ",".join(ALL_PERMISSIONS),
    }


def advance(**kwargs) -> None:
    clock.set_now(clock.now() + timedelta(**kwargs))


def check(label: str, condition: bool, observed: str) -> None:
    verdict = "PASS" if condition else "FAIL"
    if not condition:
        FAILURES.append(label)
    print("[" + verdict + "] " + label + " :: " + observed)


def flow(client: TestClient, run_id: str) -> str:
    created = client.post(BASE, json={"source_run_id": run_id}, headers=headers("user-ops-01"))
    version_id = created.json()["id"]
    client.post(BASE + "/" + version_id + "/start-shadow", headers=headers("user-ops-01"))
    advance(days=14)
    client.post(
        BASE + "/" + version_id + "/submit",
        json={"comparison_report": "docs/shadow/compare-2026-11.md"},
        headers=headers("user-ops-01"),
    )
    advance(seconds=1)
    client.post(BASE + "/" + version_id + "/approve", headers=headers("user-ops-02"))
    advance(seconds=1)
    client.post(BASE + "/" + version_id + "/activate", headers=headers("user-ops-02"))
    return version_id


def main() -> int:
    clock.set_now(FROZEN_NOW)
    ensure_schema()
    info = ensure_demo_dataset()
    run_id = info["run_id"]
    app = create_app()

    with TestClient(app) as client:
        print("== AC1: shadow window is enforced on submit ==")
        created = client.post(BASE, json={"source_run_id": run_id}, headers=headers("user-ops-01"))
        version_id = created.json()["id"]
        print("create -> " + str(created.status_code) + " version_no=" + str(created.json()["version_no"]))
        client.post(BASE + "/" + version_id + "/start-shadow", headers=headers("user-ops-01"))
        advance(days=13)
        early = client.post(
            BASE + "/" + version_id + "/submit",
            json={"comparison_report": "docs/shadow/compare-2026-11.md"},
            headers=headers("user-ops-01"),
        )
        body = early.json()
        check(
            "AC1 submit at day 13 is rejected",
            early.status_code == 409 and body["code"] == "shadow_window_not_met",
            "status=" + str(early.status_code) + " code=" + body["code"]
            + " days_elapsed=" + str(body["context"]["days_elapsed"])
            + " days_required=" + str(body["context"]["days_required"]),
        )
        advance(days=1)
        on_time = client.post(
            BASE + "/" + version_id + "/submit",
            json={"comparison_report": "docs/shadow/compare-2026-11.md"},
            headers=headers("user-ops-01"),
        )
        check(
            "AC1 submit at day 14 succeeds",
            on_time.status_code == 200 and on_time.json()["status"] == "submitted",
            "status=" + str(on_time.status_code) + " version_status=" + on_time.json()["status"],
        )

        print("== AC2: submitter cannot approve the same version ==")
        self_approval = client.post(
            BASE + "/" + version_id + "/approve", headers=headers("user-ops-01")
        )
        payload = self_approval.json()
        check(
            "AC2 self approval is forbidden",
            self_approval.status_code == 403 and payload["code"] == "self_approval_forbidden",
            "status=" + str(self_approval.status_code) + " code=" + payload["code"]
            + " submitter_id=" + payload["context"]["submitter_id"],
        )
        advance(seconds=1)
        approved = client.post(BASE + "/" + version_id + "/approve", headers=headers("user-ops-02"))
        check(
            "AC2 a different approver succeeds",
            approved.status_code == 200 and approved.json()["status"] == "approved",
            "status=" + str(approved.status_code) + " approver_id=" + approved.json()["approver_id"],
        )
        advance(seconds=1)
        activated = client.post(BASE + "/" + version_id + "/activate", headers=headers("user-ops-02"))
        check(
            "activate version 1",
            activated.status_code == 200 and activated.json()["status"] == "active",
            "status=" + str(activated.status_code) + " effective_at=" + activated.json()["effective_at"],
        )

        print("== AC3: rollback restores the previous weights and triggers recalc ==")
        advance(days=1)
        second_id = flow(client, run_id)
        current = client.get(BASE + "/active", headers=headers("user-ops-01")).json()
        check(
            "version 2 is active before rollback",
            current["version_no"] == 2,
            "active version_no=" + str(current["version_no"]),
        )
        before = clock.now()
        rolled = client.post(BASE + "/" + second_id + "/rollback", headers=headers("user-ops-02"))
        rolled_body = rolled.json()
        restored = client.get(BASE + "/active", headers=headers("user-ops-01")).json()
        version_one = client.get(BASE + "/" + version_id, headers=headers("user-ops-01")).json()
        check(
            "AC3 get_active_weights returns the previous version weights",
            restored["health_weights"] == HEALTH
            and restored["match_weights"] == MATCH
            and restored["health_weights"] == version_one["health_weights"]
            and restored["match_weights"] == version_one["match_weights"]
            and restored["version_no"] == rolled_body["version_no"],
            "status=" + str(rolled.status_code) + " active_version_no="
            + str(restored["version_no"]) + " previous_version_no=1 health="
            + str(restored["health_weights"]),
        )
        check(
            "AC3 rollback record points at the rolled back version",
            rolled_body["rollback_of"] == second_id and rolled_body["status"] == "active",
            "rollback_of=" + str(rolled_body["rollback_of"]) + " new_version_no="
            + str(rolled_body["version_no"]),
        )
        check(
            "AC3 rollback takes effect within one minute",
            datetime.fromisoformat(rolled_body["effective_at"]) - before <= timedelta(minutes=1),
            "effective_at=" + rolled_body["effective_at"] + " requested_at=" + before.isoformat(),
        )
        jobs = client.get(BASE + "/recalc-jobs", headers=headers("user-ops-01")).json()
        reasons = [item["reason"] for item in jobs["items"]]
        today = clock.now().date().isoformat()
        rollback_jobs = [
            item for item in jobs["items"]
            if item["reason"] == "weight_version.rollback" and item["job_date"] == today
        ]
        check(
            "AC3 daily recalculation is queued for today",
            len(rollback_jobs) == 1 and jobs["total"] >= 2,
            "jobs_total=" + str(jobs["total"]) + " reasons=" + str(reasons)
            + " rollback_job_date=" + (rollback_jobs[0]["job_date"] if rollback_jobs else "none"),
        )

        print("== AC4: activation and rollback each write one audit entry ==")
        activation_logs = client.get(
            BASE + "/audit-logs", params={"version_id": version_id}, headers=headers("user-ops-01")
        ).json()["items"]
        activation_entries = [
            item for item in activation_logs if item["action"] == "weight_version.activate"
        ]
        check(
            "AC4 activation writes exactly one audit entry",
            len(activation_entries) == 1,
            "entries=" + str(len(activation_entries)) + " actor_id="
            + (activation_entries[0]["actor_id"] if activation_entries else "none")
            + " source=" + (activation_entries[0]["source"] if activation_entries else "none"),
        )
        rollback_logs = client.get(
            BASE + "/audit-logs",
            params={"version_id": rolled_body["id"]},
            headers=headers("user-ops-01"),
        ).json()["items"]
        rollback_entries = [item for item in rollback_logs if item["action"] == "weight_version.rollback"]
        check(
            "AC4 rollback writes exactly one audit entry",
            len(rollback_entries) == 1,
            "entries=" + str(len(rollback_entries)) + " payload="
            + (str(rollback_entries[0]["payload"]) if rollback_entries else "none"),
        )
        noticed = client.get(
            BASE + "/" + rolled_body["id"] + "/notifications", headers=headers("user-ops-01")
        ).json()
        check(
            "member managers are notified on rollback",
            noticed["total"] == 3
            and {item["body"] for item in noticed["items"]}
            == {"健康分权重已调整，部分会员状态可能变化"},
            "recipients=" + str(sorted(item["recipient_id"] for item in noticed["items"])),
        )

    print("")
    if FAILURES:
        print("RESULT: " + str(len(FAILURES)) + " check(s) failed: " + ", ".join(FAILURES))
        return 1
    print("RESULT: all acceptance checks passed (AC1, AC2, AC3, AC4)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
