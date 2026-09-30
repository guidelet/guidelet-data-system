#!/usr/bin/env bash
# Dump DB nghiệp vụ (warehouse + nhãn) và DB của Metabase.
# Cron gọi hằng ngày; deploy.sh gọi trước mỗi migration.
set -euo pipefail
umask 027   # file dump mới: chủ sở hữu đọc/ghi, nhóm guidelet chỉ đọc, người ngoài không đọc được

APP_DIR=/srv/guidelet/app
BACKUP_DIR=/srv/guidelet/backups
KEEP_DAYS=14
cd "$APP_DIR"

env_get() { sed -n "s/^$1=//p" "$2" 2>/dev/null | tail -n1; }

# Compose luôn đọc dòng image của app; exec vào db không cần tag thật
: "${IMAGE_TAG:=$(env_get IMAGE_TAG .env)}"
export IMAGE_TAG="${IMAGE_TAG:-none}"
COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.prod.yml)

PGUSER=$(env_get POSTGRES_USER app.env)
TS=$(date +%F_%H%M%S)

for DB in "$(env_get POSTGRES_DB app.env)" "$(env_get MB_DB_DBNAME app.env)"; do
  OUT="$BACKUP_DIR/${DB}_${TS}.dump"
  # Ghi ra .tmp rồi mới đổi tên: file .dump nào tồn tại cũng là file hoàn chỉnh
  "${COMPOSE[@]}" exec -T db pg_dump -U "$PGUSER" -Fc "$DB" > "$OUT.tmp"
  mv "$OUT.tmp" "$OUT"
  echo "$(date '+%F %T') OK $OUT"
done

find "$BACKUP_DIR" -name '*.dump' -mtime +"$KEEP_DAYS" -delete
find "$BACKUP_DIR" -name '*.dump.tmp' -mmin +60 -delete