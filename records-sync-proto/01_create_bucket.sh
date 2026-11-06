#!/usr/bin/env bash
# Step 1: create the distribution bucket and apply its security baseline.
# Covers SR-01 (private bucket), SR-02 (TLS only), SR-03 (encryption at rest),
# FR-EXP-14 (automatic expiry of distribution copies).
# Safe to re-run: each step simply re-applies its setting.
set -euo pipefail
source "$(dirname "$0")/common.sh"

create_bucket() {
  if aws s3api head-bucket --bucket "$BUCKET" >/dev/null 2>&1; then
    log "Bucket $BUCKET already exists - keeping it"
  else
    log "Creating bucket $BUCKET in $AWS_REGION"
    aws s3api create-bucket --bucket "$BUCKET" --region "$AWS_REGION" \
      --create-bucket-configuration LocationConstraint="$AWS_REGION" >/dev/null
  fi
}

block_public_access() {
  log "Blocking all public access"
  aws s3api put-public-access-block --bucket "$BUCKET" \
    --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
}

enable_default_encryption() {
  log "Enabling default encryption (SSE-S3)"
  aws s3api put-bucket-encryption --bucket "$BUCKET" \
    --server-side-encryption-configuration \
    '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"},"BucketKeyEnabled":true}]}'
}

enforce_tls() {
  log "Denying any request not made over TLS"
  local policy
  policy=$(cat <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "DenyNonTLS",
      "Effect": "Deny",
      "Principal": "*",
      "Action": "s3:*",
      "Resource": ["arn:aws:s3:::${BUCKET}", "arn:aws:s3:::${BUCKET}/*"],
      "Condition": { "Bool": { "aws:SecureTransport": "false" } }
    }
  ]
}
EOF
)
  aws s3api put-bucket-policy --bucket "$BUCKET" --policy "$policy"
}

set_lifecycle() {
  log "Setting lifecycle: expire hospital files after ${RETENTION_DAYS} days"
  local rules
  rules=$(cat <<EOF
{
  "Rules": [
    {
      "ID": "expire-distribution-copies",
      "Status": "Enabled",
      "Filter": { "Prefix": "${PREFIX_ROOT}/" },
      "Expiration": { "Days": ${RETENTION_DAYS} },
      "AbortIncompleteMultipartUpload": { "DaysAfterInitiation": 7 }
    }
  ]
}
EOF
)
  aws s3api put-bucket-lifecycle-configuration --bucket "$BUCKET" --lifecycle-configuration "$rules"
}

tag_bucket() {
  aws s3api put-bucket-tagging --bucket "$BUCKET" \
    --tagging "TagSet=[{Key=project,Value=${PROJECT_TAG}}]"
}

main() {
  create_bucket
  block_public_access
  enable_default_encryption
  enforce_tls
  set_lifecycle
  tag_bucket
  log "Distribution bucket ready: s3://${BUCKET}"
}

main "$@"
