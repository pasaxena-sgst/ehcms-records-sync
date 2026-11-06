#!/usr/bin/env bash
# Step 4: upload a hospital's generated files to its prefix (stands in for the Export Service).
# Order matters: documents first, then index, then manifest, so a client never sees a
# manifest that lists files which are not there yet.
#
# Usage: ./04_upload_samples.sh HOSP001
set -euo pipefail
source "$(dirname "$0")/common.sh"

HOSP="${1:-}"
validate_hosp_id "$HOSP"
SRC="$OUT_DIR/$HOSP"
DEST="s3://${BUCKET}/$(hospital_prefix "$HOSP")"

[[ -d "$SRC/records" ]] || die "No generated files in $SRC. Run: python3 03_generate_samples.py $HOSP"

upload_folder() {
  local folder="$1"
  log "Uploading $folder/ -> ${DEST}${folder}/"
  aws s3 sync "$SRC/$folder" "${DEST}${folder}/" --only-show-errors
}

main() {
  upload_folder records
  upload_folder _index
  upload_folder _manifest
  log "Upload complete. Objects now under ${DEST}:"
  aws s3 ls "$DEST" --recursive --summarize | tail -2
}

main "$@"
