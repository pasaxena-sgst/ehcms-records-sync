#!/usr/bin/env bash
# Step 6: offboard one hospital (FR-ONB-06, FR-ONB-07, FR-ONB-08).
# Revokes its credentials, deletes its IAM user and deletes its files from the bucket,
# then prints a simple deletion record.
#
# Usage: ./06_remove_hospital.sh HOSP001                # full offboarding
#        ./06_remove_hospital.sh HOSP001 --keep-files   # revoke access only (e.g. to re-issue keys)
set -euo pipefail
source "$(dirname "$0")/common.sh"

HOSP="${1:-}"
validate_hosp_id "$HOSP"
KEEP_FILES="false"
[[ "${2:-}" == "--keep-files" ]] && KEEP_FILES="true"

IAM_USER="$(iam_user_for "$HOSP")"
PREFIX="$(hospital_prefix "$HOSP")"

revoke_access() {
  if ! aws iam get-user --user-name "$IAM_USER" >/dev/null 2>&1; then
    log "IAM user $IAM_USER not found - nothing to revoke"
    return
  fi
  local key policy
  for key in $(aws iam list-access-keys --user-name "$IAM_USER" \
                 --query 'AccessKeyMetadata[].AccessKeyId' --output text); do
    log "Deleting access key $key"
    aws iam delete-access-key --user-name "$IAM_USER" --access-key-id "$key"
  done
  for policy in $(aws iam list-attached-user-policies --user-name "$IAM_USER" \
                    --query 'AttachedPolicies[].PolicyArn' --output text); do
    log "Detaching policy $policy"
    aws iam detach-user-policy --user-name "$IAM_USER" --policy-arn "$policy"
  done
  for policy in $(aws iam list-user-policies --user-name "$IAM_USER" \
                    --query 'PolicyNames[]' --output text); do
    log "Deleting inline policy $policy"
    aws iam delete-user-policy --user-name "$IAM_USER" --policy-name "$policy"
  done
  log "Deleting IAM user $IAM_USER"
  aws iam delete-user --user-name "$IAM_USER"
  rm -f "$(key_file_for "$HOSP")"
}

count_objects() {
  aws s3api list-objects-v2 --bucket "$BUCKET" --prefix "$PREFIX" \
    --query 'length(Contents || `[]`)' --output text
}

delete_files() {
  local before after
  before="$(count_objects)"
  log "Deleting $before objects under s3://$BUCKET/$PREFIX"
  aws s3 rm "s3://$BUCKET/$PREFIX" --recursive --only-show-errors
  after="$(count_objects)"
  print_deletion_record "$before" "$after"
}

print_deletion_record() {
  cat <<EOF

---- Deletion record ----
Hospital     : $HOSP
Bucket/prefix: s3://$BUCKET/$PREFIX
Objects found: $1
Objects left : $2
Date (UTC)   : $(date -u +%Y-%m-%dT%H:%M:%SZ)
Operator     : $(aws sts get-caller-identity --query Arn --output text)
-------------------------
EOF
}

main() {
  revoke_access
  if [[ "$KEEP_FILES" == "true" ]]; then
    log "Files kept (--keep-files). Access revoked only."
  else
    delete_files
  fi
}

main "$@"
