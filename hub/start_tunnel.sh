#!/bin/sh
# 選配：Cloudflare Tunnel（免開路由器 Port、自動 HTTPS，支援 Quick Tunnel 或永久 Token）
# 用法 1（快速測試，免帳號）：sh start_tunnel.sh
# 用法 2（永久自訂網域）：   sh start_tunnel.sh <CLOUDFLARE_TUNNEL_TOKEN>
set -e

APP_DIR="${APP_DIR:-/share/CACHEDEV1_DATA/Container/nas-photo-line-hub}"
DOCKER="${DOCKER:-/share/CACHEDEV1_DATA/.qpkg/container-station/bin/docker}"
IMAGE="${IMAGE:-arm32v7/python:3.12-slim}"
PORT="${PORT:-8095}"
BIN="$APP_DIR/cloudflared"

if [ ! -x "$BIN" ]; then
    echo "⬇️ 正在下載 cloudflared (linux-arm)..."
    curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm -o "$BIN"
    chmod +x "$BIN"
fi

"$DOCKER" rm -f nas-photo-tunnel >/dev/null 2>&1 || true
if [ -n "$1" ]; then
    "$DOCKER" run -d --name nas-photo-tunnel --restart unless-stopped --network host \
      -v "$BIN:/usr/local/bin/cloudflared:ro" "$IMAGE" \
      /usr/local/bin/cloudflared tunnel --no-autoupdate run --token "$1"
    echo "✅ 永久 Cloudflare Tunnel 已啟動！"
else
    "$DOCKER" run -d --name nas-photo-tunnel --restart unless-stopped --network host \
      -v "$BIN:/usr/local/bin/cloudflared:ro" "$IMAGE" \
      /usr/local/bin/cloudflared tunnel --no-autoupdate --url "http://127.0.0.1:${PORT}"
    sleep 6
    echo "🔗 Quick Tunnel 臨時 HTTPS 網址："
    "$DOCKER" logs nas-photo-tunnel 2>&1 | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | head -n 1 || true
fi
