#!/usr/bin/env bash
# Remove everything this prototype created: all hospital IAM users, all files, the bucket.
# Asks you to type the bucket name to confirm.
#
# Usage: ./99_teardown.sh
set -euo pipefail
source "$(dirname "$0")/common.sh"

confirm() {
  echo "This deletes bucket s3://$BUCKET, all its files, the Status API, and all IAM users named ${USER_PREFIX}*"
  read -r -p "Type the bucket name to confirm: " answer
  [[ "$answer" == "$BUCKET" ]] || die "Not confirmed - nothing deleted"
}

remove_all_hospitals() {
  local user hosp
  for user in $(aws iam list-users \
                  --query "Users[?starts_with(UserName, '${USER_PREFIX}')].UserName" --output text); do
    hosp="$(echo "${user#"$USER_PREFIX"}" | tr '[:lower:]' '[:upper:]')"
    log "Offboarding $hosp"
    "$SCRIPT_DIR/06_remove_hospital.sh" "$hosp" --keep-files
  done
}

remove_bucket() {
  if aws s3api head-bucket --bucket "$BUCKET" >/dev/null 2>&1; then
    log "Emptying and deleting bucket $BUCKET"
    aws s3 rm "s3://$BUCKET" --recursive --only-show-errors
    aws s3api delete-bucket --bucket "$BUCKET"
  else
    log "Bucket $BUCKET not found"
  fi
}

main() {
  confirm
  "$SCRIPT_DIR/98_remove_status.sh"
  remove_all_hospitals
  remove_bucket
  rm -rf "$KEYS_DIR" "$OUT_DIR"
  log "Teardown complete"
}

main "$@"
