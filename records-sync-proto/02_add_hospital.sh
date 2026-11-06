#!/usr/bin/env bash
# Step 2: onboard one hospital.
# Creates a read-only IAM user limited to the hospital's prefix (SR-04)
# and writes its credentials to keys/<HOSP_ID>.env for the prototype client.
#
# PROTOTYPE ONLY: static access keys are used here for simplicity.
# Production must follow SR-05/SR-06 (no long-lived keys handled by people).
#
# Usage: ./02_add_hospital.sh HOSP001
set -euo pipefail
source "$(dirname "$0")/common.sh"

HOSP="${1:-}"
validate_hosp_id "$HOSP"
IAM_USER="$(iam_user_for "$HOSP")"
PREFIX="$(hospital_prefix "$HOSP")"

create_user() {
  if aws iam get-user --user-name "$IAM_USER" >/dev/null 2>&1; then
    log "IAM user $IAM_USER already exists - keeping it"
  else
    log "Creating IAM user $IAM_USER"
    aws iam create-user --user-name "$IAM_USER" \
      --tags Key=project,Value="$PROJECT_TAG" Key=hospital,Value="$HOSP" >/dev/null
  fi
}

attach_read_policy() {
  log "Attaching read-only policy for s3://${BUCKET}/${PREFIX}"
  local policy
  policy=$(cat <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ListOwnPrefixOnly",
      "Effect": "Allow",
      "Action": "s3:ListBucket",
      "Resource": "arn:aws:s3:::${BUCKET}",
      "Condition": { "StringLike": { "s3:prefix": ["${PREFIX}", "${PREFIX}*"] } }
    },
    {
      "Sid": "ReadOwnFilesOnly",
      "Effect": "Allow",
      "Action": "s3:GetObject",
      "Resource": "arn:aws:s3:::${BUCKET}/${PREFIX}*"
    }
  ]
}
EOF
)
  aws iam put-user-policy --user-name "$IAM_USER" \
    --policy-name records-sync-read --policy-document "$policy"
}

issue_keys() {
  local key_file count key_id secret
  key_file="$(key_file_for "$HOSP")"
  count=$(aws iam list-access-keys --user-name "$IAM_USER" \
    --query 'length(AccessKeyMetadata)' --output text)

  if [[ "$count" -ge 1 ]]; then
    log "User already has an access key - not issuing another."
    log "To re-issue, run ./06_remove_hospital.sh $HOSP --keep-files, then this script again."
    return
  fi

  log "Issuing access key -> $key_file"
  mkdir -p "$KEYS_DIR"
  chmod 700 "$KEYS_DIR"
  read -r key_id secret < <(aws iam create-access-key --user-name "$IAM_USER" \
    --query 'AccessKey.[AccessKeyId,SecretAccessKey]' --output text)

  umask 077
  cat > "$key_file" <<EOF
# Prototype credentials for ${HOSP}. Read-only, limited to ${PREFIX}.
# Treat as a secret: do not email, commit or share.
HOSPITAL_ID=${HOSP}
AWS_REGION=${AWS_REGION}
BUCKET=${BUCKET}
PREFIX=${PREFIX}
AWS_ACCESS_KEY_ID=${key_id}
AWS_SECRET_ACCESS_KEY=${secret}
EOF
}

connect_status_api() {
  local policy_arn report_url key_file
  policy_arn="$(status_output ReportPolicyArn)"
  [[ -n "$policy_arn" ]] || return 0   # Status API not deployed yet; step 8 will connect later
  report_url="$(status_output ReportUrl)"
  aws iam attach-user-policy --user-name "$IAM_USER" --policy-arn "$policy_arn"
  key_file="$(key_file_for "$HOSP")"
  if [[ -f "$key_file" ]] && ! grep -q '^STATUS_URL=' "$key_file"; then
    echo "STATUS_URL=$report_url" >> "$key_file"
  fi
  log "Connected to the Status API"
}

main() {
  create_user
  attach_read_policy
  issue_keys
  connect_status_api
  log "Hospital $HOSP onboarded. New IAM permissions can take ~10-30 seconds to apply."
}

main "$@"
