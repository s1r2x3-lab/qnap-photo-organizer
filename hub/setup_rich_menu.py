#!/usr/bin/env python3
"""一鍵部署 iPhone 風格 2500x1686 LINE Rich Menu（底部固定控制面板）工具（純標準函式庫）。"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


def load_dotenv(env_path: Path) -> dict[str, str]:
    vals: dict[str, str] = {}
    if not env_path.is_file():
        return vals
    for raw in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


def build_rich_menu_spec(public_base_url: str, access_token: str) -> dict[str, Any]:
    """回傳與 hub/assets/rich_menu_ios.jpg (2500x1686) 像素完全對齊的 6 格 Rich Menu 設定。"""
    base = public_base_url.strip().rstrip("/")
    app_uri = f"{base}/?token={urllib.parse.quote(access_token.strip())}" if access_token.strip() else f"{base}/"
    return {
        "size": {"width": 2500, "height": 1686},
        "selected": True,
        "name": "qnap-nas-ios-bento-v1",
        "chatBarText": "📸 NAS 相簿控制台",
        "areas": [
            # Row 1
            {
                "bounds": {"x": 0, "y": 0, "width": 833, "height": 843},
                "action": {"type": "postback", "label": "隨機回憶", "data": "action=carousel_random"},
            },
            {
                "bounds": {"x": 833, "y": 0, "width": 834, "height": 843},
                "action": {"type": "postback", "label": "那年今日", "data": "action=onthisday"},
            },
            {
                "bounds": {"x": 1667, "y": 0, "width": 833, "height": 843},
                "action": {"type": "postback", "label": "時間軸年份", "data": "action=years"},
            },
            # Row 2
            {
                "bounds": {"x": 0, "y": 843, "width": 833, "height": 843},
                "action": {"type": "postback", "label": "我的收藏", "data": "action=favorites"},
            },
            {
                "bounds": {"x": 833, "y": 843, "width": 834, "height": 843},
                "action": {"type": "postback", "label": "備份與狀態", "data": "action=backup_panel"},
            },
            {
                "bounds": {"x": 1667, "y": 843, "width": 833, "height": 843},
                "action": {"type": "uri", "label": "開啟相簿 App", "uri": app_uri},
            },
        ],
    }


def _api(url: str, token: str, method: str = "GET", body: bytes | None = None, ctype: str = "application/json") -> Any:
    headers = {"Authorization": f"Bearer {token}"}
    if body is not None:
        headers["Content-Type"] = ctype
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8", errors="ignore").strip()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        err = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"LINE API {method} {url} -> HTTP {exc.code}: {err}") from exc


def deploy_rich_menu(token: str, public_base_url: str, access_token: str, image_path: Path) -> str:
    if not token:
        raise ValueError("缺少 LINE_CHANNEL_ACCESS_TOKEN")
    if not public_base_url.startswith("https://"):
        raise ValueError("PUBLIC_BASE_URL 必須為 https:// 網址")
    if not image_path.is_file():
        raise FileNotFoundError(f"找不到 Rich Menu 圖片：{image_path}")

    # 1. Create new Rich Menu
    spec = build_rich_menu_spec(public_base_url, access_token)
    created = _api(
        "https://api.line.me/v2/bot/richmenu",
        token,
        method="POST",
        body=json.dumps(spec, ensure_ascii=False).encode("utf-8"),
    )
    menu_id = created["richMenuId"]

    # 2. Upload Retina JPEG/PNG artwork
    img_bytes = image_path.read_bytes()
    ctype = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"
    _api(
        f"https://api-data.line.me/v2/bot/richmenu/{menu_id}/content",
        token,
        method="POST",
        body=img_bytes,
        ctype=ctype,
    )

    # 3. Set as default Rich Menu for all users
    _api(f"https://api.line.me/v2/bot/user/all/richmenu/{menu_id}", token, method="POST", body=b"")

    # 4. Clean up older menus with same prefix
    existing = _api("https://api.line.me/v2/bot/richmenu/list", token, method="GET").get("richmenus", [])
    for rm in existing:
        old_id = rm.get("richMenuId", "")
        if old_id and old_id != menu_id and str(rm.get("name", "")).startswith("qnap-nas-ios"):
            try:
                _api(f"https://api.line.me/v2/bot/richmenu/{old_id}", token, method="DELETE")
            except Exception:
                pass
    return menu_id


def main() -> None:
    script_dir = Path(__file__).resolve().parent
    env_file = Path(os.environ.get("ENV_FILE", str(script_dir.parent / ".env")))
    cfg = load_dotenv(env_file)
    token = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN") or cfg.get("LINE_CHANNEL_ACCESS_TOKEN", "")
    public_url = os.environ.get("PUBLIC_BASE_URL") or cfg.get("PUBLIC_BASE_URL", "")
    access_token = os.environ.get("ACCESS_TOKEN") or cfg.get("ACCESS_TOKEN", "")
    img_path = Path(os.environ.get("RICH_MENU_IMAGE", str(script_dir / "assets" / "rich_menu_ios.jpg")))

    menu_id = deploy_rich_menu(token, public_url, access_token, img_path)
    print(f"✅ iPhone 風格 Rich Menu 已上線並設為預設面板：{menu_id}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"❌ 部署 Rich Menu 失敗：{exc}", file=sys.stderr)
        sys.exit(1)
