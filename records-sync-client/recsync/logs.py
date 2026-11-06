"""Logging: daily log files kept for 30 days (FR-AGT-17).

Logs record S3 keys (UHID and document IDs) and errors, never patient names:
names exist only inside the index CSV, which the app does not read.
"""

from __future__ import annotations

import logging
from logging.handlers import TimedRotatingFileHandler

from .config import data_dir

FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def setup_logging(retention_days: int = 30, verbose: bool = False) -> None:
    folder = data_dir() / "logs"
    folder.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    root.handlers.clear()

    file_handler = TimedRotatingFileHandler(
        folder / "recsync.log", when="midnight", backupCount=retention_days, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter(FORMAT))
    root.addHandler(file_handler)

    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter("%(levelname)-7s %(message)s"))
    root.addHandler(console)

    # boto3 is very chatty at INFO; keep only its warnings
    for noisy in ("boto3", "botocore", "s3transfer", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
