"""Validate and trim an incoming run report before it is stored."""

import json

from settings import MAX_ERRORS_KEPT, MAX_REPORT_BYTES

NUMBER_FIELDS = ["listed", "downloaded", "skipped", "bytes_downloaded", "verified",
                 "unverified", "remote_records", "missing_locally"]
TEXT_FIELDS = ["hospital_id", "agent_version", "started_at", "finished_at", "status"]
VALID_STATUS = {"success", "partial", "failed"}


class BadReport(ValueError):
    pass


def parse_report(body: str) -> dict:
    if not body:
        raise BadReport("Empty report")
    if len(body.encode("utf-8")) > MAX_REPORT_BYTES:
        raise BadReport("Report too large")
    try:
        raw = json.loads(body)
    except ValueError as exc:
        raise BadReport(f"Not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise BadReport("Report must be a JSON object")

    report = {}
    for field in TEXT_FIELDS:
        value = raw.get(field)
        report[field] = str(value)[:64] if value is not None else ""
    for field in NUMBER_FIELDS:
        value = raw.get(field)
        report[field] = int(value) if isinstance(value, (int, float)) else None
    disk = raw.get("free_disk_gb")
    report["free_disk_gb"] = float(disk) if isinstance(disk, (int, float)) else None
    errors = raw.get("errors") or []
    report["errors"] = [str(e)[:300] for e in errors[:MAX_ERRORS_KEPT]] if isinstance(errors, list) else []

    if report["status"] not in VALID_STATUS:
        raise BadReport(f"Unknown status '{report['status']}'")
    if not report["started_at"]:
        raise BadReport("Missing started_at")
    return report
