"""Manifests: the daily lists of exported files with their SHA-256 checksums (FR-EXP-10)."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

log = logging.getLogger(__name__)

MANIFEST_FOLDER = "_manifest"


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_manifests(dest: Path) -> dict:
    """Return {relative_path: entry} from every local manifest. Later files win."""
    entries = {}
    folder = dest / MANIFEST_FOLDER
    if not folder.is_dir():
        return entries
    for path in sorted(folder.glob("manifest_*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("Skipping unreadable manifest %s: %s", path.name, exc)
            continue
        for entry in data.get("files", []):
            if "path" in entry and "sha256" in entry:
                entries[entry["path"]] = entry
    return entries


def matches(path: Path, entry: dict) -> bool:
    """True if the file has the size and checksum the manifest expects."""
    if path.stat().st_size != entry.get("size", path.stat().st_size):
        return False
    return sha256_of(path) == entry["sha256"]
