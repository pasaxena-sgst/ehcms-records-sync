# Changelog

All notable changes to e-HCMS Hospital Records Sync. Versions follow MAJOR.MINOR.PATCH.

## 2026-11-06 (night)

### Documents
- Hospital Responsibilities v1.0 (`docs/eHCMS_Records_Sync_Hospital_Responsibilities_v1.0.docx`):
  one-page, hospital-facing note on who is responsible for the local copy, the one-PC
  licence, exclusions, incident steps and signatures. Needs legal review before use.
- Cost and Pricing v1.0 (`docs/eHCMS_Records_Sync_Cost_and_Pricing_v1.0.docx`): internal
  estimate for 30, 100 and 250-bed hospitals (AWS about Rs 16-130 per month per hospital),
  setup effort 3.5-5 hours, suggested setup and monthly fees.
- `docs/build/`: scripts that generate both Word files.

## 2026-11-06 (evening)

### Documents
- System Architecture v0.1 (`docs/eHCMS_Hospital_Records_Sync_Architecture_v0.1.docx`):
  components, ten decisions (three open), flows, security, DPDP mapping, deployment,
  operations, seven open decisions for HSPL.
- Status API proven end to end in HSPL's account (signed report, dashboard, failure
  turning red, alert email). Not needed beyond testing; remove with `98_remove_status.sh`.

## 2026-11-06 (later)

### AWS setup and Status API 0.2.2
- Fix: `CodeUri: status_api/` set on each Lambda function instead of in Globals.
  `aws cloudformation package` ignores Globals, so it had packaged the whole folder and
  Lambda failed with "No module named 'app'". Deployed and confirmed in HSPL's account.

### AWS setup and Status API 0.2.1
- Fix: the HTTP API now enables IAM authorisation (`EnableIamAuthorizer`), which SAM
  requires before a route can use `AWS_IAM`. First deployment failed without it.
- Template now checked with the official AWS SAM translator as well as cfn-lint.
- `07_deploy_status.sh` treats a stack left in REVIEW_IN_PROGRESS after a failed first
  attempt as new, so a re-run asks for the email and password again.

## 2026-11-06

### AWS setup and Status API (`records-sync-proto`) 0.2.0
- Status API (API Gateway + Lambda), run history in DynamoDB (400 days), HSPL dashboard,
  daily 07:00 IST email alerts through SNS (FR-MON-01..06).
- Agents sign reports with their own hospital IAM credentials; the service can list
  hospital folders but cannot read patient files.
- New scripts: `07_deploy_status.sh`, `08_connect_hospitals.sh`, `98_remove_status.sh`.
- `02_add_hospital.sh` connects new hospitals to the Status API automatically;
  `06_remove_hospital.sh` detaches managed policies; `99_teardown.sh` removes the Status API.
- 13 automated tests (`tests/test_status_api.py`).

### Windows client (`records-sync-client`) 0.2.0
- Run reports signed (SigV4) and sent to the Status API after every run.
- Reports how many of the hospital's S3 records are on the PC (FR-MON-03).
- New command `set-status-url`; `activate` reads `STATUS_URL` from the key file.
- 18 automated tests.

### Windows client 0.1.1
- `status` shows times in the PC's local time instead of UTC.
- Runs on Python 3.9+ (macOS built-in Python); `pytest.ini` added.
- Verified on Windows Server 2022: standalone .exe, DPAPI-encrypted credentials,
  data folder limited to SYSTEM and Administrators, nightly task running as SYSTEM.

## 2026-11-02

### Windows client 0.1.0
- One-way, checksum-verified, never-delete sync; activation; status; verify;
  Windows scheduled task; local run reports; 12 automated tests.

### AWS setup (`records-sync-proto`) 0.1.0
- Distribution bucket (private, encrypted, TLS-only, 90-day expiry), per-hospital
  read-only IAM users, sample record generator, upload, isolation tests (8/8 passed),
  offboarding and teardown.

### Requirements v0.1
- `docs/eHCMS_Hospital_Records_Sync_Requirements_v0.1.docx`
