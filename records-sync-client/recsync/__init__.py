"""eHCMS Records Sync client (prototype).

Downloads a hospital's exported patient records from its S3 prefix to a local folder,
one way, verifying every file against the daily manifest.
"""

from __future__ import annotations

__version__ = "0.2.0"
APP_NAME = "eHCMS Records Sync"
