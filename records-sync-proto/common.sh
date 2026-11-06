#!/usr/bin/env bash
# Shared helper functions. Sourced by every step script; not run directly.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=config.env
source "$SCRIPT_DIR/config.env"

KEYS_DIR="$SCRIPT_DIR/keys"
OUT_DIR="$SCRIPT_DIR/out"

log()  { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
die()  { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

# Hospital IDs follow the pattern HOSP001.
validate_hosp_id() {
  [[ "${1:-}" =~ ^HOSP[0-9]{3}$ ]] || die "Hospital ID must look like HOSP001 (got '${1:-}')"
}

# IAM user name for a hospital, e.g. HOSP001 -> ehcms-sync-proto-hosp001
iam_user_for() {
  echo "${USER_PREFIX}$(echo "$1" | tr '[:upper:]' '[:lower:]')"
}

# S3 prefix for a hospital, always with trailing slash, e.g. hospitals/HOSP001/
hospital_prefix() {
  echo "${PREFIX_ROOT}/$1/"
}

# Credentials file produced for a hospital by 02_add_hospital.sh
key_file_for() {
  echo "$KEYS_DIR/$1.env"
}

# Read one output (e.g. ReportUrl) of the Status API stack; empty if not deployed.
status_output() {
  aws cloudformation describe-stacks --stack-name "$STATUS_STACK" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text 2>/dev/null \
    | grep -v '^None$' || true
}
