# eHCMS Records Sync — Windows client prototype (Phase 2)

A command-line Windows app that downloads one hospital's records from its S3 prefix to a
local folder every night. It works one way only, verifies every file against the daily
manifest, and never deletes anything locally. It is built to run against the bucket and
hospitals created by the Phase 1 scripts (`records-sync-proto`).

## How the code is organised

Each module does one job; `cli.py` only wires them together.

| Module | Job | Requirements |
|---|---|---|
| `config.py` | Settings file and protected data folder | FR-AGT-04, SR-11 |
| `credentials.py` | Read key file once; store secret encrypted (Windows DPAPI) | SR-05 |
| `s3access.py` | S3 client over HTTPS with retries; bandwidth limit | FR-AGT-09 |
| `manifest.py` | Load manifests, compute SHA-256 | FR-AGT-12 |
| `syncer.py` | One sync run: new/changed only, atomic, verified, never deletes, disk check | FR-AGT-07, 08, 10, 12, 14 |
| `reporting.py` | Run report saved locally, signed (SigV4) and sent to the Status API | FR-AGT-15, 16 |
| `logs.py` | Daily log files kept 30 days, no patient names | FR-AGT-17 |
| `windows.py` | Scheduled task as SYSTEM, sync window, BitLocker check | FR-AGT-03, 05, 06, 11 |
| `cli.py` | Commands and retry loop | FR-AGT-11, 13 |

## Commands

```
eHCMSRecordsSync activate --key-file HOSP001.env [--dest D:\eHCMS_Records]
eHCMSRecordsSync sync --now          manual run ("Sync now")
eHCMSRecordsSync status              last sync, next run, errors, free space
eHCMSRecordsSync verify              re-check local files against manifests
eHCMSRecordsSync install-schedule    nightly task, runs as SYSTEM
eHCMSRecordsSync remove-schedule
eHCMSRecordsSync set-status-url URL  send run reports to the HSPL Status API
eHCMSRecordsSync deactivate          remove credentials and settings, keep files
```

Exit codes: 0 success, 2 partial (some files failed), 1 failed, 3 not activated or bad input.

## 1. Build the .exe (on any Windows PC, once)

Install Python 3.11 or 3.12 from python.org (tick "Add Python to PATH"), then in this folder:

```
build_exe.bat
```

Result: `dist\eHCMSRecordsSync.exe`, a single file. Hospital PCs need no Python.

## 2. Try it on a Windows test machine

Prerequisite: Phase 1 steps 1–4 done, and `HOSP001.env` downloaded from CloudShell.

Open **Command Prompt as Administrator** in the folder holding the .exe:

```
eHCMSRecordsSync activate --key-file C:\temp\HOSP001.env
del C:\temp\HOSP001.env
eHCMSRecordsSync sync --now
eHCMSRecordsSync status
eHCMSRecordsSync verify
```

Open `D:\eHCMS_Records` (or `C:\`): patient folders under `records\`, and the index CSV in
`_index\`. Open the CSV in Excel and check the Hindi and Marathi names display correctly.

Then schedule it and test the scheduled path:

```
eHCMSRecordsSync install-schedule
```

In **Task Scheduler**, find "eHCMS Records Sync", right-click → **Run**, then check
`status` again. This proves the SYSTEM account can decrypt the credentials and write files.

### Things worth trying

- **Next night:** in CloudShell, `python3 03_generate_samples.py HOSP001 --date <tomorrow>`
  and `./04_upload_samples.sh HOSP001`, then `sync --now`. Only the new files download.
- **Interrupted download:** disconnect the network during a sync, reconnect, sync again.
- **Revoked access:** in CloudShell, `./06_remove_hospital.sh HOSP001 --keep-files`, then
  `sync --now`. The run fails with a clear "access revoked" message.
- **Tampering:** edit a downloaded PDF, then run `verify`.

Logs: `C:\ProgramData\eHCMS Records Sync\logs\`. Run reports: `...\reports\`.

## 2a. Testing on a Mac (development mode)

Everything except the Windows-only parts (DPAPI, scheduled task, folder permissions,
BitLocker check) runs on macOS with Python 3.9 or later. On a Mac the credentials are
stored **unencrypted** in `~/.ehcms-records-sync/`, so use sample data only.

```bash
cd records-sync-client
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt moto pytest
python -m pytest -v                                # offline tests, no AWS needed
python recsync_main.py activate --key-file ~/Downloads/HOSP001.env --dest ~/eHCMS_Records
python recsync_main.py sync --now
python recsync_main.py status
python recsync_main.py verify
```

## 3. Automated tests

```
pip install -r requirements-dev.txt
pytest -v
```

12 tests run against a simulated S3 (moto) using the Phase 1 sample generator, so keep
`records-sync-proto` next to this folder. They cover: activation, first full sync with
checksum verification, no re-download, next-night incremental sync, no local deletion,
tampered file rejected, interrupted-run cleanup, unsafe S3 key blocked, low-disk stop,
revoked access without retries, local tampering found by `verify`, and run reports.

## Prototype limits

- **Windows-only parts are untested here.** DPAPI encryption, the scheduled task,
  folder permissions and the BitLocker check can only be confirmed on Windows (section 2).
- **Static access keys** from the Phase 1 key file. Production replaces this with the
  activation-code flow and short-lived credentials (FR-ONB-04, SR-05, SR-06).
- **Scheduled task, not a Windows Service.** It is simpler for a prototype and behaves
  the same at night. A service is open question 2 in the requirements.
- **No status screen** (FR-AGT-19) or auto-update (FR-AGT-18); `status` covers the first.
- **Status API:** reports are signed with the hospital's own AWS credentials and sent after
  every run. If the key file has a `STATUS_URL` line, `activate` picks it up; otherwise use
  `set-status-url`.
- **Not code-signed** (SR-10). Windows SmartScreen may warn on first run.
