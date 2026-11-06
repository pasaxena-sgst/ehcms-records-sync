"""Configuration: where the app keeps its settings, and what they contain.

Settings live in a protected data folder:
  Windows : C:\\ProgramData\\eHCMS Records Sync\\config.json
  Other   : ~/.ehcms-records-sync/config.json   (development and testing only)
Set RECSYNC_DATA_DIR to override (used by tests).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from . import APP_NAME

IS_WINDOWS = sys.platform == "win32"


class NotActivatedError(Exception):
    """Raised when the app has not been activated on this machine yet."""


def data_dir() -> Path:
    """Folder for config, credentials, logs and run reports."""
    override = os.environ.get("RECSYNC_DATA_DIR")
    if override:
        path = Path(override)
    elif IS_WINDOWS:
        path = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / APP_NAME
    else:
        path = Path.home() / ".ehcms-records-sync"
    path.mkdir(parents=True, exist_ok=True)
    return path


def secure_data_dir() -> None:
    """SR-11: on Windows, allow only SYSTEM and Administrators into the data folder."""
    if not IS_WINDOWS:
        os.chmod(data_dir(), 0o700)
        return
    subprocess.run(
        ["icacls", str(data_dir()), "/inheritance:r",
         "/grant:r", "*S-1-5-18:(OI)(CI)F",      # SYSTEM
         "/grant:r", "*S-1-5-32-544:(OI)(CI)F"],  # Administrators
        check=True, capture_output=True)


def default_dest_dir() -> str:
    """FR-AGT-04: D:\\eHCMS_Records if a D: drive exists, else C:\\eHCMS_Records."""
    if IS_WINDOWS:
        return r"D:\eHCMS_Records" if Path("D:\\").exists() else r"C:\eHCMS_Records"
    return str(Path.home() / "eHCMS_Records")


@dataclass
class AppConfig:
    hospital_id: str
    bucket: str
    prefix: str                       # e.g. hospitals/HOSP001/  (always ends with /)
    region: str = "ap-south-1"
    dest_dir: str = field(default_factory=default_dest_dir)
    window_start: str = "01:00"       # FR-AGT-06 sync window, local time
    window_end: str = "05:00"
    bandwidth_kbps: int = 0           # FR-AGT-09, 0 = unlimited
    min_free_gb: float = 5.0          # FR-AGT-14
    retry_delays_min: list = field(default_factory=lambda: [5, 15, 30])  # FR-AGT-11
    status_url: str = ""              # FR-AGT-15, empty = reports kept locally only
    log_retention_days: int = 30      # FR-AGT-17
    endpoint_url: str = ""            # testing only; empty = real AWS over HTTPS

    @staticmethod
    def path() -> Path:
        return data_dir() / "config.json"

    def save(self) -> None:
        self.path().write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls) -> "AppConfig":
        path = cls.path()
        if not path.exists():
            raise NotActivatedError(
                "This machine is not activated. Run: eHCMSRecordsSync activate --key-file <file>")
        raw = json.loads(path.read_text(encoding="utf-8"))
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in known})

    @property
    def dest(self) -> Path:
        return Path(self.dest_dir)


def remove_config() -> None:
    AppConfig.path().unlink(missing_ok=True)
