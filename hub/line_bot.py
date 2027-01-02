#!/usr/bin/env python3
"""LINE Messaging API 完整互動模組（純標準函式庫，支援圖卡 Review、收藏/待刪 Postback、LINE 傳圖備份與主動推播）。"""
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


def fmt_size(b: int | float) -> str:
    val = float(b)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024:
            return f"{val:.1f} {u}"
        val /= 1024
    return f"{val:.1f} PB"


def quick_reply_items() -> dict[str, Any]:
    return {
        "items": [
            {"type": "action", "action": {"type": "message", "label": "🎲 隨機回憶", "text": "隨機回憶"}},
            {"type": "action", "action": {"type": "message", "label": "📆 那年今日", "text": "那年今日"}},
            {"type": "action", "action": {"type": "message", "label": "📅 年份瀏覽", "text": "年份"}},
            {"type": "action", "action": {"type": "message", "label": "📥 立即備份", "text": "立即備份"}},
            {"type": "action", "action": {"type": "message", "label": "❤️ 我的收藏", "text": "收藏"}},
            {"type": "action", "action": {"type": "message", "label": "📊 NAS 狀態", "text": "狀態"}},
            {"type": "action", "action": {"type": "message", "label": "🌐 手機相簿", "text": "相簿"}},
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
        # Attach quickReply to last message
        if "quickReply" not in messages[-1]:
            messages[-1]["quickReply"] = quick_reply_items()
        self._api_post(
            "https://api.line.me/v2/bot/message/reply",
            {"replyToken": reply_token, "messages": messages[:5]},
        )

    def push(self, user_id: str, messages: list[dict[str, Any]]) -> tuple[bool, str]:
        target = user_id or self.notify_user_id or self.db.get_kv("last_line_user_id")
        if not target:
            return False, "尚未記錄 LINE userId（請先在 LINE 對機器人傳一句「選單」）"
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

    def _build_photo_flex(self, item: dict[str, Any], title_prefix: str = "📸 NAS 相簿回憶") -> dict[str, Any]:
        mid = int(item["id"])
        ym = item.get("exif_ym") or item.get("exif_year") or "無日期"
        cam = item.get("camera_model") or "未記錄相機"
        size_s = fmt_size(int(item.get("size") or 0))
        res_s = f"{item['width']}×{item['height']}" if item.get("width") and item.get("height") else ""
        fav_icon = "❤️ 已收藏" if item.get("favorite") else "🤍 收藏"
        fname = Path(item["rel_path"]).name

        body_contents: list[dict[str, Any]] = [
            {"type": "text", "text": title_prefix, "weight": "bold", "size": "sm", "color": "#1DB446"},
            {"type": "text", "text": f"📅 {ym}  |  {size_s}", "weight": "bold", "size": "md", "margin": "sm"},
            {"type": "text", "text": f"📷 {cam}" + (f" ({res_s})" if res_s else ""), "size": "xs", "color": "#666666", "wrap": True},
            {"type": "text", "text": f"📁 {item['category']}/{fname}", "size": "xxs", "color": "#999999", "wrap": True, "margin": "xs"},
        ]

        footer_buttons: list[dict[str, Any]] = [
            {
                "type": "button",
                "style": "secondary",
                "height": "sm",
                "action": {"type": "postback", "label": fav_icon, "data": f"action=fav&id={mid}"},
            },
            {
                "type": "button",
                "style": "secondary",
                "height": "sm",
                "action": {"type": "postback", "label": "🗑️ 移至待刪", "data": f"action=trash&id={mid}"},
            },
            {
                "type": "button",
                "style": "primary",
                "height": "sm",
                "action": {"type": "postback", "label": "🎲 下一張", "data": "action=random"},
            },
        ]

        bubble: dict[str, Any] = {
            "type": "bubble",
            "body": {"type": "box", "layout": "vertical", "spacing": "xs", "contents": body_contents},
            "footer": {"type": "box", "layout": "horizontal", "spacing": "sm", "contents": footer_buttons},
        }

        if self.public_base_url.startswith("https://"):
            img_url = self.sign_url_fn(mid, "thumb")
            open_url = self._web_url(f"open={mid}")
            bubble["hero"] = {
                "type": "image",
                "url": img_url,
                "size": "full",
                "aspectRatio": "4:3",
                "aspectMode": "cover",
                "action": {"type": "uri", "uri": open_url},
            }

        return {"type": "flex", "altText": f"{title_prefix} - {ym} ({fname})", "contents": bubble}

    def notify_backup_summary(self, res: dict[str, Any]) -> None:
        if not self.is_configured:
            return
        disk = shutil.disk_usage(self.photo_root)
        lines = [
            "📥 NAS 自動備份完成通知",
            f"• 新增相片：{res['archived_photos']} 張",
            f"• 新增影片：{res['archived_videos']} 支",
            f"• 重複略過：{res['duplicates']} 檔",
            f"• NAS 剩餘空間：{fmt_size(disk.free)}",
        ]
        if res.get("sample_paths"):
            lines.append("• 最新歸檔：" + res["sample_paths"][0])
        lines.append(f"\n🌐 手機立即 Review：\n{self._web_url('mode=recent')}")
        self.push("", [{"type": "text", "text": "\n".join(lines), "quickReply": quick_reply_items()}])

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
            self.reply(reply_token, [{"type": "text", "text": f"⛔ 此為私人 NAS 相簿機器人（未授權帳號）。\n你的 userId：{user_id}"}])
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

        # 1) 直接傳送相片／影片 → 自動備份到 NAS
        if mtype in ("image", "video"):
            default_ext = ".jpg" if mtype == "image" else ".mp4"
            try:
                downloaded = self._download_line_media(msg["id"], default_ext)
                res = self.backup.ingest_file(downloaded, source_label="line")
                if res["status"] == "archived":
                    txt = (
                        f"✅ 已自動備份並歸檔到 NAS！\n"
                        f"• 分類：{res['category']}\n"
                        f"• 檔案：{Path(res['rel_path']).name}（{fmt_size(res['size'])}）\n"
                        f"• SHA-256 去重：確認為新檔"
                    )
                elif res["status"] == "duplicate":
                    txt = (
                        f"♻️ 偵測到相同檔案已存在於 NAS 相簿，已自動略過不重複存檔！\n"
                        f"• 現有位置：{res['existing_rel']}"
                    )
                else:
                    txt = f"⚠️ 檔案無法歸檔：{res.get('reason', '未知原因')}"
            except Exception as exc:
                txt = f"❌ 下載備份失敗：{exc}"
            self.reply(reply_token, [{"type": "text", "text": txt}])
            return

        if mtype != "text":
            self.reply(reply_token, [{"type": "text", "text": "請傳送相片／影片直接備份，或點選下方快捷指令操作！"}])
            return

        text = (msg.get("text") or "").strip()
        low = text.lower()

        # 2) 指令路由
        if any(k in low for k in ("那年今日", "歷史上的今天", "那年今月")):
            now = datetime.now()
            items = self.db.pick_on_this_day_photos(now.month, now.day, count=1)
            _, total_m = self.db.query_media(mode="onthisday", month=now.month, day=now.day, limit=1)
            if not items:
                self.reply(reply_token, [{"type": "text", "text": f"目前找不到歷年 {now.month} 月的相片紀錄。"}])
            else:
                self.reply(
                    reply_token,
                    [
                        self._build_photo_flex(items[0], title_prefix=f"📆 那年今月（歷年 {now.month} 月共 {total_m:,} 檔）"),
                        {"type": "text", "text": f"🌐 瀏覽歷年 {now.month} 月全部回憶：\n{self._web_url('mode=onthisday')}"},
                    ],
                )
            return

        if any(k in low for k in ("隨機", "回憶", "看照片", "抽")):
            items = self.db.pick_random_photos(count=1)
            if not items:
                self.reply(reply_token, [{"type": "text", "text": "目前相簿中尚無可抽樣的相片。"}])
            else:
                msgs = [self._build_photo_flex(items[0])]
                if not self.public_base_url.startswith("https://"):
                    msgs.append({"type": "text", "text": f"💡 設定 HTTPS 網址後卡片會直接顯示大圖！\n內網預覽：{self._web_url('open=' + str(items[0]['id']))}"})
                self.reply(reply_token, msgs)
            return

        if any(k in low for k in ("狀態", "空間", "報告", "統計")):
            st = self.db.get_summary_stats()
            disk = shutil.disk_usage(self.photo_root)
            pending = self.backup.count_inbox_pending()
            runs = self.backup.db.recent_backup_runs(limit=1)
            last_run = f"{runs[0]['run_at']}（+{runs[0]['archived_photos']}照/+{runs[0]['archived_videos']}影）" if runs else "尚無紀錄"
            txt = (
                f"📊 QNAP NAS 相簿即時狀態\n"
                f"• 相片正本：{st['photos']:,} 張\n"
                f"• 影片正本：{st['videos']:,} 支\n"
                f"• 合計容量：{fmt_size(st['total_bytes'])}\n"
                f"• ❤️ 已收藏：{st['favorites']:,} 檔｜🗑️ 待刪暫存：{st['trashed']:,} 檔\n"
                f"• 📥 收件匣待處理：{pending} 檔\n"
                f"• 🕒 最近備份：{last_run}\n"
                f"• 💾 硬碟剩餘：{fmt_size(disk.free)} / {fmt_size(disk.total)}"
            )
            self.reply(reply_token, [{"type": "text", "text": txt}])
            return

        if any(k in low for k in ("備份", "掃描", "inbox")):
            res = self.backup.scan_inbox(min_age_seconds=3, source="line_trigger")
            txt = (
                f"📥 Mobile_Inbox 掃描歸檔完成！\n"
                f"• 掃描檔案：{res['scanned']} 檔\n"
                f"• ✅ 新增相片：{res['archived_photos']} 張\n"
                f"• 🎬 新增影片：{res['archived_videos']} 支\n"
                f"• ♻️ 重複略過：{res['duplicates']} 檔\n"
                f"• ❌ 錯誤：{res['errors']} 檔"
            )
            self.reply(reply_token, [{"type": "text", "text": txt}])
            return

        if any(k in low for k in ("相簿", "網址", "review", "網頁")):
            self.reply(
                reply_token,
                [{"type": "text", "text": f"🌐 點此開啟手機專屬 NAS 相簿 Review：\n{self._web_url()}"}],
            )
            return

        if "收藏" in low:
            items, total = self.db.query_media(mode="favorites", limit=1)
            if total == 0:
                self.reply(reply_token, [{"type": "text", "text": "❤️ 目前還沒有收藏的相片，抽一張「隨機回憶」點收藏試試吧！"}])
            else:
                self.reply(
                    reply_token,
                    [
                        self._build_photo_flex(items[0], title_prefix=f"❤️ 我的收藏（共 {total} 檔）"),
                        {"type": "text", "text": f"查看全部 {total} 檔收藏：\n{self._web_url('mode=favorites')}"},
                    ],
                )
            return

        # 查詢指定年份（如 2010）或年月（如 2011-05）
        cleaned = text.replace("年份", "").strip()
        if cleaned.isdigit() and len(cleaned) == 4:
            items = self.db.pick_random_photos(count=1, year=cleaned)
            months = self.db.get_months_for_year(cleaned)
            total_y = sum(m["count"] for m in months)
            if total_y == 0:
                self.reply(reply_token, [{"type": "text", "text": f"找不到 {cleaned} 年的相片紀錄。"}])
            else:
                msgs: list[dict[str, Any]] = []
                if items:
                    msgs.append(self._build_photo_flex(items[0], title_prefix=f"📅 {cleaned} 年精選（共 {total_y:,} 檔）"))
                msgs.append({"type": "text", "text": f"🌐 瀏覽 {cleaned} 年全部 {total_y:,} 檔：\n{self._web_url('mode=year&year=' + cleaned)}"})
                self.reply(reply_token, msgs)
            return

        if len(cleaned) == 7 and cleaned[:4].isdigit() and cleaned[4] == "-" and cleaned[5:].isdigit():
            items = self.db.pick_random_photos(count=1, ym=cleaned)
            _, total_m = self.db.query_media(mode="year", ym=cleaned, limit=1)
            if total_m == 0:
                self.reply(reply_token, [{"type": "text", "text": f"找不到 {cleaned} 的相片紀錄。"}])
            else:
                msgs = []
                if items:
                    msgs.append(self._build_photo_flex(items[0], title_prefix=f"📅 {cleaned} 精選（共 {total_m:,} 檔）"))
                msgs.append({"type": "text", "text": f"🌐 瀏覽 {cleaned} 全部 {total_m:,} 檔：\n{self._web_url('mode=year&ym=' + cleaned)}"})
                self.reply(reply_token, msgs)
            return

        if "年份" in low:
            st = self.db.get_summary_stats()
            top = "\n".join(f"• {y['year']} 年：{y['count']:,} 檔" for y in st["years"][:15])
            txt = f"📅 相簿年份一覽（直接輸入年份如 `2010` 或 `2011-05` 即可抽看）：\n{top}"
            self.reply(reply_token, [{"type": "text", "text": txt}])
            return

        # 預設歡迎與功能選單
        uid_hint = f"\n🔑 你的 LINE userId：`{user_id}`" if (user_id and not self.notify_user_id) else ""
        help_txt = (
            "📸 QNAP NAS 相簿助理已連線！\n\n"
            "你可以直接：\n"
            "• 傳送相片／影片 → 自動去重歸檔備份到 NAS\n"
            "• 輸入「隨機回憶」→ 抽看歷史照片並收藏／標記待刪\n"
            "• 輸入年份（例：2010 或 2011-05）→ 瀏覽該時期相簿\n"
            "• 輸入「立即備份」→ 立刻歸檔手機上傳收件匣\n"
            "• 輸入「狀態」→ 查看容量與最新備份\n"
            "• 輸入「相簿」→ 開啟手機網頁完整 Review"
            f"{uid_hint}"
        )
        self.reply(reply_token, [{"type": "text", "text": help_txt}])

    def _handle_postback(self, reply_token: str, data: str) -> None:
        qs = urllib.parse.parse_qs(data)
        action = (qs.get("action") or [""])[0]
        mid_str = (qs.get("id") or ["0"])[0]
        mid = int(mid_str) if mid_str.isdigit() else 0

        if action == "random":
            items = self.db.pick_random_photos(count=1)
            if items:
                self.reply(reply_token, [self._build_photo_flex(items[0])])
            else:
                self.reply(reply_token, [{"type": "text", "text": "尚無可抽樣的相片。"}])
            return

        if action == "fav" and mid > 0:
            val = self.db.toggle_favorite(mid)
            txt = "❤️ 已加入我的收藏！" if val == 1 else "🤍 已取消收藏。"
            self.reply(reply_token, [{"type": "text", "text": txt}])
            return

        if action == "trash" and mid > 0:
            ok, msg = self.trash_fn(mid)
            if ok:
                qr = {
                    "items": [
                        {"type": "action", "action": {"type": "postback", "label": "↩️ 誤按！立即還原", "data": f"action=restore&id={mid}"}},
                        {"type": "action", "action": {"type": "postback", "label": "🎲 下一張回憶", "data": "action=random"}},
                        {"type": "action", "action": {"type": "message", "label": "🌐 開啟手機相簿", "text": "相簿"}},
                    ]
                }
                self.reply(reply_token, [{"type": "text", "text": f"🗑️ {msg}（未永久刪除，隨時可還原）", "quickReply": qr}])
            else:
                self.reply(reply_token, [{"type": "text", "text": f"⚠️ {msg}"}])
            return

        if action == "restore" and mid > 0:
            ok, msg = self.restore_fn(mid)
            self.reply(reply_token, [{"type": "text", "text": ("↩️ " if ok else "⚠️ ") + msg}])
            return
