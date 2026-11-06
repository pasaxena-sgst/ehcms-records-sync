"""Tests for the Status API, dashboard and daily check, against simulated AWS (moto).

Run from records-sync-proto:  python -m pytest -v tests
"""

import base64
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "status_api"))

REGION = "ap-south-1"
BUCKET = "ehcms-sync-test"
TABLE = "status-test"
PASSWORD = "correct-horse-battery"


# ---------------------------------------------------------------- fixtures and helpers

@pytest.fixture
def aws(monkeypatch):
    for key, value in {
        "AWS_DEFAULT_REGION": REGION, "AWS_ACCESS_KEY_ID": "x", "AWS_SECRET_ACCESS_KEY": "x",
        "TABLE_NAME": TABLE, "BUCKET": BUCKET, "PREFIX_ROOT": "hospitals",
        "USER_PREFIX": "ehcms-sync-proto-", "DASHBOARD_USER": "hspl",
        "DASHBOARD_PASSWORD": PASSWORD, "DASHBOARD_URL": "https://example/dashboard",
    }.items():
        monkeypatch.setenv(key, value)
    with mock_aws():
        boto3.client("dynamodb").create_table(
            TableName=TABLE, BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"},
                                  {"AttributeName": "sk", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"},
                       {"AttributeName": "sk", "KeyType": "RANGE"}])
        s3 = boto3.client("s3")
        s3.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": REGION})
        for hosp in ("HOSP001", "HOSP002", "HOSP003"):
            s3.put_object(Bucket=BUCKET, Key=f"hospitals/{hosp}/_index/x.csv", Body=b"x")
        yield


def report(hospital="HOSP001", status="success", started=None, **extra):
    started = started or datetime.now(timezone.utc)
    body = {"hospital_id": hospital, "agent_version": "0.2.0", "status": status,
            "started_at": started.isoformat(timespec="seconds"),
            "finished_at": (started + timedelta(seconds=40)).isoformat(timespec="seconds"),
            "listed": 19, "downloaded": 19, "skipped": 0, "bytes_downloaded": 22000,
            "verified": 17, "unverified": 0, "remote_records": 17, "missing_locally": 0,
            "errors": [], "free_disk_gb": 120.5}
    body.update(extra)
    return body


def post(body, user="ehcms-sync-proto-hosp001"):
    import app
    event = {"rawPath": "/report", "requestContext": {
        "http": {"method": "POST"},
        "authorizer": {"iam": {"userArn": f"arn:aws:iam::381491854596:user/{user}"}}},
        "body": body if isinstance(body, str) else json.dumps(body)}
    return app.handler(event)


def get(path="/dashboard", query=None, password=PASSWORD):
    import app
    headers = {}
    if password is not None:
        token = base64.b64encode(f"hspl:{password}".encode()).decode()
        headers["authorization"] = f"Basic {token}"
    return app.handler({"rawPath": path, "requestContext": {"http": {"method": "GET"}},
                        "headers": headers, "queryStringParameters": query})


# ---------------------------------------------------------------- receiving reports

def test_report_is_stored(aws):
    assert post(report())["statusCode"] == 200
    import store
    latest = store.get_latest("HOSP001")
    assert latest["last_report"]["verified"] == 17
    assert latest["last_success_at"]
    assert list(latest["nights"].values()) == ["success"]
    assert len(store.get_runs("HOSP001")) == 1


def test_unsigned_or_unknown_caller_is_rejected(aws):
    assert post(report(), user="some-other-user")["statusCode"] == 403


def test_hospital_cannot_report_for_another(aws):
    assert post(report(hospital="HOSP002"))["statusCode"] == 403


def test_bad_reports_are_rejected(aws):
    assert post("not json")["statusCode"] == 400
    assert post(report(status="exploded"))["statusCode"] == 400
    assert post(report(errors=["x" * 70000]))["statusCode"] == 400   # too large


def test_best_result_of_the_night_wins(aws):
    night = datetime(2026, 11, 6, 20, 0, tzinfo=timezone.utc)      # 01:30 IST on 7 Nov
    post(report(status="failed", started=night, errors=["network"]))
    post(report(status="success", started=night + timedelta(minutes=30)))
    post(report(status="partial", started=night + timedelta(minutes=60), errors=["x"]))
    import store
    assert store.get_latest("HOSP001")["nights"]["2026-11-07"] == "success"


# ---------------------------------------------------------------- health rules

def evaluate_with(**latest):
    from health import evaluate
    return evaluate(latest, datetime.now(timezone.utc))


def test_health_rules():
    now = datetime.now(timezone.utc)
    recent = now.isoformat()
    old = (now - timedelta(hours=60)).isoformat()
    ok = report()

    assert evaluate_with(last_report=ok, last_heard_at=recent, last_success_at=recent).level == "ok"
    assert evaluate_with().level == "warn"                                     # never reported
    assert evaluate_with(last_report=ok, last_heard_at=old, last_success_at=old).level == "critical"
    checksum = report(status="partial", errors=["Checksum mismatch after retry: x"])
    assert evaluate_with(last_report=checksum, last_heard_at=recent,
                         last_success_at=recent).level == "critical"
    low_disk = report(free_disk_gb=7.5)
    assert evaluate_with(last_report=low_disk, last_heard_at=recent,
                         last_success_at=recent).level == "warn"
    gap = report(missing_locally=3)
    health = evaluate_with(last_report=gap, last_heard_at=recent, last_success_at=recent)
    assert health.level == "warn" and "3 record(s)" in health.issues[0]


# ---------------------------------------------------------------- dashboard

def test_dashboard_needs_password(aws):
    assert get(password=None)["statusCode"] == 401
    assert get(password="wrong-password-123")["statusCode"] == 401


def test_dashboard_lists_all_opted_in_hospitals(aws):
    post(report())
    page = get()
    assert page["statusCode"] == 200
    html = page["body"]
    for hosp in ("HOSP001", "HOSP002", "HOSP003"):   # 002 and 003 never reported
        assert hosp in html
    assert "Never reported" in html
    assert html.index("HOSP002") < html.index("HOSP001")   # problems listed first


def test_hospital_page_shows_history(aws):
    post(report(status="partial", errors=["LabReport_LR1107001.pdf: timeout"]))
    html = get(query={"hospital": "hosp001"})["body"]
    assert "Run history" in html and "LabReport_LR1107001.pdf" in html


def test_dashboard_escapes_untrusted_text(aws):
    post(report(status="partial", errors=["<script>alert(1)</script>"]))
    html = get(query={"hospital": "HOSP001"})["body"]
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_status_json(aws):
    post(report())
    data = json.loads(get("/api/status")["body"])
    by_id = {h["hospital_id"]: h for h in data["hospitals"]}
    assert by_id["HOSP001"]["health"] == "ok"
    assert by_id["HOSP002"]["health"] == "warn"


# ---------------------------------------------------------------- daily check

def test_daily_check_alerts_only_when_needed(aws, monkeypatch):
    sent = []
    import checker
    monkeypatch.setattr(checker, "send_alert",
                        lambda subject, message: sent.append({"Subject": subject, "Message": message}))

    result = checker.handler()
    assert result == {"checked": 3, "alerted": 3}          # nobody has reported yet
    assert "HOSP003" in sent[0]["Message"]

    for hosp in ("HOSP001", "HOSP002", "HOSP003"):
        post(report(hospital=hosp), user=f"ehcms-sync-proto-{hosp.lower()}")
    sent.clear()
    assert checker.handler()["alerted"] == 0
    assert sent == []


# ---------------------------------------------------------------- end to end with the real client

def test_real_client_report_is_accepted(aws, tmp_path, monkeypatch):
    client_dir = Path(__file__).resolve().parents[2] / "records-sync-client"
    if not client_dir.exists():
        pytest.skip("records-sync-client not found next to records-sync-proto")
    sys.path.insert(0, str(client_dir))
    from dataclasses import asdict
    from recsync.syncer import RunResult

    result = RunResult(hospital_id="HOSP001", started_at=datetime.now(timezone.utc).isoformat(),
                       finished_at=datetime.now(timezone.utc).isoformat(), status="success",
                       downloaded=19, verified=17, remote_records=34, missing_locally=0,
                       free_disk_gb=145.0)
    assert post(json.dumps(asdict(result)))["statusCode"] == 200
