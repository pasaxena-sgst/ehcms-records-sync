#!/usr/bin/env bash
# Step 8: let every onboarded hospital's agent send reports to the Status API,
# and add the report URL to each hospital's key file.
# Safe to re-run. New hospitals added later by 02_add_hospital.sh are connected automatically.
set -euo pipefail
source "$(dirname "$0")/common.sh"

POLICY_ARN="$(status_output ReportPolicyArn)"
REPORT_URL="$(status_output ReportUrl)"
[[ -n "$POLICY_ARN" ]] || die "Status API not deployed yet. Run ./07_deploy_status.sh first."

connect() {
  local user="$1" hosp key_file
  hosp="$(echo "${user#"$USER_PREFIX"}" | tr '[:lower:]' '[:upper:]')"
  aws iam attach-user-policy --user-name "$user" --policy-arn "$POLICY_ARN"
  key_file="$(key_file_for "$hosp")"
  if [[ -f "$key_file" ]]; then
    grep -v '^STATUS_URL=' "$key_file" > "$key_file.tmp" || true
    echo "STATUS_URL=$REPORT_URL" >> "$key_file.tmp"
    mv "$key_file.tmp" "$key_file"; chmod 600 "$key_file"
  fi
  log "$hosp connected"
}

main() {
  local users
  users=$(aws iam list-users \
    --query "Users[?starts_with(UserName, '${USER_PREFIX}')].UserName" --output text)
  [[ -n "$users" ]] || die "No hospitals found. Run ./02_add_hospital.sh first."
  for user in $users; do connect "$user"; done
  echo
  echo "Report URL for agents: $REPORT_URL"
  echo "On an already activated machine, run:"
  echo "  eHCMSRecordsSync set-status-url $REPORT_URL"
}

main "$@"
