#!/usr/bin/env bash
# Remove the Status API stack (dashboard, run history, alerts) and its code bucket.
set -euo pipefail
source "$(dirname "$0")/common.sh"

if aws cloudformation describe-stacks --stack-name "$STATUS_STACK" >/dev/null 2>&1; then
  POLICY_ARN="$(status_output ReportPolicyArn)"
  for user in $(aws iam list-entities-for-policy --policy-arn "$POLICY_ARN" \
                  --query 'PolicyUsers[].UserName' --output text 2>/dev/null); do
    aws iam detach-user-policy --user-name "$user" --policy-arn "$POLICY_ARN"
  done
  log "Deleting stack $STATUS_STACK"
  aws cloudformation delete-stack --stack-name "$STATUS_STACK"
  aws cloudformation wait stack-delete-complete --stack-name "$STATUS_STACK"
fi
if aws s3api head-bucket --bucket "$ARTIFACT_BUCKET" >/dev/null 2>&1; then
  aws s3 rm "s3://$ARTIFACT_BUCKET" --recursive --only-show-errors
  aws s3api delete-bucket --bucket "$ARTIFACT_BUCKET"
fi
log "Status API removed"
