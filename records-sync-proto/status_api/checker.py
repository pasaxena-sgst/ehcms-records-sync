"""Daily health check (07:00 IST): email HSPL support about hospitals that need attention.

FR-MON-04. Uses the same rules as the dashboard, so an alert always matches what the
dashboard shows.
"""

import logging
from datetime import datetime, timezone

import boto3

import store
from health import LEVELS, evaluate
from settings import IST, env

log = logging.getLogger()
log.setLevel(logging.INFO)


def build_message(problems: list, total: int, now: datetime) -> tuple:
    critical = [p for p in problems if p[1].level == "critical"]
    subject = (f"Records Sync: {len(critical)} hospital(s) need action"
               if critical else f"Records Sync: {len(problems)} hospital(s) to watch")
    lines = [f"Daily check at {now.astimezone(IST):%d-%b-%Y %H:%M} IST: "
             f"{len(problems)} of {total} hospitals need attention.", ""]
    for hospital, health in problems:
        label = "ACTION" if health.level == "critical" else "Watch"
        lines.append(f"{hospital} ({label})")
        lines.extend(f"  - {issue}" for issue in health.issues)
        lines.append("")
    dashboard = env("DASHBOARD_URL")
    if dashboard:
        lines.append(f"Dashboard: {dashboard}")
    return subject[:99], "\n".join(lines)


def send_alert(subject: str, message: str) -> None:
    boto3.client("sns").publish(TopicArn=env("TOPIC_ARN"), Subject=subject, Message=message)


def handler(_event=None, _context=None) -> dict:
    now = datetime.now(timezone.utc)
    hospitals = store.all_hospitals()
    problems = []
    for hospital, latest in hospitals.items():
        health = evaluate(latest, now)
        if health.level != "ok":
            problems.append((hospital, health))
    problems.sort(key=lambda p: (-LEVELS.index(p[1].level), p[0]))

    if problems:
        subject, message = build_message(problems, len(hospitals), now)
        send_alert(subject, message)
        log.info("Alert sent for %d hospital(s)", len(problems))
    else:
        log.info("All %d hospitals healthy; no alert sent", len(hospitals))
    return {"checked": len(hospitals), "alerted": len(problems)}
