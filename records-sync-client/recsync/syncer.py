"""Sync engine: one-way download from the hospital's S3 prefix to the local folder.

Rules it follows:
  - New or changed files only (size or newer timestamp), like `aws s3 sync`   FR-AGT-07
  - Never deletes local files                                                 FR-AGT-08
  - Downloads into a temporary folder and moves the file into place only
    after it is complete and verified, so no half-written file ever appears   FR-AGT-10
  - Manifests first, then every record checked against its checksum           FR-AGT-12
  - Stops before starting if free disk space is too low                       FR-AGT-14
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .config import AppConfig
from .manifest import MANIFEST_FOLDER, load_manifests, matches

log = logging.getLogger(__name__)

INCOMING_FOLDER = ".incoming"   # temporary downloads, same drive as the destination
MAX_ERRORS_REPORTED = 50


class LowDiskSpaceError(Exception):
    pass


@dataclass
class RemoteObject:
    key: str            # full S3 key
    rel: str            # key relative to the hospital prefix
    size: int
    last_modified: datetime


@dataclass
class RunResult:
    hospital_id: str
    agent_version: str = __version__
    started_at: str = ""
    finished_at: str = ""
    status: str = "running"         # success | partial | failed
    listed: int = 0
    downloaded: int = 0
    skipped: int = 0
    bytes_downloaded: int = 0
    verified: int = 0
    unverified: int = 0             # record files with no manifest entry
    remote_records: int = 0         # record files in S3 for this hospital (FR-MON-03)
    missing_locally: int = 0        # of those, how many are not on this PC
    errors: list = field(default_factory=list)
    free_disk_gb: float = 0.0

    def add_error(self, message: str) -> None:
        log.error(message)
        if len(self.errors) < MAX_ERRORS_REPORTED:
            self.errors.append(message)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- disk

def free_gb(path: Path) -> float:
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return shutil.disk_usage(probe).free / 1024 ** 3


# ---------------------------------------------------------------- listing

def list_remote(client, cfg: AppConfig) -> list:
    objects = []
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=cfg.bucket, Prefix=cfg.prefix):
        for item in page.get("Contents", []):
            key = item["Key"]
            if key.endswith("/"):
                continue  # folder marker, nothing to download
            objects.append(RemoteObject(key=key, rel=key[len(cfg.prefix):],
                                        size=item["Size"], last_modified=item["LastModified"]))
    return objects


# ---------------------------------------------------------------- local paths

def local_path_for(dest: Path, rel: str) -> Path:
    """Map an S3 key to a local path, refusing anything that would escape the folder."""
    target = dest.joinpath(*rel.split("/")).resolve()
    if dest.resolve() not in target.parents:
        raise ValueError(f"Refusing unsafe key: {rel}")
    return target


def needs_download(obj: RemoteObject, path: Path) -> bool:
    if not path.exists():
        return True
    stat = path.stat()
    return stat.st_size != obj.size or stat.st_mtime + 1 < obj.last_modified.timestamp()


def incoming_path(dest: Path, obj: RemoteObject) -> Path:
    name = hashlib.sha1(obj.key.encode("utf-8")).hexdigest() + ".part"
    return dest / INCOMING_FOLDER / name


def clear_incoming(dest: Path) -> None:
    """Remove leftovers of an interrupted run before starting."""
    folder = dest / INCOMING_FOLDER
    if folder.exists():
        shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.system(f'attrib +h "{folder}" >nul 2>&1')


def place_file(part: Path, path: Path, obj: RemoteObject) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.replace(part, path)
    stamp = obj.last_modified.timestamp()
    os.utime(path, (stamp, stamp))


# ---------------------------------------------------------------- downloading

def fetch(client, cfg, obj, transfer) -> Path:
    part = incoming_path(cfg.dest, obj)
    client.download_file(cfg.bucket, obj.key, str(part), Config=transfer)
    return part


def download_plain(client, cfg, obj, transfer, result) -> None:
    """Manifests and index files: no checksum to compare against."""
    path = local_path_for(cfg.dest, obj.rel)
    if not needs_download(obj, path):
        result.skipped += 1
        return
    part = fetch(client, cfg, obj, transfer)
    place_file(part, path, obj)
    result.downloaded += 1
    result.bytes_downloaded += obj.size


def download_verified(client, cfg, obj, transfer, manifest, result) -> None:
    """Record files: verify against the manifest, re-download once on mismatch."""
    path = local_path_for(cfg.dest, obj.rel)
    if not needs_download(obj, path):
        result.skipped += 1
        return

    entry = manifest.get(obj.rel)
    for attempt in (1, 2):
        part = fetch(client, cfg, obj, transfer)
        if entry is None or matches(part, entry):
            break
        part.unlink(missing_ok=True)
        if attempt == 2:
            result.add_error(f"Checksum mismatch after retry: {obj.rel}")
            return
        log.warning("Checksum mismatch, downloading again: %s", obj.rel)

    place_file(part, path, obj)
    result.downloaded += 1
    result.bytes_downloaded += obj.size
    if entry is None:
        result.unverified += 1
        log.warning("No manifest entry, file not verified: %s", obj.rel)
    else:
        result.verified += 1


# ---------------------------------------------------------------- one run

def run_sync(client, cfg: AppConfig, transfer) -> RunResult:
    result = RunResult(hospital_id=cfg.hospital_id, started_at=now_iso())
    cfg.dest.mkdir(parents=True, exist_ok=True)
    result.free_disk_gb = round(free_gb(cfg.dest), 1)
    if result.free_disk_gb < cfg.min_free_gb:
        raise LowDiskSpaceError(
            f"Only {result.free_disk_gb} GB free on {cfg.dest} (minimum {cfg.min_free_gb} GB)")

    clear_incoming(cfg.dest)
    objects = list_remote(client, cfg)
    result.listed = len(objects)
    log.info("Listed %d objects under s3://%s/%s", len(objects), cfg.bucket, cfg.prefix)

    manifests = [o for o in objects if o.rel.startswith(MANIFEST_FOLDER + "/")]
    others = [o for o in objects if not o.rel.startswith(MANIFEST_FOLDER + "/")]

    for obj in manifests:                      # 1. manifests first
        _safely(download_plain, client, cfg, obj, transfer, result)
    manifest = load_manifests(cfg.dest)

    for obj in others:                         # 2. records and index files
        if obj.rel.startswith("records/"):
            _safely(download_verified, client, cfg, obj, transfer, manifest, result)
        else:
            _safely(download_plain, client, cfg, obj, transfer, result)

    count_reconciliation(cfg, others, result)
    shutil.rmtree(cfg.dest / INCOMING_FOLDER, ignore_errors=True)
    result.finished_at = now_iso()
    if not result.errors:
        result.status = "success"
    else:
        result.status = "partial" if result.downloaded else "failed"
    log.info("Run %s: %d downloaded, %d skipped, %d verified, %d errors",
             result.status, result.downloaded, result.skipped, result.verified, len(result.errors))
    return result


def count_reconciliation(cfg: AppConfig, objects: list, result: RunResult) -> None:
    """FR-MON-03: how many of the hospital's S3 records are actually on this PC."""
    records = [o for o in objects if o.rel.startswith("records/")]
    result.remote_records = len(records)
    missing = 0
    for obj in records:
        try:
            if not local_path_for(cfg.dest, obj.rel).exists():
                missing += 1
        except ValueError:
            missing += 1
    result.missing_locally = missing


def _safely(func, *args) -> None:
    """Run one file's download; a single bad file must not stop the whole run."""
    result = args[-1]
    obj = args[2]
    try:
        func(*args)
    except Exception as exc:  # noqa: BLE001 - recorded and reported, run continues
        result.add_error(f"{obj.rel}: {type(exc).__name__}: {exc}")
