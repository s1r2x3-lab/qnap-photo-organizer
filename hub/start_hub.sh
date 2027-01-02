#!/bin/sh
# 在 QNAP TS-131P（Container Station）啟動或重啟 nas-photo-line-hub 容器
set -e

APP_DIR="${APP_DIR:-/share/CACHEDEV1_DATA/Container/nas-photo-line-hub}"
DOCKER="${DOCKER:-/share/CACHEDEV1_DATA/.qpkg/container-station/bin/docker}"
IMAGE="${IMAGE:-arm32v7/python:3.12-slim}"
PORT="${PORT:-8095}"

if [ ! -f "$APP_DIR/.env" ]; then
    echo "❌ 找不到 $APP_DIR/.env，請先複製 hub/.env.example 並設定 ACCESS_TOKEN / SIGNING_SECRET。"
    exit 1
fi

"$DOCKER" rm -f nas-photo-line-hub >/dev/null 2>&1 || true
"$DOCKER" run -d \
  --name nas-photo-line-hub \
  --restart unless-stopped \
  --env-file "$APP_DIR/.env" \
  -e PYTHONUNBUFFERED=1 \
  -e PYTHONIOENCODING=utf-8 \
  -e LANG=C.UTF-8 \
  -e LC_ALL=C.UTF-8 \
  -p "${PORT}:${PORT}" \
  -v "$APP_DIR/app:/app/src:ro" \
  -v "$APP_DIR/data:/app/data" \
  -v /share/CACHEDEV1_DATA:/share/CACHEDEV1_DATA \
  "$IMAGE" \
  python3 -u /app/src/server.py

echo "✅ nas-photo-line-hub 已啟動（Port ${PORT}，重開機自動恢復）"
