"""Entry point for the eHCMS Records Sync client (also the PyInstaller entry)."""
import sys

from recsync.cli import main

if __name__ == "__main__":
    sys.exit(main())
