#!/usr/bin/env python3
"""LINE Messaging API Apple iOS 風格互動模組（含家人授權審核機制、角色權限分級、5 張滑動輪播、時間軸年份卡與空間儀表板）。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from backup_engine import BackupEngine
from db import HubDB

# Apple iOS Dark Mode Design Tokens
IOS_BG = "#1C1C1E"
IOS_ELEVATED = "#2C2C2E"
IOS_CTA_BG = "#112442"
IOS_SEP = "#38383A"
IOS_TEXT = "#FFFFFF"
IOS_TEXT_SUB = "#AEAEB2"
IOS_TEXT_MUTE = "#8E8E93"
IOS_BLUE = "#0A84FF"
IOS_INDIGO = "#5E5CE6"
IOS_PINK = "#FF375F"
IOS_GREEN = "#30D158"
IOS_ORANGE = "#FF9F0A"
IOS_RED = "#FF453A"
IOS_DARK_RED = "#5A1F24"

ROLE_LABELS = {
    "admin": "👑 管理者",
    "editor": "⭐ 家人（完整權限）",
    "viewer": "👀 家人（瀏覽＋備份）",
}

STATUS_LABELS = {
    "approved": "✅ 已授權",
    "pending": "⏳ 待審核",
    "revoked": "🚫 已停權",
}


def fmt_size(b: int | float) -> str:
    val = float(b)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024:
            return f"{val:.1f} {u}"
        val /= 1024
    return f"{val:.1f} PB"


def fmt_human_ym(ym: str, yr: str) -> str:
    if ym and len(ym) == 7 and ym[4] == "-":
        y, m = ym.split("-")
        return f"{y} 年 {int(m)} 月"
    if yr and yr.isdigit():
        return f"{yr} 年"
    return "珍貴回憶"


def years_ago_tag(yr: str) -> str:
    if yr and yr.isdigit():
        diff = datetime.now().year - int(yr)
        if diff > 0:
            return f"{diff} 年前"
        if diff == 0:
            return "今年"
    return ""


def quick_reply_items(is_admin: bool = False) -> dict[str, Any]:
    """精簡 iOS 底部膠囊快捷列（管理者專屬多出「家人管理」按鈕）。"""
    items: list[dict[str, Any]] = [
        {"type": "action", "action": {"type": "postback", "label": "✨ 換 5 張回憶", "data": "action=carousel_random"}},
        {"type": "action", "action": {"type": "postback", "label": "📆 那年今日", "data": "action=onthisday"}},
        {"type": "action", "action": {"type": "postback", "label": "📅 選年份", "data": "action=years"}},
        {"type": "action", "action": {"type": "postback", "label": "❤️ 我的收藏", "data": "action=favorites"}},
        {"type": "action", "action": {"type": "postback", "label": "📊 空間與備份", "data": "action=backup_panel"}},
    ]
    if is_admin:
        items.append({"type": "action", "action": {"type": "postback", "label": "👥 家人管理", "data": "action=admin_users"}})
    return {"items": items}


class LineBot:
    def __init__(
        self,
        db: HubDB,
        backup_engine: BackupEngine,
        photo_root: Path,
        channel_secret: str,
        channel_access_token: str,
        allowed_user_ids: set[str],
        notify_user_id: str,
        public_base_url: str,
        access_token: str,
        sign_url_fn: Callable[[int, str], str],
        trash_fn: Callable[[int], tuple[bool, str]],
        restore_fn: Callable[[int], tuple[bool, str]],
        magic_link_fn: Callable[[str, str], str] | None = None,
    ):
        self.db = db
        self.backup = backup_engine
        self.photo_root = photo_root
        self.channel_secret = channel_secret.strip()
        self.channel_access_token = channel_access_token.strip()
        self.allowed_user_ids = {u.strip() for u in allowed_user_ids if u.strip()}
        self.notify_user_id = notify_user_id.strip()
        self.admin_user_ids = set(self.allowed_user_ids)
        if self.notify_user_id:
            self.admin_user_ids.add(self.notify_user_id)
        self.public_base_url = public_base_url.strip().rstrip("/")
        self.access_token = access_token.strip()
        self.sign_url_fn = sign_url_fn
        self.trash_fn = trash_fn
        self.restore_fn = restore_fn
        self.magic_link_fn = magic_link_fn

        if self.admin_user_ids:
            self.db.ensure_line_admins(self.admin_user_ids)

    @property
    def is_configured(self) -> bool:
        return bool(self.channel_secret and self.channel_access_token)

    def verify_signature(self, body: bytes, signature: str) -> bool:
        if not self.channel_secret or not signature:
            return False
        digest = hmac.new(self.channel_secret.encode("utf-8"), body, hashlib.sha256).digest()
        expected = base64.b64encode(digest).decode("ascii")
        return hmac.compare_digest(expected, signature.strip())

    def _api_post(self, url: str, payload: dict[str, Any]) -> tuple[bool, str]:
        if not self.channel_access_token:
            return False, "LINE_CHANNEL_ACCESS_TOKEN 未設定"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.channel_access_token}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return True, resp.read().decode("utf-8", errors="ignore")
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")
            print(f"[LineBot] HTTP {exc.code}: {err_body}", flush=True)
            return False, f"HTTP {exc.code}: {err_body}"
        except Exception as exc:
            print(f"[LineBot] API error: {exc}", flush=True)
            return False, str(exc)

    def _fetch_profile(self, user_id: str) -> tuple[str, str]:
        """從 LINE Messaging API 讀取成員顯示名稱與大頭貼（讓管理者審核時一眼認出家人）。"""
        if not self.channel_access_token or not user_id:
            return "", ""
        url = f"https://api.line.me/v2/bot/profile/{urllib.parse.quote(user_id)}"
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {self.channel_access_token}"})
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                return str(data.get("displayName") or ""), str(data.get("pictureUrl") or "")
        except Exception:
            return "", ""

    def reply(self, reply_token: str, messages: list[dict[str, Any]], *, is_admin: bool = False, attach_qr: bool = True) -> None:
        if not messages:
            return
        if attach_qr and "quickReply" not in messages[-1]:
            messages[-1]["quickReply"] = quick_reply_items(is_admin=is_admin)
        self._api_post(
            "https://api.line.me/v2/bot/message/reply",
            {"replyToken": reply_token, "messages": messages[:5]},
        )

    def push(self, user_id: str, messages: list[dict[str, Any]]) -> tuple[bool, str]:
        target = user_id or self.notify_user_id or self.db.get_kv("last_line_user_id")
        if not target:
            return False, "尚未記錄 LINE userId"
        return self._api_post(
            "https://api.line.me/v2/bot/message/push",
            {"to": target, "messages": messages[:5]},
        )

    def _push_to_admins(self, messages: list[dict[str, Any]]) -> None:
        targets = set(self.admin_user_ids)
        if not targets and self.notify_user_id:
            targets.add(self.notify_user_id)
        for uid in targets:
            self.push(uid, messages)

    def _download_line_media(self, message_id: str, default_ext: str) -> Path:
        url = f"https://api-data.line.me/v2/bot/message/{message_id}/content"
        req = urllib.request.Request(
            url,
            headers={"Authorization": f"Bearer {self.channel_access_token}"},
        )
        upload_dir = self.backup.inbox_dir / "line_uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        with urllib.request.urlopen(req, timeout=60) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            ext = default_ext
            if "png" in ctype:
                ext = ".png"
            elif "jpeg" in ctype or "jpg" in ctype:
                ext = ".jpg"
            elif "mp4" in ctype:
                ext = ".mp4"
            elif "quicktime" in ctype:
                ext = ".mov"
            tmp_path = upload_dir / f"LINE_{stamp}_{message_id[-6:]}{ext}"
            with tmp_path.open("wb") as out:
                shutil.copyfileobj(resp, out, length=65536)
        return tmp_path

    def _web_url(self, query: str = "", *, role: str = "admin", uid: str = "web_admin") -> str:
        base = self.public_base_url or os.environ.get("LAN_BASE_URL", "http://localhost:8095").rstrip("/")
        if self.magic_link_fn:
            ml = self.magic_link_fn(role, uid)
            auth_q = f"ml={urllib.parse.quote(ml)}"
        else:
            auth_q = f"token={urllib.parse.quote(self.access_token)}"
        return f"{base}/?{auth_q}" + (f"&{query}" if query else "")

    # ------------------------------------------------------------------
    # 家人授權檢查與審核工作流
    # ------------------------------------------------------------------

    def _resolve_user(self, user_id: str) -> dict[str, Any]:
        """解析目前 LINE 成員的授權狀態與角色；首次出現自動建立紀錄。"""
        is_cfg_admin = user_id in self.admin_user_ids
        rec = self.db.get_line_user(user_id)

        if is_cfg_admin:
            name = ""
            pic = ""
            if rec is None or not rec.get("display_name") or rec.get("display_name") == "管理員":
                name, pic = self._fetch_profile(user_id)
            rec = self.db.upsert_line_user_request(
                user_id,
                display_name=name or (rec["display_name"] if rec else "管理員"),
                picture_url=pic or (rec["picture_url"] if rec else ""),
                default_status="approved",
                default_role="admin",
            )
            if rec["role"] != "admin" or rec["status"] != "approved":
                self.db.ensure_line_admins({user_id})
                rec = self.db.get_line_user(user_id) or rec
            return rec

        # 若系統尚未設定任何管理者（開放模式），則預設視為 approved admin 向下相容
        if not self.admin_user_ids:
            return self.db.upsert_line_user_request(
                user_id, display_name="成員", default_status="approved", default_role="admin"
            )

        name = ""
        pic = ""
        if rec is None or not rec.get("display_name") or rec.get("display_name") == "新成員":
            name, pic = self._fetch_profile(user_id)
        return self.db.upsert_line_user_request(
            user_id,
            display_name=name,
            picture_url=pic,
            default_status="pending",
            default_role="viewer",
        )

    def _handle_unauthorized_user(self, reply_token: str, user: dict[str, Any]) -> None:
        uid = user["user_id"]
        status = user["status"]
        name = user.get("display_name") or "新成員"

        if status == "revoked":
            card = self._build_toast_card(
                accent=IOS_RED,
                badge="PRIVATE FAMILY NAS",
                title="目前沒有相簿存取權限",
                subtitle="此為私人家庭 NAS 相簿。若您是家人且需要重新開通，請直接聯繫管理員。",
            )
            self.reply(reply_token, [card], attach_qr=False)
            return

        # pending：回覆申請人並通知管理者（10 分鐘內防重複洗版通知）
        now = int(time.time())
        if now - int(user.get("last_notified_at") or 0) >= 600:
            self.db.mark_line_user_notified(uid)
            approval_card = self._build_approval_request_card(user)
            self._push_to_admins([approval_card])

        pending_card = self._build_toast_card(
            accent=IOS_ORANGE,
            badge="FAMILY ACCESS · 等待管理員審核",
            title=f"{name}，已送出加入申請",
            subtitle="已即時通知相簿管理員審核！通過後您會馬上收到歡迎通知，即可點選下方控制面板瀏覽家庭回憶與上傳備份。",
        )
        self.reply(reply_token, [pending_card], attach_qr=False)

    def _build_approval_request_card(self, user: dict[str, Any]) -> dict[str, Any]:
        """推送給管理者的 Apple iOS 新家人申請審核卡片（支援一鍵核准／分級／拒絕）。"""
        uid = user["user_id"]
        name = user.get("display_name") or "未命名成員"
        pic = user.get("picture_url") or ""
        req_time = datetime.fromtimestamp(int(user.get("requested_at") or time.time())).strftime("%Y-%m-%d %H:%M")

        bubble: dict[str, Any] = {
            "type": "bubble",
            "size": "mega",
            "styles": {
                "body": {"backgroundColor": IOS_BG},
                "footer": {"backgroundColor": IOS_BG, "separator": True, "separatorColor": IOS_SEP},
            },
            "body": {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "18px",
                "spacing": "md",
                "contents": [
                    {"type": "text", "text": "FAMILY REQUEST · 家人存取申請", "size": "xxs", "weight": "bold", "color": IOS_ORANGE},
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "spacing": "md",
                        "alignItems": "center",
                        "contents": [
                            *(
                                [
                                    {
                                        "type": "image",
                                        "url": pic,
                                        "size": "sm",
                                        "aspectRatio": "1:1",
                                        "aspectMode": "cover",
                                        "flex": 0,
                                    }
                                ]
                                if pic.startswith("https://")
                                else []
                            ),
                            {
                                "type": "box",
                                "layout": "vertical",
                                "flex": 1,
                                "contents": [
                                    {"type": "text", "text": name, "size": "lg", "weight": "bold", "color": IOS_TEXT, "wrap": True},
                                    {"type": "text", "text": f"申請時間：{req_time}", "size": "xs", "color": IOS_TEXT_SUB, "margin": "xs"},
                                    {"type": "text", "text": f"ID: {uid[:14]}...", "size": "xxs", "color": IOS_TEXT_MUTE},
                                ],
                            },
                        ],
                    },
                    {
                        "type": "text",
                        "text": "請選擇要授予此家人的相簿權限（「瀏覽＋備份」最安全，可看圖與傳圖備份但無法刪檔）：",
                        "size": "xs",
                        "color": IOS_TEXT_SUB,
                        "wrap": True,
                    },
                ],
            },
            "footer": {
                "type": "box",
                "layout": "vertical",
                "spacing": "sm",
                "paddingAll": "12px",
                "contents": [
                    {
                        "type": "button",
                        "style": "primary",
                        "color": IOS_GREEN,
                        "height": "sm",
                        "action": {"type": "postback", "label": "✅ 核准（瀏覽＋傳圖備份）", "data": f"action=admin_approve&uid={uid}&role=viewer"},
                    },
                    {
                        "type": "button",
                        "style": "primary",
                        "color": IOS_BLUE,
                        "height": "sm",
                        "action": {"type": "postback", "label": "⭐ 核准（完整權限：可待刪）", "data": f"action=admin_approve&uid={uid}&role=editor"},
                    },
                    {
                        "type": "button",
                        "style": "primary",
                        "color": IOS_DARK_RED,
                        "height": "sm",
                        "action": {"type": "postback", "label": "❌ 拒絕存取", "data": f"action=admin_reject&uid={uid}"},
                    },
                ],
            },
        }
        return {"type": "flex", "altText": f"🔔 新家人申請加入相簿：{name}", "contents": bubble}

    def _build_family_management_carousel(self, admin_uid: str) -> dict[str, Any]:
        """Apple Family Sharing 風格家人授權管理橫向輪播（僅管理者可見）。"""
        users = self.db.list_line_users()
        counts = self.db.count_line_users_by_status()

        summary_card: dict[str, Any] = {
            "type": "bubble",
            "size": "kilo",
            "styles": {
                "body": {"backgroundColor": IOS_CTA_BG},
                "footer": {"backgroundColor": IOS_CTA_BG, "separator": True, "separatorColor": "#233C63"},
            },
            "body": {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "18px",
                "spacing": "sm",
                "contents": [
                    {"type": "text", "text": "FAMILY SHARING", "size": "xxs", "weight": "bold", "color": "#7CC4FA"},
                    {"type": "text", "text": "家人授權管理中心", "size": "lg", "weight": "bold", "color": IOS_TEXT},
                    {"type": "text", "text": f"✅ 已授權：{counts['approved']} 人\n⏳ 待審核：{counts['pending']} 人\n🚫 已停權：{counts['revoked']} 人", "size": "sm", "color": "#D6E6FF", "wrap": True, "margin": "md"},
                    {"type": "text", "text": "往右滑動管理每位成員權限，或邀請家人加入本官方帳號後即會自動跳出審核通知。", "size": "xxs", "color": "#9CC0F5", "wrap": True, "margin": "md"},
                ],
            },
            "footer": {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "10px",
                "contents": [
                    {
                        "type": "button",
                        "style": "primary",
                        "color": IOS_BLUE,
                        "height": "sm",
                        "action": {"type": "uri", "label": "🌐 網頁版成員管理", "uri": self._web_url("mode=backup", role="admin", uid=admin_uid)},
                    }
                ],
            },
        }

        bubbles: list[dict[str, Any]] = [summary_card]
        for u in users[:9]:
            uid = u["user_id"]
            name = u.get("display_name") or "未命名成員"
            status = u.get("status") or "pending"
            role = u.get("role") or "viewer"
            is_mgr = role == "admin"
            badge_color = IOS_ORANGE if status == "pending" else (IOS_RED if status == "revoked" else (IOS_BLUE if is_mgr else IOS_GREEN))
            status_txt = ROLE_LABELS.get(role, role) if status == "approved" else STATUS_LABELS.get(status, status)

            btns: list[dict[str, Any]] = []
            if is_mgr:
                btns.append({"type": "text", "text": "👑 系統最高管理員", "size": "xs", "color": IOS_TEXT_MUTE, "align": "center"})
            elif status == "pending":
                btns.append({"type": "button", "style": "primary", "color": IOS_GREEN, "height": "sm", "action": {"type": "postback", "label": "✅ 核准（瀏覽＋備份）", "data": f"action=admin_approve&uid={uid}&role=viewer"}})
                btns.append({"type": "button", "style": "primary", "color": IOS_BLUE, "height": "sm", "action": {"type": "postback", "label": "⭐ 核准（完整權限）", "data": f"action=admin_approve&uid={uid}&role=editor"}})
                btns.append({"type": "button", "style": "primary", "color": IOS_DARK_RED, "height": "sm", "action": {"type": "postback", "label": "❌ 拒絕", "data": f"action=admin_reject&uid={uid}"}})
            elif status == "approved":
                if role == "viewer":
                    btns.append({"type": "button", "style": "primary", "color": IOS_BLUE, "height": "sm", "action": {"type": "postback", "label": "⭐ 升級為完整權限", "data": f"action=admin_role&uid={uid}&role=editor"}})
                else:
                    btns.append({"type": "button", "style": "primary", "color": IOS_ELEVATED, "height": "sm", "action": {"type": "postback", "label": "👀 改為瀏覽＋備份", "data": f"action=admin_role&uid={uid}&role=viewer"}})
                btns.append({"type": "button", "style": "primary", "color": IOS_DARK_RED, "height": "sm", "action": {"type": "postback", "label": "🚫 停用權限", "data": f"action=admin_revoke&uid={uid}"}})
            else:
                btns.append({"type": "button", "style": "primary", "color": IOS_GREEN, "height": "sm", "action": {"type": "postback", "label": "↩️ 重新授權（瀏覽＋備份）", "data": f"action=admin_approve&uid={uid}&role=viewer"}})

            m_bubble: dict[str, Any] = {
                "type": "bubble",
                "size": "kilo",
                "styles": {
                    "body": {"backgroundColor": IOS_BG},
                    "footer": {"backgroundColor": IOS_BG, "separator": True, "separatorColor": IOS_SEP},
                },
                "body": {
                    "type": "box",
                    "layout": "vertical",
                    "paddingAll": "16px",
                    "spacing": "xs",
                    "contents": [
                        {"type": "text", "text": status_txt, "size": "xxs", "weight": "bold", "color": badge_color},
                        {"type": "text", "text": name, "size": "lg", "weight": "bold", "color": IOS_TEXT, "wrap": True, "margin": "xs"},
                        {"type": "text", "text": f"ID: {uid[:14]}...", "size": "xxs", "color": IOS_TEXT_MUTE},
                    ],
                },
                "footer": {
                    "type": "box",
                    "layout": "vertical",
                    "spacing": "xs",
                    "paddingAll": "10px",
                    "contents": btns,
                },
            }
            if str(u.get("picture_url") or "").startswith("https://"):
                m_bubble["hero"] = {
                    "type": "image",
                    "url": u["picture_url"],
                    "size": "full",
                    "aspectRatio": "4:3",
                    "aspectMode": "cover",
                }
            bubbles.append(m_bubble)

        return {"type": "flex", "altText": f"👥 家人授權管理（已授權 {counts['approved']} / 待審 {counts['pending']}）", "contents": {"type": "carousel", "contents": bubbles}}

    # ------------------------------------------------------------------
    # Apple Photos 風格 Flex Message 元件庫
    # ------------------------------------------------------------------

    def _build_photo_bubble(
        self,
        item: dict[str, Any],
        *,
        badge_text: str = "精選回憶",
        badge_color: str = IOS_INDIGO,
        size: str = "kilo",
        role: str = "admin",
        uid: str = "web_admin",
    ) -> dict[str, Any]:
        """單張 Apple Photos Dark Mode 相片卡片（依角色自動控制是否顯示待刪按鈕）。"""
        mid = int(item["id"])
        ym = item.get("exif_ym") or ""
        yr = item.get("exif_year") or (ym[:4] if len(ym) >= 4 else "")
        date_title = fmt_human_ym(ym, yr)
        ago = years_ago_tag(yr)
        tag_label = f"{badge_text} · {ago}" if ago else badge_text
        cam = (item.get("camera_model") or "").strip() or "相簿珍藏"
        size_s = fmt_size(int(item.get("size") or 0))
        res_s = f"{item['width']}×{item['height']}" if item.get("width") and item.get("height") else ""
        meta_line = f"{cam} · {size_s}" + (f" · {res_s}" if res_s else "")
        fname = Path(item["rel_path"]).name
        fav_label = "❤️ 已收藏" if item.get("favorite") else "🤍 收藏"
        fav_bg = IOS_PINK if item.get("favorite") else IOS_ELEVATED
        open_url = self._web_url(f"open={mid}", role=role, uid=uid)

        can_delete = role in ("admin", "editor")
        second_btn = (
            {
                "type": "button",
                "style": "primary",
                "color": IOS_ELEVATED,
                "height": "sm",
                "action": {"type": "postback", "label": "🗑️ 待刪", "data": f"action=trash&id={mid}"},
            }
            if can_delete
            else {
                "type": "button",
                "style": "primary",
                "color": IOS_ELEVATED,
                "height": "sm",
                "action": {"type": "uri", "label": "🔍 看原圖", "uri": open_url},
            }
        )

        bubble: dict[str, Any] = {
            "type": "bubble",
            "size": size,
            "styles": {
                "body": {"backgroundColor": IOS_BG},
                "footer": {"backgroundColor": IOS_BG, "separator": True, "separatorColor": IOS_SEP},
            },
            "body": {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "paddingAll": "14px",
                "contents": [
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "contents": [
                            {"type": "text", "text": tag_label, "size": "xxs", "weight": "bold", "color": badge_color, "flex": 1},
                            {"type": "text", "text": "點圖看原檔 ↗", "size": "xxs", "color": IOS_TEXT_MUTE, "align": "end"},
                        ],
                    },
                    {"type": "text", "text": date_title, "weight": "bold", "size": "lg", "color": IOS_TEXT, "margin": "xs"},
                    {"type": "text", "text": meta_line, "size": "xs", "color": IOS_TEXT_SUB, "maxLines": 1},
                    {"type": "text", "text": fname, "size": "xxs", "color": IOS_TEXT_MUTE, "maxLines": 1},
                ],
            },
            "footer": {
                "type": "box",
                "layout": "horizontal",
                "spacing": "sm",
                "paddingAll": "10px",
                "contents": [
                    {
                        "type": "button",
                        "style": "primary",
                        "color": fav_bg,
                        "height": "sm",
                        "action": {"type": "postback", "label": fav_label, "data": f"action=fav&id={mid}"},
                    },
                    second_btn,
                ],
            },
        }

        if self.public_base_url.startswith("https://"):
            img_url = self.sign_url_fn(mid, "thumb")
            bubble["hero"] = {
                "type": "image",
                "url": img_url,
                "size": "full",
                "aspectRatio": "4:3",
                "aspectMode": "cover",
                "backgroundColor": "#111114",
                "action": {"type": "uri", "uri": open_url},
            }
        return bubble

    def _build_photo_carousel(
        self,
        items: list[dict[str, Any]],
        *,
        alt_text: str,
        badge_text: str,
        badge_color: str,
        more_title: str,
        more_sub: str,
        web_query: str,
        next_postback: str,
        next_label: str = "✨ 再看 5 張",
        role: str = "admin",
        uid: str = "web_admin",
    ) -> dict[str, Any]:
        """iPhone 相簿橫向滑動回憶輪播（5 張相片卡 + 1 張探索更多終點卡）。"""
        bubbles = [
            self._build_photo_bubble(it, badge_text=badge_text, badge_color=badge_color, size="kilo", role=role, uid=uid)
            for it in items[:5]
        ]

        end_card: dict[str, Any] = {
            "type": "bubble",
            "size": "kilo",
            "styles": {"body": {"backgroundColor": IOS_CTA_BG}},
            "body": {
                "type": "box",
                "layout": "vertical",
                "justifyContent": "center",
                "spacing": "md",
                "paddingAll": "20px",
                "contents": [
                    {"type": "text", "text": "📸", "size": "3xl", "align": "center"},
                    {"type": "text", "text": more_title, "weight": "bold", "size": "lg", "color": IOS_TEXT, "align": "center", "wrap": True},
                    {"type": "text", "text": more_sub, "size": "xs", "color": "#B6D4FE", "align": "center", "wrap": True},
                    {
                        "type": "button",
                        "style": "primary",
                        "color": IOS_BLUE,
                        "height": "sm",
                        "margin": "lg",
                        "action": {"type": "uri", "label": "🌐 開啟相簿 App", "uri": self._web_url(web_query, role=role, uid=uid)},
                    },
                    {
                        "type": "button",
                        "style": "primary",
                        "color": "#21395E",
                        "height": "sm",
                        "action": {"type": "postback", "label": next_label, "data": next_postback},
                    },
                ],
            },
        }
        bubbles.append(end_card)
        return {"type": "flex", "altText": alt_text, "contents": {"type": "carousel", "contents": bubbles}}

    def _build_photo_flex(self, item: dict[str, Any], title_prefix: str = "📸 NAS 相簿回憶") -> dict[str, Any]:
        bubble = self._build_photo_bubble(item, badge_text=title_prefix, badge_color=IOS_INDIGO, size="mega")
        return {"type": "flex", "altText": title_prefix, "contents": bubble}

    def _build_years_hub(self, *, role: str = "admin", uid: str = "web_admin") -> dict[str, Any]:
        """iPhone 相簿「時間軸年份」視覺化 3 欄快速選年卡。"""
        st = self.db.get_summary_stats()
        years = st["years"][:12]
        yr_range = f"{years[-1]['year']}–{years[0]['year']}" if len(years) >= 2 else (years[0]["year"] if years else "尚無")

        grid_rows: list[dict[str, Any]] = []
        for i in range(0, len(years), 3):
            chunk = years[i : i + 3]
            row_btns: list[dict[str, Any]] = []
            for y in chunk:
                row_btns.append(
                    {
                        "type": "box",
                        "layout": "vertical",
                        "backgroundColor": IOS_ELEVATED,
                        "cornerRadius": "12px",
                        "paddingAll": "10px",
                        "alignItems": "center",
                        "flex": 1,
                        "action": {"type": "postback", "label": f"{y['year']} 年", "data": f"action=year&year={y['year']}"},
                        "contents": [
                            {"type": "text", "text": str(y["year"]), "weight": "bold", "size": "md", "color": IOS_TEXT},
                            {"type": "text", "text": f"{y['count']:,} 檔", "size": "xxs", "color": IOS_TEXT_SUB, "margin": "xs"},
                        ],
                    }
                )
            while len(row_btns) < 3:
                row_btns.append({"type": "filler"})
            grid_rows.append({"type": "box", "layout": "horizontal", "spacing": "sm", "margin": "sm", "contents": row_btns})

        bubble: dict[str, Any] = {
            "type": "bubble",
            "size": "mega",
            "styles": {
                "body": {"backgroundColor": IOS_BG},
                "footer": {"backgroundColor": IOS_BG, "separator": True, "separatorColor": IOS_SEP},
            },
            "body": {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "18px",
                "contents": [
                    {"type": "text", "text": "YEARS · 時間軸", "size": "xxs", "weight": "bold", "color": IOS_BLUE},
                    {"type": "text", "text": "選擇年份瀏覽回憶", "weight": "bold", "size": "xl", "color": IOS_TEXT, "margin": "xs"},
                    {
                        "type": "text",
                        "text": f"橫跨 {yr_range} · 點擊任一年份立即滑看 5 張精選（也可直接輸入如 2011-05 或相機名稱搜尋）",
                        "size": "xs",
                        "color": IOS_TEXT_SUB,
                        "wrap": True,
                        "margin": "xs",
                    },
                    *grid_rows,
                ],
            },
            "footer": {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "12px",
                "contents": [
                    {
                        "type": "button",
                        "style": "primary",
                        "color": IOS_BLUE,
                        "height": "sm",
                        "action": {"type": "uri", "label": "🌐 在相簿 App 瀏覽完整時間軸", "uri": self._web_url("mode=year", role=role, uid=uid)},
                    }
                ],
            },
        }
        return {"type": "flex", "altText": "📅 時間軸年份瀏覽", "contents": bubble}

    def _build_status_dashboard(self, *, role: str = "admin", uid: str = "web_admin") -> dict[str, Any]:
        """iPhone 設定「儲存空間與自動備份儀表板」卡片（管理者額外顯示家人管理入口）。"""
        st = self.db.get_summary_stats()
        disk = shutil.disk_usage(self.photo_root)
        used_pct = max(2, min(98, int(round((disk.used / disk.total) * 100)))) if disk.total > 0 else 10
        free_pct = max(2, 100 - used_pct)
        pending = self.backup.count_inbox_pending()
        runs = self.db.recent_backup_runs(limit=1)
        last_run = f"{runs[0]['run_at']} (+{runs[0]['archived_photos']}照/+{runs[0]['archived_videos']}影)" if runs else "尚無自動備份紀錄"
        is_admin = role == "admin"

        def _metric_tile(icon: str, label: str, val: str, accent: str) -> dict[str, Any]:
            return {
                "type": "box",
                "layout": "vertical",
                "backgroundColor": IOS_ELEVATED,
                "cornerRadius": "14px",
                "paddingAll": "12px",
                "flex": 1,
                "contents": [
                    {"type": "text", "text": f"{icon} {label}", "size": "xxs", "color": IOS_TEXT_SUB},
                    {"type": "text", "text": val, "size": "lg", "weight": "bold", "color": accent, "margin": "xs"},
                ],
            }

        footer_btns: list[dict[str, Any]] = [
            {
                "type": "button",
                "style": "primary",
                "color": IOS_GREEN,
                "height": "sm",
                "action": {"type": "postback", "label": "📤 立即掃描歸檔收件匣", "data": "action=backup_now"},
            }
        ]
        if is_admin:
            uc = self.db.count_line_users_by_status()
            pend_tag = f"・{uc['pending']} 待審" if uc["pending"] > 0 else ""
            footer_btns.append(
                {
                    "type": "button",
                    "style": "primary",
                    "color": IOS_INDIGO,
                    "height": "sm",
                    "action": {"type": "postback", "label": f"👥 家人授權管理（{uc['approved']} 人{pend_tag}）", "data": "action=admin_users"},
                }
            )
            footer_btns.append(
                {
                    "type": "button",
                    "style": "primary",
                    "color": IOS_ELEVATED,
                    "height": "sm",
                    "action": {"type": "uri", "label": "⚙️ 開啟自動備份與安全設定", "uri": self._web_url("mode=backup", role=role, uid=uid)},
                }
            )
        else:
            footer_btns.append(
                {
                    "type": "button",
                    "style": "primary",
                    "color": IOS_BLUE,
                    "height": "sm",
                    "action": {"type": "uri", "label": "🌐 開啟家庭相簿 App", "uri": self._web_url("", role=role, uid=uid)},
                }
            )

        bubble: dict[str, Any] = {
            "type": "bubble",
            "size": "mega",
            "styles": {
                "body": {"backgroundColor": IOS_BG},
                "footer": {"backgroundColor": IOS_BG, "separator": True, "separatorColor": IOS_SEP},
            },
            "body": {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "18px",
                "spacing": "md",
                "contents": [
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "alignItems": "center",
                        "contents": [
                            {
                                "type": "box",
                                "layout": "vertical",
                                "flex": 1,
                                "contents": [
                                    {"type": "text", "text": f"STORAGE & BACKUP · {ROLE_LABELS.get(role, '')}", "size": "xxs", "weight": "bold", "color": IOS_GREEN},
                                    {"type": "text", "text": "QNAP NAS 儲存儀表板", "size": "lg", "weight": "bold", "color": IOS_TEXT, "margin": "xs"},
                                ],
                            },
                            {"type": "text", "text": f"已用 {used_pct}%", "size": "sm", "weight": "bold", "color": IOS_BLUE, "align": "end"},
                        ],
                    },
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "height": "10px",
                        "cornerRadius": "6px",
                        "backgroundColor": IOS_ELEVATED,
                        "contents": [
                            {"type": "box", "layout": "vertical", "flex": used_pct, "backgroundColor": IOS_BLUE, "contents": []},
                            {"type": "box", "layout": "vertical", "flex": free_pct, "backgroundColor": IOS_ELEVATED, "contents": []},
                        ],
                    },
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "contents": [
                            {"type": "text", "text": f"相簿佔用 {fmt_size(st['total_bytes'])}", "size": "xs", "color": IOS_TEXT_SUB},
                            {"type": "text", "text": f"剩餘 {fmt_size(disk.free)}", "size": "xs", "weight": "bold", "color": IOS_GREEN, "align": "end"},
                        ],
                    },
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "spacing": "sm",
                        "contents": [
                            _metric_tile("📷", "相片正本", f"{st['photos']:,}", IOS_TEXT),
                            _metric_tile("🎬", "影片正本", f"{st['videos']:,}", IOS_BLUE),
                        ],
                    },
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "spacing": "sm",
                        "contents": [
                            _metric_tile("❤️", "我的收藏", f"{st['favorites']:,}", IOS_PINK),
                            _metric_tile("📥", "收件匣待處理", f"{pending:,} 檔", IOS_ORANGE if pending > 0 else IOS_GREEN),
                        ],
                    },
                    {
                        "type": "text",
                        "text": f"🕒 最近備份：{last_run}\n💡 直接在此傳送相片／影片即可秒速備份去重",
                        "size": "xxs",
                        "color": IOS_TEXT_MUTE,
                        "wrap": True,
                    },
                ],
            },
            "footer": {
                "type": "box",
                "layout": "vertical",
                "spacing": "sm",
                "paddingAll": "12px",
                "contents": footer_btns,
            },
        }
        return {"type": "flex", "altText": f"📊 NAS 剩餘 {fmt_size(disk.free)}｜共 {st['total']:,} 檔", "contents": bubble}

    def _build_toast_card(
        self,
        *,
        accent: str,
        badge: str,
        title: str,
        subtitle: str,
        buttons: list[dict[str, Any]] | None = None,
        hero_media_id: int | None = None,
        role: str = "admin",
        uid: str = "web_admin",
    ) -> dict[str, Any]:
        bubble: dict[str, Any] = {
            "type": "bubble",
            "size": "kilo",
            "styles": {
                "body": {"backgroundColor": IOS_BG},
                "footer": {"backgroundColor": IOS_BG, "separator": True, "separatorColor": IOS_SEP},
            },
            "body": {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "paddingAll": "16px",
                "contents": [
                    {"type": "text", "text": badge, "size": "xxs", "weight": "bold", "color": accent},
                    {"type": "text", "text": title, "size": "md", "weight": "bold", "color": IOS_TEXT, "wrap": True},
                    {"type": "text", "text": subtitle, "size": "xs", "color": IOS_TEXT_SUB, "wrap": True, "margin": "xs"},
                ],
            },
        }
        if hero_media_id and self.public_base_url.startswith("https://"):
            bubble["hero"] = {
                "type": "image",
                "url": self.sign_url_fn(hero_media_id, "thumb"),
                "size": "full",
                "aspectRatio": "4:3",
                "aspectMode": "cover",
                "action": {"type": "uri", "uri": self._web_url(f"open={hero_media_id}", role=role, uid=uid)},
            }
        if buttons:
            bubble["footer"] = {
                "type": "box",
                "layout": "vertical",
                "spacing": "sm",
                "paddingAll": "10px",
                "contents": buttons,
            }
        return {"type": "flex", "altText": f"{badge}：{title}", "contents": bubble}

    def notify_backup_summary(self, res: dict[str, Any]) -> None:
        if not self.is_configured:
            return
        disk = shutil.disk_usage(self.photo_root)
        sample = f"\n最新歸檔：{res['sample_paths'][0]}" if res.get("sample_paths") else ""
        admin_uid = next(iter(self.admin_user_ids), "web_admin")
        card = self._build_toast_card(
            accent=IOS_GREEN,
            badge="AUTO BACKUP · 自動備份完成",
            title=f"新增 {res['archived_photos']} 張相片・{res['archived_videos']} 支影片",
            subtitle=f"SHA-256 重複略過：{res['duplicates']} 檔\nNAS 剩餘空間：{fmt_size(disk.free)}{sample}",
            buttons=[
                {
                    "type": "button",
                    "style": "primary",
                    "color": IOS_BLUE,
                    "height": "sm",
                    "action": {"type": "uri", "label": "🆕 立即瀏覽最新備份", "uri": self._web_url("mode=recent", role="admin", uid=admin_uid)},
                }
            ],
        )
        card["quickReply"] = quick_reply_items(is_admin=True)
        self.push("", [card])

    # ------------------------------------------------------------------
    # 高階動作回應器
    # ------------------------------------------------------------------

    def _reply_random_carousel(self, reply_token: str, *, role: str, uid: str) -> None:
        is_admin = role == "admin"
        items = self.db.pick_random_photos(count=5)
        if not items:
            self.reply(reply_token, [self._build_toast_card(accent=IOS_ORANGE, badge="MEMORIES", title="尚無相片", subtitle="目前相簿中還沒有可抽樣的相片。")], is_admin=is_admin)
            return
        st = self.db.get_summary_stats()
        msg = self._build_photo_carousel(
            items,
            alt_text="✨ 隨機回憶精選（5 張滑動輪播）",
            badge_text="✨ 隨機回憶",
            badge_color=IOS_INDIGO,
            more_title="探索全部珍藏回憶",
            more_sub=f"家庭 NAS 共收錄 {st['photos']:,} 張相片與 {st['videos']:,} 支影片",
            web_query="mode=random",
            next_postback="action=carousel_random",
            next_label="✨ 再換 5 張回憶",
            role=role,
            uid=uid,
        )
        self.reply(reply_token, [msg], is_admin=is_admin)

    def _reply_on_this_day(self, reply_token: str, *, role: str, uid: str) -> None:
        is_admin = role == "admin"
        now = datetime.now()
        items = self.db.pick_on_this_day_photos(now.month, now.day, count=5)
        _, total_m = self.db.query_media(mode="onthisday", month=now.month, day=now.day, limit=1)
        if not items:
            self.reply(
                reply_token,
                [self._build_toast_card(accent=IOS_ORANGE, badge="ON THIS DAY", title=f"找不到歷年 {now.month} 月回憶", subtitle="換個「隨機回憶」探索其他月份吧！")],
                is_admin=is_admin,
            )
            return
        yrs = self.db.get_years_for_month(now.month)
        span = f"橫跨 {len(yrs)} 個年份・共 {total_m:,} 檔" if yrs else f"共 {total_m:,} 檔"
        msg = self._build_photo_carousel(
            items,
            alt_text=f"📆 那年今日（歷年 {now.month} 月回憶）",
            badge_text=f"📆 歷年 {now.month} 月",
            badge_color=IOS_ORANGE,
            more_title=f"歷年 {now.month} 月完整回憶",
            more_sub=span,
            web_query="mode=onthisday",
            next_postback="action=onthisday",
            next_label="📆 再抽 5 張那年今月",
            role=role,
            uid=uid,
        )
        self.reply(reply_token, [msg], is_admin=is_admin)

    def _reply_favorites(self, reply_token: str, *, role: str, uid: str) -> None:
        is_admin = role == "admin"
        items, total = self.db.pick_favorite_photos(count=5)
        if total == 0:
            card = self._build_toast_card(
                accent=IOS_PINK,
                badge="FAVORITES · 我的收藏",
                title="還沒有收藏的相片",
                subtitle="滑動「隨機回憶」並點擊下方 🤍 收藏，就能建立專屬精選相簿！",
                buttons=[
                    {"type": "button", "style": "primary", "color": IOS_INDIGO, "height": "sm", "action": {"type": "postback", "label": "✨ 抽 5 張隨機回憶", "data": "action=carousel_random"}}
                ],
            )
            self.reply(reply_token, [card], is_admin=is_admin)
            return
        msg = self._build_photo_carousel(
            items,
            alt_text=f"❤️ 我的收藏（共 {total:,} 檔）",
            badge_text="❤️ 我的收藏",
            badge_color=IOS_PINK,
            more_title=f"共 {total:,} 檔最愛珍藏",
            more_sub="前往相簿 App 檢視所有已收藏相片與影片",
            web_query="mode=favorites",
            next_postback="action=carousel_random",
            next_label="✨ 探索更多回憶",
            role=role,
            uid=uid,
        )
        self.reply(reply_token, [msg], is_admin=is_admin)

    def _reply_year_or_ym(self, reply_token: str, *, year: str = "", ym: str = "", role: str, uid: str) -> None:
        is_admin = role == "admin"
        items = self.db.pick_random_photos(count=5, year=year, ym=ym)
        if ym:
            _, total = self.db.query_media(mode="year", ym=ym, limit=1)
            label = fmt_human_ym(ym, ym[:4])
            q = f"mode=year&ym={ym}"
            nxt = f"action=ym&ym={ym}"
        else:
            months = self.db.get_months_for_year(year)
            total = sum(m["count"] for m in months)
            label = f"{year} 年"
            q = f"mode=year&year={year}"
            nxt = f"action=year&year={year}"

        if total == 0 or not items:
            self.reply(
                reply_token,
                [self._build_toast_card(accent=IOS_BLUE, badge="TIMELINE", title=f"找不到 {label} 的相片", subtitle="點選「時間軸年份」查看有紀錄的年份。")],
                is_admin=is_admin,
            )
            return
        msg = self._build_photo_carousel(
            items,
            alt_text=f"📅 {label} 精選回憶（共 {total:,} 檔）",
            badge_text=f"📅 {label}",
            badge_color=IOS_BLUE,
            more_title=f"{label} 完整相簿",
            more_sub=f"共 {total:,} 檔相片與影片",
            web_query=q,
            next_postback=nxt,
            next_label=f"🎲 再抽 5 張 {label}",
            role=role,
            uid=uid,
        )
        self.reply(reply_token, [msg], is_admin=is_admin)

    def _reply_search(self, reply_token: str, keyword: str, *, role: str, uid: str) -> None:
        is_admin = role == "admin"
        items, total = self.db.search_photos_for_line(keyword, count=5)
        if total == 0 or not items:
            card = self._build_toast_card(
                accent=IOS_BLUE,
                badge="SEARCH · 相簿搜尋",
                title=f"找不到「{keyword}」相關相片",
                subtitle="試試搜尋相機品牌（如 Canon、iPhone、SONY、SAMSUNG），或直接點選下方控制面板！",
                buttons=[
                    {"type": "button", "style": "primary", "color": IOS_INDIGO, "height": "sm", "action": {"type": "postback", "label": "✨ 抽 5 張隨機回憶", "data": "action=carousel_random"}},
                    {"type": "button", "style": "primary", "color": IOS_ELEVATED, "height": "sm", "action": {"type": "postback", "label": "📅 瀏覽時間軸年份", "data": "action=years"}},
                ],
            )
            self.reply(reply_token, [card], is_admin=is_admin)
            return
        q_enc = urllib.parse.quote(keyword)
        msg = self._build_photo_carousel(
            items,
            alt_text=f"🔍 搜尋「{keyword}」找到 {total:,} 檔",
            badge_text=f"🔍 {keyword}",
            badge_color=IOS_BLUE,
            more_title=f"「{keyword}」搜尋結果",
            more_sub=f"共找到 {total:,} 張相符相片",
            web_query=f"q={q_enc}",
            next_postback="action=carousel_random",
            next_label="✨ 換看隨機回憶",
            role=role,
            uid=uid,
        )
        self.reply(reply_token, [msg], is_admin=is_admin)

    def _reply_open_album(self, reply_token: str, *, role: str, uid: str) -> None:
        is_admin = role == "admin"
        role_desc = ROLE_LABELS.get(role, "家庭成員")
        card = self._build_toast_card(
            accent=IOS_BLUE,
            badge=f"QNAP PHOTOS APP · {role_desc}",
            title="開啟專屬家庭相簿 App",
            subtitle="已為您產生 24 小時專屬安全登入連結（支援全螢幕滑動看圖、影片串流、搜尋與上傳備份）。",
            buttons=[
                {"type": "button", "style": "primary", "color": IOS_BLUE, "height": "sm", "action": {"type": "uri", "label": "🌐 立即進入相簿 App", "uri": self._web_url("", role=role, uid=uid)}}
            ],
        )
        self.reply(reply_token, [card], is_admin=is_admin)

    def _reply_backup_now(self, reply_token: str, *, role: str, uid: str) -> None:
        is_admin = role == "admin"
        res = self.backup.scan_inbox(min_age_seconds=3, source="line_trigger")
        disk = shutil.disk_usage(self.photo_root)
        added = res["archived_photos"] + res["archived_videos"]
        card = self._build_toast_card(
            accent=IOS_GREEN if res["errors"] == 0 else IOS_ORANGE,
            badge="INBOX SCAN · 收件匣歸檔完成",
            title=f"新增 {res['archived_photos']} 照・{res['archived_videos']} 影" if added > 0 else "目前收件匣沒有新檔案",
            subtitle=(
                f"掃描總數：{res['scanned']} 檔｜重複略過：{res['duplicates']} 檔｜錯誤：{res['errors']} 檔\n"
                f"NAS 剩餘空間：{fmt_size(disk.free)}"
            ),
            buttons=[
                {
                    "type": "button",
                    "style": "primary",
                    "color": IOS_BLUE,
                    "height": "sm",
                    "action": {"type": "uri", "label": "🆕 檢視最新備份", "uri": self._web_url("mode=recent", role=role, uid=uid)},
                }
            ],
        )
        self.reply(reply_token, [card], is_admin=is_admin)

    # ------------------------------------------------------------------
    # Webhook 事件分派
    # ------------------------------------------------------------------

    def handle_webhook(self, payload: dict[str, Any]) -> None:
        for ev in payload.get("events", []):
            try:
                self._handle_event(ev)
            except Exception as exc:
                print(f"[LineBot] event error: {exc}", flush=True)

    def _handle_event(self, ev: dict[str, Any]) -> None:
        source = ev.get("source") or {}
        user_id = source.get("userId", "")
        reply_token = ev.get("replyToken", "")
        if not reply_token or not user_id:
            return

        user = self._resolve_user(user_id)
        if user["status"] != "approved":
            self._handle_unauthorized_user(reply_token, user)
            return

        role = str(user.get("role") or "viewer")
        is_admin = role == "admin"
        if is_admin:
            self.db.set_kv("last_line_user_id", user_id)

        ev_type = ev.get("type")
        if ev_type == "follow":
            self.reply(reply_token, [self._build_status_dashboard(role=role, uid=user_id)], is_admin=is_admin)
            return

        if ev_type == "postback":
            self._handle_postback(reply_token, ev.get("postback", {}).get("data", ""), role=role, uid=user_id)
            return

        if ev_type != "message":
            return

        msg = ev.get("message") or {}
        mtype = msg.get("type")

        # 1) 直接傳送相片／影片 → 秒速備份並回傳 iOS 視覺回饋卡
        if mtype in ("image", "video"):
            default_ext = ".jpg" if mtype == "image" else ".mp4"
            try:
                downloaded = self._download_line_media(msg["id"], default_ext)
                res = self.backup.ingest_file(downloaded, source_label="line")
                if res["status"] == "archived":
                    mid = int(res["id"])
                    is_photo = res.get("media_kind") == "photo"
                    card = self._build_toast_card(
                        accent=IOS_GREEN,
                        badge="SAVED TO NAS · 備份成功",
                        title=Path(res["rel_path"]).name,
                        subtitle=f"📁 {res['category']}\n💾 {fmt_size(res['size'])} · SHA-256 確認為新檔",
                        hero_media_id=mid if is_photo else None,
                        role=role,
                        uid=user_id,
                        buttons=[
                            {
                                "type": "button",
                                "style": "primary",
                                "color": IOS_BLUE,
                                "height": "sm",
                                "action": {"type": "uri", "label": "🔍 在相簿 App 檢視", "uri": self._web_url(f"open={mid}", role=role, uid=user_id)},
                            }
                        ],
                    )
                elif res["status"] == "duplicate":
                    card = self._build_toast_card(
                        accent=IOS_ORANGE,
                        badge="DEDUPLICATED · 重複略過",
                        title="這張已存在於 NAS 相簿",
                        subtitle=f"SHA-256 完全相同，已自動略過不佔空間。\n📁 {res['existing_rel']}",
                    )
                else:
                    card = self._build_toast_card(accent=IOS_RED, badge="UPLOAD SKIPPED", title="檔案無法歸檔", subtitle=str(res.get("reason", "未知原因")))
            except Exception as exc:
                card = self._build_toast_card(accent=IOS_RED, badge="BACKUP ERROR", title="下載備份失敗", subtitle=str(exc))
            self.reply(reply_token, [card], is_admin=is_admin)
            return

        if mtype != "text":
            self.reply(
                reply_token,
                [self._build_toast_card(accent=IOS_BLUE, badge="QNAP PHOTOS", title="支援傳圖秒速備份", subtitle="直接傳送相片／影片即可自動備份，或點選下方控制面板瀏覽相簿！")],
                is_admin=is_admin,
            )
            return

        text = (msg.get("text") or "").strip()
        low = text.lower()

        if is_admin and any(k in low for k in ("家人", "成員", "授權", "權限", "審核")):
            self.reply(reply_token, [self._build_family_management_carousel(user_id)], is_admin=True)
            return

        if any(k in low for k in ("那年今日", "歷史上的今天", "那年今月")):
            self._reply_on_this_day(reply_token, role=role, uid=user_id)
            return

        if any(k in low for k in ("隨機", "回憶", "看照片", "抽")):
            self._reply_random_carousel(reply_token, role=role, uid=user_id)
            return

        if any(k in low for k in ("狀態", "空間", "報告", "統計", "儀表板")):
            self.reply(reply_token, [self._build_status_dashboard(role=role, uid=user_id)], is_admin=is_admin)
            return

        if any(k in low for k in ("備份", "掃描", "inbox")):
            self._reply_backup_now(reply_token, role=role, uid=user_id)
            return

        if any(k in low for k in ("相簿", "網址", "review", "網頁", "app")):
            self._reply_open_album(reply_token, role=role, uid=user_id)
            return

        if "收藏" in low:
            self._reply_favorites(reply_token, role=role, uid=user_id)
            return

        cleaned = text.replace("年份", "").strip()
        if cleaned.isdigit() and len(cleaned) == 4:
            self._reply_year_or_ym(reply_token, year=cleaned, role=role, uid=user_id)
            return

        if len(cleaned) == 7 and cleaned[:4].isdigit() and cleaned[4] == "-" and cleaned[5:].isdigit():
            self._reply_year_or_ym(reply_token, ym=cleaned, role=role, uid=user_id)
            return

        if "年份" in low or "時間軸" in low:
            self.reply(reply_token, [self._build_years_hub(role=role, uid=user_id)], is_admin=is_admin)
            return

        if any(k in low for k in ("選單", "幫助", "help", "功能", "hi", "hello", "你好")):
            self.reply(reply_token, [self._build_status_dashboard(role=role, uid=user_id)], is_admin=is_admin)
            return

        self._reply_search(reply_token, text, role=role, uid=user_id)

    def _handle_postback(self, reply_token: str, data: str, *, role: str, uid: str) -> None:
        qs = urllib.parse.parse_qs(data)
        action = (qs.get("action") or [""])[0]
        mid_str = (qs.get("id") or ["0"])[0]
        mid = int(mid_str) if mid_str.isdigit() else 0
        is_admin = role == "admin"

        # --- 管理者專屬授權操作 ---
        if action.startswith("admin_"):
            if not is_admin:
                self.reply(
                    reply_token,
                    [self._build_toast_card(accent=IOS_RED, badge="ADMIN ONLY", title="僅限管理員操作", subtitle="此功能僅供相簿管理員使用。")],
                    is_admin=False,
                )
                return

            if action == "admin_users":
                self.reply(reply_token, [self._build_family_management_carousel(uid)], is_admin=True)
                return

            target_uid = (qs.get("uid") or [""])[0].strip()
            target_role = (qs.get("role") or ["viewer"])[0].strip()

            if action == "admin_approve" and target_uid:
                updated = self.db.set_line_user_access(target_uid, "approved", role=target_role, actor=uid)
                if not updated:
                    self.reply(reply_token, [self._build_toast_card(accent=IOS_RED, badge="ERROR", title="找不到該成員紀錄", subtitle=target_uid)], is_admin=True)
                    return
                t_name = updated.get("display_name") or "成員"
                r_label = ROLE_LABELS.get(updated["role"], updated["role"])
                self.reply(
                    reply_token,
                    [
                        self._build_toast_card(
                            accent=IOS_GREEN,
                            badge="APPROVED · 已核准加入",
                            title=f"✅ 已開通 {t_name}",
                            subtitle=f"目前權限：{r_label}\n已同步發送歡迎通知給對方！",
                            buttons=[{"type": "button", "style": "primary", "color": IOS_ELEVATED, "height": "sm", "action": {"type": "postback", "label": "👥 查看所有成員", "data": "action=admin_users"}}],
                        )
                    ],
                    is_admin=True,
                )
                welcome = self._build_toast_card(
                    accent=IOS_GREEN,
                    badge="WELCOME · 歡迎加入家庭相簿",
                    title=f"🎉 {t_name}，您的授權已通過！",
                    subtitle=f"您的權限：{r_label}\n現在點選下方控制面板，即可滑動瀏覽回憶、查看那年今日，或直接傳送相片／影片備份到家庭 NAS！",
                    buttons=[{"type": "button", "style": "primary", "color": IOS_INDIGO, "height": "sm", "action": {"type": "postback", "label": "✨ 立刻抽 5 張家庭回憶", "data": "action=carousel_random"}}],
                )
                welcome["quickReply"] = quick_reply_items(is_admin=False)
                self.push(target_uid, [welcome])
                return

            if action in ("admin_reject", "admin_revoke") and target_uid:
                updated = self.db.set_line_user_access(target_uid, "revoked", actor=uid)
                t_name = (updated.get("display_name") if updated else "") or target_uid[:12]
                title = f"❌ 已拒絕 {t_name}" if action == "admin_reject" else f"🚫 已停用 {t_name} 的權限"
                self.reply(
                    reply_token,
                    [
                        self._build_toast_card(
                            accent=IOS_ORANGE,
                            badge="ACCESS REVOKED",
                            title=title,
                            subtitle="對方的 LINE 互動與相簿網頁登入已立即失效（隨時可於家人管理重新授權）。",
                            buttons=[{"type": "button", "style": "primary", "color": IOS_ELEVATED, "height": "sm", "action": {"type": "postback", "label": "👥 查看所有成員", "data": "action=admin_users"}}],
                        )
                    ],
                    is_admin=True,
                )
                return

            if action == "admin_role" and target_uid and target_role in ("viewer", "editor"):
                updated = self.db.set_line_user_access(target_uid, "approved", role=target_role, actor=uid)
                t_name = (updated.get("display_name") if updated else "") or target_uid[:12]
                r_label = ROLE_LABELS.get(target_role, target_role)
                self.reply(
                    reply_token,
                    [
                        self._build_toast_card(
                            accent=IOS_BLUE,
                            badge="ROLE UPDATED · 權限已更新",
                            title=f"{t_name} → {r_label}",
                            subtitle="新權限已立即生效。",
                            buttons=[{"type": "button", "style": "primary", "color": IOS_ELEVATED, "height": "sm", "action": {"type": "postback", "label": "👥 查看所有成員", "data": "action=admin_users"}}],
                        )
                    ],
                    is_admin=True,
                )
                return

        # --- 一般互動操作 ---
        if action in ("carousel_random", "random"):
            self._reply_random_carousel(reply_token, role=role, uid=uid)
            return

        if action == "onthisday":
            self._reply_on_this_day(reply_token, role=role, uid=uid)
            return

        if action == "years":
            self.reply(reply_token, [self._build_years_hub(role=role, uid=uid)], is_admin=is_admin)
            return

        if action == "year":
            yr = (qs.get("year") or [""])[0]
            self._reply_year_or_ym(reply_token, year=yr, role=role, uid=uid)
            return

        if action == "ym":
            ym = (qs.get("ym") or [""])[0]
            self._reply_year_or_ym(reply_token, ym=ym, role=role, uid=uid)
            return

        if action == "favorites":
            self._reply_favorites(reply_token, role=role, uid=uid)
            return

        if action == "backup_panel":
            self.reply(reply_token, [self._build_status_dashboard(role=role, uid=uid)], is_admin=is_admin)
            return

        if action == "backup_now":
            self._reply_backup_now(reply_token, role=role, uid=uid)
            return

        if action == "open_album":
            self._reply_open_album(reply_token, role=role, uid=uid)
            return

        if action == "fav" and mid > 0:
            val = self.db.toggle_favorite(mid)
            if val == 1:
                card = self._build_toast_card(
                    accent=IOS_PINK,
                    badge="FAVORITES",
                    title="❤️ 已加入我的收藏",
                    subtitle="隨時可點底部「我的收藏」回味珍藏相片。",
                    buttons=[{"type": "button", "style": "primary", "color": IOS_ELEVATED, "height": "sm", "action": {"type": "postback", "label": "❤️ 查看我的收藏", "data": "action=favorites"}}],
                )
            else:
                card = self._build_toast_card(accent=IOS_TEXT_SUB, badge="FAVORITES", title="🤍 已取消收藏", subtitle="已從收藏清單移除。")
            self.reply(reply_token, [card], is_admin=is_admin)
            return

        if action == "trash" and mid > 0:
            if role not in ("admin", "editor"):
                self.reply(
                    reply_token,
                    [self._build_toast_card(accent=IOS_ORANGE, badge="PERMISSION", title="無法刪除相片", subtitle="您目前的權限為「瀏覽＋備份」，僅管理員或完整權限家人可移除相片。")],
                    is_admin=False,
                )
                return
            ok, msg = self.trash_fn(mid)
            if ok:
                card = self._build_toast_card(
                    accent=IOS_ORANGE,
                    badge="TRASH · 安全暫存",
                    title="已移至待刪暫存區",
                    subtitle=f"{msg}\n不會立即永久刪除，隨時可一鍵復原。",
                    buttons=[
                        {"type": "button", "style": "primary", "color": IOS_BLUE, "height": "sm", "action": {"type": "postback", "label": "↩️ 誤按！立即復原", "data": f"action=restore&id={mid}"}},
                        {"type": "button", "style": "primary", "color": IOS_ELEVATED, "height": "sm", "action": {"type": "postback", "label": "✨ 繼續看 5 張回憶", "data": "action=carousel_random"}},
                    ],
                )
                self.reply(reply_token, [card], is_admin=is_admin)
            else:
                self.reply(reply_token, [self._build_toast_card(accent=IOS_RED, badge="NOTICE", title="無法移動", subtitle=msg)], is_admin=is_admin)
            return

        if action == "restore" and mid > 0:
            if role not in ("admin", "editor"):
                self.reply(
                    reply_token,
                    [self._build_toast_card(accent=IOS_ORANGE, badge="PERMISSION", title="僅管理員可還原", subtitle="您目前的權限為「瀏覽＋備份」。")],
                    is_admin=False,
                )
                return
            ok, msg = self.restore_fn(mid)
            card = self._build_toast_card(
                accent=IOS_GREEN if ok else IOS_RED,
                badge="RESTORED · 已還原" if ok else "ERROR",
                title="↩️ 已還原回原相簿" if ok else "還原失敗",
                subtitle=msg,
            )
            self.reply(reply_token, [card], is_admin=is_admin)
            return
