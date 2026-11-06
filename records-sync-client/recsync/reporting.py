"""Run reports: saved locally after every run and sent to the HSPL Status API if configured.

FR-AGT-15 (run report), FR-AGT-16 (a report is sent even when nothing was downloaded,
so it doubles as the daily heartbeat).
"""

from __future__ import annotations

import json
import logging
import time
import urllib.request
from dataclasses import asdict
from pathlib import Path

from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials as SigningCredentials

from .config import AppConfig, data_dir
from .credentials import Credentials
from .syncer import RunResult

log = logging.getLogger(__name__)


def reports_dir() -> Path:
    folder = data_dir() / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def save_report(result: RunResult, retention_days: int) -> Path:
    stamp = result.started_at.replace(":", "").replace("-", "")[:15] or time.strftime("%Y%m%dT%H%M%S")
    path = reports_dir() / f"run_{stamp}.json"
    path.write_text(json.dumps(asdict(result), indent=2), encoding="utf-8")
    prune_reports(retention_days)
    return path


def prune_reports(retention_days: int) -> None:
    cutoff = time.time() - retention_days * 86400
    for old in reports_dir().glob("run_*.json"):
        if old.stat().st_mtime < cutoff:
            old.unlink(missing_ok=True)


def last_report() -> dict | None:
    reports = sorted(reports_dir().glob("run_*.json"))
    if not reports:
        return None
    return json.loads(reports[-1].read_text(encoding="utf-8"))


def last_successful_report() -> dict | None:
    for path in sorted(reports_dir().glob("run_*.json"), reverse=True):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("status") == "success":
            return data
    return None


def signed_headers(url: str, body: bytes, cfg: AppConfig, creds: Credentials) -> dict:
    """Sign the request with the hospital's own AWS credentials (SigV4).

    API Gateway checks the signature, so the Status API knows for certain which
    hospital sent the report, and a revoked hospital can no longer report.
    """
    request = AWSRequest(method="POST", url=url, data=body,
                         headers={"Content-Type": "application/json"})
    signer = SigV4Auth(SigningCredentials(creds.access_key_id, creds.secret_access_key),
                       "execute-api", cfg.region)
    signer.add_auth(request)
    return dict(request.headers.items())


def send_report(result: RunResult, cfg: AppConfig, creds: Credentials) -> bool:
    """POST the report to the Status API. Failure is logged, never fatal."""
    if not cfg.status_url:
        log.info("No status_url configured; report kept locally only")
        return False
    body = json.dumps(asdict(result)).encode("utf-8")
    headers = signed_headers(cfg.status_url, body, cfg, creds)
    request = urllib.request.Request(cfg.status_url, data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as resp:
            log.info("Report sent to Status API (HTTP %s)", resp.status)
            return True
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not send report to Status API: %s", exc)
        return False
