"""Windows integration: nightly scheduled task, admin check, BitLocker check, sync window.

The task runs as SYSTEM, so it works with nobody logged in (FR-AGT-03), and uses
"start when available" so a run missed while the PC was off happens at next startup
(FR-AGT-11). Each hospital gets its own start minute inside the window, so hospitals
do not all start together (FR-AGT-06).
"""

from __future__ import annotations

import random
import subprocess
import sys
from datetime import datetime, time, timedelta
from pathlib import Path

from .config import IS_WINDOWS, AppConfig

TASK_NAME = "eHCMS Records Sync"


def require_windows() -> None:
    if not IS_WINDOWS:
        raise RuntimeError("This command works only on Windows.")


def is_admin() -> bool:
    if not IS_WINDOWS:
        return False
    import ctypes
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def _powershell(script: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True, text=True)


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


# ---------------------------------------------------------------- sync window

def parse_hhmm(value: str) -> time:
    return datetime.strptime(value, "%H:%M").time()


def window_minutes(cfg: AppConfig) -> int:
    start = datetime.combine(datetime.today(), parse_hhmm(cfg.window_start))
    end = datetime.combine(datetime.today(), parse_hhmm(cfg.window_end))
    if end <= start:
        end += timedelta(days=1)
    return int((end - start).total_seconds() // 60)


def window_end_after(start_moment: datetime, cfg: AppConfig) -> datetime:
    """The end of the window that started at or before start_moment."""
    end = datetime.combine(start_moment.date(), parse_hhmm(cfg.window_end))
    if end <= start_moment:
        end += timedelta(days=1)
    return end


def scheduled_start(cfg: AppConfig) -> str:
    """Stable per-hospital start time in the first hour of the window."""
    offset = random.Random(cfg.hospital_id).randint(0, min(59, window_minutes(cfg) - 1))
    start = datetime.combine(datetime.today(), parse_hhmm(cfg.window_start)) + timedelta(minutes=offset)
    return start.strftime("%H:%M")


# ---------------------------------------------------------------- scheduled task

def task_command() -> tuple[str, str]:
    """What the task runs: the packaged .exe, or python + script during development."""
    if getattr(sys, "frozen", False):
        return sys.executable, "sync"
    script = Path(__file__).resolve().parent.parent / "recsync_main.py"
    return sys.executable, f'"{script}" sync'


def install_task(cfg: AppConfig) -> str:
    require_windows()
    exe, args = task_command()
    at = scheduled_start(cfg)
    hours = max(1, -(-window_minutes(cfg) // 60))  # round up
    script = f"""
$a = New-ScheduledTaskAction -Execute {_ps_quote(exe)} -Argument {_ps_quote(args)}
$t = New-ScheduledTaskTrigger -Daily -At {_ps_quote(at)}
$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours {hours})
$p = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName {_ps_quote(TASK_NAME)} -Action $a -Trigger $t -Settings $s -Principal $p -Force | Out-Null
"""
    proc = _powershell(script)
    if proc.returncode != 0:
        raise RuntimeError(f"Could not create scheduled task: {proc.stderr.strip()}")
    return at


def remove_task() -> None:
    require_windows()
    proc = _powershell(f"Unregister-ScheduledTask -TaskName {_ps_quote(TASK_NAME)} -Confirm:$false")
    if proc.returncode != 0:
        raise RuntimeError(f"Could not remove scheduled task: {proc.stderr.strip()}")


def task_next_run() -> str | None:
    if not IS_WINDOWS:
        return None
    proc = _powershell(
        f"(Get-ScheduledTaskInfo -TaskName {_ps_quote(TASK_NAME)}).NextRunTime.ToString('yyyy-MM-dd HH:mm')")
    return proc.stdout.strip() if proc.returncode == 0 and proc.stdout.strip() else None


# ---------------------------------------------------------------- BitLocker

def bitlocker_protected(dest: Path) -> bool | None:
    """FR-AGT-05: True / False, or None if it cannot be determined (e.g. not admin)."""
    if not IS_WINDOWS:
        return None
    drive = (dest.drive or "C:").rstrip("\\")
    proc = _powershell(f"(Get-BitLockerVolume -MountPoint {_ps_quote(drive)}).ProtectionStatus")
    out = proc.stdout.strip()
    if proc.returncode != 0 or not out:
        return None
    return out.lower() == "on"
