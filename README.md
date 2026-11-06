# e-HCMS Hospital Records Sync

Opt-in nightly download of a hospital's finalised patient records (prescriptions, lab and
radiology reports, discharge summaries) from a dedicated S3 bucket to a Windows PC at the
hospital, with monitoring for HSPL support. Prototype stage; owner: HSPL.

| Folder | What it is | Version |
|---|---|---|
| `docs/` | Requirements v0.1, System Architecture v0.1, Hospital Responsibilities v1.0, Cost and Pricing v1.0 (internal), dashboard preview | — |
| `records-sync-proto/` | AWS setup scripts (run in CloudShell), Status API and dashboard | see `VERSION` |
| `records-sync-client/` | Windows sync agent (Python, packaged as .exe) | see `recsync/__init__.py` |

Each folder has its own README with step-by-step instructions. `CHANGELOG.md` records
what changed in each version.

## Never commit secrets

Hospital key files (`keys/`, `HOSP*.env`), `.pem` key pairs and credentials are excluded by
`.gitignore`. Before every commit, check `git status` lists no such file.

## Running the tests

```
cd records-sync-client && python -m pytest -v
cd ../records-sync-proto && python -m pytest -v tests
```
Needs `pip install boto3 moto pytest`. No AWS account is used by the tests.
