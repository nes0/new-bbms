#!/bin/bash
# Nightly, on the live legacy server: dump the database for the shadow site (spec 08 §8.3, layer 3).
#
# Dumps the legacy database as `mysqldump --xml` (one consistent moment, without locking the live site), compresses
# it, encrypts it to the shadow site's certificate (only the shadow site's private key can read it), and uploads it to
# a private Spaces bucket. Nothing is kept on this server. Leaves out the tables the import never reads, including
# password reset tokens.
#
# Set up (docs/deployment.md, "The shadow site"): everything lives in /etc/bbms-shadow, readable only by root:
#   my.cnf            [client] user=shadow_dump, password=…  (a MySQL user with SELECT only)
#   cert.pem          the shadow site's certificate (public)
#   upload.env        SPACES_KEY, SPACES_SECRET, SPACES_BUCKET, SPACES_REGION
#   upload_to_spaces.py, and this script
# Run from /etc/cron.d/bbms-shadow at 06:30 UTC, after the legacy nightly jobs (01:00-06:00 UTC).
#
#   dump_legacy.sh                  # dump, encrypt, upload (the nightly run)
#   dump_legacy.sh --output FILE    # dump and encrypt to FILE instead of uploading (for testing)
set -euo pipefail
CONF=${BBMS_SHADOW_CONF:-/etc/bbms-shadow}
DB=${BBMS_SHADOW_DB:-bbms}
OUTPUT=""
[ "${1:-}" = --output ] && OUTPUT=${2:?--output needs a file}
umask 077
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
NAME="bbms-$(date -u +%Y%m%dT%H%M%SZ).xml.gz.p7m"

echo "$(date -u +%FT%TZ) dumping $DB"
mysqldump --defaults-extra-file="$CONF/my.cnf" --xml --single-transaction --order-by-primary --no-tablespaces --skip-triggers \
  --ignore-table="$DB.password_reminders" --ignore-table="$DB.failed_jobs" --ignore-table="$DB.settings" \
  --ignore-table="$DB.migrations" --ignore-table="$DB.detected_devices" --ignore-table="$DB.storage_boxes" \
  "$DB" | gzip -9 > "$WORK/dump.xml.gz"
openssl smime -encrypt -binary -aes256 -outform DER -in "$WORK/dump.xml.gz" -out "$WORK/$NAME" "$CONF/cert.pem"
if [ -n "$OUTPUT" ]; then
  cp "$WORK/$NAME" "$OUTPUT"
else
  python3 "$CONF/upload_to_spaces.py" "$CONF/upload.env" "$WORK/$NAME" "dumps/$NAME"
fi
echo "$(date -u +%FT%TZ) done: $(stat -c %s "$WORK/$NAME") bytes"
