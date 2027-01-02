#!/usr/bin/env python3
"""LINE Messaging API Apple iOS 風格互動模組（純標準函式庫，支援 5 張滑動回憶輪播、時間軸年份卡、iOS 空間儀表板、傳圖備份卡與 Rich Menu 連動）。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import shutil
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


def quick_reply_items() -> dict[str, Any]:
    """精簡 iOS 底部膠囊快捷列（採 Postback 不洗版聊天室）。"""
    return {
        "items": [
            {"type": "action", "action": {"type": "postback", "label": "✨ 換 5 張回憶", "data": "action=carousel_random"}},
            {"type": "action", "action": {"type": "postback", "label": "📆 那年今日", "data": "action=onthisday"}},
            {"type": "action", "action": {"type": "postback", "label": "📅 選年份", "data": "action=years"}},
            {"type": "action", "action": {"type": "postback", "label": "❤️ 我的收藏", "data": "action=favorites"}},
            {"type": "action", "action": {"type": "postback", "label": "📊 空間與備份", "data": "action=backup_panel"}},
        ]
    }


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
    ):
        self.db = db
        self.backup = backup_engine
        self.photo_root = photo_root
        self.channel_secret = channel_secret.strip()
        self.channel_access_token = channel_access_token.strip()
        self.allowed_user_ids = {u.strip() for u in allowed_user_ids if u.strip()}
        self.notify_user_id = notify_user_id.strip()
        self.public_base_url = public_base_url.strip().rstrip("/")
        self.access_token = access_token.strip()
        self.sign_url_fn = sign_url_fn
        self.trash_fn = trash_fn
        self.restore_fn = restore_fn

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

    def reply(self, reply_token: str, messages: list[dict[str, Any]]) -> None:
        if not messages:
            return
        if "quickReply" not in messages[-1]:
            messages[-1]["quickReply"] = quick_reply_items()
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

    def _web_url(self, query: str = "") -> str:
        base = self.public_base_url or os.environ.get("LAN_BASE_URL", "http://localhost:8095").rstrip("/")
        tok = f"token={urllib.parse.quote(self.access_token)}"
        return f"{base}/?{tok}" + (f"&{query}" if query else "")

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
    ) -> dict[str, Any]:
        """單張 Apple Photos Dark Mode 相片卡片（用於 5 張滑動輪播或單張預覽）。"""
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
        open_url = self._web_url(f"open={mid}")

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
                            {
                                "type": "text",
                                "text": tag_label,
                                "size": "xxs",
                                "weight": "bold",
                                "color": badge_color,
                                "flex": 1,
                            },
                            {
                                "type": "text",
                                "text": "點圖看原檔 ↗",
                                "size": "xxs",
                                "color": IOS_TEXT_MUTE,
                                "align": "end",
                            },
                        ],
                    },
                    {
                        "type": "text",
                        "text": date_title,
                        "weight": "bold",
                        "size": "lg",
                        "color": IOS_TEXT,
                        "margin": "xs",
                    },
                    {
                        "type": "text",
                        "text": meta_line,
                        "size": "xs",
                        "color": IOS_TEXT_SUB,
                        "maxLines": 1,
                    },
                    {
                        "type": "text",
                        "text": fname,
                        "size": "xxs",
                        "color": IOS_TEXT_MUTE,
                        "maxLines": 1,
                    },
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
                    {
                        "type": "button",
                        "style": "primary",
                        "color": IOS_ELEVATED,
                        "height": "sm",
                        "action": {"type": "postback", "label": "🗑️ 待刪", "data": f"action=trash&id={mid}"},
                    },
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
    ) -> dict[str, Any]:
        """iPhone 相簿橫向滑動回憶輪播（5 張相片卡 + 1 張探索更多終點卡）。"""
        bubbles = [
            self._build_photo_bubble(it, badge_text=badge_text, badge_color=badge_color, size="kilo")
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
                    {
                        "type": "text",
                        "text": more_title,
                        "weight": "bold",
                        "size": "lg",
                        "color": IOS_TEXT,
                        "align": "center",
                        "wrap": True,
                    },
                    {
                        "type": "text",
                        "text": more_sub,
                        "size": "xs",
                        "color": "#B6D4FE",
                        "align": "center",
                        "wrap": True,
                    },
                    {
                        "type": "button",
                        "style": "primary",
                        "color": IOS_BLUE,
                        "height": "sm",
                        "margin": "lg",
                        "action": {"type": "uri", "label": "🌐 開啟相簿 App", "uri": self._web_url(web_query)},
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
        """保留相容方法：單張精緻 Apple Photos 大卡片。"""
        bubble = self._build_photo_bubble(item, badge_text=title_prefix, badge_color=IOS_INDIGO, size="mega")
        return {"type": "flex", "altText": title_prefix, "contents": bubble}

    def _build_years_hub(self) -> dict[str, Any]:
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
                        "action": {"type": "uri", "label": "🌐 在相簿 App 瀏覽完整時間軸", "uri": self._web_url("mode=year")},
                    }
                ],
            },
        }
        return {"type": "flex", "altText": "📅 時間軸年份瀏覽", "contents": bubble}

    def _build_status_dashboard(self) -> dict[str, Any]:
        """iPhone 設定「儲存空間與自動備份儀表板」卡片。"""
        st = self.db.get_summary_stats()
        disk = shutil.disk_usage(self.photo_root)
        used_pct = max(2, min(98, int(round((disk.used / disk.total) * 100)))) if disk.total > 0 else 10
        free_pct = max(2, 100 - used_pct)
        pending = self.backup.count_inbox_pending()
        runs = self.db.recent_backup_runs(limit=1)
        last_run = f"{runs[0]['run_at']} (+{runs[0]['archived_photos']}照/+{runs[0]['archived_videos']}影)" if runs else "尚無自動備份紀錄"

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
                                    {"type": "text", "text": "STORAGE & BACKUP", "size": "xxs", "weight": "bold", "color": IOS_GREEN},
                                    {"type": "text", "text": "QNAP NAS 儲存儀表板", "size": "lg", "weight": "bold", "color": IOS_TEXT, "margin": "xs"},
                                ],
                            },
                            {"type": "text", "text": f"已用 {used_pct}%", "size": "sm", "weight": "bold", "color": IOS_BLUE, "align": "end"},
                        ],
                    },
                    # iOS 風格磁碟進度條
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
                "contents": [
                    {
                        "type": "button",
                        "style": "primary",
                        "color": IOS_GREEN,
                        "height": "sm",
                        "action": {"type": "postback", "label": "📤 立即掃描歸檔收件匣", "data": "action=backup_now"},
                    },
                    {
                        "type": "button",
                        "style": "primary",
                        "color": IOS_ELEVATED,
                        "height": "sm",
                        "action": {"type": "uri", "label": "⚙️ 開啟 iPhone 自動備份與密碼設定", "uri": self._web_url("mode=backup")},
                    },
                ],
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
    ) -> dict[str, Any]:
        """Apple iOS 通知橫幅風格精巧回饋卡片（支援操作按鈕與選填預覽圖）。"""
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
                "action": {"type": "uri", "uri": self._web_url(f"open={hero_media_id}")},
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
                    "action": {"type": "uri", "label": "🆕 立即瀏覽最新備份", "uri": self._web_url("mode=recent")},
                }
            ],
        )
        card["quickReply"] = quick_reply_items()
        self.push("", [card])

    # ------------------------------------------------------------------
    # 高階動作回應器（同時供 Rich Menu Postback 與文字指令共用）
    # ------------------------------------------------------------------

    def _reply_random_carousel(self, reply_token: str) -> None:
        items = self.db.pick_random_photos(count=5)
        if not items:
            self.reply(reply_token, [self._build_toast_card(accent=IOS_ORANGE, badge="MEMORIES", title="尚無相片", subtitle="目前相簿中還沒有可抽樣的相片。")])
            return
        st = self.db.get_summary_stats()
        msg = self._build_photo_carousel(
            items,
            alt_text="✨ 隨機回憶精選（5 張滑動輪播）",
            badge_text="✨ 隨機回憶",
            badge_color=IOS_INDIGO,
            more_title="探索全部珍藏回憶",
            more_sub=f"你的 NAS 共收錄 {st['photos']:,} 張相片與 {st['videos']:,} 支影片",
            web_query="mode=random",
            next_postback="action=carousel_random",
            next_label="✨ 再換 5 張回憶",
        )
        self.reply(reply_token, [msg])

    def _reply_on_this_day(self, reply_token: str) -> None:
        now = datetime.now()
        items = self.db.pick_on_this_day_photos(now.month, now.day, count=5)
        _, total_m = self.db.query_media(mode="onthisday", month=now.month, day=now.day, limit=1)
        if not items:
            self.reply(
                reply_token,
                [self._build_toast_card(accent=IOS_ORANGE, badge="ON THIS DAY", title=f"找不到歷年 {now.month} 月回憶", subtitle="換個「隨機回憶」探索其他月份吧！")],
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
        )
        self.reply(reply_token, [msg])

    def _reply_favorites(self, reply_token: str) -> None:
        items, total = self.db.pick_favorite_photos(count=5)
        if total == 0:
            card = self._build_toast_card(
                accent=IOS_PINK,
                badge="FAVORITES · 我的收藏",
                title="還沒有收藏的相片",
                subtitle="滑動「隨機回憶」並點擊下方 🤍 收藏，就能建立你的專屬精選相簿！",
                buttons=[
                    {"type": "button", "style": "primary", "color": IOS_INDIGO, "height": "sm", "action": {"type": "postback", "label": "✨ 抽 5 張隨機回憶", "data": "action=carousel_random"}}
                ],
            )
            self.reply(reply_token, [card])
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
        )
        self.reply(reply_token, [msg])

    def _reply_year_or_ym(self, reply_token: str, year: str = "", ym: str = "") -> None:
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
        )
        self.reply(reply_token, [msg])

    def _reply_search(self, reply_token: str, keyword: str) -> None:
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
            self.reply(reply_token, [card])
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
        )
        self.reply(reply_token, [msg])

    def _reply_backup_now(self, reply_token: str) -> None:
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
                    "action": {"type": "uri", "label": "🆕 檢視最新備份", "uri": self._web_url("mode=recent")},
                }
            ],
        )
        self.reply(reply_token, [card])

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
        if not reply_token:
            return

        if self.allowed_user_ids and user_id not in self.allowed_user_ids:
            self.reply(
                reply_token,
                [self._build_toast_card(accent=IOS_RED, badge="PRIVATE NAS", title="未授權存取", subtitle=f"此為私人 NAS 相簿助理。\n你的 userId：{user_id}")],
            )
            return

        if user_id:
            self.db.set_kv("last_line_user_id", user_id)

        ev_type = ev.get("type")
        if ev_type == "postback":
            self._handle_postback(reply_token, ev.get("postback", {}).get("data", ""))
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
                        buttons=[
                            {
                                "type": "button",
                                "style": "primary",
                                "color": IOS_BLUE,
                                "height": "sm",
                                "action": {"type": "uri", "label": "🔍 在相簿 App 檢視", "uri": self._web_url(f"open={mid}")},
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
                    card = self._build_toast_card(
                        accent=IOS_RED,
                        badge="UPLOAD SKIPPED",
                        title="檔案無法歸檔",
                        subtitle=str(res.get("reason", "未知原因")),
                    )
            except Exception as exc:
                card = self._build_toast_card(accent=IOS_RED, badge="BACKUP ERROR", title="下載備份失敗", subtitle=str(exc))
            self.reply(reply_token, [card])
            return

        if mtype != "text":
            self.reply(
                reply_token,
                [self._build_toast_card(accent=IOS_BLUE, badge="QNAP PHOTOS", title="支援傳圖秒速備份", subtitle="直接傳送相片／影片即可自動備份，或點選下方控制面板瀏覽相簿！")],
            )
            return

        text = (msg.get("text") or "").strip()
        low = text.lower()

        if any(k in low for k in ("那年今日", "歷史上的今天", "那年今月")):
            self._reply_on_this_day(reply_token)
            return

        if any(k in low for k in ("隨機", "回憶", "看照片", "抽")):
            self._reply_random_carousel(reply_token)
            return

        if any(k in low for k in ("狀態", "空間", "報告", "統計", "儀表板")):
            self.reply(reply_token, [self._build_status_dashboard()])
            return

        if any(k in low for k in ("備份", "掃描", "inbox")):
            self._reply_backup_now(reply_token)
            return

        if any(k in low for k in ("相簿", "網址", "review", "網頁", "app")):
            card = self._build_toast_card(
                accent=IOS_BLUE,
                badge="QNAP PHOTOS APP",
                title="開啟完整手機相簿",
                subtitle="支援全螢幕左右滑動切圖、關鍵字搜尋、批次選取與高清影片串流。",
                buttons=[
                    {"type": "button", "style": "primary", "color": IOS_BLUE, "height": "sm", "action": {"type": "uri", "label": "🌐 立即開啟相簿 App", "uri": self._web_url()}}
                ],
            )
            self.reply(reply_token, [card])
            return

        if "收藏" in low:
            self._reply_favorites(reply_token)
            return

        cleaned = text.replace("年份", "").strip()
        if cleaned.isdigit() and len(cleaned) == 4:
            self._reply_year_or_ym(reply_token, year=cleaned)
            return

        if len(cleaned) == 7 and cleaned[:4].isdigit() and cleaned[4] == "-" and cleaned[5:].isdigit():
            self._reply_year_or_ym(reply_token, ym=cleaned)
            return

        if "年份" in low or "時間軸" in low:
            self.reply(reply_token, [self._build_years_hub()])
            return

        if any(k in low for k in ("選單", "幫助", "help", "功能", "hi", "hello", "你好")):
            self.reply(reply_token, [self._build_status_dashboard()])
            return

        # 其餘任意文字 → 智慧當作關鍵字搜尋相簿（相機品牌 / 檔名 / 年月）
        self._reply_search(reply_token, text)

    def _handle_postback(self, reply_token: str, data: str) -> None:
        qs = urllib.parse.parse_qs(data)
        action = (qs.get("action") or [""])[0]
        mid_str = (qs.get("id") or ["0"])[0]
        mid = int(mid_str) if mid_str.isdigit() else 0

        if action in ("carousel_random", "random"):
            self._reply_random_carousel(reply_token)
            return

        if action == "onthisday":
            self._reply_on_this_day(reply_token)
            return

        if action == "years":
            self.reply(reply_token, [self._build_years_hub()])
            return

        if action == "year":
            yr = (qs.get("year") or [""])[0]
            self._reply_year_or_ym(reply_token, year=yr)
            return

        if action == "ym":
            ym = (qs.get("ym") or [""])[0]
            self._reply_year_or_ym(reply_token, ym=ym)
            return

        if action == "favorites":
            self._reply_favorites(reply_token)
            return

        if action == "backup_panel":
            self.reply(reply_token, [self._build_status_dashboard()])
            return

        if action == "backup_now":
            self._reply_backup_now(reply_token)
            return

        if action == "fav" and mid > 0:
            val = self.db.toggle_favorite(mid)
            if val == 1:
                card = self._build_toast_card(
                    accent=IOS_PINK,
                    badge="FAVORITES",
                    title="❤️ 已加入我的收藏",
                    subtitle="隨時可點底部「我的收藏」回味珍藏相片。",
                    buttons=[
                        {"type": "button", "style": "primary", "color": IOS_ELEVATED, "height": "sm", "action": {"type": "postback", "label": "❤️ 查看我的收藏", "data": "action=favorites"}}
                    ],
                )
            else:
                card = self._build_toast_card(accent=IOS_TEXT_SUB, badge="FAVORITES", title="🤍 已取消收藏", subtitle="已從收藏清單移除。")
            self.reply(reply_token, [card])
            return

        if action == "trash" and mid > 0:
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
                self.reply(reply_token, [card])
            else:
                self.reply(reply_token, [self._build_toast_card(accent=IOS_RED, badge="NOTICE", title="無法移動", subtitle=msg)])
            return

        if action == "restore" and mid > 0:
            ok, msg = self.restore_fn(mid)
            card = self._build_toast_card(
                accent=IOS_GREEN if ok else IOS_RED,
                badge="RESTORED · 已還原" if ok else "ERROR",
                title="↩️ 已還原回原相簿" if ok else "還原失敗",
                subtitle=msg,
            )
            self.reply(reply_token, [card])
            return
