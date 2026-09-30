#!/usr/bin/env bash
# Đẩy backup Postgres, Lake và Staging ra ngoài VPS bằng rclone.
set -euo pipefail

REMOTE="${REMOTE:-gdrive:guidelet}"

# Backup DB: copy (không sync) để VPS bị xóa dữ liệu cũng không kéo theo bản ngoài
rclone copy /srv/guidelet/backups "$REMOTE/db" --include '*.dump'
rclone delete "$REMOTE/db" --min-age 60d

# Lake: manifest và file nhỏ. Bỏ tarball CodeNet (8,3 GB) — tải lại được từ IBM
rclone copy /srv/guidelet/lake "$REMOTE/lake" --exclude '*.tar.gz'

# Parquet staging: rclone bỏ qua file không đổi
rclone copy /srv/guidelet/staging/codenet "$REMOTE/staging/codenet"

echo "$(date '+%F %T') offsite OK"