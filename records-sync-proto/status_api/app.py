"""Status API entry point (API Gateway HTTP API, payload 2.0).

  POST /report       agent run report, signed with the hospital's IAM credentials (FR-MON-01)
  GET  /dashboard    HSPL dashboard, all hospitals or ?hospital=HOSP001 (FR-MON-02, 03)
  GET  /api/status   the same data as JSON, for a future e-HCMS Super Admin screen
"""

import base64
import json
import logging
from datetime import datetime, timezone

import store
import views
from health import LEVELS, evaluate
from identity import dashboard_allowed, hospital_from_caller
from reports import BadReport, parse_report

log = logging.getLogger()
log.setLevel(logging.INFO)


def respond(status: int, body, content_type: str = "application/json", headers=None) -> dict:
    text = body if isinstance(body, str) else json.dumps(body)
    base = {"content-type": content_type, "cache-control": "no-store",
            "x-content-type-options": "nosniff", "referrer-policy": "no-referrer"}
    base.update(headers or {})
    return {"statusCode": status, "headers": base, "body": text}


def request_body(event: dict) -> str:
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8")
    return body


# ---------------------------------------------------------------- routes

def post_report(event: dict) -> dict:
    hospital = hospital_from_caller(event)
    if not hospital:
        return respond(403, {"error": "Caller is not a hospital agent"})
    try:
        report = parse_report(request_body(event))
    except BadReport as exc:
        return respond(400, {"error": str(exc)})
    if report["hospital_id"].upper() != hospital:
        log.warning("Hospital %s tried to report as %s", hospital, report["hospital_id"])
        return respond(403, {"error": "Report is for a different hospital"})
    report["hospital_id"] = hospital
    store.save_report(hospital, report, datetime.now(timezone.utc))
    log.info("Report stored: %s %s", hospital, report["status"])
    return respond(200, {"ok": True})


def hospital_rows(now: datetime) -> list:
    rows = []
    for hospital, latest in store.all_hospitals().items():
        rows.append((hospital, latest, evaluate(latest, now)))
    rows.sort(key=lambda r: (-LEVELS.index(r[2].level), r[0]))  # problems first
    return rows


def get_dashboard(event: dict) -> dict:
    now = datetime.now(timezone.utc)
    hospital = ((event.get("queryStringParameters") or {}).get("hospital") or "").upper()
    if hospital:
        latest = store.get_latest(hospital)
        html = views.hospital_page(hospital, latest, evaluate(latest, now),
                                   store.get_runs(hospital), now)
    else:
        html = views.overview(hospital_rows(now), now)
    return respond(200, html, "text/html; charset=utf-8")


def get_status_json(_event: dict) -> dict:
    now = datetime.now(timezone.utc)
    data = [{
        "hospital_id": hospital,
        "health": health.level,
        "issues": health.issues,
        "last_success_at": (latest or {}).get("last_success_at"),
        "last_heard_at": (latest or {}).get("last_heard_at"),
        "last_report": (latest or {}).get("last_report"),
        "nights": (latest or {}).get("nights", {}),
    } for hospital, latest, health in hospital_rows(now)]
    return respond(200, {"generated_at": now.isoformat(timespec="seconds"), "hospitals": data})


def handler(event: dict, _context=None) -> dict:
    http = event.get("requestContext", {}).get("http", {})
    route = (http.get("method", ""), event.get("rawPath", ""))
    try:
        if route == ("POST", "/report"):
            return post_report(event)
        if route in {("GET", "/dashboard"), ("GET", "/api/status")}:
            if not dashboard_allowed(event):
                return respond(401, {"error": "Sign in required"},
                               headers={"www-authenticate": 'Basic realm="Records Sync"'})
            return get_dashboard(event) if route[1] == "/dashboard" else get_status_json(event)
        return respond(404, {"error": "Not found"})
    except Exception:  # noqa: BLE001 - never leak internals to the caller
        log.exception("Unhandled error on %s %s", *route)
        return respond(500, {"error": "Internal error"})
