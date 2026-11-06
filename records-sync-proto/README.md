# e-HCMS Hospital Records Sync — AWS prototype (Phase 1)

Sets up the server side of the Records Sync requirements in your own AWS account:
a separate distribution bucket, two test hospitals with read-only access to their own
folder, realistic sample records, and a security test that proves isolation.

Each script does one job and shares settings through `config.env` and `common.sh`.

## Where to run it

**AWS CloudShell** in region **Asia Pacific (Mumbai) ap-south-1** is easiest: AWS CLI and
Python 3 are already installed and you are already signed in. Sign in as a user with
admin rights for S3 and IAM.

1. Open CloudShell (the `>_` icon at the top of the AWS console), region Mumbai.
2. **Actions → Upload file** → upload `records-sync-proto.zip`.
3. Run:

```bash
unzip records-sync-proto.zip && cd records-sync-proto
chmod +x *.sh
```

It also runs on a Mac terminal with AWS CLI v2 configured (`aws configure`).

## Run order

| Step | Command | What it does | Requirement |
|---|---|---|---|
| 1 | `./01_create_bucket.sh` | Private, encrypted, TLS-only bucket with 90-day expiry | SR-01..03, FR-EXP-14 |
| 2 | `./02_add_hospital.sh HOSP001` then `HOSP002` | Read-only IAM user per hospital, scoped to its prefix; keys saved to `keys/` | SR-04, FR-ONB-03 |
| 3 | `python3 03_generate_samples.py HOSP001` then `HOSP002` | 17 sample documents, index CSV, manifest with SHA-256 | FR-FLD-01..05, FR-EXP-08, FR-EXP-10 |
| 4 | `./04_upload_samples.sh HOSP001` then `HOSP002` | Uploads documents, then index, then manifest | Export Service stand-in |
| 5 | `./05_test_access.sh HOSP001 HOSP002` | 8 tests: own files readable; other hospital, writes, deletes, plain HTTP all denied | AC-05, SR-02 |
| 6 | `./06_remove_hospital.sh HOSP002` | Offboarding: revoke access, delete files, print deletion record | FR-ONB-06..08, AC-09 |
| 7 | `./07_deploy_status.sh you@healthsmarttech.in` | Status API, run history, dashboard, daily email alerts (asks for a dashboard password) | FR-MON-01..06 |
| 8 | `./08_connect_hospitals.sh` | Lets each hospital's agent send reports; adds `STATUS_URL` to key files | FR-MON-01 |
| — | `./98_remove_status.sh` | Removes the Status API only | — |
| — | `./99_teardown.sh` | Removes everything the prototype created | — |

To simulate another night's export, generate and upload a new day:

```bash
python3 03_generate_samples.py HOSP001 --date 2026-11-03
./04_upload_samples.sh HOSP001
```

## What the sample data contains

Per hospital per day: 5 patients (2 IPD, 3 OPD), prescriptions, lab and radiology reports,
discharge summaries, uploaded PNG "scans", one uploaded PDF with no encounter
(`NO_ENCOUNTER`), and one amended discharge summary (`_v2`). Two patient names are in
Hindi and Marathi to test the index CSV in Excel. All documents are marked as samples.

```
hospitals/HOSP001/
  records/<UHID>/<EncounterNo>/<DocType>/<DocType>_<DocID>_<YYYYMMDD>[_vN].<ext>
  _index/index_YYYY-MM-DD.csv
  _manifest/manifest_YYYY-MM-DD.json
```

## Handing credentials to the client app

`keys/HOSP001.env` holds the hospital's read-only credentials, bucket and prefix. The
client prototype will read this file. Download it from CloudShell (**Actions → Download
file**), copy it to the test Windows machine, and delete any copies you no longer need.

## Phase 3: Status API, dashboard and alerts

`07_deploy_status.sh` deploys a small serverless service (CloudFormation stack
`ehcms-records-sync-status`) from `status_template.yaml` and the code in `status_api/`:

| Module | Job |
|---|---|
| `app.py` | Routes: `POST /report` (agents), `GET /dashboard`, `GET /api/status` |
| `identity.py` | Which hospital sent a report (from its AWS signature); dashboard sign-in |
| `reports.py` | Validates and trims incoming reports |
| `store.py` | DynamoDB: latest status per hospital, run history kept 400 days |
| `health.py` | Health rules shared by dashboard and alerts |
| `views.py` | Dashboard pages |
| `checker.py` | Daily 07:00 IST check, emails HSPL support through SNS |

Security: agents sign reports with their own hospital credentials (API Gateway IAM
auth), so a hospital cannot report as another and a revoked hospital stops reporting.
The service can list hospital folders but cannot read any patient file. Reports hold
counts, dates and error messages only, never patient names.

After deploying: confirm the subscription email from AWS, run `./08_connect_hospitals.sh`,
then on each activated machine run `eHCMSRecordsSync set-status-url <ReportUrl>`.

Tests (no AWS needed): `pip install boto3 moto pytest` then `python -m pytest -v tests`.

## Important: prototype shortcuts

- **Static IAM access keys** are used for simplicity. Production must not hand out
  long-lived keys (SR-05, SR-06); the architecture document will define the credential model.
- **No Export Service yet.** Step 4 stands in for it.
- **Dashboard sign-in is a single shared password** (HTTP Basic). Production moves the
  dashboard into e-HCMS Super Admin screens using `/api/status`.
- Use **only sample data** in this account, never real patient records.

Cost is negligible: a few hundred KB of storage and a handful of requests.
