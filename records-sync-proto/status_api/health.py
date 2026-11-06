"""Health rules for one hospital. Used by both the dashboard and the daily alert check."""

from dataclasses import dataclass, field
from datetime import datetime

from settings import (DISK_CRITICAL_GB, DISK_WARN_GB, MAX_SILENCE, MAX_SINCE_SUCCESS)
from store import parse_time

LEVELS = ["ok", "warn", "critical"]


@dataclass
class Health:
    level: str = "ok"
    issues: list = field(default_factory=list)
    issue_levels: list = field(default_factory=list)   # level of each issue, same order

    def add(self, level: str, message: str) -> None:
        self.issues.append(message)
        self.issue_levels.append(level)
        if LEVELS.index(level) > LEVELS.index(self.level):
            self.level = level


def days_text(delta) -> str:
    hours = int(delta.total_seconds() // 3600)
    return f"{hours} hours" if hours < 48 else f"{hours // 24} days"


def evaluate(latest, now: datetime) -> Health:
    health = Health()
    if not latest or not latest.get("last_report"):
        health.add("warn", "Never reported. Check the agent is installed and activated.")
        return health

    report = latest["last_report"]
    heard = parse_time(latest.get("last_heard_at"))
    if heard and now - heard > MAX_SILENCE:
        health.add("critical", f"Agent not heard from for {days_text(now - heard)}.")

    success = parse_time(latest.get("last_success_at"))
    if success is None:
        health.add("critical", "No successful sync yet.")
    elif now - success > MAX_SINCE_SUCCESS:
        health.add("critical", f"No successful sync for {days_text(now - success)}.")

    errors = report.get("errors") or []
    if report.get("status") == "failed":
        detail = errors[0] if errors else "no detail"
        health.add("critical", f"Last run failed: {detail}")
    elif report.get("status") == "partial":
        health.add("warn", f"Last run had {len(errors)} file error(s).")
    if any("checksum" in e.lower() for e in errors):
        health.add("critical", "Checksum mismatch in last run: a file may be corrupted.")

    disk = report.get("free_disk_gb")
    if disk is not None and disk < DISK_CRITICAL_GB:
        health.add("critical", f"Disk almost full: {disk} GB free.")
    elif disk is not None and disk < DISK_WARN_GB:
        health.add("warn", f"Disk getting full: {disk} GB free.")

    missing = report.get("missing_locally")
    if missing:
        health.add("warn", f"{missing} record(s) in S3 not yet on the PC.")
    return health
