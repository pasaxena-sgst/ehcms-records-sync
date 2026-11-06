"""S3 access: one place that creates the S3 client and the transfer settings."""

from __future__ import annotations

import boto3
from boto3.s3.transfer import TransferConfig
from botocore.config import Config

from . import __version__
from .config import AppConfig
from .credentials import Credentials


def make_client(cfg: AppConfig, creds: Credentials):
    """S3 client using the hospital's read-only credentials, HTTPS only, with retries."""
    session = boto3.session.Session(
        aws_access_key_id=creds.access_key_id,
        aws_secret_access_key=creds.secret_access_key,
        region_name=cfg.region,
    )
    return session.client(
        "s3",
        endpoint_url=cfg.endpoint_url or None,
        config=Config(
            retries={"max_attempts": 5, "mode": "standard"},
            connect_timeout=20,
            read_timeout=120,
            user_agent_extra=f"eHCMSRecordsSync/{__version__}",
        ),
    )


def make_transfer_config(cfg: AppConfig) -> TransferConfig:
    """FR-AGT-09: optional bandwidth cap to protect slow hospital links."""
    kwargs = {"max_concurrency": 4, "use_threads": True}
    if cfg.bandwidth_kbps > 0:
        kwargs["max_bandwidth"] = cfg.bandwidth_kbps * 1024 // 8  # kilobits/s -> bytes/s
    return TransferConfig(**kwargs)


def check_access(client, cfg: AppConfig) -> int:
    """Confirm the credentials can list the hospital's prefix. Returns objects seen (max 1)."""
    resp = client.list_objects_v2(Bucket=cfg.bucket, Prefix=cfg.prefix, MaxKeys=1)
    return resp.get("KeyCount", 0)
