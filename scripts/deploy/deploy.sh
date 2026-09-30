#!/usr/bin/env bash
# Chạy trên VPS. CD gọi:        TAG=<commit-sha> bash /srv/guidelet/scripts/deploy.sh
# Quay lại bản cũ bằng tay:     TAG=<sha-cũ>     bash /srv/guidelet/scripts/deploy.sh
#
# Hai file trong APP_DIR:
#   app.env  — secret và cấu hình, CD ghi từ GitHub Secrets (qua app.env.new). Quyền 640, nhóm guidelet
#   .env     — chỉ một dòng IMAGE_TAG, chỉ script này ghi, sau khi healthz xanh
set -euo pipefail

: "${TAG:?Thiếu TAG}"
APP_DIR=/srv/guidelet/app
SCRIPTS_DIR=/srv/guidelet/scripts
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:5000/healthz}"   # đổi nếu đổi cổng ở docker-compose.prod.yml
KEEP_IMAGES=5
cd "$APP_DIR"
COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.prod.yml)

# 0. Nhận app.env mới từ CD (nếu có).
#    640 + nhóm guidelet: ai trong nhóm chạy deploy thì cron backup của người kia vẫn đọc được (#13).
if [[ -f app.env.new ]]; then
  mv -f app.env.new app.env
fi
[[ -f app.env ]] || { echo "Thiếu app.env"; exit 1; }
chgrp guidelet app.env
chmod 640 app.env

PREV_TAG=$(sed -n 's/^IMAGE_TAG=//p' .env 2>/dev/null | tail -n1 || true)
echo "Deploy $TAG (bản đang chạy: ${PREV_TAG:-chưa có})"

# Mọi lệnh compose trong script dùng tag mới qua biến shell (ưu tiên hơn .env).
# .env chỉ được ghi SAU KHI healthz xanh, nên lỗi ở bất kỳ bước nào cũng không làm .env trỏ sai.
export IMAGE_TAG="$TAG"

# 1. Bảo đảm db đang chạy (lần deploy đầu db chưa có), rồi backup trước mọi migration
"${COMPOSE[@]}" up -d --wait db
bash "$SCRIPTS_DIR/backup_db.sh"

# 2. Kéo image mới. Lỗi (PAT hết hạn, mạng) thì dừng, app cũ vẫn chạy
"${COMPOSE[@]}" pull app

# 3. Migration trong container dùng một lần, TRƯỚC khi thay app.
#    Postgres chạy DDL trong transaction nên migration lỗi được rollback.
if ! "${COMPOSE[@]}" run --rm app flask db upgrade; then
  echo "Migration lỗi — app cũ vẫn chạy, không đổi gì"
  exit 1
fi

# 4. Thay app bằng bản mới
"${COMPOSE[@]}" up -d app metabase

# 5. Kiểm sức khỏe
for _ in $(seq 1 20); do
  if curl -fsS "$HEALTH_URL" > /dev/null; then
    # Ghi lại cả file .env (một dòng) rồi đổi tên: không có trường hợp dính dòng hay file dở
    printf 'IMAGE_TAG=%s\n' "$TAG" > .env.tmp
    mv -f .env.tmp .env
    echo "Deploy thành công: $TAG"

    # Giữ KEEP_IMAGES image gần nhất của app để rollback được; xóa phần còn lại.
    # Chỉ đụng image của repo này. `image prune` chỉ xóa image dangling (kể cả của dịch vụ khác — vô hại).
    IMAGE_REPO=$("${COMPOSE[@]}" config --images | grep '/guidelet-data-system:' | sed 's/:[^:]*$//')
    docker image ls "$IMAGE_REPO" --format '{{.Tag}}' \
      | tail -n +"$((KEEP_IMAGES + 1))" \
      | xargs -r -I{} docker image rm "$IMAGE_REPO:{}" || true
    docker image prune -f
    exit 0
  fi
  sleep 3
done

# 6. Healthz không lên: quay về image cũ (schema KHÔNG tự quay lại, xem dưới)
echo "Healthcheck lỗi"
if [[ -n "$PREV_TAG" ]]; then
  echo "Quay về $PREV_TAG"
  IMAGE_TAG="$PREV_TAG" "${COMPOSE[@]}" up -d app
else
  echo "Lần deploy đầu, không có bản cũ để quay về"
fi
exit 1