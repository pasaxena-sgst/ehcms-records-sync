"""End-to-end tests of the client against a simulated S3 (moto).

Uses the Phase 1 sample generator (../records-sync-proto/03_generate_samples.py) so the
test data has exactly the layout, index and manifest the real export will produce.

Run:  pip install -r requirements-dev.txt  then  pytest -v
"""

import importlib.util
import json
from pathlib import Path

import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws

ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT.parent / "records-sync-proto" / "03_generate_samples.py"
BUCKET = "ehcms-sync-test"
HOSP = "HOSP001"
PREFIX = f"hospitals/{HOSP}/"
REGION = "ap-south-1"


# ---------------------------------------------------------------- fixtures

def load_generator():
    if not GENERATOR.exists():
        pytest.skip("records-sync-proto/03_generate_samples.py not found next to this project")
    spec = importlib.util.spec_from_file_location("gen", GENERATOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def generate_day(tmp_path, day):
    """Generate one export day locally; return the folder holding records/_index/_manifest."""
    gen = load_generator()
    gen.OUT_DIR = tmp_path / "generated"
    import datetime as dt
    d = dt.date.fromisoformat(day)
    base = gen.OUT_DIR / HOSP
    records = gen.build_records(HOSP, d)
    entries = gen.write_documents(base, HOSP, records)
    gen.write_index(base, d, records)
    gen.write_manifest(base, HOSP, d, entries)
    return base, len(entries)


def upload_folder(s3, base):
    for path in sorted(base.rglob("*")):
        if path.is_file():
            s3.upload_file(str(path), BUCKET, PREFIX + path.relative_to(base).as_posix())


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("RECSYNC_DATA_DIR", str(tmp_path / "appdata"))
    for var in ("AWS_PROFILE", "AWS_SESSION_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    with mock_aws():
        s3 = boto3.client("s3", region_name=REGION)
        s3.create_bucket(Bucket=BUCKET,
                         CreateBucketConfiguration={"LocationConstraint": REGION})

        key_file = tmp_path / f"{HOSP}.env"
        key_file.write_text(
            f"HOSPITAL_ID={HOSP}\nAWS_REGION={REGION}\nBUCKET={BUCKET}\nPREFIX={PREFIX}\n"
            "AWS_ACCESS_KEY_ID=AKIATEST\nAWS_SECRET_ACCESS_KEY=secret\n", encoding="utf-8")
        dest = tmp_path / "eHCMS_Records"

        from recsync.cli import main
        yield {"s3": s3, "tmp": tmp_path, "dest": dest, "key_file": key_file, "main": main}


def activate(env):
    return env["main"](["activate", "--key-file", str(env["key_file"]),
                        "--dest", str(env["dest"])])


def last_report():
    from recsync.reporting import last_report as lr
    return lr()


def record_files(dest):
    return sorted(p for p in (dest / "records").rglob("*") if p.is_file())


# ---------------------------------------------------------------- tests

def test_activate_saves_config_and_credentials(env):
    assert activate(env) == 0
    from recsync.config import AppConfig
    from recsync.credentials import load_credentials
    cfg = AppConfig.load()
    assert cfg.hospital_id == HOSP and cfg.prefix == PREFIX
    assert load_credentials().access_key_id == "AKIATEST"


def test_first_sync_downloads_and_verifies_everything(env):
    base, count = generate_day(env["tmp"], "2026-11-02")
    upload_folder(env["s3"], base)
    activate(env)

    assert env["main"](["sync", "--now"]) == 0
    report = last_report()
    assert report["status"] == "success"
    assert report["verified"] == count            # every record checked against manifest
    assert report["downloaded"] == count + 2      # + index + manifest
    assert len(record_files(env["dest"])) == count
    assert (env["dest"] / "_index" / "index_2026-11-02.csv").exists()
    assert not (env["dest"] / ".incoming").exists()


def test_second_sync_downloads_nothing(env):
    base, count = generate_day(env["tmp"], "2026-11-02")
    upload_folder(env["s3"], base)
    activate(env)
    env["main"](["sync", "--now"])

    assert env["main"](["sync", "--now"]) == 0
    report = last_report()
    assert report["downloaded"] == 0
    assert report["skipped"] == count + 2


def test_next_night_downloads_only_new_files(env):
    base, count = generate_day(env["tmp"], "2026-11-02")
    upload_folder(env["s3"], base)
    activate(env)
    env["main"](["sync", "--now"])

    base2, count2 = generate_day(env["tmp"], "2026-11-03")
    upload_folder(env["s3"], base2)
    env["main"](["sync", "--now"])
    report = last_report()
    assert report["status"] == "success"
    assert report["verified"] == count2
    assert len(record_files(env["dest"])) == count + count2


def test_files_removed_from_s3_are_kept_locally(env):
    base, count = generate_day(env["tmp"], "2026-11-02")
    upload_folder(env["s3"], base)
    activate(env)
    env["main"](["sync", "--now"])

    objects = env["s3"].list_objects_v2(Bucket=BUCKET, Prefix=PREFIX)["Contents"]
    for obj in objects:                           # simulate the 90-day expiry
        env["s3"].delete_object(Bucket=BUCKET, Key=obj["Key"])
    env["main"](["sync", "--now"])
    assert len(record_files(env["dest"])) == count


def test_checksum_mismatch_is_rejected(env):
    base, _ = generate_day(env["tmp"], "2026-11-02")
    upload_folder(env["s3"], base)
    bad_key = next(o["Key"] for o in env["s3"].list_objects_v2(
        Bucket=BUCKET, Prefix=PREFIX + "records/")["Contents"])
    env["s3"].put_object(Bucket=BUCKET, Key=bad_key, Body=b"tampered content")
    activate(env)

    assert env["main"](["sync", "--now"]) == 2    # partial
    report = last_report()
    assert any("Checksum mismatch" in e for e in report["errors"])
    local_bad = env["dest"].joinpath(*bad_key[len(PREFIX):].split("/"))
    assert not local_bad.exists()                 # bad file never placed


def test_leftovers_of_interrupted_run_are_cleared(env):
    base, count = generate_day(env["tmp"], "2026-11-02")
    upload_folder(env["s3"], base)
    activate(env)
    leftover = env["dest"] / ".incoming" / "abc.part"
    leftover.parent.mkdir(parents=True)
    leftover.write_bytes(b"half a file")

    assert env["main"](["sync", "--now"]) == 0
    assert not leftover.exists()
    assert len(record_files(env["dest"])) == count


def test_unsafe_key_cannot_escape_destination(env):
    env["s3"].put_object(Bucket=BUCKET, Key=PREFIX + "records/../../escape.txt", Body=b"x")
    activate(env)
    env["main"](["sync", "--now"])
    assert not (env["tmp"] / "escape.txt").exists()
    assert any("unsafe" in e.lower() for e in last_report()["errors"])


def test_low_disk_space_stops_the_run(env):
    activate(env)
    from recsync.config import AppConfig
    cfg = AppConfig.load()
    cfg.min_free_gb = 10 ** 9
    cfg.save()
    assert env["main"](["sync", "--now"]) == 1
    assert "GB free" in last_report()["errors"][0]


def test_revoked_access_fails_without_retry(env, monkeypatch):
    activate(env)
    calls = []

    def denied(*_a, **_k):
        calls.append(1)
        raise ClientError({"Error": {"Code": "AccessDenied", "Message": "denied"}}, "ListObjectsV2")

    monkeypatch.setattr("recsync.cli.run_sync", denied)
    assert env["main"](["sync", "--now"]) == 1
    assert len(calls) == 1
    assert "revoked" in last_report()["errors"][0]


def test_verify_detects_local_tampering(env):
    base, _ = generate_day(env["tmp"], "2026-11-02")
    upload_folder(env["s3"], base)
    activate(env)
    env["main"](["sync", "--now"])
    assert env["main"](["verify"]) == 0

    record_files(env["dest"])[0].write_bytes(b"edited")
    assert env["main"](["verify"]) == 2


def test_reports_are_saved_as_json(env):
    activate(env)
    env["main"](["sync", "--now"])
    reports = list((Path(env["tmp"]) / "appdata" / "reports").glob("run_*.json"))
    assert reports
    data = json.loads(reports[0].read_text(encoding="utf-8"))
    assert data["hospital_id"] == HOSP and "agent_version" in data


def test_status_shows_local_time():
    from datetime import datetime, timezone
    from recsync.cli import local_time
    utc = datetime(2026, 11, 6, 3, 57, tzinfo=timezone.utc)
    expected = utc.astimezone().strftime("%d-%b-%Y %H:%M")
    assert local_time(utc.isoformat()) == expected
    assert local_time(None) == "never"


def test_report_counts_records_on_pc(env):
    base, count = generate_day(env["tmp"], "2026-11-02")
    upload_folder(env["s3"], base)
    activate(env)
    env["main"](["sync", "--now"])
    report = last_report()
    assert report["remote_records"] == count
    assert report["missing_locally"] == 0


def test_missing_records_are_counted(env):
    base, count = generate_day(env["tmp"], "2026-11-02")
    upload_folder(env["s3"], base)
    bad_key = next(o["Key"] for o in env["s3"].list_objects_v2(
        Bucket=BUCKET, Prefix=PREFIX + "records/")["Contents"])
    env["s3"].put_object(Bucket=BUCKET, Key=bad_key, Body=b"tampered")
    activate(env)
    env["main"](["sync", "--now"])
    assert last_report()["missing_locally"] == 1   # rejected file is not on the PC


def test_report_is_signed_with_hospital_credentials(env, monkeypatch):
    activate(env)
    assert env["main"](["set-status-url", "https://abc123.execute-api.ap-south-1.amazonaws.com/report"]) == 0
    sent = {}

    class FakeResponse:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_urlopen(request, timeout=0):
        sent["url"] = request.full_url
        sent["headers"] = {k.lower(): v for k, v in request.header_items()}
        sent["body"] = json.loads(request.data)
        return FakeResponse()

    monkeypatch.setattr("recsync.reporting.urllib.request.urlopen", fake_urlopen)
    env["main"](["sync", "--now"])
    auth = sent["headers"]["authorization"]
    assert auth.startswith("AWS4-HMAC-SHA256 Credential=AKIATEST/")
    assert "/ap-south-1/execute-api/aws4_request" in auth
    assert "x-amz-date" in sent["headers"]
    assert sent["body"]["hospital_id"] == HOSP


def test_status_url_must_be_https(env):
    activate(env)
    assert env["main"](["set-status-url", "http://insecure.example.com/report"]) == 3


def test_status_url_read_from_key_file(env):
    with env["key_file"].open("a") as fh:
        fh.write("STATUS_URL=https://abc123.execute-api.ap-south-1.amazonaws.com/report\n")
    activate(env)
    from recsync.config import AppConfig
    assert AppConfig.load().status_url.endswith("/report")
