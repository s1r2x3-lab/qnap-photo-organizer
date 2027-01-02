#!/usr/bin/env python3
"""QNAP TS-131P 輕量手機相簿 Review + 自動備份 + LINE Bot 整合主伺服器（純 Python 3.12 標準函式庫）。"""
from __future__ import annotations

import hashlib
import hmac
import http.cookies
import json
import mimetypes
import os
import re
import shutil
import threading
import time
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from auth import AuthManager, SESSION_TTL_SECONDS
from backup_engine import BackupEngine
from db import HubDB
from line_bot import LineBot, fmt_size
from web_ui import INDEX_HTML, LOGIN_HTML

PORT = int(os.environ.get("PORT", "8095"))
PHOTO_ROOT = Path(os.environ.get("PHOTO_ROOT", "/share/CACHEDEV1_DATA/Multimedia/Public_已整理")).resolve()
INBOX_DIR = Path(os.environ.get("INBOX_DIR", "/share/CACHEDEV1_DATA/Multimedia/Mobile_Inbox")).resolve()
DATA_DIR = Path(os.environ.get("DATA_DIR", "/app/data")).resolve()
ACCESS_TOKEN = os.environ.get("ACCESS_TOKEN", "").strip()
WEB_PASSWORD = os.environ.get("WEB_PASSWORD", "").strip()
SIGNING_SECRET = os.environ.get("SIGNING_SECRET", "nas-photo-sign-default").strip()
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
LAN_BASE_URL = os.environ.get("LAN_BASE_URL", f"http://localhost:{PORT}").strip().rstrip("/")
LINE_CHANNEL_SECRET = os.environ.get("LINE_CHANNEL_SECRET", "").strip()
LINE_CHANNEL_ACCESS_TOKEN = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "").strip()
LINE_ALLOWED_USER_IDS = set(filter(None, (x.strip() for x in os.environ.get("LINE_ALLOWED_USER_IDS", "").split(","))))
LINE_NOTIFY_USER_ID = os.environ.get("LINE_NOTIFY_USER_ID", "").strip()
AUTO_BACKUP_INTERVAL = int(os.environ.get("AUTO_BACKUP_INTERVAL_SECONDS", "600"))

TRASH_DIR = PHOTO_ROOT / "_待刪暫存區"
TRASH_DIR.mkdir(parents=True, exist_ok=True)

_SYNC_LOCK = threading.Lock()
_SYNC_BATCH: dict[str, Any] = {
    "scanned": 0, "archived_photos": 0, "archived_videos": 0,
    "duplicates": 0, "errors": 0, "sample_paths": [],
}

auth = AuthManager(
    data_dir=DATA_DIR,
    api_token=ACCESS_TOKEN,
    signing_secret=SIGNING_SECRET,
    env_web_password=WEB_PASSWORD,
)


def detect_ext_from_bytes(head: bytes, content_type: str = "") -> str:
    """從二進位檔頭自動辨識相片／影片格式（讓 iPhone 捷徑免填檔名標頭也能直接自動備份）。"""
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return ".avi"
    if len(head) >= 12 and head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"):
            return ".heic"
        if brand == b"qt  ":
            return ".mov"
        return ".mp4"
    if len(head) >= 8 and head[4:8] in (b"moov", b"wide", b"mdat"):
        return ".mov"
    ct = (content_type or "").lower()
    if "heic" in ct or "heif" in ct:
        return ".heic"
    if "png" in ct:
        return ".png"
    if "quicktime" in ct:
        return ".mov"
    if "mp4" in ct:
        return ".mp4"
    return ".jpg"


def extract_exif_jpeg_thumb(path: Path) -> bytes | None:
    """純二進位極速擷取 JPEG 內嵌 EXIF 縮圖（<1ms、免裝 Pillow），加速手機瀑布流載入。"""
    if path.suffix.lower() not in (".jpg", ".jpeg"):
        return None
    try:
        with path.open("rb") as f:
            head = f.read(65536)
        if not head.startswith(b"\xff\xd8"):
            return None
        start = head.find(b"\xff\xd8", 2)
        if start < 0:
            return None
        end = head.find(b"\xff\xd9", start + 2)
        if end < 0:
            return None
        thumb = head[start : end + 2]
        if 1024 <= len(thumb) <= 64000:
            return thumb
    except OSError:
        return None
    return None


def make_sig(media_id: int, kind: str, exp: int) -> str:
    msg = f"{media_id}:{kind}:{exp}".encode("utf-8")
    return hmac.new(SIGNING_SECRET.encode("utf-8"), msg, hashlib.sha256).hexdigest()[:24]


def verify_sig(media_id: int, kind: str, sig: str, exp_str: str) -> bool:
    if not sig or not exp_str.isdigit():
        return False
    exp = int(exp_str)
    if exp < int(time.time()):
        return False
    return hmac.compare_digest(make_sig(media_id, kind, exp), sig)


def build_signed_media_url(media_id: int, kind: str = "thumb", ttl: int = 86400 * 7) -> str:
    exp = int(time.time()) + ttl
    sig = make_sig(media_id, kind, exp)
    base = PUBLIC_BASE_URL or LAN_BASE_URL
    return f"{base}/media/{kind}/{media_id}?exp={exp}&sig={sig}"


db = HubDB(DATA_DIR / "hub.db", PHOTO_ROOT)


def trash_media(media_id: int) -> tuple[bool, str]:
    item = db.get_media(media_id)
    if not item:
        return False, "找不到該檔案"
    if item["trashed"]:
        return True, "該檔案已在待刪暫存區"
    src = PHOTO_ROOT / item["rel_path"]
    if not src.exists():
        return False, "磁碟上找不到原檔"
    TRASH_DIR.mkdir(parents=True, exist_ok=True)
    dst = TRASH_DIR / f"{media_id}_{src.name}"
    shutil.move(str(src), str(dst))
    db.mark_trashed(media_id, str(dst.relative_to(PHOTO_ROOT)), item["rel_path"])
    return True, f"已移至待刪暫存區：{src.name}"


def restore_media(media_id: int) -> tuple[bool, str]:
    item = db.get_media(media_id)
    if not item or not item["trashed"]:
        return False, "該檔案不在待刪暫存區"
    src = PHOTO_ROOT / item["rel_path"]
    orig_rel = item["trashed_from"]
    dst = PHOTO_ROOT / orig_rel
    if not src.exists():
        return False, "暫存區找不到該檔案"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    db.mark_restored(media_id, orig_rel)
    return True, f"已還原至原位：{orig_rel}"


def purge_media(media_id: int) -> tuple[bool, int, str]:
    """永久刪除「已在待刪暫存區內」的單一檔案，嚴格防止誤刪正常相簿檔案。"""
    item = db.get_media(media_id)
    if not item:
        return False, 0, "找不到該檔案"
    if not item["trashed"]:
        return False, 0, "安全限制：只能永久刪除「待刪暫存區」內的檔案"
    target = (PHOTO_ROOT / item["rel_path"]).resolve()
    trash_root = TRASH_DIR.resolve()
    try:
        target.relative_to(trash_root)
    except ValueError:
        return False, 0, "路徑安全檢查失敗，已中止刪除"

    freed = int(item.get("size") or 0)
    if target.is_file():
        try:
            freed = max(freed, target.stat().st_size)
            target.unlink()
        except OSError as exc:
            return False, 0, f"刪除磁碟檔案失敗：{exc}"
    db.delete_media(media_id)
    return True, freed, f"已永久刪除：{target.name}"


def purge_all_trashed(ids: list[int] | None = None) -> dict[str, Any]:
    """永久清空待刪暫存區（或指定的待刪項目清單）。"""
    if ids is not None:
        target_ids = [int(i) for i in ids if int(i) > 0][:500]
    else:
        target_ids = [int(it["id"]) for it in db.get_all_trashed()]
    purged = 0
    failed = 0
    freed_bytes = 0
    for mid in target_ids:
        ok, freed, _ = purge_media(mid)
        if ok:
            purged += 1
            freed_bytes += freed
        else:
            failed += 1
    return {
        "ok": True,
        "purged": purged,
        "failed": failed,
        "freed_bytes": freed_bytes,
        "freed_human": fmt_size(freed_bytes),
    }


def batch_media_action(action: str, ids: list[int]) -> dict[str, Any]:
    """批次處理相片：favorite / unfavorite / trash / restore / purge。"""
    clean_ids = []
    seen = set()
    for raw_id in ids:
        try:
            mid = int(raw_id)
        except (TypeError, ValueError):
            continue
        if mid > 0 and mid not in seen:
            seen.add(mid)
            clean_ids.append(mid)
        if len(clean_ids) >= 200:
            break

    if not clean_ids:
        return {"ok": False, "error": "未選取任何項目"}

    if action == "favorite":
        n = db.batch_set_favorite(clean_ids, 1)
        return {"ok": True, "action": action, "processed": n, "failed": len(clean_ids) - n, "freed_bytes": 0}
    if action == "unfavorite":
        n = db.batch_set_favorite(clean_ids, 0)
        return {"ok": True, "action": action, "processed": n, "failed": len(clean_ids) - n, "freed_bytes": 0}

    processed = 0
    failed = 0
    freed_bytes = 0
    if action == "trash":
        for mid in clean_ids:
            ok, _ = trash_media(mid)
            if ok:
                processed += 1
            else:
                failed += 1
    elif action == "restore":
        for mid in clean_ids:
            ok, _ = restore_media(mid)
            if ok:
                processed += 1
            else:
                failed += 1
    elif action == "purge":
        for mid in clean_ids:
            ok, freed, _ = purge_media(mid)
            if ok:
                processed += 1
                freed_bytes += freed
            else:
                failed += 1
    else:
        return {"ok": False, "error": f"不支援的批次動作：{action}"}

    return {
        "ok": True,
        "action": action,
        "processed": processed,
        "failed": failed,
        "freed_bytes": freed_bytes,
        "freed_human": fmt_size(freed_bytes),
    }


backup_engine: BackupEngine
line_bot: LineBot


def on_auto_backup_done(res: dict[str, Any]) -> None:
    line_bot.notify_backup_summary(res)


backup_engine = BackupEngine(
    db=db,
    photo_root=PHOTO_ROOT,
    inbox_dir=INBOX_DIR,
    interval_seconds=AUTO_BACKUP_INTERVAL,
    on_notify=on_auto_backup_done,
)

line_bot = LineBot(
    db=db,
    backup_engine=backup_engine,
    photo_root=PHOTO_ROOT,
    channel_secret=LINE_CHANNEL_SECRET,
    channel_access_token=LINE_CHANNEL_ACCESS_TOKEN,
    allowed_user_ids=LINE_ALLOWED_USER_IDS,
    notify_user_id=LINE_NOTIFY_USER_ID,
    public_base_url=PUBLIC_BASE_URL,
    access_token=ACCESS_TOKEN,
    sign_url_fn=build_signed_media_url,
    trash_fn=trash_media,
    restore_fn=restore_media,
    magic_link_fn=lambda r, u: auth.create_magic_link_token(r, u),
)


class HubHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def handle(self) -> None:
        try:
            super().handle()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[HTTP] {self.address_string()} {fmt % args}", flush=True)

    def _client_ip(self) -> str:
        xff = self.headers.get("X-Forwarded-For", "").strip()
        if xff:
            return xff.split(",")[0].strip()
        return self.client_address[0] if self.client_address else "unknown"

    def _is_https(self) -> bool:
        return self.headers.get("X-Forwarded-Proto", "").lower() == "https"

    def _session_cookie_header(self, role: str = "admin", uid: str = "web_admin") -> str:
        val = auth.create_session_cookie_value(SESSION_TTL_SECONDS, role=role, uid=uid)
        sec = "; Secure" if self._is_https() else ""
        return f"nas_photo_session={val}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_TTL_SECONDS}{sec}"

    def _clear_cookie_headers(self) -> list[str]:
        sec = "; Secure" if self._is_https() else ""
        return [
            f"nas_photo_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0{sec}",
            f"nas_photo_token=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0{sec}",
        ]

    def _send_json(self, code: int, obj: Any, extra_cookies: list[str] | None = None) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        for ck in extra_cookies or []:
            self.send_header("Set-Cookie", ck)
        self.end_headers()
        self.wfile.write(raw)

    def _send_text(self, code: int, text: str, ctype: str = "text/plain; charset=utf-8") -> None:
        raw = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self, max_bytes: int = 1024 * 1024) -> dict[str, Any] | None:
        length = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(min(max(length, 0), max_bytes))
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def _check_auth(self, qs: dict[str, list[str]]) -> tuple[bool, bool, str, str]:
        """回傳 (是否授權通過, 是否需要設定簽章 Session Cookie, role, uid)。"""
        if not auth.auth_enabled:
            return True, False, "admin", "web_admin"
        tok_q = (qs.get("token") or [""])[0]
        if tok_q and auth.verify_api_token(tok_q):
            return True, True, "admin", "web_admin"
        ml_q = (qs.get("ml") or [""])[0]
        if ml_q:
            ml_info = auth.verify_magic_link_token(ml_q)
            if ml_info:
                uid = ml_info["uid"]
                role = ml_info["role"]
                if uid != "web_admin":
                    u = db.get_line_user(uid)
                    if not u or u["status"] != "approved":
                        return False, False, "", ""
                    role = str(u.get("role") or "viewer")
                return True, True, role, uid
        hdr_tok = self.headers.get("X-Access-Token", "")
        if hdr_tok and auth.verify_api_token(hdr_tok):
            return True, False, "admin", "web_admin"
        cookie_hdr = self.headers.get("Cookie", "")
        if cookie_hdr:
            ck = http.cookies.SimpleCookie()
            try:
                ck.load(cookie_hdr)
            except http.cookies.CookieError:
                return False, False, "", ""
            if "nas_photo_session" in ck:
                sess = auth.parse_session_cookie(ck["nas_photo_session"].value)
                if sess:
                    uid = sess["uid"]
                    role = sess["role"]
                    if uid != "web_admin":
                        u = db.get_line_user(uid)
                        if not u or u["status"] != "approved":
                            return False, False, "", ""
                        role = str(u.get("role") or "viewer")
                    return True, False, role, uid
            if "nas_photo_token" in ck and auth.verify_legacy_token_cookie(ck["nas_photo_token"].value):
                return True, False, "admin", "web_admin"
        return False, False, "", ""

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/health":
            self._send_json(
                200,
                {
                    "ok": True,
                    "indexed": db.count_media(),
                    "line_configured": line_bot.is_configured,
                    "auth_separated": auth.is_separated,
                },
            )
            return

        if path == "/logout":
            self.send_response(302)
            for ck in self._clear_cookie_headers():
                self.send_header("Set-Cookie", ck)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        # Media endpoints allow either authenticated session OR signed HMAC link (for LINE Flex cards)
        if path.startswith("/media/"):
            parts = path.strip("/").split("/")
            if len(parts) == 3 and parts[1] in ("thumb", "raw") and parts[2].isdigit():
                kind = parts[1]
                mid = int(parts[2])
                authed, _, _, _ = self._check_auth(qs)
                sig_ok = verify_sig(mid, kind, (qs.get("sig") or [""])[0], (qs.get("exp") or [""])[0])
                if not authed and not sig_ok:
                    self._send_text(401, "Unauthorized")
                    return
                self._serve_media(mid, kind, download=bool(qs.get("download")))
                return
            self._send_text(404, "Not Found")
            return

        authed, set_cookie, role, uid = self._check_auth(qs)
        if not authed:
            if path == "/":
                self._send_text(200, LOGIN_HTML.replace("__ERR__", ""), "text/html; charset=utf-8")
                return
            self._send_text(401, "🔒 需要登入（請開啟相簿首頁輸入存取密碼）")
            return

        if path == "/":
            if set_cookie:
                self.send_response(302)
                self.send_header("Set-Cookie", self._session_cookie_header(role=role, uid=uid))
                clean_qs = {k: v[0] for k, v in qs.items() if k not in ("token", "ml")}
                loc = "/?" + urllib.parse.urlencode(clean_qs) if clean_qs else "/"
                self.send_header("Location", loc)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            raw = INDEX_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if path == "/api/auth/status":
            st = auth.get_status()
            st["current_role"] = role
            st["is_admin"] = role == "admin"
            st["can_delete"] = role in ("admin", "editor")
            self._send_json(200, st)
            return

        if path == "/api/line/users":
            if role != "admin":
                self._send_json(403, {"error": "admin only"})
                return
            self._send_json(
                200,
                {
                    "users": db.list_line_users(),
                    "counts": db.count_line_users_by_status(),
                    "groups": [g for g in db.list_line_groups() if not str(g.get("group_id", "")).startswith("user:")],
                },
            )
            return

        if path == "/api/stats":
            st = db.get_summary_stats()
            disk = shutil.disk_usage(PHOTO_ROOT)
            st["disk_free_bytes"] = disk.free
            st["disk_total_bytes"] = disk.total
            st["disk_free_human"] = fmt_size(disk.free)
            self._send_json(200, st)
            return

        if path == "/api/months":
            yr = (qs.get("year") or [""])[0]
            self._send_json(200, {"months": db.get_months_for_year(yr)})
            return

        if path == "/api/media":
            mode = (qs.get("mode") or ["random"])[0]
            now = datetime.now()
            m_str = (qs.get("month") or [str(now.month)])[0]
            d_str = (qs.get("day") or [str(now.day)])[0]
            month_val = int(m_str) if m_str.isdigit() else now.month
            day_val = int(d_str) if d_str.isdigit() else now.day
            shuffle_val = (qs.get("shuffle") or ["0"])[0] in ("1", "true", "yes")
            items, total = db.query_media(
                mode=mode,
                year=(qs.get("year") or [""])[0],
                ym=(qs.get("ym") or [""])[0],
                category=(qs.get("category") or [""])[0],
                media_kind=(qs.get("media_kind") or [""])[0],
                q=(qs.get("q") or [""])[0],
                trip=(qs.get("trip") or [""])[0],
                month=month_val,
                day=day_val,
                shuffle=shuffle_val,
                limit=int((qs.get("limit") or ["36"])[0]),
                offset=int((qs.get("offset") or ["0"])[0]),
            )
            payload: dict[str, Any] = {"items": items, "total": total}
            if mode == "onthisday":
                payload["month"] = month_val
                payload["day"] = day_val
                payload["years"] = db.get_years_for_month(month_val)
            self._send_json(200, payload)
            return

        if path.startswith("/api/item/"):
            mid_s = path.split("/")[-1]
            if mid_s.isdigit():
                item = db.get_media(int(mid_s))
                if item:
                    self._send_json(200, item)
                    return
            self._send_json(404, {"error": "not found"})
            return

        if path == "/api/backup/status":
            if role != "admin":
                self._send_json(403, {"error": "admin only"})
                return
            base_u = PUBLIC_BASE_URL or LAN_BASE_URL
            tok_q = f"?token={urllib.parse.quote(ACCESS_TOKEN)}" if ACCESS_TOKEN else ""
            self._send_json(
                200,
                {
                    "inbox_pending": backup_engine.count_inbox_pending(),
                    "interval_seconds": backup_engine.interval_seconds,
                    "line_configured": line_bot.is_configured,
                    "public_base_url": PUBLIC_BASE_URL,
                    "auto_sync_url": f"{base_u}/api/auto-sync{tok_q}",
                    "auto_sync_finish_url": f"{base_u}/api/auto-sync/finish{tok_q}",
                    "notify_user_id": LINE_NOTIFY_USER_ID or db.get_kv("last_line_user_id"),
                    "recent_runs": db.recent_backup_runs(20),
                },
            )
            return

        self._send_text(404, "Not Found")

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        length = int(self.headers.get("Content-Length") or "0")

        # 1) LINE Webhook (authenticated via X-Line-Signature)
        if path == "/line/webhook":
            body = self.rfile.read(min(length, 5 * 1024 * 1024))
            sig = self.headers.get("X-Line-Signature", "")
            if not line_bot.is_configured:
                self._send_json(503, {"error": "LINE credentials not configured"})
                return
            if not line_bot.verify_signature(body, sig):
                self._send_json(403, {"error": "invalid signature"})
                return
            try:
                payload = json.loads(body.decode("utf-8"))
            except Exception:
                self._send_json(400, {"error": "bad json"})
                return
            threading.Thread(target=line_bot.handle_webhook, args=(payload,), daemon=True).start()
            self._send_json(200, {"ok": True})
            return

        if path == "/login":
            ip = self._client_ip()
            allowed, retry_after = auth.check_rate_limit(ip)
            raw_body = self.rfile.read(min(length, 4096)).decode("utf-8", errors="ignore")
            if not allowed:
                mins = max(1, (retry_after + 59) // 60)
                self._send_text(
                    429,
                    LOGIN_HTML.replace("__ERR__", f"⏳ 登入嘗試次數過多，請於約 {mins} 分鐘後再試"),
                    "text/html; charset=utf-8",
                )
                return
            form = urllib.parse.parse_qs(raw_body)
            entered = (form.get("token") or [""])[0].strip()
            if auth.verify_web_password(entered):
                auth.clear_login_failures(ip)
                self.send_response(302)
                self.send_header("Set-Cookie", self._session_cookie_header())
                self.send_header("Location", "/")
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                rem = auth.record_login_failure(ip)
                hint = f"（剩餘 {rem} 次機會）" if rem <= 3 else ""
                self._send_text(
                    401,
                    LOGIN_HTML.replace("__ERR__", f"❌ 密碼錯誤，請再試一次{hint}"),
                    "text/html; charset=utf-8",
                )
            return

        if path == "/api/auth/logout":
            self._send_json(200, {"ok": True}, extra_cookies=self._clear_cookie_headers())
            return

        authed, _, role, uid = self._check_auth(qs)
        if not authed:
            self._send_json(401, {"error": "unauthorized"})
            return

        if path == "/api/line/users/update":
            if role != "admin":
                self._send_json(403, {"ok": False, "error": "僅限管理員操作"})
                return
            data = self._read_json_body(4096) or {}
            target_uid = str(data.get("user_id") or "").strip()
            new_status = str(data.get("status") or "").strip()
            new_role = str(data.get("role") or "").strip() or None
            before = db.get_line_user(target_uid)
            updated = db.set_line_user_access(target_uid, new_status, role=new_role, actor=uid)
            if not updated:
                self._send_json(400, {"ok": False, "error": "找不到該成員或狀態無效"})
                return
            # 若是由待審核／停權改為核准，同步推送歡迎卡片給家人
            if before and before.get("status") != "approved" and updated.get("status") == "approved" and line_bot.is_configured:
                t_name = updated.get("display_name") or "成員"
                welcome = line_bot._build_toast_card(
                    accent="#30D158",
                    badge="WELCOME · 歡迎加入家庭相簿",
                    title=f"🎉 {t_name}，您的授權已通過！",
                    subtitle="管理員已開通您的家庭相簿存取權限，現在即可點選下方控制面板瀏覽回憶與傳圖備份！",
                )
                line_bot.push(target_uid, [welcome])
            self._send_json(200, {"ok": True, "user": updated})
            return

        if path == "/api/line/groups/update":
            if role != "admin":
                self._send_json(403, {"ok": False, "error": "僅限管理員操作"})
                return
            data = self._read_json_body(4096) or {}
            gid = str(data.get("group_id") or "").strip()
            st = str(data.get("status") or "").strip()
            updated = db.set_line_group_status(gid, st, actor=uid)
            if not updated:
                self._send_json(400, {"ok": False, "error": "找不到該群組或狀態無效"})
                return
            self._send_json(200, {"ok": True, "group": updated})
            return

        if path == "/api/auth/password":
            if role != "admin":
                self._send_json(403, {"ok": False, "message": "僅限管理員修改登入密碼"})
                return
            data = self._read_json_body(4096)
            if not data:
                self._send_json(400, {"ok": False, "message": "無效的請求格式"})
                return
            ok, msg = auth.set_custom_password(
                str(data.get("current_password") or ""),
                str(data.get("new_password") or ""),
            )
            if ok:
                self._send_json(
                    200,
                    {"ok": True, "message": msg, "status": auth.get_status()},
                    extra_cookies=[self._session_cookie_header()],
                )
            else:
                self._send_json(400, {"ok": False, "message": msg})
            return

        if path in ("/api/upload", "/api/auto-sync"):
            is_auto = path == "/api/auto-sync"
            raw_name = (qs.get("filename") or [self.headers.get("X-Filename", "")])[0].strip()
            ctype = self.headers.get("Content-Type", "")
            up_dir = INBOX_DIR / ("phone_autosync" if is_auto else "web_uploads")
            up_dir.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            tmp_raw = up_dir / f"tmp_{stamp}_{int(time.time()*1000)%10000}.bin"

            remaining = length
            first_chunk = b""
            with tmp_raw.open("wb") as out:
                while remaining > 0:
                    chunk = self.rfile.read(min(65536, remaining))
                    if not chunk:
                        break
                    if not first_chunk:
                        first_chunk = chunk[:64]
                    out.write(chunk)
                    remaining -= len(chunk)

            if raw_name:
                safe_name = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fff]", "_", Path(raw_name).name)
                if "." not in safe_name:
                    safe_name += detect_ext_from_bytes(first_chunk, ctype)
            else:
                ext = detect_ext_from_bytes(first_chunk, ctype)
                safe_name = f"Phone_{stamp}_{int(time.time()*1000)%1000}{ext}"

            final_tmp = up_dir / safe_name
            if final_tmp.exists():
                final_tmp = up_dir / f"{int(time.time()*1000)%100000}_{safe_name}"
            tmp_raw.rename(final_tmp)

            res = backup_engine.ingest_file(final_tmp, source_label="phone_autosync" if is_auto else "web_upload")
            if is_auto:
                with _SYNC_LOCK:
                    _SYNC_BATCH["scanned"] += 1
                    if res.get("status") == "archived":
                        if res.get("media_kind") == "video":
                            _SYNC_BATCH["archived_videos"] += 1
                        else:
                            _SYNC_BATCH["archived_photos"] += 1
                        if len(_SYNC_BATCH["sample_paths"]) < 5:
                            _SYNC_BATCH["sample_paths"].append(res.get("rel_path", ""))
                    elif res.get("status") == "duplicate":
                        _SYNC_BATCH["duplicates"] += 1
                    else:
                        _SYNC_BATCH["errors"] += 1
            self._send_json(200, res)
            return

        if path == "/api/auto-sync/finish":
            with _SYNC_LOCK:
                batch = {
                    "source": "phone_autosync",
                    "scanned": _SYNC_BATCH["scanned"],
                    "archived_photos": _SYNC_BATCH["archived_photos"],
                    "archived_videos": _SYNC_BATCH["archived_videos"],
                    "duplicates": _SYNC_BATCH["duplicates"],
                    "errors": _SYNC_BATCH["errors"],
                    "sample_paths": list(_SYNC_BATCH["sample_paths"]),
                }
                _SYNC_BATCH.update({"scanned": 0, "archived_photos": 0, "archived_videos": 0, "duplicates": 0, "errors": 0, "sample_paths": []})
            if batch["scanned"] > 0:
                db.log_backup_run(
                    source="phone_autosync",
                    scanned=batch["scanned"],
                    archived_photos=batch["archived_photos"],
                    archived_videos=batch["archived_videos"],
                    duplicates=batch["duplicates"],
                    errors=batch["errors"],
                    detail="; ".join(batch["sample_paths"]),
                )
                if batch["archived_photos"] + batch["archived_videos"] > 0:
                    line_bot.notify_backup_summary(batch)
            self._send_json(200, {"ok": True, **batch})
            return

        if path == "/api/backup/trigger":
            res = backup_engine.scan_inbox(min_age_seconds=3, source="web_trigger")
            self._send_json(200, res)
            return

        if path == "/api/auto-sync/test":
            if role != "admin":
                self._send_json(403, {"ok": False, "error": "僅限管理員測試"})
                return
            inbox_ok = INBOX_DIR.is_dir() and os.access(INBOX_DIR, os.W_OK)
            disk = shutil.disk_usage(PHOTO_ROOT)
            self._send_json(
                200,
                {
                    "ok": bool(inbox_ok),
                    "inbox_writable": inbox_ok,
                    "inbox_pending": backup_engine.count_inbox_pending(),
                    "disk_free_human": fmt_size(disk.free),
                    "line_configured": line_bot.is_configured,
                    "watcher_alive": bool(backup_engine._thread and backup_engine._thread.is_alive()),
                },
            )
            return

        if path == "/api/batch":
            data = self._read_json_body(65536)
            if not data or not isinstance(data.get("ids"), list):
                self._send_json(400, {"ok": False, "error": "請提供 action 與 ids 清單"})
                return
            act = str(data.get("action") or "")
            if act in ("trash", "restore", "purge") and role not in ("admin", "editor"):
                self._send_json(403, {"ok": False, "error": "目前權限僅供瀏覽與備份，無法移除相片"})
                return
            res = batch_media_action(act, data["ids"])
            self._send_json(200 if res.get("ok") else 400, res)
            return

        if path == "/api/trash/purge":
            if role not in ("admin", "editor"):
                self._send_json(403, {"ok": False, "error": "僅限管理員或完整權限成員清空待刪區"})
                return
            data = self._read_json_body(65536) or {}
            if data.get("all") is True:
                res = purge_all_trashed(None)
            elif isinstance(data.get("ids"), list):
                res = purge_all_trashed(data["ids"])
            else:
                self._send_json(400, {"ok": False, "error": "請明確指定 all: true 或 ids 清單"})
                return
            self._send_json(200, res)
            return

        if path.startswith("/api/purge/"):
            if role not in ("admin", "editor"):
                self._send_json(403, {"ok": False, "message": "目前權限無法永久刪除相片"})
                return
            mid_s = path.split("/")[-1]
            if not mid_s.isdigit():
                self._send_json(400, {"ok": False, "message": "無效的 ID"})
                return
            ok, freed, msg = purge_media(int(mid_s))
            self._send_json(200 if ok else 400, {"ok": ok, "freed_bytes": freed, "freed_human": fmt_size(freed), "message": msg})
            return

        if path.startswith("/api/favorite/"):
            mid = int(path.split("/")[-1])
            val = db.toggle_favorite(mid)
            self._send_json(200, {"ok": val is not None, "favorite": val})
            return

        if path.startswith("/api/trash/"):
            if role not in ("admin", "editor"):
                self._send_json(403, {"ok": False, "message": "目前權限無法移至待刪暫存區"})
                return
            mid = int(path.split("/")[-1])
            ok, msg = trash_media(mid)
            self._send_json(200, {"ok": ok, "message": msg})
            return

        if path.startswith("/api/restore/"):
            if role not in ("admin", "editor"):
                self._send_json(403, {"ok": False, "message": "目前權限無法還原相片"})
                return
            mid = int(path.split("/")[-1])
            ok, msg = restore_media(mid)
            self._send_json(200, {"ok": ok, "message": msg})
            return

        self._send_json(404, {"error": "not found"})

    def _serve_media(self, media_id: int, kind: str, download: bool = False) -> None:
        item = db.get_media(media_id)
        if not item:
            self._send_text(404, "Not Found")
            return
        file_path = (PHOTO_ROOT / item["rel_path"]).resolve()
        if not str(file_path).startswith(str(PHOTO_ROOT)) or not file_path.is_file():
            self._send_text(404, "File missing")
            return

        if kind == "thumb":
            thumb = extract_exif_jpeg_thumb(file_path)
            if thumb:
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(thumb)))
                self.send_header("Cache-Control", "private, max-age=86400")
                self.end_headers()
                self.wfile.write(thumb)
                return

        size = file_path.stat().st_size
        ctype = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
        if file_path.suffix.lower() == ".mov":
            ctype = "video/quicktime"
        elif file_path.suffix.lower() == ".mp4":
            ctype = "video/mp4"

        range_hdr = self.headers.get("Range")
        start = 0
        end = size - 1
        status = 200
        if range_hdr and range_hdr.startswith("bytes="):
            spec = range_hdr[6:].split(",")[0].strip()
            parts = spec.split("-")
            if parts[0]:
                start = int(parts[0])
            if len(parts) > 1 and parts[1]:
                end = min(int(parts[1]), size - 1)
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            status = 206

        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "private, max-age=86400")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if download:
            fn = urllib.parse.quote(file_path.name)
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{fn}")
        self.end_headers()

        with file_path.open("rb") as f:
            f.seek(start)
            rem = length
            while rem > 0:
                chunk = f.read(min(65536, rem))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except BrokenPipeError:
                    break
                rem -= len(chunk)


def main() -> None:
    print(f"🚀 Starting NAS Photo Review & LINE Hub on port {PORT}...", flush=True)
    if db.count_media() == 0:
        print("📚 Indexing existing photos/videos from manifest.csv...", flush=True)
        t0 = time.time()
        res = db.bootstrap_from_manifest()
        print(f"✅ Indexed {res['imported']:,} items in {time.time()-t0:.1f}s!", flush=True)
    else:
        print(f"✅ Loaded existing index: {db.count_media():,} items.", flush=True)

    backup_engine.start_background()
    print(f"📥 Auto-backup watcher started (every {AUTO_BACKUP_INTERVAL}s on {INBOX_DIR})", flush=True)
    print(f"🔒 Auth mode: {auth.password_source} (separated={auth.is_separated})", flush=True)
    print(f"💬 LINE Bot configured: {line_bot.is_configured}", flush=True)

    srv = ThreadingHTTPServer(("0.0.0.0", PORT), HubHandler)
    srv.serve_forever()


if __name__ == "__main__":
    main()
