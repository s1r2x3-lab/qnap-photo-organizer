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
import struct
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from backup_engine import BackupEngine
from db import HubDB
from line_bot import LineBot, fmt_size

PORT = int(os.environ.get("PORT", "8095"))
PHOTO_ROOT = Path(os.environ.get("PHOTO_ROOT", "/share/CACHEDEV1_DATA/Multimedia/Public_已整理")).resolve()
INBOX_DIR = Path(os.environ.get("INBOX_DIR", "/share/CACHEDEV1_DATA/Multimedia/Mobile_Inbox")).resolve()
DATA_DIR = Path(os.environ.get("DATA_DIR", "/app/data")).resolve()
ACCESS_TOKEN = os.environ.get("ACCESS_TOKEN", "").strip()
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

import threading as _threading

_SYNC_LOCK = _threading.Lock()
_SYNC_BATCH: dict[str, Any] = {
    "scanned": 0, "archived_photos": 0, "archived_videos": 0,
    "duplicates": 0, "errors": 0, "sample_paths": [],
}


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
        # Find second SOI (FFD8) inside APP1 EXIF header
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
)


INDEX_HTML = r"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,viewport-fit=cover">
<title>📸 QNAP NAS 相簿 Review & 自動備份中心</title>
<style>
  :root { --bg:#0d1117; --card:#161b22; --border:#2b313a; --text:#e6edf3; --muted:#8b949e; --accent:#2f81f7; --green:#2ea043; --red:#f85149; }
  * { box-sizing:border-box; -webkit-tap-highlight-color:transparent; }
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans TC",sans-serif; background:var(--bg); color:var(--text); }
  header { position:sticky; top:0; z-index:20; background:rgba(13,17,23,.94); backdrop-filter:blur(10px); border-bottom:1px solid var(--border); padding:10px 12px; }
  .top-row { display:flex; align-items:center; justify-content:space-between; gap:8px; }
  .brand { font-weight:700; font-size:15px; display:flex; align-items:center; gap:6px; }
  .badge { font-size:11px; background:#1f2937; color:#93c5fd; padding:3px 8px; border-radius:999px; white-space:nowrap; }
  .tabs { display:flex; gap:6px; overflow-x:auto; padding:8px 0 2px; scrollbar-width:none; }
  .tabs::-webkit-scrollbar { display:none; }
  .tab { flex:0 0 auto; border:1px solid var(--border); background:var(--card); color:var(--text); padding:6px 12px; border-radius:999px; font-size:13px; cursor:pointer; }
  .tab.active { background:var(--accent); border-color:var(--accent); color:#fff; font-weight:600; }
  .controls { display:flex; flex-wrap:wrap; gap:8px; padding:10px 12px 4px; align-items:center; }
  select, button.btn { background:var(--card); color:var(--text); border:1px solid var(--border); border-radius:8px; padding:7px 10px; font-size:13px; cursor:pointer; }
  button.btn-primary { background:var(--accent); border-color:var(--accent); color:#fff; font-weight:600; }
  button.btn-green { background:var(--green); border-color:var(--green); color:#fff; font-weight:600; }
  button.btn-red { background:var(--red); border-color:var(--red); color:#fff; font-weight:600; }
  .meta-bar { padding:4px 12px 8px; font-size:12px; color:var(--muted); display:flex; justify-content:space-between; align-items:center; }
  .grid { display:grid; grid-template-columns:repeat(3,1fr); gap:3px; padding:0 3px 80px; }
  @media (min-width:720px){ .grid { grid-template-columns:repeat(5,1fr); gap:6px; padding:0 12px 80px; } }
  @media (min-width:1100px){ .grid { grid-template-columns:repeat(7,1fr); } }
  .tile { position:relative; aspect-ratio:1/1; background:#1b2028; overflow:hidden; cursor:pointer; border-radius:4px; }
  .tile img { width:100%; height:100%; object-fit:cover; display:block; }
  .tile .tag { position:absolute; bottom:4px; left:4px; background:rgba(0,0,0,.68); color:#fff; font-size:10px; padding:2px 5px; border-radius:4px; }
  .tile .fav-dot { position:absolute; top:4px; right:4px; font-size:14px; text-shadow:0 1px 4px #000; }
  .video-ph { width:100%; height:100%; display:flex; flex-direction:column; align-items:center; justify-content:center; background:linear-gradient(135deg,#1e293b,#0f172a); color:#93c5fd; font-size:26px; }
  .video-ph span { font-size:11px; margin-top:4px; color:#cbd5e1; }
  .pager { position:fixed; bottom:0; left:0; right:0; background:rgba(13,17,23,.95); border-top:1px solid var(--border); padding:8px 12px; display:flex; justify-content:space-between; align-items:center; z-index:15; }
  /* Lightbox */
  .lb { position:fixed; inset:0; background:rgba(0,0,0,.96); z-index:50; display:none; flex-direction:column; }
  .lb.open { display:flex; }
  .lb-top { display:flex; justify-content:space-between; align-items:center; padding:10px 14px; border-bottom:1px solid #222; }
  .lb-stage { flex:1; display:flex; align-items:center; justify-content:center; overflow:hidden; position:relative; padding:8px; }
  .lb-stage img, .lb-stage video { max-width:100%; max-height:100%; object-fit:contain; border-radius:4px; }
  .lb-info { padding:8px 14px; font-size:12px; color:#cbd5e1; background:#11161d; border-top:1px solid #222; }
  .lb-actions { display:flex; gap:8px; padding:10px 14px; background:#0d1117; justify-content:space-around; flex-wrap:wrap; }
  .panel { padding:14px; max-width:760px; margin:0 auto 80px; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:14px; margin-bottom:12px; }
  .card h3 { margin:0 0 8px; font-size:15px; }
  .kv { display:flex; justify-content:space-between; padding:5px 0; border-bottom:1px solid #21262d; font-size:13px; }
  .toast { position:fixed; top:68px; left:50%; transform:translateX(-50%); background:#1f6feb; color:#fff; padding:8px 16px; border-radius:999px; font-size:13px; z-index:80; display:none; box-shadow:0 6px 20px rgba(0,0,0,.45); }
</style>
</head>
<body>
<header>
  <div class="top-row">
    <div class="brand">📸 QNAP 相簿 Review</div>
    <div style="display:flex;gap:6px;align-items:center;">
      <span class="badge" id="diskBadge">載入中...</span>
      <label class="btn btn-green" style="padding:5px 10px;font-size:12px;border-radius:8px;cursor:pointer;">
        📤 上傳備份
        <input id="uploadInput" type="file" multiple accept="image/*,video/*" style="display:none">
      </label>
    </div>
  </div>
  <div class="tabs" id="tabs">
    <button class="tab active" data-mode="random">🎲 隨機回憶</button>
    <button class="tab" data-mode="year">📅 年份月份</button>
    <button class="tab" data-mode="feature">🖼️ 無日期分類</button>
    <button class="tab" data-mode="videos">🎬 影片</button>
    <button class="tab" data-mode="favorites">❤️ 收藏</button>
    <button class="tab" data-mode="recent">🆕 最新備份</button>
    <button class="tab" data-mode="trashed">🗑️ 待刪暫存</button>
    <button class="tab" data-mode="backup">📥 備份與 LINE</button>
  </div>
</header>

<div class="controls" id="controls"></div>
<div class="meta-bar" id="metaBar"></div>
<div class="grid" id="grid"></div>
<div class="panel" id="backupPanel" style="display:none;"></div>

<div class="pager" id="pager">
  <button class="btn" id="prevPage">◀ 上一頁</button>
  <span id="pageInfo" style="font-size:12px;color:var(--muted);"></span>
  <button class="btn btn-primary" id="nextPage">下一頁 ▶</button>
</div>

<div class="lb" id="lightbox">
  <div class="lb-top">
    <span id="lbTitle" style="font-size:13px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"></span>
    <button class="btn" onclick="closeLb()">✕ 關閉</button>
  </div>
  <div class="lb-stage" id="lbStage"></div>
  <div class="lb-info" id="lbInfo"></div>
  <div class="lb-actions" id="lbActions"></div>
</div>

<div class="toast" id="toast"></div>

<script>
let state = { mode:'random', year:'', ym:'', category:'', offset:0, limit:36, items:[], total:0, stats:null, curIdx:-1 };

function toast(msg){
  const t = document.getElementById('toast');
  t.textContent = msg; t.style.display='block';
  clearTimeout(window._tt); window._tt = setTimeout(()=>t.style.display='none', 2600);
}
function fmtSize(b){
  const u=['B','KB','MB','GB','TB']; let i=0, v=Number(b||0);
  while(v>=1024 && i<u.length-1){ v/=1024; i++; }
  return v.toFixed(1)+' '+u[i];
}
async function api(url, opts){
  const r = await fetch(url, opts);
  if(r.status===401){ alert('存取權杖無效，請由正確連結開啟'); throw new Error('401'); }
  return r.json();
}

async function init(){
  const qs = new URLSearchParams(location.search);
  if(qs.get('mode')) state.mode = qs.get('mode');
  if(qs.get('year')) state.year = qs.get('year');
  if(qs.get('ym')) state.ym = qs.get('ym');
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
}

document.getElementById('tabs').addEventListener('click', e=>{
  const btn = e.target.closest('.tab');
  if(!btn) return;
  selectTab(btn.dataset.mode, true);
});

async function selectTab(mode, resetFilter){
  state.mode = mode; state.offset = 0;
  if(resetFilter){ state.year=''; state.ym=''; state.category=''; }
  document.querySelectorAll('.tab').forEach(b=>b.classList.toggle('active', b.dataset.mode===mode));
  const isBackup = mode === 'backup';
  document.getElementById('grid').style.display = isBackup ? 'none' : 'grid';
  document.getElementById('pager').style.display = isBackup ? 'none' : 'flex';
  document.getElementById('backupPanel').style.display = isBackup ? 'block' : 'none';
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
  box.innerHTML = '';
  if(state.mode === 'random'){
    box.innerHTML = `<button class="btn btn-primary" onclick="loadItems()">🎲 再換一批隨機回憶</button>`;
  } else if(state.mode === 'year'){
    const years = state.stats ? state.stats.years : [];
    if(!state.year && years.length) state.year = years[0].year;
    let html = `<select id="selYear">`;
    for(const y of years){ html += `<option value="${y.year}" ${y.year===state.year?'selected':''}>${y.year} 年 (${y.count.toLocaleString()})</option>`; }
    html += `</select><select id="selMonth"><option value="">全部月份</option></select>`;
    box.innerHTML = html;
    document.getElementById('selYear').onchange = async e=>{ state.year=e.target.value; state.ym=''; state.offset=0; await loadMonths(); await loadItems(); };
    document.getElementById('selMonth').onchange = async e=>{ state.ym=e.target.value; state.offset=0; await loadItems(); };
    await loadMonths();
  } else if(state.mode === 'feature'){
    const cats = state.stats ? state.stats.feature_categories : [];
    if(!state.category && cats.length) state.category = cats[0].category;
    let html = `<select id="selCat">`;
    for(const c of cats){
      const label = c.category.replace('01_相片_依特徵_無日期/','');
      html += `<option value="${c.category}" ${c.category===state.category?'selected':''}>${label} (${c.count.toLocaleString()})</option>`;
    }
    html += `</select>`;
    box.innerHTML = html;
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

async function loadItems(){
  const p = new URLSearchParams({
    mode: state.mode, year: state.year, ym: state.ym, category: state.category,
    limit: state.limit, offset: state.offset
  });
  const data = await api('/api/media?'+p.toString());
  state.items = data.items || [];
  state.total = data.total || 0;
  document.getElementById('metaBar').innerHTML = `<span>共 <b>${state.total.toLocaleString()}</b> 個項目</span><span>點擊相片可檢視大圖、收藏或移至待刪</span>`;
  const grid = document.getElementById('grid');
  grid.innerHTML = state.items.map((it, idx)=>{
    const label = it.exif_ym || it.exif_year || (it.media_kind==='video'?'影片':'');
    const fav = it.favorite ? `<div class="fav-dot">❤️</div>` : '';
    if(it.media_kind === 'video'){
      return `<div class="tile" onclick="openLb(${idx})"><div class="video-ph">🎬<span>${fmtSize(it.size)}</span></div><div class="tag">${label||'影片'}</div>${fav}</div>`;
    }
    return `<div class="tile" onclick="openLb(${idx})"><img loading="lazy" src="/media/thumb/${it.id}" alt=""><div class="tag">${label}</div>${fav}</div>`;
  }).join('') || `<div style="grid-column:1/-1;text-align:center;padding:48px;color:var(--muted);">這個分類目前沒有項目</div>`;

  const page = Math.floor(state.offset / state.limit) + 1;
  const pages = Math.max(1, Math.ceil(state.total / state.limit));
  document.getElementById('pageInfo').textContent = state.mode==='random' ? '隨機抽樣模式' : `第 ${page} / ${pages} 頁`;
  document.getElementById('prevPage').disabled = state.mode==='random' || state.offset <= 0;
  document.getElementById('nextPage').textContent = state.mode==='random' ? '🎲 換一批' : '下一頁 ▶';
  document.getElementById('nextPage').disabled = state.mode!=='random' && (state.offset + state.limit >= state.total);
}

document.getElementById('prevPage').onclick = ()=>{ if(state.offset>0){ state.offset=Math.max(0,state.offset-state.limit); loadItems(); window.scrollTo(0,0); } };
document.getElementById('nextPage').onclick = ()=>{ if(state.mode==='random'){ loadItems(); window.scrollTo(0,0); } else { state.offset+=state.limit; loadItems(); window.scrollTo(0,0); } };

function openLb(idx){
  state.curIdx = idx;
  const it = state.items[idx];
  if(!it) return;
  document.getElementById('lightbox').classList.add('open');
  document.getElementById('lbTitle').textContent = it.rel_path.split('/').pop();
  const stage = document.getElementById('lbStage');
  if(it.media_kind === 'video'){
    stage.innerHTML = `<video controls autoplay playsinline src="/media/raw/${it.id}"></video>`;
  } else {
    stage.innerHTML = `<img src="/media/raw/${it.id}" alt="">`;
  }
  document.getElementById('lbInfo').innerHTML =
    `📅 ${it.exif_ym||it.exif_year||'無日期'} ｜ 📷 ${it.camera_model||'無相機資訊'} ｜ 📐 ${it.width||'?'}×${it.height||'?'} ｜ 💾 ${fmtSize(it.size)}<br><span style="color:#8b949e">📁 ${it.rel_path}</span>`;

  const trashBtn = it.trashed
    ? `<button class="btn btn-green" onclick="doRestore(${it.id})">↩️ 還原回原相簿</button>`
    : `<button class="btn btn-red" onclick="doTrash(${it.id})">🗑️ 移至待刪暫存</button>`;
  document.getElementById('lbActions').innerHTML = `
    <button class="btn" onclick="navLb(-1)">◀ 上一張</button>
    <button class="btn" onclick="doFav(${it.id})">${it.favorite?'❤️ 已收藏':'🤍 加入收藏'}</button>
    ${trashBtn}
    <a class="btn" href="/media/raw/${it.id}?download=1" style="text-decoration:none;">⬇️ 原檔</a>
    <button class="btn" onclick="navLb(1)">下一張 ▶</button>
  `;
}
function closeLb(){
  document.getElementById('lbStage').innerHTML = '';
  document.getElementById('lightbox').classList.remove('open');
}
function navLb(delta){
  const n = state.curIdx + delta;
  if(n >= 0 && n < state.items.length) openLb(n);
}
async function doFav(id){
  const r = await api('/api/favorite/'+id, {method:'POST'});
  state.items[state.curIdx].favorite = r.favorite;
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
  closeLb(); await refreshStats(); await loadItems();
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
  const d = await api('/api/backup/status');
  const runsHtml = (d.recent_runs || []).map(r=>
    `<div class="kv"><span>${r.run_at} (${r.source})</span><span>+${r.archived_photos}照 / +${r.archived_videos}影 / 略過${r.duplicates}重複</span></div>`
  ).join('') || '<div style="color:var(--muted);font-size:13px;">尚無自動備份紀錄</div>';

  document.getElementById('backupPanel').innerHTML = `
    <div class="card">
      <h3>📱 iPhone 原生「捷徑」全自動備份（免裝任何 App！）</h3>
      <p style="font-size:12px;color:var(--muted);margin:0 0 10px;line-height:1.5;">
        在 iPhone 內建「捷徑 App → 自動化 → 新增個人自動化」設為<b>每天 23:00 或接上充電器時（立即執行、不詢問）</b>：
      </p>
      <ol style="font-size:12px;color:#cbd5e1;padding-left:18px;margin:0 0 10px;line-height:1.7;">
        <li>動作 1：<b>尋找相片</b> → 篩選條件「拍攝日期 在最近 2 天內」</li>
        <li>動作 2：<b>重複執行每一項目</b>（對象：相片）</li>
        <li>迴圈內動作：<b>取得 URL 內容</b> → 貼上「同步上傳網址」、方法選 <b>POST</b>、要求內文選 <b>檔案 → 重複項目</b>（免填任何標頭，NAS 自動辨識 HEIC/JPG/MOV 與 SHA-256 去重！）</li>
        <li>迴圈外動作（選填）：<b>取得 URL 內容</b> → 貼上「完成通知網址」、方法選 <b>POST</b>（自動觸發 LINE 備份結報推播）</li>
      </ol>
      <div class="kv" style="flex-direction:column;gap:6px;">
        <span>🔗 自動同步上傳網址（POST 檔案）：</span>
        <div style="display:flex;gap:6px;">
          <input readonly value="${d.auto_sync_url}" style="flex:1;background:#0d1117;color:#93c5fd;border:1px solid var(--border);border-radius:6px;padding:6px 8px;font-size:11px;">
          <button class="btn btn-primary" onclick="copyText('${d.auto_sync_url}')">複製</button>
        </div>
      </div>
      <div class="kv" style="flex-direction:column;gap:6px;border-bottom:none;">
        <span>🔔 完成通知網址（POST 觸發 LINE 結報）：</span>
        <div style="display:flex;gap:6px;">
          <input readonly value="${d.auto_sync_finish_url}" style="flex:1;background:#0d1117;color:#86efac;border:1px solid var(--border);border-radius:6px;padding:6px 8px;font-size:11px;">
          <button class="btn btn-green" onclick="copyText('${d.auto_sync_finish_url}')">複製</button>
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
      <div class="kv"><span>永久 HTTPS 網址</span><span>${d.public_base_url || '（尚未設定）'}</span></div>
      <div class="kv"><span>LINE Webhook URL</span><code>${(d.public_base_url||'') + '/line/webhook'}</code></div>
      <div class="kv"><span>LINE 自動通知對象</span><span>${d.notify_user_id || '（尚未綁定，在 LINE 傳「選單」即可自動綁定）'}</span></div>
    </div>
    <div class="card">
      <h3>🕒 最近備份歸檔紀錄</h3>
      ${runsHtml}
    </div>
  `;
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
  .box { width:100%; max-width:340px; background:#161b22; border:1px solid #2b313a; border-radius:16px; padding:26px 22px; text-align:center; box-shadow:0 12px 32px rgba(0,0,0,.45); }
  h2 { margin:0 0 8px; font-size:20px; }
  p { margin:0 0 18px; color:#8b949e; font-size:13px; }
  input { width:100%; padding:12px 14px; border-radius:10px; border:1px solid #30363d; background:#0d1117; color:#fff; font-size:16px; text-align:center; box-sizing:border-box; margin-bottom:12px; }
  button { width:100%; padding:12px; border-radius:10px; border:none; background:#2f81f7; color:#fff; font-size:15px; font-weight:600; cursor:pointer; }
  .err { color:#f85149; font-size:13px; margin-top:10px; min-height:18px; }
</style>
</head>
<body>
  <div class="box">
    <h2>📸 QNAP 私人相簿</h2>
    <p>請輸入存取密碼（登入後手機自動記住 30 天）</p>
    <form method="POST" action="/login">
      <input type="password" name="token" placeholder="輸入存取密碼" autocomplete="current-password" autofocus required>
      <button type="submit">解鎖進入相簿</button>
    </form>
    <div class="err">__ERR__</div>
  </div>
</body>
</html>
"""


class HubHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        # Keep logs concise on NAS
        print(f"[HTTP] {self.address_string()} {fmt % args}", flush=True)

    def _send_json(self, code: int, obj: Any) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_text(self, code: int, text: str, ctype: str = "text/plain; charset=utf-8") -> None:
        raw = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _check_auth(self, qs: dict[str, list[str]]) -> tuple[bool, bool]:
        """回傳 (是否授權通過, 是否需要設定 Cookie)。"""
        if not ACCESS_TOKEN:
            return True, False
        tok_q = (qs.get("token") or [""])[0]
        if tok_q and hmac.compare_digest(tok_q, ACCESS_TOKEN):
            return True, True
        hdr_tok = self.headers.get("X-Access-Token", "")
        if hdr_tok and hmac.compare_digest(hdr_tok, ACCESS_TOKEN):
            return True, False
        cookie_hdr = self.headers.get("Cookie", "")
        if cookie_hdr:
            ck = http.cookies.SimpleCookie()
            ck.load(cookie_hdr)
            if "nas_photo_token" in ck and hmac.compare_digest(ck["nas_photo_token"].value, ACCESS_TOKEN):
                return True, False
        return False, False

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/health":
            self._send_json(200, {"ok": True, "indexed": db.count_media(), "line_configured": line_bot.is_configured})
            return

        # Media endpoints allow either authenticated session OR signed HMAC link (for LINE Flex cards)
        if path.startswith("/media/"):
            parts = path.strip("/").split("/")
            if len(parts) == 3 and parts[1] in ("thumb", "raw") and parts[2].isdigit():
                kind = parts[1]
                mid = int(parts[2])
                authed, _ = self._check_auth(qs)
                sig_ok = verify_sig(mid, kind, (qs.get("sig") or [""])[0], (qs.get("exp") or [""])[0])
                if not authed and not sig_ok:
                    self._send_text(401, "Unauthorized")
                    return
                self._serve_media(mid, kind, download=bool(qs.get("download")))
                return
            self._send_text(404, "Not Found")
            return

        authed, set_cookie = self._check_auth(qs)
        if not authed:
            if path == "/":
                self._send_text(200, LOGIN_HTML.replace("__ERR__", ""), "text/html; charset=utf-8")
                return
            self._send_text(401, "🔒 需要登入（請開啟相簿首頁輸入存取密碼）")
            return

        if path == "/":
            if set_cookie:
                self.send_response(302)
                self.send_header("Set-Cookie", f"nas_photo_token={ACCESS_TOKEN}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000")
                clean_qs = {k: v[0] for k, v in qs.items() if k != "token"}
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
            items, total = db.query_media(
                mode=(qs.get("mode") or ["random"])[0],
                year=(qs.get("year") or [""])[0],
                ym=(qs.get("ym") or [""])[0],
                category=(qs.get("category") or [""])[0],
                media_kind=(qs.get("media_kind") or [""])[0],
                limit=int((qs.get("limit") or ["36"])[0]),
                offset=int((qs.get("offset") or ["0"])[0]),
            )
            self._send_json(200, {"items": items, "total": total})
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
            # Respond 200 immediately; process events in background thread so LINE never times out
            import threading
            threading.Thread(target=line_bot.handle_webhook, args=(payload,), daemon=True).start()
            self._send_json(200, {"ok": True})
            return

        if path == "/login":
            raw_body = self.rfile.read(min(length, 4096)).decode("utf-8", errors="ignore")
            form = urllib.parse.parse_qs(raw_body)
            entered = (form.get("token") or [""])[0].strip()
            if ACCESS_TOKEN and hmac.compare_digest(entered, ACCESS_TOKEN):
                self.send_response(302)
                self.send_header("Set-Cookie", f"nas_photo_token={ACCESS_TOKEN}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000")
                self.send_header("Location", "/")
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self._send_text(401, LOGIN_HTML.replace("__ERR__", "❌ 密碼錯誤，請再試一次"), "text/html; charset=utf-8")
            return

        authed, _ = self._check_auth(qs)
        if not authed:
            self._send_json(401, {"error": "unauthorized"})
            return

        if path in ("/api/upload", "/api/auto-sync"):
            is_auto = path == "/api/auto-sync"
            raw_name = (qs.get("filename") or [self.headers.get("X-Filename", "")])[0].strip()
            ctype = self.headers.get("Content-Type", "")
            up_dir = INBOX_DIR / ("phone_autosync" if is_auto else "web_uploads")
            up_dir.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            tmp_raw = up_dir / f"tmp_{stamp}_{int(time.time()*1000)%10000}.bin"

            # Stream body to disk (never buffers big 4K videos in 1GB RAM!)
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

            # Determine safe final filename + accurate extension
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

        if path.startswith("/api/favorite/"):
            mid = int(path.split("/")[-1])
            val = db.toggle_favorite(mid)
            self._send_json(200, {"ok": val is not None, "favorite": val})
            return

        if path.startswith("/api/trash/"):
            mid = int(path.split("/")[-1])
            ok, msg = trash_media(mid)
            self._send_json(200, {"ok": ok, "message": msg})
            return

        if path.startswith("/api/restore/"):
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
        print("📚 Indexing existing 114,189 photos/videos from manifest.csv...", flush=True)
        t0 = time.time()
        res = db.bootstrap_from_manifest()
        print(f"✅ Indexed {res['imported']:,} items in {time.time()-t0:.1f}s!", flush=True)
    else:
        print(f"✅ Loaded existing index: {db.count_media():,} items.", flush=True)

    backup_engine.start_background()
    print(f"📥 Auto-backup watcher started (every {AUTO_BACKUP_INTERVAL}s on {INBOX_DIR})", flush=True)
    print(f"💬 LINE Bot configured: {line_bot.is_configured}", flush=True)

    srv = ThreadingHTTPServer(("0.0.0.0", PORT), HubHandler)
    srv.serve_forever()


if __name__ == "__main__":
    main()
