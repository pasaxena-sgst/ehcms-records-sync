#!/usr/bin/env bash
# Step 5: security tests using a hospital's own credentials (AC-05, SR-02, SR-04).
# Each test runs as the hospital's IAM user, never as you.
#
# Usage: ./05_test_access.sh HOSP001 HOSP002
#        (first = hospital under test, second = another hospital it must NOT reach)
set -euo pipefail
source "$(dirname "$0")/common.sh"

HOSP="${1:-}"; OTHER="${2:-}"
validate_hosp_id "$HOSP"
validate_hosp_id "$OTHER"
[[ "$HOSP" != "$OTHER" ]] || die "Give two different hospital IDs"

KEY_FILE="$(key_file_for "$HOSP")"
[[ -f "$KEY_FILE" ]] || die "No credentials at $KEY_FILE. Run ./02_add_hospital.sh $HOSP"

OWN_PREFIX="$(hospital_prefix "$HOSP")"
OTHER_PREFIX="$(hospital_prefix "$OTHER")"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT
PASSED=0; FAILED=0

# Run a command with ONLY the hospital's credentials (env vars override CloudShell's own).
as_hospital() {
  (
    set -a; source "$KEY_FILE"; set +a
    unset AWS_SESSION_TOKEN AWS_PROFILE
    export AWS_DEFAULT_REGION="$AWS_REGION"
    "$@"
  )
}

pass() { PASSED=$((PASSED + 1)); printf '  PASS  %s\n' "$1"; }
fail() { FAILED=$((FAILED + 1)); printf '  FAIL  %s\n' "$1"; }

expect_ok() {
  local name="$1"; shift
  local out
  if out=$(as_hospital "$@" 2>&1); then pass "$name"
  else fail "$name (expected success: $(head -1 <<<"$out"))"; fi
}

expect_denied() {
  local name="$1"; shift
  local out
  if out=$(as_hospital "$@" 2>&1); then
    fail "$name (expected AccessDenied but it succeeded)"
  elif grep -qiE 'AccessDenied|Forbidden|403' <<<"$out"; then
    pass "$name"
  else
    fail "$name (failed, but not with AccessDenied: $(head -1 <<<"$out"))"
  fi
}

# Find one real object key under a prefix, using YOUR (admin) credentials.
first_key_under() {
  aws s3api list-objects-v2 --bucket "$BUCKET" --prefix "$1" --max-items 1 \
    --query 'Contents[0].Key' --output text 2>/dev/null || echo "None"
}

main() {
  local own_key other_key
  own_key="$(first_key_under "$OWN_PREFIX")"
  other_key="$(first_key_under "$OTHER_PREFIX")"
  [[ "$own_key" != "None" ]] || die "$HOSP has no files yet. Run step 3 and 4 for $HOSP first."

  echo "Testing $HOSP credentials against s3://$BUCKET"
  echo "Allowed:"
  expect_ok     "List own prefix"                  aws s3 ls "s3://$BUCKET/$OWN_PREFIX" --recursive
  expect_ok     "Sync own prefix to a temp folder" aws s3 sync "s3://$BUCKET/$OWN_PREFIX" "$TMP_DIR" --only-show-errors

  echo "Must be denied:"
  expect_denied "List bucket root"                 aws s3 ls "s3://$BUCKET/"
  expect_denied "List $OTHER prefix"               aws s3 ls "s3://$BUCKET/$OTHER_PREFIX"
  if [[ "$other_key" != "None" ]]; then
    expect_denied "Download a $OTHER file"         aws s3 cp "s3://$BUCKET/$other_key" "$TMP_DIR/x"
  else
    echo "  SKIP  Download a $OTHER file ($OTHER has no files; run steps 3-4 for it)"
  fi
  expect_denied "Upload into own prefix"           aws s3 cp "$KEY_FILE" "s3://$BUCKET/${OWN_PREFIX}should-not-exist.txt"
  expect_denied "Delete an own file"               aws s3 rm "s3://$BUCKET/$own_key"
  expect_denied "Request over plain HTTP"          aws s3 ls "s3://$BUCKET/$OWN_PREFIX" \
                                                     --endpoint-url "http://s3.${AWS_REGION}.amazonaws.com"

  echo
  echo "Result: $PASSED passed, $FAILED failed"
  if [[ "$FAILED" -gt 0 ]]; then
    echo "If this ran within a minute of step 2, wait briefly for IAM to apply and re-run."
    exit 1
  fi
}

main "$@"
