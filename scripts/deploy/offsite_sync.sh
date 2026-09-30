#!/usr/bin/env bash
# Đẩy backup Postgres, Lake và Staging ra ngoài VPS bằng rclone (remote gdrive, scope drive.file).
# Dùng client ID mặc định của rclone: quota dùng chung nên đôi khi bị 403 rateLimitExceeded.
# Cờ thử lại giúp phần lớn trường hợp tự qua; phần còn sót được chép ở lần chạy sau
# vì rclone copy bỏ qua file đã có và không đổi.
set -euo pipefail

REMOTE="${REMOTE:-gdrive:guidelet}"
RETRY=(--retries 10 --low-level-retries 20 --retries-sleep 30s)

# Backup DB: copy (không sync) để VPS bị xóa dữ liệu cũng không kéo theo bản ngoài
rclone copy /srv/guidelet/backups "$REMOTE/db" --include '*.dump' "${RETRY[@]}"
rclone delete "$REMOTE/db" --min-age 60d "${RETRY[@]}"

# Lake: gồm cả tarball CodeNet. URL tải của IBM đã đổi một lần; bản trên Drive là nguồn dự phòng.
rclone copy /srv/guidelet/lake "$REMOTE/lake" --exclude '.venv/**' "${RETRY[@]}"

# Parquet staging (thư mục có thể chưa tồn tại trước khi nạp CodeNet)
if [[ -d /srv/guidelet/staging/codenet ]]; then
  rclone copy /srv/guidelet/staging/codenet "$REMOTE/staging/codenet" "${RETRY[@]}"
fi

echo "$(date '+%F %T') offsite OK"