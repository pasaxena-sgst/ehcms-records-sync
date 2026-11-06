#!/usr/bin/env bash
# Step 7: deploy the Status API, run-history store, HSPL dashboard and daily email alerts.
# Covers FR-MON-01..06. Safe to re-run: it updates the existing stack.
#
# Usage: ./07_deploy_status.sh you@healthsmarttech.in
#        (asks for a dashboard password the first time)
set -euo pipefail
source "$(dirname "$0")/common.sh"

ALERT_EMAIL="${1:-}"

ensure_artifact_bucket() {
  if aws s3api head-bucket --bucket "$ARTIFACT_BUCKET" >/dev/null 2>&1; then return; fi
  log "Creating code bucket $ARTIFACT_BUCKET"
  aws s3api create-bucket --bucket "$ARTIFACT_BUCKET" --region "$AWS_REGION" \
    --create-bucket-configuration LocationConstraint="$AWS_REGION" >/dev/null
  aws s3api put-public-access-block --bucket "$ARTIFACT_BUCKET" --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
}

stack_exists() {
  # A stack left in REVIEW_IN_PROGRESS by a failed first attempt counts as not existing.
  local status
  status=$(aws cloudformation describe-stacks --stack-name "$STATUS_STACK" \
    --query 'Stacks[0].StackStatus' --output text 2>/dev/null) || return 1
  [[ "$status" != "REVIEW_IN_PROGRESS" ]]
}

collect_parameters() {
  PARAMS=("DistributionBucket=$BUCKET" "PrefixRoot=$PREFIX_ROOT" "UserPrefix=$USER_PREFIX")
  if stack_exists && [[ -z "$ALERT_EMAIL" ]]; then
    return  # update: keep the existing email and password
  fi
  [[ -n "$ALERT_EMAIL" ]] || die "Give the alert email: ./07_deploy_status.sh you@healthsmarttech.in"
  local pw1 pw2
  read -r -s -p "Choose a dashboard password (12+ characters): " pw1; echo
  read -r -s -p "Type it again: " pw2; echo
  [[ "$pw1" == "$pw2" ]] || die "Passwords do not match"
  [[ ${#pw1} -ge 12 ]] || die "Password must be at least 12 characters"
  PARAMS+=("AlertEmail=$ALERT_EMAIL" "DashboardPassword=$pw1")
}

deploy() {
  local dir; dir="$(cd "$(dirname "$0")" && pwd)"
  log "Packaging Lambda code"
  aws cloudformation package --template-file "$dir/status_template.yaml" \
    --s3-bucket "$ARTIFACT_BUCKET" --output-template-file "$dir/.status_packaged.yaml" >/dev/null
  log "Deploying stack $STATUS_STACK (2-4 minutes on first run)"
  aws cloudformation deploy --template-file "$dir/.status_packaged.yaml" \
    --stack-name "$STATUS_STACK" --capabilities CAPABILITY_IAM CAPABILITY_AUTO_EXPAND \
    --parameter-overrides "${PARAMS[@]}" --no-fail-on-empty-changeset
}

main() {
  ensure_artifact_bucket
  collect_parameters
  deploy
  echo
  log "Status API ready."
  echo "  Dashboard : $(status_output DashboardUrl)   (user: hspl)"
  echo "  Report URL: $(status_output ReportUrl)"
  echo
  echo "Next: confirm the 'AWS Notification - Subscription Confirmation' email,"
  echo "      then run ./08_connect_hospitals.sh"
}

main "$@"
