"""Settings read from the Lambda environment, plus the health-check thresholds."""

import os
from datetime import timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")

# Health rules (FR-MON-04). Kept here so the dashboard and the daily check agree.
MAX_SILENCE = timedelta(hours=48)        # agent not heard from
MAX_SINCE_SUCCESS = timedelta(hours=48)  # no successful sync for two nights
DISK_WARN_GB = 10
DISK_CRITICAL_GB = 5

RUN_RETENTION_DAYS = 400                 # FR-MON-06: at least one year
NIGHTS_KEPT = 30                         # history strip data kept on the summary row
NIGHTS_SHOWN = 14                        # history strip shown on the dashboard
MAX_REPORT_BYTES = 64 * 1024
MAX_ERRORS_KEPT = 20


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def table_name() -> str:
    return env("TABLE_NAME")


def bucket() -> str:
    return env("BUCKET")


def prefix_root() -> str:
    return env("PREFIX_ROOT", "hospitals")


def user_prefix() -> str:
    return env("USER_PREFIX", "ehcms-sync-proto-")
