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


INDEX_HTML = r"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,viewport-fit=cover">
<title>📸 QNAP NAS 相簿 Review & 自動備份中心</title>
<style>
  :root { --bg:#0d1117; --card:#161b22; --border:#2b313a; --text:#e6edf3; --muted:#8b949e; --accent:#2f81f7; --green:#2ea043; --red:#f85149; --amber:#d29922; }
  * { box-sizing:border-box; -webkit-tap-highlight-color:transparent; }
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans TC",sans-serif; background:var(--bg); color:var(--text); }
  header { position:sticky; top:0; z-index:20; background:rgba(13,17,23,.95); backdrop-filter:blur(10px); border-bottom:1px solid var(--border); padding:10px 12px 8px; }
  .top-row { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; }
  .brand { font-weight:700; font-size:15px; display:flex; align-items:center; gap:6px; }
  .badge { font-size:11px; background:#1f2937; color:#93c5fd; padding:3px 8px; border-radius:999px; white-space:nowrap; }
  .tabs { display:flex; gap:6px; overflow-x:auto; padding:8px 0 2px; scrollbar-width:none; }
  .tabs::-webkit-scrollbar { display:none; }
  .tab { flex:0 0 auto; border:1px solid var(--border); background:var(--card); color:var(--text); padding:6px 11px; border-radius:999px; font-size:13px; cursor:pointer; white-space:nowrap; }
  .tab.active { background:var(--accent); border-color:var(--accent); color:#fff; font-weight:600; }
  .search-wrap { display:flex; gap:6px; padding:8px 12px 2px; align-items:center; }
  .search-wrap input { flex:1; background:var(--card); color:var(--text); border:1px solid var(--border); border-radius:8px; padding:8px 11px; font-size:13px; outline:none; }
  .search-wrap input:focus { border-color:var(--accent); }
  .controls { display:flex; flex-wrap:wrap; gap:8px; padding:8px 12px 4px; align-items:center; justify-content:space-between; }
  .controls-left { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
  select, button.btn, a.btn { background:var(--card); color:var(--text); border:1px solid var(--border); border-radius:8px; padding:7px 10px; font-size:13px; cursor:pointer; text-decoration:none; display:inline-flex; align-items:center; gap:4px; }
  button.btn:disabled { opacity:.45; cursor:not-allowed; }
  button.btn-primary { background:var(--accent); border-color:var(--accent); color:#fff; font-weight:600; }
  button.btn-green { background:var(--green); border-color:var(--green); color:#fff; font-weight:600; }
  button.btn-red { background:var(--red); border-color:var(--red); color:#fff; font-weight:600; }
  button.btn-amber { background:#3a2b0d; border-color:var(--amber); color:#f2cc60; font-weight:600; }
  .meta-bar { padding:4px 12px 8px; font-size:12px; color:var(--muted); display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; }
  .grid { display:grid; grid-template-columns:repeat(3,1fr); gap:3px; padding:0 3px 96px; }
  @media (min-width:720px){ .grid { grid-template-columns:repeat(5,1fr); gap:6px; padding:0 12px 96px; } }
  @media (min-width:1100px){ .grid { grid-template-columns:repeat(7,1fr); } }
  .tile { position:relative; aspect-ratio:1/1; background:#1b2028; overflow:hidden; cursor:pointer; border-radius:4px; border:2px solid transparent; transition:border-color .12s, transform .12s; }
  .tile img { width:100%; height:100%; object-fit:cover; display:block; }
  .tile.selected { border-color:#58a6ff; }
  .tile.selected img, .tile.selected .video-ph { opacity:.76; transform:scale(.96); }
  .tile .sel-box { position:absolute; top:5px; left:5px; width:22px; height:22px; border-radius:50%; border:2px solid rgba(255,255,255,.85); background:rgba(0,0,0,.45); color:#fff; display:none; align-items:center; justify-content:center; font-size:13px; font-weight:700; z-index:4; }
  body.select-mode .tile .sel-box { display:flex; }
  .tile.selected .sel-box { background:var(--accent); border-color:var(--accent); }
  .tile .tag { position:absolute; bottom:4px; left:4px; background:rgba(0,0,0,.72); color:#fff; font-size:10px; padding:2px 5px; border-radius:4px; }
  .tile .exact-dot { position:absolute; bottom:4px; right:4px; background:#d29922; color:#0d1117; font-size:9px; font-weight:700; padding:1px 4px; border-radius:4px; }
  .tile .fav-dot { position:absolute; top:4px; right:4px; font-size:14px; text-shadow:0 1px 4px #000; }
  .video-ph { width:100%; height:100%; display:flex; flex-direction:column; align-items:center; justify-content:center; background:linear-gradient(135deg,#1e293b,#0f172a); color:#93c5fd; font-size:26px; }
  .video-ph span { font-size:11px; margin-top:4px; color:#cbd5e1; }
  .pager, .batch-bar { position:fixed; bottom:0; left:0; right:0; background:rgba(13,17,23,.96); border-top:1px solid var(--border); padding:8px 12px; display:flex; justify-content:space-between; align-items:center; z-index:15; gap:8px; flex-wrap:wrap; }
  .batch-bar { display:none; background:#111b2a; border-top:1px solid var(--accent); z-index:18; }
  .batch-bar.open { display:flex; }
  /* Lightbox */
  .lb { position:fixed; inset:0; background:rgba(0,0,0,.97); z-index:50; display:none; flex-direction:column; touch-action:none; }
  .lb.open { display:flex; }
  .lb-top { display:flex; justify-content:space-between; align-items:center; gap:8px; padding:10px 14px; border-bottom:1px solid #222; }
  .lb-stage { flex:1; display:flex; align-items:center; justify-content:center; overflow:hidden; position:relative; padding:8px; user-select:none; }
  .lb-stage img, .lb-stage video { max-width:100%; max-height:100%; object-fit:contain; border-radius:4px; transition:transform .16s ease-out, opacity .16s ease-out; }
  .lb-nav-btn { position:absolute; top:50%; transform:translateY(-50%); background:rgba(0,0,0,.45); color:#fff; border:1px solid rgba(255,255,255,.18); width:40px; height:52px; border-radius:10px; font-size:18px; cursor:pointer; display:none; align-items:center; justify-content:center; }
  @media (min-width:720px){ .lb-nav-btn { display:flex; } }
  .lb-nav-prev { left:12px; }
  .lb-nav-next { right:12px; }
  .lb-info { padding:8px 14px; font-size:12px; color:#cbd5e1; background:#11161d; border-top:1px solid #222; line-height:1.5; }
  .lb-actions { display:flex; gap:8px; padding:10px 14px; background:#0d1117; justify-content:space-around; flex-wrap:wrap; }
  .panel { padding:14px; max-width:760px; margin:0 auto 88px; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:14px; margin-bottom:12px; }
  .card h3 { margin:0 0 8px; font-size:15px; }
  .kv { display:flex; justify-content:space-between; padding:6px 0; border-bottom:1px solid #21262d; font-size:13px; gap:8px; align-items:center; }
  .form-row { display:flex; flex-direction:column; gap:6px; margin-bottom:10px; }
  .form-row label { font-size:12px; color:var(--muted); }
  .form-row input { width:100%; background:#0d1117; color:#fff; border:1px solid var(--border); border-radius:8px; padding:9px 11px; font-size:14px; }
  .toast { position:fixed; top:68px; left:50%; transform:translateX(-50%); background:#1f6feb; color:#fff; padding:8px 16px; border-radius:999px; font-size:13px; z-index:80; display:none; box-shadow:0 6px 20px rgba(0,0,0,.45); max-width:90vw; text-align:center; }
</style>
</head>
<body>
<header>
  <div class="top-row">
    <div class="brand">📸 QNAP 相簿 Review</div>
    <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
      <span class="badge" id="diskBadge">載入中...</span>
      <label class="btn btn-green" style="padding:5px 10px;font-size:12px;border-radius:8px;cursor:pointer;">
        📤 上傳備份
        <input id="uploadInput" type="file" multiple accept="image/*,video/*" style="display:none">
      </label>
      <button class="btn" style="padding:5px 9px;font-size:12px;" onclick="doLogout()" title="登出並清除此裝置登入狀態">🚪 登出</button>
    </div>
  </div>
  <div class="tabs" id="tabs">
    <button class="tab active" data-mode="random">🎲 隨機回憶</button>
    <button class="tab" data-mode="onthisday">📆 那年今日</button>
    <button class="tab" data-mode="year">📅 年份月份</button>
    <button class="tab" data-mode="feature">🖼️ 無日期分類</button>
    <button class="tab" data-mode="videos">🎬 影片</button>
    <button class="tab" data-mode="favorites">❤️ 收藏</button>
    <button class="tab" data-mode="recent">🆕 最新備份</button>
    <button class="tab" data-mode="trashed" id="tabTrashed">🗑️ 待刪暫存</button>
    <button class="tab" data-mode="backup" id="tabBackup">⚙️ 備份・成員・安全</button>
  </div>
</header>

<div class="search-wrap" id="searchWrap">
  <input id="searchInput" type="search" placeholder="🔍 搜尋檔名、相機型號、年月（例：Canon、iPhone、2011-05）">
  <button class="btn btn-primary" id="searchBtn">搜尋</button>
  <button class="btn" id="clearSearchBtn" style="display:none;" title="清除搜尋">✕</button>
</div>

<div class="controls" id="controls"></div>
<div class="meta-bar" id="metaBar"></div>
<div class="grid" id="grid"></div>
<div class="panel" id="backupPanel" style="display:none;"></div>

<div class="pager" id="pager">
  <button class="btn" id="prevPage">◀ 上一頁</button>
  <span id="pageInfo" style="font-size:12px;color:var(--muted);"></span>
  <button class="btn btn-primary" id="nextPage">下一頁 ▶</button>
</div>

<div class="batch-bar" id="batchBar">
  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
    <b id="batchCount" style="font-size:13px;color:#93c5fd;">已選 0 張</b>
    <button class="btn" style="padding:5px 8px;font-size:12px;" onclick="selectAllPage()">全選本頁</button>
    <button class="btn" style="padding:5px 8px;font-size:12px;" onclick="exitSelectMode()">取消</button>
  </div>
  <div id="batchActions" style="display:flex;gap:6px;flex-wrap:wrap;"></div>
</div>

<div class="lb" id="lightbox">
  <div class="lb-top">
    <span id="lbTitle" style="font-size:13px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"></span>
    <div style="display:flex;align-items:center;gap:8px;flex-shrink:0;">
      <span id="lbCounter" style="font-size:12px;color:#8b949e;"></span>
      <button class="btn" onclick="closeLb()">✕ 關閉</button>
    </div>
  </div>
  <div class="lb-stage" id="lbStage"></div>
  <div class="lb-info" id="lbInfo"></div>
  <div class="lb-actions" id="lbActions"></div>
</div>

<div class="toast" id="toast"></div>

<script>
const NOW = new Date();
let state = {
  mode:'random', year:'', ym:'', category:'', q:'',
  month: NOW.getMonth() + 1, day: NOW.getDate(), otdShuffle: false,
  offset:0, limit:36, items:[], total:0, stats:null, curIdx:-1,
  selectMode:false, selectedIds: new Set(),
  role:'admin', isAdmin:true, canDelete:true
};

function toast(msg){
  const t = document.getElementById('toast');
  t.textContent = msg; t.style.display='block';
  clearTimeout(window._tt); window._tt = setTimeout(()=>t.style.display='none', 2800);
}
function fmtSize(b){
  const u=['B','KB','MB','GB','TB']; let i=0, v=Number(b||0);
  while(v>=1024 && i<u.length-1){ v/=1024; i++; }
  return v.toFixed(1)+' '+u[i];
}
function escHtml(s){
  return String(s||'').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
async function api(url, opts){
  const r = await fetch(url, opts);
  if(r.status===401){
    toast('登入已過期，請重新登入');
    setTimeout(()=>location.reload(), 600);
    throw new Error('401');
  }
  return r.json();
}

async function doLogout(){
  if(!confirm('確定要登出嗎？（登出後下次需重新輸入密碼）')) return;
  await fetch('/api/auth/logout', {method:'POST'});
  location.href = '/';
}

async function init(){
  const qs = new URLSearchParams(location.search);
  if(qs.get('mode')) state.mode = qs.get('mode');
  if(qs.get('year')) state.year = qs.get('year');
  if(qs.get('ym')) state.ym = qs.get('ym');
  if(qs.get('q')){ state.q = qs.get('q'); document.getElementById('searchInput').value = state.q; }
  const authSt = await api('/api/auth/status');
  state.role = authSt.current_role || 'admin';
  state.isAdmin = !!authSt.is_admin;
  state.canDelete = !!authSt.can_delete;
  if(!state.canDelete){
    document.getElementById('tabTrashed').style.display = 'none';
    if(state.mode === 'trashed') state.mode = 'random';
  }
  if(!state.isAdmin){
    document.getElementById('tabBackup').style.display = 'none';
    if(state.mode === 'backup') state.mode = 'random';
  }
  await refreshStats();
  selectTab(state.mode, false);
  if(qs.get('open')){
    const id = Number(qs.get('open'));
    const one = await api('/api/item/'+id);
    if(one && one.id){ state.items=[one]; state.curIdx=0; openLb(0); }
  }
}

async function refreshStats(){
  const data = await api('/api/stats');
  state.stats = data;
  document.getElementById('diskBadge').textContent = `剩餘 ${data.disk_free_human} ｜ ${data.total.toLocaleString()} 檔`;
  const tt = document.getElementById('tabTrashed');
  tt.textContent = data.trashed > 0 ? `🗑️ 待刪 (${data.trashed})` : '🗑️ 待刪暫存';
}

document.getElementById('tabs').addEventListener('click', e=>{
  const btn = e.target.closest('.tab');
  if(!btn) return;
  exitSelectMode();
  selectTab(btn.dataset.mode, true);
});

function runSearch(){
  state.q = document.getElementById('searchInput').value.trim();
  state.offset = 0;
  document.getElementById('clearSearchBtn').style.display = state.q ? 'inline-flex' : 'none';
  if(state.mode === 'backup'){
    selectTab('random', false);
    return;
  }
  loadItems();
}
document.getElementById('searchBtn').onclick = runSearch;
document.getElementById('searchInput').addEventListener('keydown', e=>{ if(e.key==='Enter') runSearch(); });
document.getElementById('clearSearchBtn').onclick = ()=>{
  document.getElementById('searchInput').value = '';
  state.q = ''; state.offset = 0;
  document.getElementById('clearSearchBtn').style.display = 'none';
  loadItems();
};

async function selectTab(mode, resetFilter){
  state.mode = mode; state.offset = 0;
  if(resetFilter){ state.year=''; state.ym=''; state.category=''; state.otdShuffle=false; }
  document.querySelectorAll('.tab').forEach(b=>b.classList.toggle('active', b.dataset.mode===mode));
  const isBackup = mode === 'backup';
  document.getElementById('searchWrap').style.display = isBackup ? 'none' : 'flex';
  document.getElementById('grid').style.display = isBackup ? 'none' : 'grid';
  document.getElementById('pager').style.display = (isBackup || state.selectMode) ? 'none' : 'flex';
  document.getElementById('backupPanel').style.display = isBackup ? 'block' : 'none';
  document.getElementById('clearSearchBtn').style.display = state.q ? 'inline-flex' : 'none';
  if(isBackup){
    document.getElementById('controls').innerHTML = '';
    document.getElementById('metaBar').innerHTML = '';
    await renderBackupPanel();
    return;
  }
  await renderControls();
  await loadItems();
}

async function renderControls(){
  const box = document.getElementById('controls');
  let leftHtml = '';
  if(state.mode === 'random'){
    leftHtml = `<button class="btn btn-primary" onclick="loadItems()">🎲 再換一批隨機回憶</button>`;
  } else if(state.mode === 'onthisday'){
    let mOpts = '';
    for(let m=1; m<=12; m++){
      mOpts += `<option value="${m}" ${m===state.month?'selected':''}>歷年 ${m} 月</option>`;
    }
    leftHtml = `
      <select id="selOtdMonth">${mOpts}</select>
      <button class="btn ${state.otdShuffle?'btn-primary':''}" id="btnOtdShuffle">🎲 隨機抽那年今月</button>
    `;
  } else if(state.mode === 'year'){
    const years = state.stats ? state.stats.years : [];
    if(!state.year && years.length) state.year = years[0].year;
    let yOpts = years.map(y=>`<option value="${y.year}" ${y.year===state.year?'selected':''}>${y.year} 年 (${y.count.toLocaleString()})</option>`).join('');
    leftHtml = `<select id="selYear">${yOpts}</select><select id="selMonth"><option value="">全部月份</option></select>`;
  } else if(state.mode === 'feature'){
    const cats = state.stats ? state.stats.feature_categories : [];
    if(!state.category && cats.length) state.category = cats[0].category;
    let cOpts = cats.map(c=>{
      const label = c.category.replace('01_相片_依特徵_無日期/','');
      return `<option value="${escHtml(c.category)}" ${c.category===state.category?'selected':''}>${escHtml(label)} (${c.count.toLocaleString()})</option>`;
    }).join('');
    leftHtml = `<select id="selCat">${cOpts}</select>`;
  } else if(state.mode === 'trashed'){
    const trCnt = state.stats ? state.stats.trashed : 0;
    const trBytes = state.stats ? state.stats.trashed_bytes : 0;
    leftHtml = `<button class="btn btn-red" onclick="purgeAllTrash()" ${trCnt===0?'disabled':''}>🔥 一鍵清空待刪暫存區 (${trCnt} 檔 / ${fmtSize(trBytes)})</button>`;
  }

  const selLabel = state.selectMode ? '✅ 結束批次選取' : '☑️ 批次選取';
  box.innerHTML = `<div class="controls-left">${leftHtml}</div><button class="btn ${state.selectMode?'btn-amber':''}" id="toggleSelectBtn" onclick="toggleSelectMode()">${selLabel}</button>`;

  if(state.mode === 'onthisday'){
    document.getElementById('selOtdMonth').onchange = e=>{ state.month=Number(e.target.value); state.offset=0; loadItems(); };
    document.getElementById('btnOtdShuffle').onclick = ()=>{ state.otdShuffle = !state.otdShuffle; state.offset=0; renderControls(); loadItems(); };
  } else if(state.mode === 'year'){
    document.getElementById('selYear').onchange = async e=>{ state.year=e.target.value; state.ym=''; state.offset=0; await loadMonths(); await loadItems(); };
    document.getElementById('selMonth').onchange = async e=>{ state.ym=e.target.value; state.offset=0; await loadItems(); };
    await loadMonths();
  } else if(state.mode === 'feature'){
    document.getElementById('selCat').onchange = async e=>{ state.category=e.target.value; state.offset=0; await loadItems(); };
  }
}

async function loadMonths(){
  const sel = document.getElementById('selMonth');
  if(!sel || !state.year) return;
  const data = await api('/api/months?year='+encodeURIComponent(state.year));
  let html = `<option value="">全部月份</option>`;
  for(const m of data.months){ html += `<option value="${m.ym}" ${m.ym===state.ym?'selected':''}>${m.ym} (${m.count.toLocaleString()})</option>`; }
  sel.innerHTML = html;
}

function toggleSelectMode(){
  if(state.selectMode){ exitSelectMode(); return; }
  state.selectMode = true;
  state.selectedIds.clear();
  document.body.classList.add('select-mode');
  document.getElementById('pager').style.display = 'none';
  document.getElementById('batchBar').classList.add('open');
  renderControls();
  updateBatchBar();
  renderGridSelection();
}
function exitSelectMode(){
  state.selectMode = false;
  state.selectedIds.clear();
  document.body.classList.remove('select-mode');
  document.getElementById('batchBar').classList.remove('open');
  if(state.mode !== 'backup') document.getElementById('pager').style.display = 'flex';
  if(state.mode !== 'backup') renderControls();
  renderGridSelection();
}
function selectAllPage(){
  const allSelected = state.items.length > 0 && state.items.every(it=>state.selectedIds.has(it.id));
  if(allSelected){ state.items.forEach(it=>state.selectedIds.delete(it.id)); }
  else { state.items.forEach(it=>state.selectedIds.add(it.id)); }
  updateBatchBar();
  renderGridSelection();
}
function updateBatchBar(){
  const n = state.selectedIds.size;
  document.getElementById('batchCount').textContent = `已選 ${n} 張`;
  const act = document.getElementById('batchActions');
  if(state.mode === 'trashed'){
    act.innerHTML = `
      <button class="btn btn-green" style="padding:5px 9px;font-size:12px;" onclick="runBatch('restore')" ${n===0?'disabled':''}>↩️ 批次還原</button>
      <button class="btn btn-red" style="padding:5px 9px;font-size:12px;" onclick="runBatch('purge')" ${n===0?'disabled':''}>🔥 批次永久刪除</button>
    `;
  } else {
    const delBtn = state.canDelete ? `<button class="btn btn-red" style="padding:5px 9px;font-size:12px;" onclick="runBatch('trash')" ${n===0?'disabled':''}>🗑️ 移至待刪</button>` : '';
    act.innerHTML = `
      <button class="btn btn-primary" style="padding:5px 9px;font-size:12px;" onclick="runBatch('favorite')" ${n===0?'disabled':''}>❤️ 收藏</button>
      <button class="btn" style="padding:5px 9px;font-size:12px;" onclick="runBatch('unfavorite')" ${n===0?'disabled':''}>🤍 取消收藏</button>
      ${delBtn}
    `;
  }
}
function renderGridSelection(){
  document.querySelectorAll('.tile[data-id]').forEach(el=>{
    const id = Number(el.dataset.id);
    const sel = state.selectedIds.has(id);
    el.classList.toggle('selected', sel);
    const box = el.querySelector('.sel-box');
    if(box) box.textContent = sel ? '✓' : '';
  });
}

async function runBatch(action){
  const ids = Array.from(state.selectedIds);
  if(!ids.length) return;
  if(action === 'purge'){
    if(!confirm(`⚠️ 確定要「永久刪除」選取的 ${ids.length} 個檔案嗎？\n此動作無法還原！`)) return;
  }
  const r = await api('/api/batch', {
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body: JSON.stringify({action, ids})
  });
  if(!r.ok){ toast('⚠️ '+(r.error||'操作失敗')); return; }
  const msgMap = {
    favorite:`❤️ 已批次收藏 ${r.processed} 個項目`,
    unfavorite:`🤍 已取消收藏 ${r.processed} 個項目`,
    trash:`🗑️ 已移至待刪暫存區 ${r.processed} 個項目（可還原）`,
    restore:`↩️ 已批次還原 ${r.processed} 個項目`,
    purge:`🔥 已永久刪除 ${r.processed} 個項目，釋放 ${r.freed_human}`
  };
  toast(msgMap[action] || '✅ 批次操作完成');
  state.selectedIds.clear();
  updateBatchBar();
  await refreshStats();
  await renderControls();
  await loadItems();
}

async function purgeAllTrash(){
  const trCnt = state.stats ? state.stats.trashed : 0;
  const trBytes = state.stats ? state.stats.trashed_bytes : 0;
  if(trCnt === 0) return;
  if(!confirm(`⚠️ 確定要「永久清空」待刪暫存區內的全部 ${trCnt} 個檔案（共 ${fmtSize(trBytes)}）嗎？\n\n清空後將從硬碟永久刪除，無法還原！`)) return;
  if(!confirm(`再次確認：真的要永久刪除全部 ${trCnt} 個待刪檔案並釋放 ${fmtSize(trBytes)} 空間嗎？`)) return;
  const r = await api('/api/trash/purge', {
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body: JSON.stringify({all:true})
  });
  toast(`🔥 已永久清空 ${r.purged} 個檔案，成功釋放 ${r.freed_human}！`);
  await refreshStats();
  await renderControls();
  await loadItems();
}

async function loadItems(){
  const p = new URLSearchParams({
    mode: state.mode, year: state.year, ym: state.ym, category: state.category,
    q: state.q, month: state.month, day: state.day, shuffle: state.otdShuffle ? '1' : '0',
    limit: state.limit, offset: state.offset
  });
  const data = await api('/api/media?'+p.toString());
  state.items = data.items || [];
  state.total = data.total || 0;

  let leftMeta = `共 <b>${state.total.toLocaleString()}</b> 個項目`;
  if(state.mode === 'onthisday'){
    const yrs = (data.years || []).map(y=>y.year);
    const span = yrs.length ? `（橫跨 ${yrs[yrs.length-1]}–${yrs[0]} 共 ${yrs.length} 個年份）` : '';
    leftMeta = `📆 歷年 ${state.month} 月回憶：共 <b>${state.total.toLocaleString()}</b> 檔 ${span}`;
  }
  if(state.q){
    leftMeta += ` ｜ 搜尋「<b>${escHtml(state.q)}</b>」`;
  }
  const rightMeta = state.selectMode ? '點選照片勾選／取消勾選' : '點擊檢視大圖（支援左右滑動切換）';
  document.getElementById('metaBar').innerHTML = `<span>${leftMeta}</span><span>${rightMeta}</span>`;

  const grid = document.getElementById('grid');
  grid.innerHTML = state.items.map((it, idx)=>{
    const label = it.exif_ym || it.exif_year || (it.media_kind==='video'?'影片':'');
    const fav = it.favorite ? `<div class="fav-dot">❤️</div>` : '';
    const exact = it.exact_day ? `<div class="exact-dot">今日</div>` : '';
    const selCls = state.selectedIds.has(it.id) ? 'selected' : '';
    const selMark = state.selectedIds.has(it.id) ? '✓' : '';
    const body = it.media_kind === 'video'
      ? `<div class="video-ph">🎬<span>${fmtSize(it.size)}</span></div>`
      : `<img loading="lazy" src="/media/thumb/${it.id}" alt="">`;
    return `<div class="tile ${selCls}" data-id="${it.id}" onclick="onTileClick(${idx})"><div class="sel-box">${selMark}</div>${body}<div class="tag">${escHtml(label||'影片')}</div>${fav}${exact}</div>`;
  }).join('') || `<div style="grid-column:1/-1;text-align:center;padding:48px;color:var(--muted);">這個分類或搜尋條件目前沒有項目</div>`;

  const isRandomMode = (state.mode==='random' && !state.q) || (state.mode==='onthisday' && state.otdShuffle);
  const page = Math.floor(state.offset / state.limit) + 1;
  const pages = Math.max(1, Math.ceil(state.total / state.limit));
  document.getElementById('pageInfo').textContent = isRandomMode ? '隨機抽樣模式' : `第 ${page} / ${pages} 頁`;
  document.getElementById('prevPage').disabled = isRandomMode || state.offset <= 0;
  document.getElementById('nextPage').textContent = isRandomMode ? '🎲 換一批' : '下一頁 ▶';
  document.getElementById('nextPage').disabled = !isRandomMode && (state.offset + state.limit >= state.total);
}

function onTileClick(idx){
  const it = state.items[idx];
  if(!it) return;
  if(state.selectMode){
    if(state.selectedIds.has(it.id)) state.selectedIds.delete(it.id);
    else state.selectedIds.add(it.id);
    updateBatchBar();
    renderGridSelection();
    return;
  }
  openLb(idx);
}

document.getElementById('prevPage').onclick = ()=>{
  if(state.offset>0){ state.offset=Math.max(0,state.offset-state.limit); loadItems(); window.scrollTo(0,0); }
};
document.getElementById('nextPage').onclick = ()=>{
  const isRandomMode = (state.mode==='random' && !state.q) || (state.mode==='onthisday' && state.otdShuffle);
  if(isRandomMode){ loadItems(); window.scrollTo(0,0); }
  else { state.offset+=state.limit; loadItems(); window.scrollTo(0,0); }
};

function openLb(idx){
  state.curIdx = idx;
  const it = state.items[idx];
  if(!it) return;
  document.getElementById('lightbox').classList.add('open');
  document.getElementById('lbTitle').textContent = it.rel_path.split('/').pop();
  document.getElementById('lbCounter').textContent = `${idx + 1} / ${state.items.length}`;
  const stage = document.getElementById('lbStage');
  const mediaHtml = it.media_kind === 'video'
    ? `<video controls autoplay playsinline src="/media/raw/${it.id}"></video>`
    : `<img id="lbMediaEl" src="/media/raw/${it.id}" alt="">`;
  stage.innerHTML = `
    <button class="lb-nav-btn lb-nav-prev" onclick="navLb(-1)" ${idx<=0?'style="opacity:.3"':''}>‹</button>
    ${mediaHtml}
    <button class="lb-nav-btn lb-nav-next" onclick="navLb(1)" ${idx>=state.items.length-1?'style="opacity:.3"':''}>›</button>
  `;
  document.getElementById('lbInfo').innerHTML =
    `📅 ${escHtml(it.exif_ym||it.exif_year||'無日期')} ｜ 📷 ${escHtml(it.camera_model||'無相機資訊')} ｜ 📐 ${it.width||'?'}×${it.height||'?'} ｜ 💾 ${fmtSize(it.size)}<br><span style="color:#8b949e">📁 ${escHtml(it.rel_path)} ｜ 👆 左右滑動切圖・下滑關閉</span>`;

  const trashBtns = !state.canDelete
    ? ''
    : (it.trashed
      ? `<button class="btn btn-green" onclick="doRestore(${it.id})">↩️ 還原</button><button class="btn btn-red" onclick="doPurgeOne(${it.id})">🔥 永久刪除</button>`
      : `<button class="btn btn-red" onclick="doTrash(${it.id})">🗑️ 移至待刪</button>`);
  document.getElementById('lbActions').innerHTML = `
    <button class="btn" onclick="navLb(-1)" ${idx<=0?'disabled':''}>◀ 上一張</button>
    <button class="btn" onclick="doFav(${it.id})">${it.favorite?'❤️ 已收藏':'🤍 收藏'}</button>
    ${trashBtns}
    <a class="btn" href="/media/raw/${it.id}?download=1">⬇️ 原檔</a>
    <button class="btn" onclick="navLb(1)" ${idx>=state.items.length-1?'disabled':''}>下一張 ▶</button>
  `;
}
function closeLb(){
  document.getElementById('lbStage').innerHTML = '';
  document.getElementById('lightbox').classList.remove('open');
  state.curIdx = -1;
}
function navLb(delta){
  const n = state.curIdx + delta;
  if(n >= 0 && n < state.items.length){ openLb(n); }
  else { toast(delta > 0 ? '已是本頁最後一張' : '已是本頁第一張'); }
}

// 燈箱觸控手勢：左右滑動切換上／下一張，下滑關閉
(function bindSwipe(){
  const stage = document.getElementById('lbStage');
  let sx=0, sy=0, dx=0, dy=0, tracking=false;
  stage.addEventListener('touchstart', e=>{
    if(e.touches.length !== 1) return;
    sx = e.touches[0].clientX; sy = e.touches[0].clientY; dx = 0; dy = 0; tracking = true;
  }, {passive:true});
  stage.addEventListener('touchmove', e=>{
    if(!tracking || e.touches.length !== 1) return;
    dx = e.touches[0].clientX - sx;
    dy = e.touches[0].clientY - sy;
    const el = document.getElementById('lbMediaEl');
    if(el && Math.abs(dx) > Math.abs(dy) && Math.abs(dx) > 12){
      el.style.transition = 'none';
      el.style.transform = `translateX(${Math.max(-140, Math.min(140, dx * 0.65))}px)`;
    }
  }, {passive:true});
  stage.addEventListener('touchend', ()=>{
    if(!tracking) return;
    tracking = false;
    const el = document.getElementById('lbMediaEl');
    if(el){ el.style.transition = 'transform .16s ease-out'; el.style.transform = 'translateX(0)'; }
    if(Math.abs(dx) >= 48 && Math.abs(dx) > Math.abs(dy) * 1.2){
      navLb(dx < 0 ? 1 : -1);
    } else if(dy >= 95 && Math.abs(dy) > Math.abs(dx) * 1.4){
      closeLb();
    }
  }, {passive:true});
})();

// 鍵盤快捷鍵（電腦瀏覽超順手）
document.addEventListener('keydown', e=>{
  if(!document.getElementById('lightbox').classList.contains('open')) return;
  if(e.key === 'ArrowLeft') navLb(-1);
  else if(e.key === 'ArrowRight') navLb(1);
  else if(e.key === 'Escape') closeLb();
  else if((e.key === 'f' || e.key === 'F') && state.items[state.curIdx]) doFav(state.items[state.curIdx].id);
});

async function doFav(id){
  const r = await api('/api/favorite/'+id, {method:'POST'});
  if(state.items[state.curIdx]) state.items[state.curIdx].favorite = r.favorite;
  toast(r.favorite ? '❤️ 已加入收藏' : '🤍 已取消收藏');
  openLb(state.curIdx);
  loadItems();
}
async function doTrash(id){
  const r = await api('/api/trash/'+id, {method:'POST'});
  toast(r.ok ? '🗑️ 已移至待刪暫存區（可還原）' : '⚠️ '+r.message);
  closeLb(); await refreshStats(); await loadItems();
}
async function doRestore(id){
  const r = await api('/api/restore/'+id, {method:'POST'});
  toast(r.ok ? '↩️ 已還原回原本資料夾' : '⚠️ '+r.message);
  closeLb(); await refreshStats(); await renderControls(); await loadItems();
}
async function doPurgeOne(id){
  if(!confirm('⚠️ 確定要「永久刪除」這張檔案嗎？此動作無法還原！')) return;
  const r = await api('/api/purge/'+id, {method:'POST'});
  toast(r.ok ? `🔥 已永久刪除（釋放 ${r.freed_human}）` : '⚠️ '+r.message);
  closeLb(); await refreshStats(); await renderControls(); await loadItems();
}

// 手機網頁直傳備份
document.getElementById('uploadInput').addEventListener('change', async e=>{
  const files = Array.from(e.target.files || []);
  if(!files.length) return;
  let ok=0, dup=0, err=0;
  toast(`📤 開始上傳備份 ${files.length} 個檔案...`);
  for(const f of files){
    try{
      const r = await fetch('/api/upload?filename='+encodeURIComponent(f.name), { method:'POST', body:f });
      const j = await r.json();
      if(j.status==='archived') ok++;
      else if(j.status==='duplicate') dup++;
      else err++;
    }catch(_){ err++; }
  }
  e.target.value = '';
  toast(`✅ 上傳完成：新增 ${ok} 檔、重複略過 ${dup} 檔`+(err?`、失敗 ${err}`:''));
  await refreshStats();
  if(state.mode==='recent' || state.mode==='backup') selectTab(state.mode, false);
});

async function renderBackupPanel(){
  const [d, authSt, famData] = await Promise.all([
    api('/api/backup/status'),
    api('/api/auth/status'),
    state.isAdmin ? api('/api/line/users') : Promise.resolve({users:[]})
  ]);
  const runsHtml = (d.recent_runs || []).map(r=>
    `<div class="kv"><span>${escHtml(r.run_at)} (${escHtml(r.source)})</span><span>+${r.archived_photos}照 / +${r.archived_videos}影 / 略過${r.duplicates}重複</span></div>`
  ).join('') || '<div style="color:var(--muted);font-size:13px;">尚無自動備份紀錄</div>';

  const roleMap = {admin:'👑 管理員', editor:'⭐ 家人（完整權限）', viewer:'👀 家人（瀏覽＋備份）'};
  const stMap = {approved:'✅ 已授權', pending:'⏳ 待審核', revoked:'🚫 已停權'};
  const famRows = (famData.users || []).map(u=>{
    const avatar = u.picture_url ? `<img src="${escHtml(u.picture_url)}" style="width:34px;height:34px;border-radius:50%;object-fit:cover;">` : `<div style="width:34px;height:34px;border-radius:50%;background:#2b313a;display:flex;align-items:center;justify-content:center;">👤</div>`;
    let btns = '';
    if(u.role === 'admin'){
      btns = `<span class="badge">最高管理員</span>`;
    } else if(u.status === 'pending'){
      btns = `<button class="btn btn-green" style="padding:4px 8px;font-size:11px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','approved','viewer')">✅ 核准(瀏覽)</button>
              <button class="btn btn-primary" style="padding:4px 8px;font-size:11px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','approved','editor')">⭐ 完整</button>
              <button class="btn btn-red" style="padding:4px 8px;font-size:11px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','revoked','viewer')">❌</button>`;
    } else if(u.status === 'approved'){
      const nxtRole = u.role === 'viewer' ? 'editor' : 'viewer';
      const nxtLbl = u.role === 'viewer' ? '⭐ 升完整' : '👀 改僅瀏覽';
      btns = `<button class="btn" style="padding:4px 8px;font-size:11px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','approved','${nxtRole}')">${nxtLbl}</button>
              <button class="btn btn-red" style="padding:4px 8px;font-size:11px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','revoked','${escHtml(u.role)}')">🚫 停用</button>`;
    } else {
      btns = `<button class="btn btn-green" style="padding:4px 8px;font-size:11px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','approved','viewer')">↩️ 重新授權</button>`;
    }
    return `<div class="kv" style="flex-wrap:wrap;">
      <div style="display:flex;align-items:center;gap:10px;">
        ${avatar}
        <div>
          <div style="font-weight:600;">${escHtml(u.display_name || '未命名成員')}</div>
          <div style="font-size:11px;color:var(--muted);">${stMap[u.status]||u.status} ｜ ${roleMap[u.role]||u.role}</div>
        </div>
      </div>
      <div style="display:flex;gap:5px;flex-wrap:wrap;">${btns}</div>
    </div>`;
  }).join('') || '<div style="color:var(--muted);font-size:13px;">尚無其他成員加入（家人加入 LINE 好友後會自動出現在此並推播通知你審核）</div>';

  const srcMap = {
    custom_file: '✅ 網頁自訂加密密碼（PBKDF2-SHA256）',
    env_web_password: '✅ 獨立登入密碼（.env WEB_PASSWORD）',
    fallback_access_token: '⚠️ 沿用自動備份 Token（建議下方設定獨立好記密碼）',
    disabled: '未啟用驗證'
  };

  document.getElementById('backupPanel').innerHTML = `
    <div class="card">
      <h3>👨‍👩‍👧‍👦 LINE 家人授權與成員管理</h3>
      <p style="font-size:12px;color:var(--muted);margin:0 0 10px;line-height:1.5;">
        家人加入 LINE 官方帳號後會先進入「⏳ 待審核」，你可在 LINE 推播卡或此處一鍵核准；停用後將立即中斷其 LINE 與網頁存取。
      </p>
      ${famRows}
    </div>
    <div class="card">
      <h3>🔒 登入密碼與帳密分離安全設定</h3>
      <div class="kv"><span>帳密分離狀態</span><b>${authSt.separated ? '✅ 已分離（改密碼不影響 iPhone 自動備份）' : '⚠️ 尚未分離'}</b></div>
      <div class="kv"><span>目前登入密碼來源</span><span>${srcMap[authSt.password_source] || authSt.password_source}</span></div>
      <div class="kv"><span>防暴力破解保護</span><span>✅ 單一 IP 10 分鐘最多失敗 10 次自動鎖定</span></div>
      <form id="pwForm" style="margin-top:12px;" onsubmit="submitPasswordChange(event)">
        <div class="form-row">
          <label>目前登入密碼</label>
          <input id="curPw" type="password" autocomplete="current-password" placeholder="輸入目前登入密碼" required>
        </div>
        <div class="form-row">
          <label>新自訂密碼（至少 6 個字元，改完後其他舊裝置會自動登出）</label>
          <input id="newPw" type="password" autocomplete="new-password" minlength="6" maxlength="128" placeholder="輸入你好記的新密碼" required>
        </div>
        <div class="form-row">
          <label>再次確認新密碼</label>
          <input id="cfmPw" type="password" autocomplete="new-password" minlength="6" maxlength="128" placeholder="再輸入一次新密碼" required>
        </div>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
          <button type="submit" class="btn btn-primary">💾 更新網頁登入密碼</button>
          <button type="button" class="btn" onclick="togglePwVis()">👁️ 顯示／隱藏密碼</button>
        </div>
      </form>
    </div>
    <div class="card">
      <h3>📱 iPhone 原生「捷徑」全自動備份（免裝任何 App！）</h3>
      <p style="font-size:12px;color:var(--muted);margin:0 0 10px;line-height:1.5;">
        以下自動備份網址使用專屬 <b>API Token</b>，與網頁登入密碼完全分離——你隨時改網頁密碼都不必重設 iPhone 捷徑！
      </p>
      <ol style="font-size:12px;color:#cbd5e1;padding-left:18px;margin:0 0 10px;line-height:1.7;">
        <li>動作 1：<b>尋找相片</b> → 篩選條件「拍攝日期 在最近 2 天內」</li>
        <li>動作 2：<b>重複執行每一項目</b>（對象：相片）</li>
        <li>迴圈內動作：<b>取得 URL 內容</b> → 貼上「同步上傳網址」、方法選 <b>POST</b>、要求內文選 <b>檔案 → 重複項目</b></li>
        <li>迴圈外動作（選填）：<b>取得 URL 內容</b> → 貼上「完成通知網址」、方法選 <b>POST</b>（自動觸發 LINE 結報推播）</li>
      </ol>
      <div class="kv" style="flex-direction:column;align-items:stretch;gap:6px;">
        <span>🔗 自動同步上傳網址（POST 檔案）：</span>
        <div style="display:flex;gap:6px;">
          <input readonly value="${escHtml(d.auto_sync_url)}" style="flex:1;background:#0d1117;color:#93c5fd;border:1px solid var(--border);border-radius:6px;padding:6px 8px;font-size:11px;">
          <button class="btn btn-primary" onclick="copyText('${escHtml(d.auto_sync_url)}')">複製</button>
        </div>
      </div>
      <div class="kv" style="flex-direction:column;align-items:stretch;gap:6px;border-bottom:none;">
        <span>🔔 完成通知網址（POST 觸發 LINE 結報）：</span>
        <div style="display:flex;gap:6px;">
          <input readonly value="${escHtml(d.auto_sync_finish_url)}" style="flex:1;background:#0d1117;color:#86efac;border:1px solid var(--border);border-radius:6px;padding:6px 8px;font-size:11px;">
          <button class="btn btn-green" onclick="copyText('${escHtml(d.auto_sync_finish_url)}')">複製</button>
        </div>
      </div>
    </div>
    <div class="card">
      <h3>📥 背景收件匣（Qfile Pro 整機備份 + 網頁直傳 + LINE 傳圖）</h3>
      <div class="kv"><span>NAS 收件匣路徑</span><code>/share/Multimedia/Mobile_Inbox</code></div>
      <div class="kv"><span>目前待歸檔檔案數</span><b>${d.inbox_pending} 檔</b></div>
      <div class="kv"><span>背景自動排程間隔</span><span>每 ${Math.round(d.interval_seconds/60)} 分鐘自動掃描去重歸檔</span></div>
      <div style="margin-top:12px;display:flex;gap:8px;flex-wrap:wrap;">
        <button class="btn btn-primary" onclick="triggerBackup()">🚀 立即掃描歸檔 Mobile_Inbox</button>
      </div>
    </div>
    <div class="card">
      <h3>💬 LINE Bot 整合狀態</h3>
      <div class="kv"><span>LINE 憑證狀態</span><b>${d.line_configured ? '✅ 已啟用' : '⏳ 尚未填入 LINE Channel 憑證'}</b></div>
      <div class="kv"><span>永久 HTTPS 網址</span><span>${escHtml(d.public_base_url || '（尚未設定）')}</span></div>
      <div class="kv"><span>LINE Webhook URL</span><code>${escHtml((d.public_base_url||'') + '/line/webhook')}</code></div>
      <div class="kv"><span>LINE 自動通知對象</span><span>${escHtml(d.notify_user_id || '（尚未綁定，在 LINE 傳「選單」即可自動綁定）')}</span></div>
    </div>
    <div class="card">
      <h3>🕒 最近備份歸檔紀錄</h3>
      ${runsHtml}
    </div>
  `;
}

async function updateFamilyUser(userId, status, role){
  const r = await api('/api/line/users/update', {
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body: JSON.stringify({user_id: userId, status, role})
  });
  toast(r.ok ? '✅ 已更新成員權限' : '⚠️ '+(r.error||'更新失敗'));
  await renderBackupPanel();
}

function togglePwVis(){
  for(const id of ['curPw','newPw','cfmPw']){
    const el = document.getElementById(id);
    if(el) el.type = el.type === 'password' ? 'text' : 'password';
  }
}

async function submitPasswordChange(ev){
  ev.preventDefault();
  const cur = document.getElementById('curPw').value;
  const nw = document.getElementById('newPw').value;
  const cf = document.getElementById('cfmPw').value;
  if(nw !== cf){ toast('❌ 兩次輸入的新密碼不一致'); return; }
  const r = await api('/api/auth/password', {
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body: JSON.stringify({current_password: cur, new_password: nw})
  });
  if(!r.ok){ toast('❌ ' + (r.message || '修改失敗')); return; }
  toast('✅ ' + r.message);
  await renderBackupPanel();
}

function copyText(txt){
  if(navigator.clipboard){ navigator.clipboard.writeText(txt).then(()=>toast('✅ 已複製到剪貼簿！')); }
  else { prompt('請手動複製以下網址：', txt); }
}

async function triggerBackup(){
  toast('🔄 正在掃描 Mobile_Inbox 並去重歸檔...');
  const r = await api('/api/backup/trigger', {method:'POST'});
  toast(`✅ 完成：新增 ${r.archived_photos} 照 / ${r.archived_videos} 影，重複略過 ${r.duplicates}`);
  await refreshStats();
  await renderBackupPanel();
}

init();
</script>
</body>
</html>
"""


LOGIN_HTML = r"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title>🔒 QNAP NAS 相簿登入</title>
<style>
  body { margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center; background:#0d1117; color:#e6edf3; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans TC",sans-serif; padding:20px; }
  .box { width:100%; max-width:350px; background:#161b22; border:1px solid #2b313a; border-radius:16px; padding:26px 22px; text-align:center; box-shadow:0 12px 32px rgba(0,0,0,.45); }
  h2 { margin:0 0 8px; font-size:20px; }
  p { margin:0 0 18px; color:#8b949e; font-size:13px; line-height:1.5; }
  .pw-wrap { position:relative; margin-bottom:12px; }
  input { width:100%; padding:12px 42px 12px 14px; border-radius:10px; border:1px solid #30363d; background:#0d1117; color:#fff; font-size:16px; text-align:center; box-sizing:border-box; }
  .eye { position:absolute; right:10px; top:50%; transform:translateY(-50%); background:none; border:none; color:#8b949e; font-size:16px; cursor:pointer; padding:4px; }
  button.submit { width:100%; padding:12px; border-radius:10px; border:none; background:#2f81f7; color:#fff; font-size:15px; font-weight:600; cursor:pointer; }
  .err { color:#f85149; font-size:13px; margin-top:12px; min-height:18px; }
</style>
</head>
<body>
  <div class="box">
    <h2>📸 QNAP 私人相簿</h2>
    <p>請輸入相簿登入密碼（登入後手機自動記住 30 天，進入後可隨時自訂密碼）</p>
    <form method="POST" action="/login">
      <div class="pw-wrap">
        <input id="pw" type="password" name="token" placeholder="輸入登入密碼" autocomplete="current-password" autofocus required>
        <button type="button" class="eye" onclick="const i=document.getElementById('pw');i.type=i.type==='password'?'text':'password'">👁️</button>
      </div>
      <button class="submit" type="submit">解鎖進入相簿</button>
    </form>
    <div class="err">__ERR__</div>
  </div>
</body>
</html>
"""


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
            self._send_json(200, {"users": db.list_line_users(), "counts": db.count_line_users_by_status()})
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
