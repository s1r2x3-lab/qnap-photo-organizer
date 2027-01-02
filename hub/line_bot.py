#!/usr/bin/env python3
"""LINE Messaging API 吉卜力溫暖風格互動模組（平衡字體排版、直覺操作、家人授權審核、5 張滑動回憶輪播與空間小管家）。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from backup_engine import BackupEngine, sanitize_trip_folder_name
from db import HubDB

# Warm Studio Ghibli Storybook Color Palette
GH_BG = "#FCF8F0"          # 暖米白和紙底色
GH_SURFACE = "#F2E9D8"     # 溫暖羊皮紙次底
GH_MEADOW = "#EAF3EA"      # 柔和草原鼠尾草底
GH_BORDER = "#E6DAC6"      # 亞麻細隔線
GH_INK = "#3A2E25"         # 溫潤深木棕主字
GH_INK_SUB = "#6E5D4F"     # 暖栗棕副字
GH_INK_MUTE = "#988777"    # 柔灰褐輔助字

GH_FOREST = "#4E8763"      # 龍貓森林綠（正向／備份／核准）
GH_TEAL = "#3C7D8C"        # 晴空水藍（相簿／時間軸／探索）
GH_TERRACOTTA = "#D67052"  # 暖陽赤陶橘（回憶／那年今日）
GH_ROSE = "#D45D79"        # 薔薇暖粉（最愛收藏）
GH_HONEY = "#C98A2E"       # 蜂蜜暖金（提醒／待審核）
GH_CLAY = "#C65A52"        # 溫和磚紅（拒絕／停權）

# 相容舊常數名稱
IOS_INDIGO = GH_TERRACOTTA

ROLE_LABELS = {
    "admin": "👑 管理員",
    "editor": "⭐ 家人（可協助整理）",
    "viewer": "🌿 家人（看照片＋傳照片）",
}

STATUS_LABELS = {
    "approved": "✅ 已通過授權",
    "pending": "⏳ 等待管理員同意",
    "revoked": "🚫 目前未開放",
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
    return "溫暖回憶"


def years_ago_tag(yr: str) -> str:
    if yr and yr.isdigit():
        diff = datetime.now().year - int(yr)
        if diff > 0:
            return f"{diff} 年前"
        if diff == 0:
            return "今年"
    return ""


def parse_trip_command(text: str) -> tuple[str, str] | None:
    """解析自然口語的出遊行程命名指令，例如：
    - 「行程 淡水老街一日遊」
    - 「出遊：阿里山看日出」
    - 「行程 2027-01-02 九份老街」
    - 「#陽明山賞花」
    回傳 (YYYY-MM-DD, 清理後的行程名稱) 或 None。
    """
    t = (text or "").strip()
    if not t:
        return None
    today = datetime.now().strftime("%Y-%m-%d")
    raw_body = ""

    m_prefix = re.match(r"^(?:出遊行程|今日行程|當日行程|設定行程|行程名稱|行程|出遊)\s*[:：]?\s*(.+)$", t)
    if m_prefix:
        raw_body = m_prefix.group(1).strip()
    elif t.startswith("#") and len(t) >= 3 and not t[1:].isdigit():
        raw_body = t[1:].strip()
    else:
        return None

    # 支援選填指定日期（如 2027-01-02 或 2027/01/02）
    m_date = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})\s+(.+)$", raw_body)
    if m_date:
        yr, mo, dy, name_part = m_date.groups()
        trip_date = f"{yr}-{int(mo):02d}-{int(dy):02d}"
        name = sanitize_trip_folder_name(name_part)
    else:
        trip_date = today
        name = sanitize_trip_folder_name(raw_body)

    if not name or name in ("查詢", "清單", "列表", "結束", "清除", "取消"):
        return None
    return trip_date, name


def quick_reply_items(is_admin: bool = False) -> dict[str, Any]:
    """直覺、自然口語的快捷按鈕列（點了不洗版聊天室）。"""
    items: list[dict[str, Any]] = [
        {"type": "action", "action": {"type": "postback", "label": "☀️ 再看 5 張", "data": "action=carousel_random"}},
        {"type": "action", "action": {"type": "postback", "label": "🌿 那年今日", "data": "action=onthisday"}},
        {"type": "action", "action": {"type": "postback", "label": "📖 選年份", "data": "action=years"}},
        {"type": "action", "action": {"type": "postback", "label": "❤️ 我的最愛", "data": "action=favorites"}},
        {"type": "action", "action": {"type": "postback", "label": "🏡 空間與備份", "data": "action=backup_panel"}},
    ]
    if is_admin:
        items.append({"type": "action", "action": {"type": "postback", "label": "👨‍👩‍👧‍👦 家人管理", "data": "action=admin_users"}})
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
        self._group_batch_lock = threading.Lock()
        self._group_prompt_timers: dict[str, threading.Timer] = {}
        self.group_prompt_delay_seconds = 3.0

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

    def _fetch_group_name(self, group_id: str) -> str:
        if not self.channel_access_token or not group_id:
            return ""
        url = f"https://api.line.me/v2/bot/group/{urllib.parse.quote(group_id)}/summary"
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {self.channel_access_token}"})
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                return str(data.get("groupName") or "")
        except Exception:
            return ""

    def _leave_group(self, group_id: str) -> None:
        if not self.channel_access_token or not group_id:
            return
        self._api_post(f"https://api.line.me/v2/bot/group/{urllib.parse.quote(group_id)}/leave", {})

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

    def _download_line_media(self, message_id: str, default_ext: str, subdir: str = "line_uploads") -> Path:
        url = f"https://api-data.line.me/v2/bot/message/{message_id}/content"
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {self.channel_access_token}"})
        upload_dir = self.backup.inbox_dir / subdir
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
        is_cfg_admin = user_id in self.admin_user_ids
        rec = self.db.get_line_user(user_id)

        if is_cfg_admin:
            name, pic = "", ""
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

        if not self.admin_user_ids:
            return self.db.upsert_line_user_request(
                user_id, display_name="成員", default_status="approved", default_role="admin"
            )

        name, pic = "", ""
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
        name = user.get("display_name") or "朋友"

        if status == "revoked":
            card = self._build_toast_card(
                accent=GH_CLAY,
                badge="🏡 家庭私人相簿",
                title="目前尚未開放存取",
                subtitle="這裡是家人的私人相簿空間，若需要重新開啟權限，請直接跟家裡的管理員說一聲喔！",
            )
            self.reply(reply_token, [card], attach_qr=False)
            return

        now = int(time.time())
        if now - int(user.get("last_notified_at") or 0) >= 600:
            self.db.mark_line_user_notified(uid)
            self._push_to_admins([self._build_approval_request_card(user)])

        pending_card = self._build_toast_card(
            accent=GH_HONEY,
            badge="⏳ 等待管理員審核",
            title=f"{name}，已幫你送出申請囉！",
            subtitle="管理員已經收到通知，按一下同意後你馬上就會收到歡迎卡片，到時候就能一起翻看家庭回憶與存照片！",
        )
        self.reply(reply_token, [pending_card], attach_qr=False)

    def _build_approval_request_card(self, user: dict[str, Any]) -> dict[str, Any]:
        """吉卜力暖色系新家人申請審核卡（字體清晰、按鈕大好按）。"""
        uid = user["user_id"]
        name = user.get("display_name") or "新成員"
        pic = user.get("picture_url") or ""
        req_time = datetime.fromtimestamp(int(user.get("requested_at") or time.time())).strftime("%m/%d %H:%M")

        bubble: dict[str, Any] = {
            "type": "bubble",
            "size": "mega",
            "styles": {
                "body": {"backgroundColor": GH_BG},
                "footer": {"backgroundColor": GH_BG, "separator": True, "separatorColor": GH_BORDER},
            },
            "body": {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "20px",
                "spacing": "md",
                "contents": [
                    {"type": "text", "text": "🔔 有家人想加入家庭相簿", "size": "xs", "weight": "bold", "color": GH_HONEY},
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "spacing": "md",
                        "alignItems": "center",
                        "contents": [
                            *(
                                [{"type": "image", "url": pic, "size": "sm", "aspectRatio": "1:1", "aspectMode": "cover", "flex": 0}]
                                if pic.startswith("https://")
                                else []
                            ),
                            {
                                "type": "box",
                                "layout": "vertical",
                                "flex": 1,
                                "contents": [
                                    {"type": "text", "text": name, "size": "xl", "weight": "bold", "color": GH_INK, "wrap": True},
                                    {"type": "text", "text": f"申請時間：{req_time}", "size": "sm", "color": GH_INK_SUB, "margin": "xs"},
                                ],
                            },
                        ],
                    },
                    {
                        "type": "text",
                        "text": "請選擇要給他的使用權限（推薦「看照片＋傳照片」，安全又不怕誤刪）：",
                        "size": "sm",
                        "color": GH_INK_SUB,
                        "wrap": True,
                    },
                ],
            },
            "footer": {
                "type": "box",
                "layout": "vertical",
                "spacing": "sm",
                "paddingAll": "14px",
                "contents": [
                    {
                        "type": "button",
                        "style": "primary",
                        "color": GH_FOREST,
                        "height": "md",
                        "action": {"type": "postback", "label": "✅ 同意（看照片＋傳照片）", "data": f"action=admin_approve&uid={uid}&role=viewer"},
                    },
                    {
                        "type": "button",
                        "style": "primary",
                        "color": GH_TEAL,
                        "height": "md",
                        "action": {"type": "postback", "label": "⭐ 同意（完整權限：可整理刪除）", "data": f"action=admin_approve&uid={uid}&role=editor"},
                    },
                    {
                        "type": "button",
                        "style": "secondary",
                        "color": GH_SURFACE,
                        "height": "sm",
                        "action": {"type": "postback", "label": "暫不開放", "data": f"action=admin_reject&uid={uid}"},
                    },
                ],
            },
        }
        return {"type": "flex", "altText": f"🔔 家人申請加入相簿：{name}", "contents": bubble}

    def _build_group_approval_card(self, grp: dict[str, Any]) -> dict[str, Any]:
        """推送給管理員的 LINE 家庭群組開通審核卡片。"""
        gid = grp["group_id"]
        gname = grp.get("group_name") or "LINE 家庭群組"
        return self._build_toast_card(
            accent=GH_HONEY,
            badge="🏡 群組相簿開通申請",
            title=f"群組「{gname}」想啟用出遊相簿",
            subtitle="同意後，群組裡大家傳的每張出遊照片與影片都會自動依日期與當日行程名稱存進家裡 NAS！",
            buttons=[
                {"type": "button", "style": "primary", "color": GH_FOREST, "height": "md", "action": {"type": "postback", "label": "✅ 同意開通此家庭群組", "data": f"action=admin_group_approve&gid={gid}"}},
                {"type": "button", "style": "secondary", "color": GH_SURFACE, "height": "sm", "action": {"type": "postback", "label": "❌ 拒絕並退出群組", "data": f"action=admin_group_reject&gid={gid}"}},
            ],
        )

    def _schedule_group_album_prompt(self, scope_id: str, push_target: str | None = None) -> None:
        """群組或個人聊天連續傳多張照片時，於最後一張後 3 秒推送 1 張『選擇現有目錄或新建相簿』詢問卡。"""
        target = push_target or (scope_id[5:] if scope_id.startswith("user:") else scope_id)
        with self._group_batch_lock:
            old_timer = self._group_prompt_timers.pop(scope_id, None)
            if old_timer is not None:
                old_timer.cancel()
            if self.group_prompt_delay_seconds > 0:
                t = threading.Timer(self.group_prompt_delay_seconds, self._push_group_album_picker, args=(scope_id, target))
                t.daemon = True
                self._group_prompt_timers[scope_id] = t
                t.start()

    def _build_group_album_picker_card(self, group_id: str) -> dict[str, Any] | None:
        """建立『存入 NAS 前先選相簿目錄』卡片：清楚列出「現有目錄」與「新建相簿目錄」。"""
        pending = self.db.get_pending_group_media(group_id)
        if not pending:
            return None
        photos_n = sum(1 for p in pending if p["media_kind"] != "video")
        videos_n = sum(1 for p in pending if p["media_kind"] == "video")
        cnt_parts = []
        if photos_n:
            cnt_parts.append(f"{photos_n} 張相片")
        if videos_n:
            cnt_parts.append(f"{videos_n} 支影片")
        cnt_txt = "、".join(cnt_parts) or f"{len(pending)} 個檔案"

        today = datetime.now().strftime("%Y-%m-%d")
        ym = today[:7]
        grp = self.db.get_line_group(group_id) or {}

        # 組合「現有目錄」選項清單（當日進行中行程 + 最近現有出遊目錄 + 標準日期目錄）
        choices: list[dict[str, str]] = []
        seen_labels: set[str] = set()

        if grp.get("active_trip_name") and grp.get("active_trip_date"):
            lbl = f"{grp['active_trip_date']} {grp['active_trip_name']}"
            seen_labels.add(lbl)
            choices.append({
                "kind": "trip",
                "trip_date": str(grp["active_trip_date"]),
                "trip_name": str(grp["active_trip_name"]),
                "label": lbl,
            })

        for tr in self.db.list_trips():
            if len(choices) >= 3:
                break
            lbl = str(tr["trip_name"])
            if lbl in seen_labels:
                continue
            seen_labels.add(lbl)
            m_tr = re.match(r"^(\d{4}-\d{2}-\d{2})\s+(.+)$", lbl)
            if m_tr:
                choices.append({"kind": "trip", "trip_date": m_tr.group(1), "trip_name": m_tr.group(2), "label": lbl})
            else:
                choices.append({"kind": "trip", "trip_date": str(tr.get("trip_date") or today), "trip_name": lbl, "label": lbl})

        # 固定附上「現有日期目錄（YYYY-MM）」選項
        choices.append({"kind": "date_only", "trip_date": today, "trip_name": "", "label": f"依日期目錄（{ym}）"})
        self.db.set_kv(f"grp_choices:{group_id}", json.dumps(choices, ensure_ascii=False))

        buttons: list[dict[str, Any]] = [
            {
                "type": "button",
                "style": "primary",
                "color": GH_TERRACOTTA,
                "height": "md",
                "action": {"type": "postback", "label": "➕ 新建出遊相簿目錄", "data": f"action=grp_new&gid={group_id}"},
            }
        ]
        for idx, ch in enumerate(choices):
            if ch["kind"] == "trip":
                short_lbl = ch["label"][:18] + ("…" if len(ch["label"]) > 18 else "")
                btn_lbl = f"📂 {short_lbl}"
                btn_color = GH_FOREST
            else:
                btn_lbl = f"📅 現有日期目錄（{ym}）"
                btn_color = GH_TEAL
            buttons.append({
                "type": "button",
                "style": "primary",
                "color": btn_color,
                "height": "sm",
                "action": {"type": "postback", "label": btn_lbl, "data": f"action=grp_pick&gid={group_id}&i={idx}"},
            })

        buttons.append({
            "type": "button",
            "style": "secondary",
            "color": GH_SURFACE,
            "height": "sm",
            "action": {"type": "postback", "label": "🗑️ 這次先不存（清空暫存）", "data": f"action=grp_discard&gid={group_id}"},
        })

        return self._build_toast_card(
            accent=GH_HONEY,
            badge=f"🗂️ 收到 {cnt_txt}（尚未存入 NAS）",
            title="請問要存到哪一個相簿目錄？",
            subtitle="可直接點選下方「📂 現有目錄」，或點「➕ 新建出遊相簿目錄」幫這趟出遊命名，選好後會立刻自動去重存進家裡 NAS！",
            buttons=buttons,
            size="mega",
        )

    def _push_group_album_picker(self, scope_id: str, push_target: str | None = None) -> None:
        with self._group_batch_lock:
            self._group_prompt_timers.pop(scope_id, None)
        card = self._build_group_album_picker_card(scope_id)
        if card:
            target = push_target or (scope_id[5:] if scope_id.startswith("user:") else scope_id)
            self.push(target, [card])

    def _commit_group_pending_to_nas(
        self,
        group_id: str,
        *,
        trip_name: str = "",
        trip_date: str = "",
    ) -> dict[str, Any]:
        """將群組暫存的所有照片／影片正式歸檔至指定 NAS 目錄並清空暫存佇列。"""
        pending = self.db.get_pending_group_media(group_id)
        photos = 0
        videos = 0
        duplicates = 0
        errors = 0
        cover_id: int | None = None
        last_cat = ""

        clean_trip = sanitize_trip_folder_name(trip_name)
        eff_date = trip_date or datetime.now().strftime("%Y-%m-%d")

        for row in pending:
            p = Path(row["file_path"])
            if not p.is_file():
                continue
            try:
                res = self.backup.ingest_file(
                    p,
                    source_label="line_group",
                    trip_name=clean_trip,
                    trip_date=eff_date,
                    source_group_id=group_id if clean_trip else "",
                )
                if res.get("status") == "archived":
                    last_cat = str(res.get("category") or last_cat)
                    if res.get("media_kind") == "video":
                        videos += 1
                    else:
                        photos += 1
                        if cover_id is None:
                            cover_id = int(res["id"])
                elif res.get("status") == "duplicate":
                    duplicates += 1
                else:
                    errors += 1
            except Exception as exc:
                errors += 1
                print(f"[LineBot] group commit error: {exc}", flush=True)

        self.db.clear_pending_group_media(group_id)
        self.db.set_group_awaiting_album(group_id, 0)
        if clean_trip:
            self.db.set_group_active_trip(group_id, eff_date, clean_trip)

        # 清理空暫存資料夾
        safe_gid = re.sub(r"[^A-Za-z0-9_-]", "_", group_id)[:40]
        stage_dir = self.backup.inbox_dir / "group_pending" / safe_gid
        try:
            if stage_dir.is_dir() and not any(stage_dir.iterdir()):
                stage_dir.rmdir()
        except OSError:
            pass

        trip_label = f"{eff_date} {clean_trip}" if clean_trip else f"日期目錄（{eff_date[:7]}）"
        return {
            "photos": photos,
            "videos": videos,
            "duplicates": duplicates,
            "errors": errors,
            "cover_id": cover_id,
            "category": last_cat,
            "trip_label": trip_label,
            "folder_seg": f"{eff_date}_{clean_trip}" if clean_trip else eff_date[:7],
        }

    def _discard_group_pending(self, group_id: str) -> int:
        pending = self.db.get_pending_group_media(group_id)
        removed = 0
        for row in pending:
            p = Path(row["file_path"])
            try:
                if p.is_file():
                    p.unlink()
                    removed += 1
            except OSError:
                pass
        self.db.clear_pending_group_media(group_id)
        self.db.set_group_awaiting_album(group_id, 0)
        return removed

    def _build_group_saved_card(self, res: dict[str, Any], *, moved_extra: int = 0) -> dict[str, Any]:
        parts = []
        if res["photos"]:
            parts.append(f"{res['photos']} 張相片")
        if res["videos"]:
            parts.append(f"{res['videos']} 支影片")
        added_txt = "、".join(parts) if parts else "0 個新檔案"
        dup_txt = f"（自動略過 {res['duplicates']} 檔重複）" if res["duplicates"] else ""
        extra_txt = f"\n✨ 並已自動把今天稍早的 {moved_extra} 個檔案一併歸入此相簿！" if moved_extra > 0 else ""
        return self._build_toast_card(
            accent=GH_FOREST,
            badge="☁️ 已安心存入家裡 NAS",
            title=f"📁 {res['trip_label']}",
            subtitle=f"共存入 {added_txt}{dup_txt}\n存放位置：{res['category'] or res['folder_seg']}{extra_txt}",
            hero_media_id=res.get("cover_id"),
            size="mega",
        )

    def _handle_group_postback(self, group_id: str, reply_token: str, data: str, *, is_admin: bool = False, attach_qr: bool = False) -> None:
        qs = urllib.parse.parse_qs(data)
        action = (qs.get("action") or [""])[0]

        if action == "grp_new":
            pending = self.db.get_pending_group_media(group_id)
            self.db.set_group_awaiting_album(group_id, int(time.time()) + 900)
            today = datetime.now().strftime("%Y-%m-%d")
            cnt_note = f"剛剛暫存的 {len(pending)} 個檔案會立刻全部存進去！" if pending else "接下來今天傳的照片都會存進這個新相簿！"
            card = self._build_toast_card(
                accent=GH_TERRACOTTA,
                badge="✏️ 新建出遊相簿目錄",
                title="請直接輸入新的相簿名稱！",
                subtitle=f"例如直接打：淡水老街一日遊\n（系統會自動加上日期「{today}_淡水老街一日遊」，{cnt_note}）",
                buttons=[
                    {"type": "button", "style": "secondary", "color": GH_SURFACE, "height": "sm", "action": {"type": "postback", "label": "取消新建，回上一步選擇", "data": f"action=grp_cancel_new&gid={group_id}"}}
                ],
            )
            self.reply(reply_token, [card], is_admin=is_admin, attach_qr=attach_qr)
            return

        if action == "grp_cancel_new":
            self.db.set_group_awaiting_album(group_id, 0)
            picker = self._build_group_album_picker_card(group_id)
            if picker:
                self.reply(reply_token, [picker], is_admin=is_admin, attach_qr=attach_qr)
            else:
                self.reply(reply_token, [self._build_toast_card(accent=GH_TEAL, badge="🌿 已取消", title="已取消新建相簿命名", subtitle="之後有需要隨時再輸入「行程 名稱」即可。", size="kilo")], is_admin=is_admin, attach_qr=attach_qr)
            return

        if action == "grp_discard":
            n = self._discard_group_pending(group_id)
            self.reply(
                reply_token,
                [self._build_toast_card(accent=GH_INK_SUB, badge="🗑️ 已清空暫存", title=f"已取消存檔（共移除 {n} 個暫存檔）", subtitle="這批照片未存入家裡 NAS，不佔空間喔！", size="kilo")],
                is_admin=is_admin,
                attach_qr=attach_qr,
            )
            return

        if action == "grp_pick":
            idx_s = (qs.get("i") or [""])[0]
            pending = self.db.get_pending_group_media(group_id)
            if not pending:
                self.reply(
                    reply_token,
                    [self._build_toast_card(accent=GH_HONEY, badge="🌿 提醒", title="這批照片已經存好囉！", subtitle="目前沒有尚未歸檔的暫存照片。", size="kilo")],
                    is_admin=is_admin,
                    attach_qr=attach_qr,
                )
                return
            raw_choices = self.db.get_kv(f"grp_choices:{group_id}")
            try:
                choices = json.loads(raw_choices) if raw_choices else []
            except Exception:
                choices = []
            idx = int(idx_s) if idx_s.isdigit() else -1
            if idx < 0 or idx >= len(choices):
                picker = self._build_group_album_picker_card(group_id)
                if picker:
                    self.reply(reply_token, [picker], is_admin=is_admin, attach_qr=attach_qr)
                return
            ch = choices[idx]
            if ch["kind"] == "trip":
                res = self._commit_group_pending_to_nas(group_id, trip_name=ch["trip_name"], trip_date=ch["trip_date"])
            else:
                res = self._commit_group_pending_to_nas(group_id, trip_name="", trip_date=ch["trip_date"])
            self.reply(reply_token, [self._build_group_saved_card(res)], is_admin=is_admin, attach_qr=attach_qr)
            return

    def _handle_group_event(self, ev: dict[str, Any], group_id: str, user_id: str, reply_token: str) -> None:
        """處理 LINE 家庭群組事件：收到照片先暫存並詢問選擇「現有目錄」或「新建相簿目錄」，選好後正式存進 NAS。"""
        ev_type = ev.get("type")
        is_admin = bool(user_id and user_id in self.admin_user_ids)
        grp = self.db.get_line_group(group_id)

        if ev_type == "join":
            gname = self._fetch_group_name(group_id) or "家庭群組"
            grp = self.db.upsert_line_group(group_id, group_name=gname, default_status="pending")
            self._push_to_admins([self._build_group_approval_card(grp)])
            if reply_token:
                card = self._build_toast_card(
                    accent=GH_FOREST,
                    badge="🌿 家庭相簿小幫手報到",
                    title=f"哈囉「{gname}」的大家！",
                    subtitle=(
                        "已通知管理員開通這個群組。\n"
                        "開通後，大家傳照片到群組時我會先詢問要存進「現有目錄」或「新建相簿目錄」，確認後就幫大家自動存進家裡 NAS！"
                    ),
                )
                self.reply(reply_token, [card], attach_qr=False)
            return

        if grp is None:
            gname = self._fetch_group_name(group_id) or "家庭群組"
            grp = self.db.upsert_line_group(
                group_id,
                group_name=gname,
                default_status="approved" if is_admin else "pending",
                approved_by=user_id if is_admin else "",
            )

        if grp["status"] == "revoked":
            return

        if grp["status"] != "approved":
            if is_admin:
                grp = self.db.set_line_group_status(group_id, "approved", actor=user_id) or grp
            else:
                if ev_type == "message" and (ev.get("message") or {}).get("type") in ("image", "video"):
                    self._push_to_admins([self._build_group_approval_card(grp)])
                return

        # 處理群組內的按鈕點擊（選擇現有目錄／新建目錄／捨棄暫存）
        if ev_type == "postback" and reply_token:
            self._handle_group_postback(group_id, reply_token, ev.get("postback", {}).get("data", ""))
            return

        if ev_type != "message":
            return

        msg = ev.get("message") or {}
        mtype = msg.get("type")
        today = datetime.now().strftime("%Y-%m-%d")

        # 1) 群組收到相片／影片 → 先下載暫存到 group_pending（尚未入庫 NAS），4 秒後推送「現有目錄 / 新建目錄」詢問卡！
        if mtype in ("image", "video"):
            default_ext = ".jpg" if mtype == "image" else ".mp4"
            safe_gid = re.sub(r"[^A-Za-z0-9_-]", "_", group_id)[:40]
            try:
                staged = self._download_line_media(msg["id"], default_ext, subdir=f"group_pending/{safe_gid}")
                mk = "video" if mtype == "video" else "photo"
                self.db.add_pending_group_media(group_id, str(staged), mk, staged.stat().st_size)
                self._schedule_group_album_prompt(group_id)
            except Exception as exc:
                print(f"[LineBot] stage group media error: {exc}", flush=True)
            return

        if mtype != "text" or not reply_token:
            return

        text = (msg.get("text") or "").strip()
        low = text.lower()

        # 2) 明確指令設定／新建出遊行程（例如：行程 淡水老街一日遊、#阿里山賞櫻）→ 立刻存入暫存照片＋搬移今日稍早照片
        parsed_trip = parse_trip_command(text)
        if parsed_trip is not None:
            t_date, t_name = parsed_trip
            pending = self.db.get_pending_group_media(group_id)
            if pending:
                res = self._commit_group_pending_to_nas(group_id, trip_name=t_name, trip_date=t_date)
                moved_res = self.backup.move_group_day_to_trip(group_id, t_date, t_name)
                self.reply(reply_token, [self._build_group_saved_card(res, moved_extra=int(moved_res.get("moved") or 0))], attach_qr=False)
            else:
                self.db.set_group_active_trip(group_id, t_date, t_name)
                self.db.set_group_awaiting_album(group_id, 0)
                moved_res = self.backup.move_group_day_to_trip(group_id, t_date, t_name)
                trip_label = f"{t_date} {t_name}"
                moved_cnt = int(moved_res.get("moved") or 0)
                extra = (
                    f"\n✨ 已自動將今天稍早存的 {moved_cnt} 個檔案歸類進「{t_date}_{t_name}」資料夾！"
                    if moved_cnt > 0
                    else "\n接下來群組傳照片時，這個目錄會出現在最前面讓大家一鍵存入喔！"
                )
                card = self._build_toast_card(
                    accent=GH_FOREST,
                    badge="🗺️ 已建立出遊相簿目錄",
                    title=trip_label,
                    subtitle=f"📁 資料夾：{t_date}_{t_name}{extra}",
                )
                self.reply(reply_token, [card], attach_qr=False)
            return

        # 3) 若剛點過「➕ 新建出遊相簿目錄」，直接把使用者打的名稱當作新相簿名並立刻存進 NAS！
        if int(grp.get("awaiting_album_until") or 0) > int(time.time()):
            if text in ("取消", "算了", "不要"):
                self.db.set_group_awaiting_album(group_id, 0)
                self.reply(reply_token, [self._build_toast_card(accent=GH_TEAL, badge="🌿 已取消", title="已取消新建相簿", subtitle="暫存照片仍保留著，需要時可打「待存」重新選擇目錄。", size="kilo")], attach_qr=False)
                return
            if "\n" not in text and 1 <= len(text) <= 40:
                m_date = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})\s+(.+)$", text)
                if m_date:
                    yr, mo, dy, name_part = m_date.groups()
                    t_date = f"{yr}-{int(mo):02d}-{int(dy):02d}"
                    t_name = sanitize_trip_folder_name(name_part)
                else:
                    t_date = today
                    t_name = sanitize_trip_folder_name(text)
                if t_name:
                    pending = self.db.get_pending_group_media(group_id)
                    if pending:
                        res = self._commit_group_pending_to_nas(group_id, trip_name=t_name, trip_date=t_date)
                        self.reply(reply_token, [self._build_group_saved_card(res)], attach_qr=False)
                    else:
                        self.db.set_group_active_trip(group_id, t_date, t_name)
                        self.db.set_group_awaiting_album(group_id, 0)
                        self.reply(
                            reply_token,
                            [self._build_toast_card(accent=GH_FOREST, badge="🗺️ 已建立新相簿目錄", title=f"{t_date} {t_name}", subtitle="接下來群組傳照片時，就會顯示這個新相簿讓大家一鍵存入！")],
                            attach_qr=False,
                        )
                    return

        # 4) 重新叫出「待存相片目錄選擇卡」
        if any(k in low for k in ("待存", "還沒存", "選目錄", "選相簿")):
            picker = self._build_group_album_picker_card(group_id)
            if picker:
                self.reply(reply_token, [picker], attach_qr=False)
            else:
                self.reply(reply_token, [self._build_toast_card(accent=GH_TEAL, badge="🌿 目前沒有待存照片", title="所有照片都已存進相簿囉", subtitle="傳照片進群組後，我就會自動詢問要存哪個目錄！", size="kilo")], attach_qr=False)
            return

        # 5) 管理員手動開通群組確認
        if is_admin and any(k in low for k in ("開通群組", "啟用群組")):
            gname = grp.get("group_name") or "家庭群組"
            card = self._build_toast_card(
                accent=GH_FOREST,
                badge="✅ 群組相簿已啟用",
                title=f"「{gname}」開始自動收集回憶！",
                subtitle="以後大家傳照片到群組時，我會先詢問要存進「現有目錄」還是「新建出遊相簿目錄」，選好後立即自動去重存進家裡 NAS！",
            )
            self.reply(reply_token, [card], attach_qr=False)
            return

        # 6) 查詢目前行程或結束行程
        if any(k in low for k in ("結束行程", "清除行程", "取消行程")):
            self.db.set_group_active_trip(group_id, "", "")
            self.db.set_group_awaiting_album(group_id, 0)
            card = self._build_toast_card(
                accent=GH_TEAL,
                badge="🌿 已重置行程設定",
                title="已結束目前的預設出遊目錄",
                subtitle="下次傳照片時依然可以自由選擇現有目錄或新建目錄！",
                size="kilo",
            )
            self.reply(reply_token, [card], attach_qr=False)
            return

        if text in ("行程", "今日行程", "出遊行程", "行程清單", "出遊清單"):
            cur = f"最近使用：{grp['active_trip_date']} {grp['active_trip_name']}" if grp.get("active_trip_name") else "尚未建立出遊行程"
            recent_trips = self.db.list_trips()[:5]
            hist = "\n".join(f"• {tr['trip_name']}（{tr['count']} 張）" for tr in recent_trips) if recent_trips else "尚無出遊行程紀錄"
            card = self._build_toast_card(
                accent=GH_TEAL,
                badge="🗺️ 家庭出遊相簿目錄",
                title=cur,
                subtitle=f"現有出遊目錄：\n{hist}\n\n💡 傳照片到群組後會自動詢問要存進現有目錄或新建目錄！",
            )
            self.reply(reply_token, [card], attach_qr=False)
            return

        # 其餘群組日常聊天完全靜音，絕不打擾家人對話！

    def _build_family_management_carousel(self, admin_uid: str) -> dict[str, Any]:
        """溫暖繪本風家庭成員管理橫向卡片（僅管理員可見）。"""
        users = self.db.list_line_users()
        counts = self.db.count_line_users_by_status()

        summary_card: dict[str, Any] = {
            "type": "bubble",
            "size": "mega",
            "styles": {
                "body": {"backgroundColor": GH_MEADOW},
                "footer": {"backgroundColor": GH_MEADOW, "separator": True, "separatorColor": "#D1E2D1"},
            },
            "body": {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "22px",
                "spacing": "md",
                "contents": [
                    {"type": "text", "text": "🏡 家庭相簿成員", "size": "xs", "weight": "bold", "color": GH_FOREST},
                    {"type": "text", "text": "家人授權管理", "size": "xl", "weight": "bold", "color": GH_INK},
                    {
                        "type": "text",
                        "text": f"✅ 已加入：{counts['approved']} 位\n⏳ 等待同意：{counts['pending']} 位\n🚫 未開放：{counts['revoked']} 位",
                        "size": "md",
                        "color": GH_INK,
                        "wrap": True,
                        "lineSpacing": "6px",
                    },
                    {
                        "type": "text",
                        "text": "往右滑可以管理每位家人；把本官方帳號分享給家人加入後，就會自動通知你審核。",
                        "size": "sm",
                        "color": GH_INK_SUB,
                        "wrap": True,
                    },
                ],
            },
            "footer": {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "14px",
                "contents": [
                    {
                        "type": "button",
                        "style": "primary",
                        "color": GH_TEAL,
                        "height": "md",
                        "action": {"type": "uri", "label": "📖 在網頁版管理成員", "uri": self._web_url("mode=backup", role="admin", uid=admin_uid)},
                    }
                ],
            },
        }

        bubbles: list[dict[str, Any]] = [summary_card]
        for u in users[:9]:
            uid = u["user_id"]
            name = u.get("display_name") or "家人"
            status = u.get("status") or "pending"
            role = u.get("role") or "viewer"
            is_mgr = role == "admin"
            badge_color = GH_HONEY if status == "pending" else (GH_CLAY if status == "revoked" else (GH_TEAL if is_mgr else GH_FOREST))
            status_txt = ROLE_LABELS.get(role, role) if status == "approved" else STATUS_LABELS.get(status, status)

            btns: list[dict[str, Any]] = []
            if is_mgr:
                btns.append({"type": "text", "text": "👑 最高管理員（本人）", "size": "sm", "color": GH_INK_MUTE, "align": "center"})
            elif status == "pending":
                btns.append({"type": "button", "style": "primary", "color": GH_FOREST, "height": "md", "action": {"type": "postback", "label": "✅ 同意（看＋傳照片）", "data": f"action=admin_approve&uid={uid}&role=viewer"}})
                btns.append({"type": "button", "style": "primary", "color": GH_TEAL, "height": "sm", "action": {"type": "postback", "label": "⭐ 同意（完整權限）", "data": f"action=admin_approve&uid={uid}&role=editor"}})
                btns.append({"type": "button", "style": "secondary", "color": GH_SURFACE, "height": "sm", "action": {"type": "postback", "label": "暫不開放", "data": f"action=admin_reject&uid={uid}"}})
            elif status == "approved":
                if role == "viewer":
                    btns.append({"type": "button", "style": "primary", "color": GH_TEAL, "height": "sm", "action": {"type": "postback", "label": "⭐ 改為完整權限", "data": f"action=admin_role&uid={uid}&role=editor"}})
                else:
                    btns.append({"type": "button", "style": "secondary", "color": GH_SURFACE, "height": "sm", "action": {"type": "postback", "label": "🌿 改為看＋傳照片", "data": f"action=admin_role&uid={uid}&role=viewer"}})
                btns.append({"type": "button", "style": "primary", "color": GH_CLAY, "height": "sm", "action": {"type": "postback", "label": "🚫 暫停權限", "data": f"action=admin_revoke&uid={uid}"}})
            else:
                btns.append({"type": "button", "style": "primary", "color": GH_FOREST, "height": "md", "action": {"type": "postback", "label": "↩️ 重新開放加入", "data": f"action=admin_approve&uid={uid}&role=viewer"}})

            m_bubble: dict[str, Any] = {
                "type": "bubble",
                "size": "mega",
                "styles": {
                    "body": {"backgroundColor": GH_BG},
                    "footer": {"backgroundColor": GH_BG, "separator": True, "separatorColor": GH_BORDER},
                },
                "body": {
                    "type": "box",
                    "layout": "vertical",
                    "paddingAll": "18px",
                    "spacing": "xs",
                    "contents": [
                        {"type": "text", "text": status_txt, "size": "xs", "weight": "bold", "color": badge_color},
                        {"type": "text", "text": name, "size": "xl", "weight": "bold", "color": GH_INK, "wrap": True, "margin": "xs"},
                    ],
                },
                "footer": {
                    "type": "box",
                    "layout": "vertical",
                    "spacing": "sm",
                    "paddingAll": "12px",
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

        return {"type": "flex", "altText": f"👨‍👩‍👧‍👦 家人管理（已加入 {counts['approved']} 位）", "contents": {"type": "carousel", "contents": bubbles}}

    # ------------------------------------------------------------------
    # 吉卜力溫暖繪本風 Flex Message 元件庫（視窗平衡字體）
    # ------------------------------------------------------------------

    def _build_photo_bubble(
        self,
        item: dict[str, Any],
        *,
        badge_text: str = "☀️ 溫暖回憶",
        badge_color: str = GH_TERRACOTTA,
        size: str = "mega",
        role: str = "admin",
        uid: str = "web_admin",
    ) -> dict[str, Any]:
        """像吉卜力手繪明信片一樣的相片卡：大字好讀、資訊純淨、按鈕好按。"""
        mid = int(item["id"])
        ym = item.get("exif_ym") or ""
        yr = item.get("exif_year") or (ym[:4] if len(ym) >= 4 else "")
        date_title = fmt_human_ym(ym, yr)
        ago = years_ago_tag(yr)
        tag_label = f"{badge_text} · {ago}" if ago else badge_text
        cam = (item.get("camera_model") or "").strip() or "家庭珍藏相片"
        size_s = fmt_size(int(item.get("size") or 0))
        meta_line = f"📷 {cam} · {size_s}"
        is_fav = bool(item.get("favorite"))
        open_url = self._web_url(f"open={mid}", role=role, uid=uid)

        fav_btn: dict[str, Any] = {
            "type": "button",
            "style": "primary" if is_fav else "secondary",
            "color": GH_ROSE if is_fav else GH_SURFACE,
            "height": "md",
            "action": {"type": "postback", "label": "❤️ 已是最愛" if is_fav else "🤍 加入最愛", "data": f"action=fav&id={mid}"},
        }

        can_delete = role in ("admin", "editor")
        second_btn: dict[str, Any] = (
            {
                "type": "button",
                "style": "secondary",
                "color": GH_SURFACE,
                "height": "md",
                "action": {"type": "postback", "label": "🗑️ 先移待刪", "data": f"action=trash&id={mid}"},
            }
            if can_delete
            else {
                "type": "button",
                "style": "primary",
                "color": GH_TEAL,
                "height": "md",
                "action": {"type": "uri", "label": "🔍 看大圖", "uri": open_url},
            }
        )

        bubble: dict[str, Any] = {
            "type": "bubble",
            "size": size,
            "styles": {
                "body": {"backgroundColor": GH_BG},
                "footer": {"backgroundColor": GH_BG, "separator": True, "separatorColor": GH_BORDER},
            },
            "body": {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "paddingAll": "18px",
                "contents": [
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "alignItems": "center",
                        "contents": [
                            {"type": "text", "text": tag_label, "size": "xs", "weight": "bold", "color": badge_color, "flex": 1},
                            {"type": "text", "text": "點相片看原圖 ↗", "size": "xs", "color": GH_INK_MUTE, "align": "end"},
                        ],
                    },
                    {"type": "text", "text": date_title, "weight": "bold", "size": "xl", "color": GH_INK, "margin": "sm"},
                    {"type": "text", "text": meta_line, "size": "sm", "color": GH_INK_SUB, "maxLines": 1, "margin": "xs"},
                ],
            },
            "footer": {
                "type": "box",
                "layout": "horizontal",
                "spacing": "sm",
                "paddingAll": "12px",
                "contents": [fav_btn, second_btn],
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
                "backgroundColor": GH_SURFACE,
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
        next_label: str = "🌿 再看 5 張新照片",
        role: str = "admin",
        uid: str = "web_admin",
    ) -> dict[str, Any]:
        """5 張暖色系明信片滑動輪播 ＋ 1 張草原探索終點卡。"""
        bubbles = [
            self._build_photo_bubble(it, badge_text=badge_text, badge_color=badge_color, size="mega", role=role, uid=uid)
            for it in items[:5]
        ]

        end_card: dict[str, Any] = {
            "type": "bubble",
            "size": "mega",
            "styles": {"body": {"backgroundColor": GH_MEADOW}},
            "body": {
                "type": "box",
                "layout": "vertical",
                "justifyContent": "center",
                "spacing": "md",
                "paddingAll": "24px",
                "contents": [
                    {"type": "text", "text": "🌿", "size": "3xl", "align": "center"},
                    {"type": "text", "text": more_title, "weight": "bold", "size": "xl", "color": GH_INK, "align": "center", "wrap": True},
                    {"type": "text", "text": more_sub, "size": "sm", "color": GH_INK_SUB, "align": "center", "wrap": True},
                    {
                        "type": "button",
                        "style": "primary",
                        "color": GH_FOREST,
                        "height": "md",
                        "margin": "lg",
                        "action": {"type": "postback", "label": next_label, "data": next_postback},
                    },
                    {
                        "type": "button",
                        "style": "primary",
                        "color": GH_TEAL,
                        "height": "md",
                        "action": {"type": "uri", "label": "📖 打開完整相簿", "uri": self._web_url(web_query, role=role, uid=uid)},
                    },
                ],
            },
        }
        bubbles.append(end_card)
        return {"type": "flex", "altText": alt_text, "contents": {"type": "carousel", "contents": bubbles}}

    def _build_photo_flex(self, item: dict[str, Any], title_prefix: str = "☀️ 溫暖回憶") -> dict[str, Any]:
        bubble = self._build_photo_bubble(item, badge_text=title_prefix, badge_color=GH_TERRACOTTA, size="mega")
        return {"type": "flex", "altText": title_prefix, "contents": bubble}

    def _build_years_hub(self, *, role: str = "admin", uid: str = "web_admin") -> dict[str, Any]:
        """溫暖歲月回憶錄：3 欄大字年份方塊，一點就看該年照片。"""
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
                        "backgroundColor": GH_SURFACE,
                        "cornerRadius": "14px",
                        "paddingAll": "12px",
                        "alignItems": "center",
                        "flex": 1,
                        "action": {"type": "postback", "label": f"{y['year']} 年", "data": f"action=year&year={y['year']}"},
                        "contents": [
                            {"type": "text", "text": str(y["year"]), "weight": "bold", "size": "lg", "color": GH_INK},
                            {"type": "text", "text": f"{y['count']:,} 張", "size": "xs", "color": GH_INK_SUB, "margin": "xs"},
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
                "body": {"backgroundColor": GH_BG},
                "footer": {"backgroundColor": GH_BG, "separator": True, "separatorColor": GH_BORDER},
            },
            "body": {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "20px",
                "contents": [
                    {"type": "text", "text": "📖 歲月回憶錄", "size": "xs", "weight": "bold", "color": GH_TEAL},
                    {"type": "text", "text": "想看哪一年的照片？", "weight": "bold", "size": "xl", "color": GH_INK, "margin": "xs"},
                    {
                        "type": "text",
                        "text": f"收錄 {yr_range} · 直接點下面年份，或打字輸入如「2011-05」也能找喔！",
                        "size": "sm",
                        "color": GH_INK_SUB,
                        "wrap": True,
                        "margin": "xs",
                    },
                    *grid_rows,
                ],
            },
            "footer": {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "14px",
                "contents": [
                    {
                        "type": "button",
                        "style": "primary",
                        "color": GH_TEAL,
                        "height": "md",
                        "action": {"type": "uri", "label": "📖 打開完整年份相簿", "uri": self._web_url("mode=year", role=role, uid=uid)},
                    }
                ],
            },
        }
        return {"type": "flex", "altText": "📖 選年份翻閱回憶", "contents": bubble}

    def _build_status_dashboard(self, *, role: str = "admin", uid: str = "web_admin") -> dict[str, Any]:
        """溫暖小屋風 NAS 空間與備份小管家（字體舒展、按鈕一目了然）。"""
        st = self.db.get_summary_stats()
        disk = shutil.disk_usage(self.photo_root)
        used_pct = max(2, min(98, int(round((disk.used / disk.total) * 100)))) if disk.total > 0 else 10
        free_pct = max(2, 100 - used_pct)
        pending = self.backup.count_inbox_pending()
        runs = self.db.recent_backup_runs(limit=1)
        last_run = f"{runs[0]['run_at']}（+{runs[0]['archived_photos']}照 / +{runs[0]['archived_videos']}影）" if runs else "尚無自動備份紀錄"
        is_admin = role == "admin"

        def _metric_tile(icon: str, label: str, val: str, accent: str) -> dict[str, Any]:
            return {
                "type": "box",
                "layout": "vertical",
                "backgroundColor": GH_SURFACE,
                "cornerRadius": "14px",
                "paddingAll": "12px",
                "flex": 1,
                "contents": [
                    {"type": "text", "text": f"{icon} {label}", "size": "xs", "color": GH_INK_SUB},
                    {"type": "text", "text": val, "size": "lg", "weight": "bold", "color": accent, "margin": "xs"},
                ],
            }

        footer_btns: list[dict[str, Any]] = [
            {
                "type": "button",
                "style": "primary",
                "color": GH_FOREST,
                "height": "md",
                "action": {"type": "postback", "label": "☁️ 幫我把新照片歸檔", "data": "action=backup_now"},
            }
        ]
        if is_admin:
            uc = self.db.count_line_users_by_status()
            pend_tag = f"・{uc['pending']} 位等同意" if uc["pending"] > 0 else ""
            footer_btns.append(
                {
                    "type": "button",
                    "style": "primary",
                    "color": GH_TERRACOTTA,
                    "height": "md",
                    "action": {"type": "postback", "label": f"👨‍👩‍👧‍👦 管理家人權限（{uc['approved']} 位{pend_tag}）", "data": "action=admin_users"},
                }
            )
            footer_btns.append(
                {
                    "type": "button",
                    "style": "secondary",
                    "color": GH_SURFACE,
                    "height": "sm",
                    "action": {"type": "uri", "label": "⚙️ 打開相簿設定與密碼", "uri": self._web_url("mode=backup", role=role, uid=uid)},
                }
            )
        else:
            footer_btns.append(
                {
                    "type": "button",
                    "style": "primary",
                    "color": GH_TEAL,
                    "height": "md",
                    "action": {"type": "uri", "label": "📖 打開完整家庭相簿", "uri": self._web_url("", role=role, uid=uid)},
                }
            )

        bubble: dict[str, Any] = {
            "type": "bubble",
            "size": "mega",
            "styles": {
                "body": {"backgroundColor": GH_BG},
                "footer": {"backgroundColor": GH_BG, "separator": True, "separatorColor": GH_BORDER},
            },
            "body": {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "20px",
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
                                    {"type": "text", "text": f"🏡 家庭相簿小管家 · {ROLE_LABELS.get(role, '')}", "size": "xs", "weight": "bold", "color": GH_FOREST},
                                    {"type": "text", "text": "家裡 NAS 空間與備份", "size": "xl", "weight": "bold", "color": GH_INK, "margin": "xs"},
                                ],
                            },
                        ],
                    },
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "height": "12px",
                        "cornerRadius": "6px",
                        "backgroundColor": GH_SURFACE,
                        "contents": [
                            {"type": "box", "layout": "vertical", "flex": used_pct, "backgroundColor": GH_FOREST, "contents": []},
                            {"type": "box", "layout": "vertical", "flex": free_pct, "backgroundColor": GH_SURFACE, "contents": []},
                        ],
                    },
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "contents": [
                            {"type": "text", "text": f"已用 {used_pct}%（{fmt_size(st['total_bytes'])}）", "size": "sm", "color": GH_INK_SUB},
                            {"type": "text", "text": f"剩餘 {fmt_size(disk.free)}", "size": "sm", "weight": "bold", "color": GH_FOREST, "align": "end"},
                        ],
                    },
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "spacing": "sm",
                        "contents": [
                            _metric_tile("📷", "珍藏相片", f"{st['photos']:,}", GH_INK),
                            _metric_tile("🎬", "家庭影片", f"{st['videos']:,}", GH_TEAL),
                        ],
                    },
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "spacing": "sm",
                        "contents": [
                            _metric_tile("❤️", "我的最愛", f"{st['favorites']:,}", GH_ROSE),
                            _metric_tile("☁️", "待歸檔新照", f"{pending:,} 檔", GH_HONEY if pending > 0 else GH_FOREST),
                        ],
                    },
                    {
                        "type": "text",
                        "text": f"🕒 最近備份：{last_run}\n💡 直接傳照片或影片到這裡，我就幫你存進家裡 NAS！",
                        "size": "xs",
                        "color": GH_INK_MUTE,
                        "wrap": True,
                        "lineSpacing": "4px",
                    },
                ],
            },
            "footer": {
                "type": "box",
                "layout": "vertical",
                "spacing": "sm",
                "paddingAll": "14px",
                "contents": footer_btns,
            },
        }
        return {"type": "flex", "altText": f"🏡 NAS 剩餘 {fmt_size(disk.free)}｜共 {st['total']:,} 檔", "contents": bubble}

    def _build_welcome_guide(self, *, role: str, uid: str) -> dict[str, Any]:
        """給家人的超直覺 3 句溫馨操作指引卡。"""
        return self._build_toast_card(
            accent=GH_FOREST,
            badge="🌿 家庭相簿小幫手",
            title="點下面選單就能看照片，完全不用打字！",
            subtitle=(
                "1️⃣ 點「看隨機回憶」或「那年今日」→ 左右滑看 5 張照片\n"
                "2️⃣ 直接傳照片／影片給我 → 自動存進家裡 NAS 並去重\n"
                "3️⃣ 想找特定回憶？打年份（如 2011）或相機名（如 Canon）就能找到！"
            ),
            buttons=[
                {"type": "button", "style": "primary", "color": GH_TERRACOTTA, "height": "md", "action": {"type": "postback", "label": "☀️ 立刻看 5 張隨機回憶", "data": "action=carousel_random"}},
                {"type": "button", "style": "primary", "color": GH_TEAL, "height": "md", "action": {"type": "uri", "label": "📖 打開全螢幕家庭相簿", "uri": self._web_url("", role=role, uid=uid)}},
            ],
            size="mega",
        )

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
        size: str = "mega",
    ) -> dict[str, Any]:
        """吉卜力暖米白回饋卡片（舒適字距與清晰閱讀比例）。"""
        bubble: dict[str, Any] = {
            "type": "bubble",
            "size": size,
            "styles": {
                "body": {"backgroundColor": GH_BG},
                "footer": {"backgroundColor": GH_BG, "separator": True, "separatorColor": GH_BORDER},
            },
            "body": {
                "type": "box",
                "layout": "vertical",
                "spacing": "sm",
                "paddingAll": "20px",
                "contents": [
                    {"type": "text", "text": badge, "size": "xs", "weight": "bold", "color": accent},
                    {"type": "text", "text": title, "size": "lg", "weight": "bold", "color": GH_INK, "wrap": True},
                    {"type": "text", "text": subtitle, "size": "sm", "color": GH_INK_SUB, "wrap": True, "lineSpacing": "5px"},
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
                "paddingAll": "14px",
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
            accent=GH_FOREST,
            badge="☁️ 自動備份完成",
            title=f"幫你存好了 {res['archived_photos']} 張相片、{res['archived_videos']} 支影片！",
            subtitle=f"自動略過重複：{res['duplicates']} 檔\n家裡 NAS 剩餘空間：{fmt_size(disk.free)}{sample}",
            buttons=[
                {
                    "type": "button",
                    "style": "primary",
                    "color": GH_TEAL,
                    "height": "md",
                    "action": {"type": "uri", "label": "📖 看看剛存好的新照片", "uri": self._web_url("mode=recent", role="admin", uid=admin_uid)},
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
            self.reply(reply_token, [self._build_toast_card(accent=GH_HONEY, badge="☀️ 隨機回憶", title="目前還沒有相片", subtitle="傳幾張照片過來就能開始建立家庭回憶錄囉！")], is_admin=is_admin)
            return
        st = self.db.get_summary_stats()
        msg = self._build_photo_carousel(
            items,
            alt_text="☀️ 隨機回憶精選（左右滑看 5 張）",
            badge_text="☀️ 隨機回憶",
            badge_color=GH_TERRACOTTA,
            more_title="還有好多珍貴回憶",
            more_sub=f"家庭相簿共收錄 {st['photos']:,} 張相片與 {st['videos']:,} 支影片",
            web_query="mode=random",
            next_postback="action=carousel_random",
            next_label="☀️ 再看 5 張新回憶",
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
                [self._build_toast_card(accent=GH_HONEY, badge="🌿 那年今日", title=f"找不到歷年 {now.month} 月的照片", subtitle="點「看隨機回憶」逛逛其他月份的美好時光吧！")],
                is_admin=is_admin,
            )
            return
        yrs = self.db.get_years_for_month(now.month)
        span = f"橫跨 {len(yrs)} 個年份 · 共 {total_m:,} 張照片" if yrs else f"共 {total_m:,} 張照片"
        msg = self._build_photo_carousel(
            items,
            alt_text=f"🌿 那年今日（歷年 {now.month} 月回憶）",
            badge_text=f"🌿 歷年 {now.month} 月",
            badge_color=GH_FOREST,
            more_title=f"歷年 {now.month} 月的溫暖時光",
            more_sub=span,
            web_query="mode=onthisday",
            next_postback="action=onthisday",
            next_label=f"🌿 再抽 5 張 {now.month} 月回憶",
            role=role,
            uid=uid,
        )
        self.reply(reply_token, [msg], is_admin=is_admin)

    def _reply_favorites(self, reply_token: str, *, role: str, uid: str) -> None:
        is_admin = role == "admin"
        items, total = self.db.pick_favorite_photos(count=5)
        if total == 0:
            card = self._build_toast_card(
                accent=GH_ROSE,
                badge="❤️ 我的最愛",
                title="還沒有按過愛心的照片喔",
                subtitle="滑看「隨機回憶」時，看到喜歡的照片點一下「🤍 加入最愛」，就會收進這裡！",
                buttons=[
                    {"type": "button", "style": "primary", "color": GH_TERRACOTTA, "height": "md", "action": {"type": "postback", "label": "☀️ 去看 5 張隨機回憶", "data": "action=carousel_random"}}
                ],
            )
            self.reply(reply_token, [card], is_admin=is_admin)
            return
        msg = self._build_photo_carousel(
            items,
            alt_text=f"❤️ 我的最愛（共 {total:,} 張）",
            badge_text="❤️ 我的最愛",
            badge_color=GH_ROSE,
            more_title=f"共珍藏了 {total:,} 張最愛",
            more_sub="點下面可以打開完整相簿慢慢欣賞",
            web_query="mode=favorites",
            next_postback="action=carousel_random",
            next_label="☀️ 逛逛其他回憶",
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
                [self._build_toast_card(accent=GH_TEAL, badge="📖 歲月回憶錄", title=f"找不到 {label} 的照片", subtitle="點選下方「選年份看」看看有哪些年份有收錄喔！")],
                is_admin=is_admin,
            )
            return
        msg = self._build_photo_carousel(
            items,
            alt_text=f"📖 {label} 回憶精選（共 {total:,} 張）",
            badge_text=f"📖 {label}",
            badge_color=GH_TEAL,
            more_title=f"{label} 的所有記憶",
            more_sub=f"共收錄 {total:,} 個相片與影片",
            web_query=q,
            next_postback=nxt,
            next_label=f"📖 再看 5 張 {label}",
            role=role,
            uid=uid,
        )
        self.reply(reply_token, [msg], is_admin=is_admin)

    def _reply_search(self, reply_token: str, keyword: str, *, role: str, uid: str) -> None:
        is_admin = role == "admin"
        items, total = self.db.search_photos_for_line(keyword, count=5)
        if total == 0 or not items:
            card = self._build_toast_card(
                accent=GH_TEAL,
                badge="🔍 相簿搜尋",
                title=f"找不到「{keyword}」相關照片",
                subtitle="你可以直接點底部的圖片選單，或是輸入年份（例：2011）、相機品牌（例：Canon、iPhone）來找照片喔！",
                buttons=[
                    {"type": "button", "style": "primary", "color": GH_TERRACOTTA, "height": "md", "action": {"type": "postback", "label": "☀️ 看 5 張隨機回憶", "data": "action=carousel_random"}},
                    {"type": "button", "style": "secondary", "color": GH_SURFACE, "height": "sm", "action": {"type": "postback", "label": "📖 選年份翻相簿", "data": "action=years"}},
                ],
            )
            self.reply(reply_token, [card], is_admin=is_admin)
            return
        q_enc = urllib.parse.quote(keyword)
        msg = self._build_photo_carousel(
            items,
            alt_text=f"🔍 搜尋「{keyword}」找到 {total:,} 張",
            badge_text=f"🔍 {keyword}",
            badge_color=GH_TEAL,
            more_title=f"「{keyword}」搜尋結果",
            more_sub=f"一共找到 {total:,} 張符合的照片",
            web_query=f"q={q_enc}",
            next_postback="action=carousel_random",
            next_label="☀️ 換看隨機回憶",
            role=role,
            uid=uid,
        )
        self.reply(reply_token, [msg], is_admin=is_admin)

    def _reply_open_album(self, reply_token: str, *, role: str, uid: str) -> None:
        is_admin = role == "admin"
        role_desc = ROLE_LABELS.get(role, "家庭成員")
        card = self._build_toast_card(
            accent=GH_TEAL,
            badge=f"📖 家庭大圖相簿 · {role_desc}",
            title="點一下就能免打密碼看全螢幕相簿",
            subtitle="已為你準備好 24 小時專屬安全入口，支援全螢幕左右滑動看大圖、播放影片、幻燈片與上傳備份。",
            buttons=[
                {"type": "button", "style": "primary", "color": GH_FOREST, "height": "md", "action": {"type": "uri", "label": "📖 打開家庭相簿", "uri": self._web_url("", role=role, uid=uid)}}
            ],
        )
        self.reply(reply_token, [card], is_admin=is_admin)

    def _reply_backup_now(self, reply_token: str, *, role: str, uid: str) -> None:
        is_admin = role == "admin"
        res = self.backup.scan_inbox(min_age_seconds=3, source="line_trigger")
        disk = shutil.disk_usage(self.photo_root)
        added = res["archived_photos"] + res["archived_videos"]
        card = self._build_toast_card(
            accent=GH_FOREST if res["errors"] == 0 else GH_HONEY,
            badge="☁️ 新照片歸檔完成",
            title=f"幫你存好了 {res['archived_photos']} 張相片、{res['archived_videos']} 支影片！" if added > 0 else "目前收件匣都已經整理乾淨囉！",
            subtitle=f"共掃描 {res['scanned']} 檔 · 略過重複 {res['duplicates']} 檔\n家裡 NAS 剩餘空間：{fmt_size(disk.free)}",
            buttons=[
                {
                    "type": "button",
                    "style": "primary",
                    "color": GH_TEAL,
                    "height": "md",
                    "action": {"type": "uri", "label": "📖 看看最新存好的照片", "uri": self._web_url("mode=recent", role=role, uid=uid)},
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
        src_type = source.get("type", "user")
        user_id = source.get("userId", "")
        reply_token = ev.get("replyToken", "")

        # 群組／多人聊天室專屬處理流程（支援當日出遊行程命名與靜音批次存圖）
        if src_type in ("group", "room"):
            scope_id = source.get("groupId") or source.get("roomId") or ""
            if scope_id:
                self._handle_group_event(ev, scope_id, user_id, reply_token)
            return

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
            self.reply(reply_token, [self._build_welcome_guide(role=role, uid=user_id)], is_admin=is_admin)
            return

        if ev_type == "postback":
            self._handle_postback(reply_token, ev.get("postback", {}).get("data", ""), role=role, uid=user_id)
            return

        if ev_type != "message":
            return

        msg = ev.get("message") or {}
        mtype = msg.get("type")

        if mtype in ("image", "video"):
            # 1 對 1 聊天室與群組一致：先安全暫存，3 秒後跳出「選擇現有目錄或新建相簿目錄」詢問卡！
            default_ext = ".jpg" if mtype == "image" else ".mp4"
            scope = f"user:{user_id}"
            safe_scope = re.sub(r"[^A-Za-z0-9_-]", "_", scope)[:40]
            self.db.upsert_line_group(scope, group_name="個人相簿", default_status="approved", approved_by=user_id)
            try:
                staged = self._download_line_media(msg["id"], default_ext, subdir=f"group_pending/{safe_scope}")
                mk = "video" if mtype == "video" else "photo"
                self.db.add_pending_group_media(scope, str(staged), mk, staged.stat().st_size)
                self._schedule_group_album_prompt(scope, push_target=user_id)
            except Exception as exc:
                card = self._build_toast_card(accent=GH_CLAY, badge="⚠️ 暫存失敗", title="下載照片時遇到問題", subtitle=str(exc))
                self.reply(reply_token, [card], is_admin=is_admin)
            return

        if mtype != "text":
            self.reply(reply_token, [self._build_welcome_guide(role=role, uid=user_id)], is_admin=is_admin)
            return

        text = (msg.get("text") or "").strip()
        low = text.lower()
        personal_scope = f"user:{user_id}"
        personal_grp = self.db.get_line_group(personal_scope)

        # 個人聊天室也支援設定今日出遊行程命名（並立刻將待存暫存照片歸入）
        parsed_trip = parse_trip_command(text)
        if parsed_trip is not None:
            t_date, t_name = parsed_trip
            self.db.upsert_line_group(personal_scope, group_name="個人相簿", default_status="approved", approved_by=user_id)
            pending = self.db.get_pending_group_media(personal_scope)
            if pending:
                res = self._commit_group_pending_to_nas(personal_scope, trip_name=t_name, trip_date=t_date)
                moved_res = self.backup.move_group_day_to_trip(personal_scope, t_date, t_name)
                self.reply(reply_token, [self._build_group_saved_card(res, moved_extra=int(moved_res.get("moved") or 0))], is_admin=is_admin)
            else:
                self.db.set_group_active_trip(personal_scope, t_date, t_name)
                self.db.set_group_awaiting_album(personal_scope, 0)
                moved_res = self.backup.move_group_day_to_trip(personal_scope, t_date, t_name)
                trip_label = f"{t_date} {t_name}"
                moved_cnt = int(moved_res.get("moved") or 0)
                extra = f"\n✨ 已將稍早傳的 {moved_cnt} 個檔案一併歸入行程資料夾！" if moved_cnt > 0 else "\n接下來傳照片時，這個目錄就會出現在最前面讓你一鍵存入！"
                card = self._build_toast_card(
                    accent=GH_FOREST,
                    badge="🗺️ 已建立出遊相簿目錄",
                    title=trip_label,
                    subtitle=f"📁 資料夾：{t_date}_{t_name}{extra}",
                    buttons=[{"type": "button", "style": "primary", "color": GH_TEAL, "height": "md", "action": {"type": "uri", "label": "📖 查看出遊行程相簿", "uri": self._web_url(f"mode=trips&trip={urllib.parse.quote(trip_label)}", role=role, uid=user_id)}}],
                )
                self.reply(reply_token, [card], is_admin=is_admin)
            return

        # 若剛在 1 對 1 點了「➕ 新建出遊相簿目錄」，直接把輸入的文字當作新相簿名稱並存入暫存照片！
        if personal_grp and int(personal_grp.get("awaiting_album_until") or 0) > int(time.time()):
            if text in ("取消", "算了", "不要"):
                self.db.set_group_awaiting_album(personal_scope, 0)
                self.reply(reply_token, [self._build_toast_card(accent=GH_TEAL, badge="🌿 已取消", title="已取消新建相簿", subtitle="需要時打「待存」可重新選擇目錄。", size="kilo")], is_admin=is_admin)
                return
            if "\n" not in text and 1 <= len(text) <= 40:
                today = datetime.now().strftime("%Y-%m-%d")
                m_date = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})\s+(.+)$", text)
                if m_date:
                    yr, mo, dy, name_part = m_date.groups()
                    t_date = f"{yr}-{int(mo):02d}-{int(dy):02d}"
                    t_name = sanitize_trip_folder_name(name_part)
                else:
                    t_date = today
                    t_name = sanitize_trip_folder_name(text)
                if t_name:
                    pending = self.db.get_pending_group_media(personal_scope)
                    if pending:
                        res = self._commit_group_pending_to_nas(personal_scope, trip_name=t_name, trip_date=t_date)
                        self.reply(reply_token, [self._build_group_saved_card(res)], is_admin=is_admin)
                    else:
                        self.db.set_group_active_trip(personal_scope, t_date, t_name)
                        self.db.set_group_awaiting_album(personal_scope, 0)
                        self.reply(reply_token, [self._build_toast_card(accent=GH_FOREST, badge="🗺️ 已建立新相簿目錄", title=f"{t_date} {t_name}", subtitle="接下來傳照片時可直接一鍵存入這個相簿！")], is_admin=is_admin)
                    return

        if any(k in low for k in ("待存", "還沒存", "選目錄", "選相簿")):
            picker = self._build_group_album_picker_card(personal_scope)
            if picker:
                self.reply(reply_token, [picker], is_admin=is_admin)
            else:
                self.reply(reply_token, [self._build_toast_card(accent=GH_TEAL, badge="🌿 目前沒有待存照片", title="所有照片都已存進相簿囉", subtitle="傳照片給我後，就會立刻跳出「現有目錄／新建目錄」讓你挑選！", size="kilo")], is_admin=is_admin)
            return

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

        if "收藏" in low or "最愛" in low:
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

        if any(k in low for k in ("選單", "幫助", "help", "功能", "怎麼用", "hi", "hello", "你好")):
            self.reply(reply_token, [self._build_welcome_guide(role=role, uid=user_id)], is_admin=is_admin)
            return

        self._reply_search(reply_token, text, role=role, uid=user_id)

    def _handle_postback(self, reply_token: str, data: str, *, role: str, uid: str) -> None:
        qs = urllib.parse.parse_qs(data)
        action = (qs.get("action") or [""])[0]
        mid_str = (qs.get("id") or ["0"])[0]
        mid = int(mid_str) if mid_str.isdigit() else 0
        is_admin = role == "admin"

        # --- 暫存相片選目錄／新建目錄 Postback（1 對 1 聊天室共用） ---
        if action in ("grp_new", "grp_cancel_new", "grp_discard", "grp_pick"):
            scope_gid = (qs.get("gid") or [f"user:{uid}"])[0]
            self._handle_group_postback(scope_gid, reply_token, data, is_admin=is_admin, attach_qr=True)
            return

        # --- 管理員專屬授權操作 ---
        if action.startswith("admin_"):
            if not is_admin:
                self.reply(
                    reply_token,
                    [self._build_toast_card(accent=GH_CLAY, badge="🔒 管理員功能", title="這項設定僅限管理員操作", subtitle="需要調整權限請直接聯繫管理員喔！")],
                    is_admin=False,
                )
                return

            if action == "admin_users":
                self.reply(reply_token, [self._build_family_management_carousel(uid)], is_admin=True)
                return

            target_gid = (qs.get("gid") or [""])[0].strip()
            if action == "admin_group_approve" and target_gid:
                grp = self.db.set_line_group_status(target_gid, "approved", actor=uid)
                gname = (grp.get("group_name") if grp else "") or "家庭群組"
                self.reply(
                    reply_token,
                    [self._build_toast_card(accent=GH_FOREST, badge="✅ 群組已開通", title=f"已開通家庭群組「{gname}」", subtitle="群組裡大家傳的相片與影片將自動依日期與當日出遊行程歸檔！")],
                    is_admin=True,
                )
                self.push(
                    target_gid,
                    [self._build_toast_card(accent=GH_FOREST, badge="🏡 家庭群組相簿已啟動", title=f"歡迎「{gname}」開始收藏回憶！", subtitle="出遊時只要輸入「行程 地點名稱」（例：行程 淡水老街一日遊），今天群組裡傳的照片與影片都會自動建立當日行程資料夾喔！")],
                )
                return

            if action == "admin_group_reject" and target_gid:
                self.db.set_line_group_status(target_gid, "revoked", actor=uid)
                self._leave_group(target_gid)
                self.reply(
                    reply_token,
                    [self._build_toast_card(accent=GH_HONEY, badge="🚫 已拒絕並退出群組", title="已拒絕此群組連線", subtitle="小幫手已自動離開該群組。")],
                    is_admin=True,
                )
                return

            target_uid = (qs.get("uid") or [""])[0].strip()
            target_role = (qs.get("role") or ["viewer"])[0].strip()

            if action == "admin_approve" and target_uid:
                updated = self.db.set_line_user_access(target_uid, "approved", role=target_role, actor=uid)
                if not updated:
                    self.reply(reply_token, [self._build_toast_card(accent=GH_CLAY, badge="⚠️ 找不到紀錄", title="查無該成員申請", subtitle=target_uid)], is_admin=True)
                    return
                t_name = updated.get("display_name") or "家人"
                r_label = ROLE_LABELS.get(updated["role"], updated["role"])
                self.reply(
                    reply_token,
                    [
                        self._build_toast_card(
                            accent=GH_FOREST,
                            badge="✅ 已完成授權",
                            title=f"已開通 {t_name} 加入家庭相簿！",
                            subtitle=f"目前權限：{r_label}\n系統也已經傳送歡迎卡片通知對方囉。",
                            buttons=[{"type": "button", "style": "secondary", "color": GH_SURFACE, "height": "sm", "action": {"type": "postback", "label": "👨‍👩‍👧‍👦 查看全部家人", "data": "action=admin_users"}}],
                        )
                    ],
                    is_admin=True,
                )
                welcome = self._build_toast_card(
                    accent=GH_FOREST,
                    badge="🏡 歡迎加入家庭相簿",
                    title=f"🎉 {t_name}，管理員已幫你開通囉！",
                    subtitle=f"你的權限：{r_label}\n現在點下方圖片選單就能一起滑看家庭回憶，或直接傳照片進來備份！",
                    buttons=[{"type": "button", "style": "primary", "color": GH_TERRACOTTA, "height": "md", "action": {"type": "postback", "label": "☀️ 立刻看 5 張家庭回憶", "data": "action=carousel_random"}}],
                )
                welcome["quickReply"] = quick_reply_items(is_admin=False)
                self.push(target_uid, [welcome])
                return

            if action in ("admin_reject", "admin_revoke") and target_uid:
                updated = self.db.set_line_user_access(target_uid, "revoked", actor=uid)
                t_name = (updated.get("display_name") if updated else "") or target_uid[:12]
                title = f"已拒絕 {t_name} 的申請" if action == "admin_reject" else f"已暫停 {t_name} 的相簿權限"
                self.reply(
                    reply_token,
                    [
                        self._build_toast_card(
                            accent=GH_HONEY,
                            badge="🚫 權限已更新",
                            title=title,
                            subtitle="對方的 LINE 與網頁相簿存取已立即中斷（隨時可在家人管理重新開放）。",
                            buttons=[{"type": "button", "style": "secondary", "color": GH_SURFACE, "height": "sm", "action": {"type": "postback", "label": "👨‍👩‍👧‍👦 查看全部家人", "data": "action=admin_users"}}],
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
                            accent=GH_TEAL,
                            badge="✨ 權限已切換",
                            title=f"{t_name} → {r_label}",
                            subtitle="新的權限已經立即生效囉。",
                            buttons=[{"type": "button", "style": "secondary", "color": GH_SURFACE, "height": "sm", "action": {"type": "postback", "label": "👨‍👩‍👧‍👦 查看全部家人", "data": "action=admin_users"}}],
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
                    accent=GH_ROSE,
                    badge="❤️ 我的最愛",
                    title="已收進你的最愛相簿囉！",
                    subtitle="之後隨時點「我的最愛」就能重溫這張照片。",
                    buttons=[{"type": "button", "style": "secondary", "color": GH_SURFACE, "height": "sm", "action": {"type": "postback", "label": "❤️ 去看我的最愛", "data": "action=favorites"}}],
                    size="kilo",
                )
            else:
                card = self._build_toast_card(accent=GH_INK_SUB, badge="🤍 我的最愛", title="已從最愛清單移除", subtitle="照片仍安全保留在原本的相簿裡。", size="kilo")
            self.reply(reply_token, [card], is_admin=is_admin)
            return

        if action == "trash" and mid > 0:
            if role not in ("admin", "editor"):
                self.reply(
                    reply_token,
                    [self._build_toast_card(accent=GH_HONEY, badge="🌿 安心保護", title="這張照片受到保護無法刪除", subtitle="你目前的權限是「看照片＋傳照片」，不用擔心會誤刪家人的珍貴相片喔！", size="kilo")],
                    is_admin=False,
                )
                return
            ok, msg = self.trash_fn(mid)
            if ok:
                card = self._build_toast_card(
                    accent=GH_HONEY,
                    badge="🗑️ 先移至待刪暫存區",
                    title="已暫時收起來，不會馬上刪掉",
                    subtitle="如果是誤按，點下面「↩️ 立刻放回原位」就能馬上復原！",
                    buttons=[
                        {"type": "button", "style": "primary", "color": GH_FOREST, "height": "md", "action": {"type": "postback", "label": "↩️ 誤按！立刻放回原位", "data": f"action=restore&id={mid}"}},
                        {"type": "button", "style": "secondary", "color": GH_SURFACE, "height": "sm", "action": {"type": "postback", "label": "☀️ 繼續看 5 張回憶", "data": "action=carousel_random"}},
                    ],
                )
                self.reply(reply_token, [card], is_admin=is_admin)
            else:
                self.reply(reply_token, [self._build_toast_card(accent=GH_CLAY, badge="⚠️ 提醒", title="無法移動這張照片", subtitle=msg, size="kilo")], is_admin=is_admin)
            return

        if action == "restore" and mid > 0:
            if role not in ("admin", "editor"):
                self.reply(reply_token, [self._build_toast_card(accent=GH_HONEY, badge="🌿 提醒", title="僅管理員可還原", subtitle="請聯繫管理員協助處理。", size="kilo")], is_admin=False)
                return
            ok, msg = self.restore_fn(mid)
            card = self._build_toast_card(
                accent=GH_FOREST if ok else GH_CLAY,
                badge="↩️ 已安全放回" if ok else "⚠️ 還原失敗",
                title="照片已經放回原本的相簿囉！" if ok else "無法還原這張照片",
                subtitle=msg,
                size="kilo",
            )
            self.reply(reply_token, [card], is_admin=is_admin)
            return
