#!/bin/sh
# 在 QNAP TS-131P（ARMv7、免 /dev/net/tun）啟動 Tailscale Userspace 與永久免費 HTTPS Funnel
set -e

APP_DIR="${APP_DIR:-/share/CACHEDEV1_DATA/Container/nas-photo-line-hub}"
TS_DIR="$APP_DIR/tailscale"
DOCKER="${DOCKER:-/share/CACHEDEV1_DATA/.qpkg/container-station/bin/docker}"
IMAGE="${IMAGE:-arm32v7/python:3.12-slim}"
HOSTNAME="${TS_HOSTNAME:-photo}"
PORT="${PORT:-8095}"

mkdir -p "$TS_DIR/bin" "$TS_DIR/state"

if [ ! -x "$TS_DIR/bin/tailscaled" ]; then
    echo "⬇️ 正在下載官方 Tailscale (linux-arm)..."
    TAR_NAME="$(curl -fsSL https://pkgs.tailscale.com/stable/ | grep -oE 'tailscale_[0-9.]+_arm\.tgz' | head -n 1)"
    curl -fsSL "https://pkgs.tailscale.com/stable/$TAR_NAME" -o "$TS_DIR/ts.tgz"
    tar -xzf "$TS_DIR/ts.tgz" -C "$TS_DIR"
    cp "$TS_DIR"/tailscale_*_arm/tailscale "$TS_DIR"/tailscale_*_arm/tailscaled "$TS_DIR/bin/"
    chmod +x "$TS_DIR/bin/tailscale" "$TS_DIR/bin/tailscaled"
    rm -rf "$TS_DIR/ts.tgz" "$TS_DIR"/tailscale_*_arm
fi

"$DOCKER" rm -f nas-photo-tailscale >/dev/null 2>&1 || true
"$DOCKER" run -d \
  --name nas-photo-tailscale \
  --restart unless-stopped \
  --network host \
  -v "$TS_DIR/bin:/usr/local/bin:ro" \
  -v "$TS_DIR/state:/var/lib/tailscale" \
  "$IMAGE" \
  /usr/local/bin/tailscaled --tun=userspace-networking --state=/var/lib/tailscale/tailscaled.state --socket=/var/lib/tailscale/tailscaled.sock

sleep 3
echo "✅ nas-photo-tailscale 已啟動。首次授權請執行："
echo "   $DOCKER exec nas-photo-tailscale tailscale --socket=/var/lib/tailscale/tailscaled.sock up --hostname=$HOSTNAME"
echo "   $DOCKER exec nas-photo-tailscale tailscale --socket=/var/lib/tailscale/tailscaled.sock funnel --bg $PORT"
