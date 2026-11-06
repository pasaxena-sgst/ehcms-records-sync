"""DynamoDB storage: one summary row per hospital plus one row per run.

  pk = HOSP001, sk = LATEST           latest report, last heard, last success, nightly strip
  pk = HOSP001, sk = RUN#<started_at> one report per run, expires after 400 days
"""

from datetime import datetime, timedelta
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Attr, Key

from settings import IST, NIGHTS_KEPT, RUN_RETENTION_DAYS, bucket, prefix_root, table_name

STATUS_RANK = {"failed": 0, "partial": 1, "success": 2}


def _table():
    return boto3.resource("dynamodb").Table(table_name())


def to_dynamo(value):
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: to_dynamo(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [to_dynamo(v) for v in value]
    return value


def from_dynamo(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: from_dynamo(v) for k, v in value.items()}
    if isinstance(value, list):
        return [from_dynamo(v) for v in value]
    return value


def parse_time(iso: str):
    try:
        return datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None


def night_of(iso: str) -> str:
    """The IST calendar date a run belongs to, e.g. 2026-11-07."""
    moment = parse_time(iso)
    return moment.astimezone(IST).strftime("%Y-%m-%d") if moment else ""


def save_report(hospital: str, report: dict, received: datetime) -> None:
    table = _table()
    received_iso = received.isoformat(timespec="seconds")
    table.put_item(Item=to_dynamo({
        "pk": hospital,
        "sk": f"RUN#{report['started_at']}",
        "received_at": received_iso,
        "expires_at": int((received + timedelta(days=RUN_RETENTION_DAYS)).timestamp()),
        "report": report,
    }))

    latest = get_latest(hospital) or {"pk": hospital, "sk": "LATEST", "nights": {}}
    latest["last_report"] = report
    latest["last_heard_at"] = received_iso
    if report["status"] == "success":
        latest["last_success_at"] = report.get("finished_at") or received_iso

    nights = latest.get("nights") or {}
    night = night_of(report["started_at"])
    if night:
        previous = nights.get(night)
        if previous is None or STATUS_RANK[report["status"]] > STATUS_RANK.get(previous, -1):
            nights[night] = report["status"]  # best result of that night wins
    latest["nights"] = {k: nights[k] for k in sorted(nights)[-NIGHTS_KEPT:]}
    table.put_item(Item=to_dynamo(latest))


def get_latest(hospital: str):
    item = _table().get_item(Key={"pk": hospital, "sk": "LATEST"}).get("Item")
    return from_dynamo(item) if item else None


def get_all_latest() -> dict:
    table = _table()
    items, kwargs = [], {"FilterExpression": Attr("sk").eq("LATEST")}
    while True:
        page = table.scan(**kwargs)
        items.extend(page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    return {item["pk"]: from_dynamo(item) for item in items}


def get_runs(hospital: str, limit: int = 30) -> list:
    page = _table().query(
        KeyConditionExpression=Key("pk").eq(hospital) & Key("sk").begins_with("RUN#"),
        ScanIndexForward=False, Limit=limit)
    return [from_dynamo(item) for item in page.get("Items", [])]


def opted_in_hospitals() -> list:
    """Hospitals with a folder in the distribution bucket (needs s3:ListBucket only)."""
    s3 = boto3.client("s3")
    found, kwargs = [], {"Bucket": bucket(), "Prefix": prefix_root() + "/", "Delimiter": "/"}
    while True:
        page = s3.list_objects_v2(**kwargs)
        for common in page.get("CommonPrefixes", []):
            found.append(common["Prefix"].rstrip("/").rsplit("/", 1)[-1])
        if not page.get("IsTruncated"):
            break
        kwargs["ContinuationToken"] = page["NextContinuationToken"]
    return found


def all_hospitals() -> dict:
    """Every opted-in or reporting hospital -> its summary row (None if never reported)."""
    latest = get_all_latest()
    names = set(latest) | set(opted_in_hospitals())
    return {name: latest.get(name) for name in sorted(names)}
