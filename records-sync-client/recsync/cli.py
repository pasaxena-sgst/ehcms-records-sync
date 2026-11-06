"""Command line: activate, sync, status, verify, install-schedule, remove-schedule, deactivate.

Exit codes: 0 success, 1 failed, 2 partial (some files failed), 3 not activated / bad input.
"""

from __future__ import annotations

import argparse
import logging
import time
from datetime import datetime
from pathlib import Path

from botocore.exceptions import ClientError, NoCredentialsError

from . import APP_NAME, __version__
from .config import (IS_WINDOWS, AppConfig, NotActivatedError, data_dir, default_dest_dir,
                     remove_config, secure_data_dir)
from .credentials import (Credentials, load_credentials, parse_key_file,
                          remove_credentials, save_credentials)
from .logs import setup_logging
from .manifest import load_manifests, matches
from .reporting import last_report, last_successful_report, save_report, send_report
from .s3access import check_access, make_client, make_transfer_config
from .syncer import LowDiskSpaceError, RunResult, free_gb, now_iso, run_sync
from . import windows

log = logging.getLogger("recsync")

FATAL_S3_CODES = {"AccessDenied", "InvalidAccessKeyId", "SignatureDoesNotMatch", "NoSuchBucket"}


# ---------------------------------------------------------------- activate

def cmd_activate(args) -> int:
    if IS_WINDOWS and not windows.is_admin():
        print("Please run this from an Administrator command prompt.")
        return 3
    try:
        values = parse_key_file(Path(args.key_file))
        for value in (args.window_start, args.window_end):
            windows.parse_hhmm(value)
    except (OSError, ValueError) as exc:
        print(f"Cannot activate: {exc}")
        return 3

    prefix = values["PREFIX"] if values["PREFIX"].endswith("/") else values["PREFIX"] + "/"
    cfg = AppConfig(
        hospital_id=values["HOSPITAL_ID"], bucket=values["BUCKET"], prefix=prefix,
        region=values.get("AWS_REGION", "ap-south-1"),
        dest_dir=args.dest or default_dest_dir(),
        window_start=args.window_start, window_end=args.window_end,
        bandwidth_kbps=args.bandwidth_kbps,
        status_url=args.status_url or values.get("STATUS_URL", ""),
        endpoint_url=args.endpoint_url,
    )
    creds = Credentials(values["AWS_ACCESS_KEY_ID"], values["AWS_SECRET_ACCESS_KEY"])

    print(f"Checking access to s3://{cfg.bucket}/{cfg.prefix} ...")
    try:
        check_access(make_client(cfg, creds), cfg)
    except Exception as exc:  # noqa: BLE001
        print(f"Access check failed, nothing saved: {exc}")
        return 1

    secure_data_dir()
    cfg.save()
    save_credentials(creds)
    cfg.dest.mkdir(parents=True, exist_ok=True)

    print(f"Activated for {cfg.hospital_id}. Records will be saved to {cfg.dest}")
    protected = windows.bitlocker_protected(cfg.dest)
    if protected is False:
        print(f"WARNING: drive {cfg.dest.drive} is NOT BitLocker-encrypted. "
              "Patient records must be stored on an encrypted drive.")
    elif protected is None and IS_WINDOWS:
        print("Note: could not confirm BitLocker status of the destination drive.")
    print("Next: run 'install-schedule', then delete the key file from this machine.")
    return 0


# ---------------------------------------------------------------- sync

def in_window(moment: datetime, cfg: AppConfig) -> bool:
    start = datetime.combine(moment.date(), windows.parse_hhmm(cfg.window_start))
    end = datetime.combine(moment.date(), windows.parse_hhmm(cfg.window_end))
    if end <= start:  # window crosses midnight
        return moment >= start or moment < end
    return start <= moment < end


def attempt_once(client, cfg, transfer) -> tuple[RunResult, bool]:
    """Run one sync attempt. Returns (result, retry_makes_sense)."""
    try:
        return run_sync(client, cfg, transfer), False
    except LowDiskSpaceError as exc:
        return failed_result(cfg, str(exc)), False
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code in FATAL_S3_CODES:
            return failed_result(cfg, f"S3 refused access ({code}): this machine's access "
                                      "may have been revoked or its credentials are invalid"), False
        return failed_result(cfg, f"S3 error {code}: {exc}"), True
    except NoCredentialsError as exc:
        return failed_result(cfg, f"No credentials: {exc}"), False
    except Exception as exc:  # noqa: BLE001 - network drops and the like: worth retrying
        return failed_result(cfg, f"{type(exc).__name__}: {exc}"), True


def failed_result(cfg: AppConfig, message: str) -> RunResult:
    result = RunResult(hospital_id=cfg.hospital_id, started_at=now_iso(),
                       finished_at=now_iso(), status="failed")
    try:
        result.free_disk_gb = round(free_gb(cfg.dest), 1)
    except OSError:
        pass
    result.add_error(message)
    return result


def cmd_sync(args) -> int:
    cfg = AppConfig.load()
    setup_logging(cfg.log_retention_days, args.verbose)
    log.info("%s %s starting sync for %s", APP_NAME, __version__, cfg.hospital_id)

    creds = load_credentials()
    client = make_client(cfg, creds)
    transfer = make_transfer_config(cfg)

    started = datetime.now()
    # Retries only inside the night window; a manual or catch-up run gets one attempt.
    retries_allowed = not args.now and in_window(started, cfg)
    deadline = windows.window_end_after(started, cfg) if retries_allowed else started

    delays = list(cfg.retry_delays_min) if retries_allowed else []
    result, retry = attempt_once(client, cfg, transfer)
    while result.status == "failed" and retry and delays:
        wait_min = delays.pop(0)
        if datetime.now().timestamp() + wait_min * 60 > deadline.timestamp():
            log.info("Next retry would fall outside the sync window; stopping")
            break
        log.info("Attempt failed; retrying in %d minutes", wait_min)
        time.sleep(wait_min * 60)
        result, retry = attempt_once(client, cfg, transfer)

    report_path = save_report(result, cfg.log_retention_days)
    send_report(result, cfg, creds)
    log.info("Report saved: %s", report_path)
    return {"success": 0, "partial": 2}.get(result.status, 1)


# ---------------------------------------------------------------- status / verify

def local_time(iso_utc: str | None) -> str:
    """Show a stored UTC timestamp in this machine's local time, e.g. 06-Nov-2026 09:27."""
    if not iso_utc:
        return "never"
    try:
        return datetime.fromisoformat(iso_utc).astimezone().strftime("%d-%b-%Y %H:%M")
    except ValueError:
        return iso_utc


def cmd_status(_args) -> int:
    cfg = AppConfig.load()
    last, ok = last_report(), last_successful_report()
    print(f"{APP_NAME} {__version__}")
    print(f"  Hospital           : {cfg.hospital_id}")
    print(f"  Source             : s3://{cfg.bucket}/{cfg.prefix}")
    print(f"  Local folder       : {cfg.dest}  ({free_gb(cfg.dest):.1f} GB free)")
    print(f"  Sync window        : {cfg.window_start} to {cfg.window_end}")
    print(f"  Next scheduled run : {windows.task_next_run() or 'not scheduled'}")
    print(f"  Last successful    : {local_time(ok['finished_at']) if ok else 'never'}")
    if last:
        if last.get("remote_records"):
            print(f"  Records on this PC : {last['remote_records'] - last['missing_locally']} "
                  f"of {last['remote_records']} in S3")
        print(f"  Last run           : {last['status']} at {local_time(last['finished_at'])} - "
              f"{last['downloaded']} downloaded, {last['skipped']} unchanged, "
              f"{len(last['errors'])} errors")
        for err in last["errors"][:5]:
            print(f"      ! {err}")
    print(f"  Status API         : {cfg.status_url or 'not set (reports kept on this PC only)'}")
    print(f"  Data folder        : {data_dir()}")
    return 0


def cmd_verify(_args) -> int:
    """Re-check every local record against the manifests."""
    cfg = AppConfig.load()
    manifest = load_manifests(cfg.dest)
    ok = missing = bad = 0
    for rel, entry in manifest.items():
        path = cfg.dest.joinpath(*rel.split("/"))
        if not path.exists():
            missing += 1
            print(f"  missing : {rel}")
        elif not matches(path, entry):
            bad += 1
            print(f"  CHANGED : {rel}")
        else:
            ok += 1
    print(f"{ok} verified, {missing} missing, {bad} changed or corrupted "
          f"(of {len(manifest)} listed in manifests)")
    return 0 if bad == 0 and missing == 0 else 2


# ---------------------------------------------------------------- schedule / deactivate

def cmd_install_schedule(_args) -> int:
    cfg = AppConfig.load()
    if not windows.is_admin():
        print("Please run this from an Administrator command prompt.")
        return 3
    at = windows.install_task(cfg)
    print(f"Scheduled task '{windows.TASK_NAME}' created: daily at {at}, runs as SYSTEM, "
          "and catches up at startup if the PC was off.")
    return 0


def cmd_remove_schedule(_args) -> int:
    windows.remove_task()
    print(f"Scheduled task '{windows.TASK_NAME}' removed.")
    return 0


def cmd_set_status_url(args) -> int:
    """Point an already activated machine at the Status API (or clear it with "")."""
    if IS_WINDOWS and not windows.is_admin():
        print("Please run this from an Administrator command prompt.")
        return 3
    cfg = AppConfig.load()
    url = args.url.strip()
    if url and not url.startswith("https://"):
        print("The Status API URL must start with https://")
        return 3
    cfg.status_url = url
    cfg.save()
    print(f"Status API URL {'set to ' + url if url else 'cleared'}. "
          "The next sync will send its report there.")
    return 0


def cmd_deactivate(_args) -> int:
    if IS_WINDOWS:
        try:
            windows.remove_task()
        except RuntimeError:
            pass
    remove_credentials()
    remove_config()
    print("Deactivated: credentials, settings and schedule removed. Downloaded records were kept.")
    return 0


# ---------------------------------------------------------------- entry point

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="eHCMSRecordsSync",
                                     description=f"{APP_NAME} {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true", help="more detailed log")
    sub = parser.add_subparsers(dest="command", required=True)

    act = sub.add_parser("activate", help="link this machine to a hospital")
    act.add_argument("--key-file", required=True, help="credentials file, e.g. HOSP001.env")
    act.add_argument("--dest", help=f"local folder (default {default_dest_dir()})")
    act.add_argument("--window-start", default="01:00", help="HH:MM (default 01:00)")
    act.add_argument("--window-end", default="05:00", help="HH:MM (default 05:00)")
    act.add_argument("--bandwidth-kbps", type=int, default=0, help="limit, 0 = none")
    act.add_argument("--status-url", default="", help="HSPL Status API URL (optional)")
    act.add_argument("--endpoint-url", default="", help=argparse.SUPPRESS)  # tests only
    act.set_defaults(func=cmd_activate)

    sync = sub.add_parser("sync", help="download new and changed records")
    sync.add_argument("--now", action="store_true", help="manual run: one attempt, no waiting")
    sync.set_defaults(func=cmd_sync)

    url = sub.add_parser("set-status-url", help="send run reports to the HSPL Status API")
    url.add_argument("url", help='Status API report URL, or "" to stop sending')
    url.set_defaults(func=cmd_set_status_url)

    for name, func, text in [
        ("status", cmd_status, "show last sync and settings"),
        ("verify", cmd_verify, "re-check local files against manifests"),
        ("install-schedule", cmd_install_schedule, "create the nightly Windows task"),
        ("remove-schedule", cmd_remove_schedule, "remove the nightly Windows task"),
        ("deactivate", cmd_deactivate, "remove credentials and settings, keep files"),
    ]:
        sub.add_parser(name, help=text).set_defaults(func=func)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except NotActivatedError as exc:
        print(exc)
        return 3
    except FileNotFoundError as exc:
        print(f"Error: {exc}")
        return 3
    except RuntimeError as exc:
        print(f"Error: {exc}")
        return 1
