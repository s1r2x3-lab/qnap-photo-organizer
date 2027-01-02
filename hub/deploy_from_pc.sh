#!/bin/sh
# 跨電腦一鍵部署至 QNAP NAS（macOS / Linux 版）
# 用法：sh hub/deploy_from_pc.sh admin@192.168.1.100
set -e

TARGET="${1:?用法：sh hub/deploy_from_pc.sh admin@<NAS_IP>}"
SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
REPO_ROOT="$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)"
REMOTE_APP_DIR="${REMOTE_APP_DIR:-/share/CACHEDEV1_DATA/Container/nas-photo-line-hub}"
REMOTE_ORG_DIR="${REMOTE_ORG_DIR:-/share/CACHEDEV1_DATA/PhotoOrganizer}"

echo "🚀 正在部署至 $TARGET ..."
ssh "$TARGET" "mkdir -p '$REMOTE_APP_DIR/app/assets' '$REMOTE_APP_DIR/data' '$REMOTE_ORG_DIR'"

scp "$REPO_ROOT/photo_organizer.py" "$REPO_ROOT/organize_photos.sh" "${TARGET}:${REMOTE_ORG_DIR}/"
scp "$REPO_ROOT/hub/"*.py "${TARGET}:${REMOTE_APP_DIR}/app/"
if [ -f "$REPO_ROOT/hub/assets/rich_menu_ios.jpg" ]; then
    scp "$REPO_ROOT/hub/assets/rich_menu_ios.jpg" "${TARGET}:${REMOTE_APP_DIR}/app/assets/"
fi
scp "$REPO_ROOT/hub/start_hub.sh" "$REPO_ROOT/hub/start_tailscale.sh" "$REPO_ROOT/hub/start_tunnel.sh" "${TARGET}:${REMOTE_APP_DIR}/"

ssh "$TARGET" "chmod +x '$REMOTE_ORG_DIR/photo_organizer.py' '$REMOTE_ORG_DIR/organize_photos.sh' '$REMOTE_APP_DIR/start_hub.sh' '$REMOTE_APP_DIR/start_tailscale.sh' '$REMOTE_APP_DIR/start_tunnel.sh'; if [ -f '$REMOTE_APP_DIR/.env' ]; then sh '$REMOTE_APP_DIR/start_hub.sh'; else echo '⚠️ 尚未建立 $REMOTE_APP_DIR/.env，請依 hub/.env.example 建立後再執行 start_hub.sh'; fi"

echo "✅ 部署完成！"
