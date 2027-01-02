#!/usr/bin/env python3
"""Apple Photos / iOS 18 深色玻璃風格網頁相簿介面（零外部框架，支援 PWA、觸控手勢、雙擊縮放、幻燈片與響應式佈局）。"""
from __future__ import annotations

FAVICON_SVG = (
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E"
    "%3Crect width='100' height='100' rx='24' fill='%23ffffff'/%3E"
    "%3Crect x='41' y='10' width='18' height='34' rx='9' fill='%23ff9f0a'/%3E"
    "%3Crect x='41' y='56' width='18' height='34' rx='9' fill='%230a84ff'/%3E"
    "%3Crect x='10' y='41' width='34' height='18' rx='9' fill='%23ff375f'/%3E"
    "%3Crect x='56' y='41' width='34' height='18' rx='9' fill='%2330d158'/%3E"
    "%3Crect x='41' y='10' width='18' height='34' rx='9' fill='%23ffd60a' transform='rotate(45 50 50)'/%3E"
    "%3Crect x='41' y='10' width='18' height='34' rx='9' fill='%2332ade6' transform='rotate(135 50 50)'/%3E"
    "%3Crect x='41' y='10' width='18' height='34' rx='9' fill='%23af52de' transform='rotate(225 50 50)'/%3E"
    "%3Crect x='41' y='10' width='18' height='34' rx='9' fill='%23ff453a' transform='rotate(315 50 50)'/%3E"
    "%3C/svg%3E"
)

INDEX_HTML = (
    r"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="NAS 相簿">
<meta name="theme-color" content="#000000">
<link rel="icon" href="__FAVICON__">
<link rel="apple-touch-icon" href="__FAVICON__">
<title>QNAP 家庭相簿</title>
<style>
  :root {
    --bg: #000000;
    --bg-elev: #121216;
    --surface: #1c1c1e;
    --surface-2: #2c2c2e;
    --surface-3: #3a3a3c;
    --glass: rgba(24, 24, 28, 0.78);
    --glass-strong: rgba(18, 18, 22, 0.90);
    --border: rgba(255, 255, 255, 0.10);
    --border-strong: rgba(255, 255, 255, 0.16);
    --text: #ffffff;
    --text-2: rgba(235, 235, 245, 0.72);
    --text-3: rgba(235, 235, 245, 0.44);
    --blue: #0a84ff;
    --indigo: #5e5ce6;
    --pink: #ff375f;
    --green: #30d158;
    --orange: #ff9f0a;
    --red: #ff453a;
    --safe-t: env(safe-area-inset-top, 0px);
    --safe-b: env(safe-area-inset-bottom, 0px);
    --grid-cols-m: 3;
    --grid-cols-d: 6;
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html, body {
    margin: 0;
    padding: 0;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "SF Pro TC", "PingFang TC", "Microsoft JhengHei UI", "Noto Sans TC", sans-serif;
    -webkit-font-smoothing: antialiased;
    font-variant-numeric: tabular-nums;
    overscroll-behavior-y: none;
  }
  svg.ic { width: 18px; height: 18px; stroke: currentColor; fill: none; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round; flex-shrink: 0; }
  svg.ic-sm { width: 15px; height: 15px; }
  svg.ic-fill { fill: currentColor; stroke: none; }

  /* Frosted Top Navigation */
  header {
    position: sticky;
    top: 0;
    z-index: 30;
    padding: calc(10px + var(--safe-t)) 14px 10px;
    background: var(--glass);
    backdrop-filter: saturate(180%) blur(24px);
    -webkit-backdrop-filter: saturate(180%) blur(24px);
    border-bottom: 0.5px solid var(--border);
  }
  .nav-inner { max-width: 1380px; margin: 0 auto; }
  .top-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  .brand { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .app-logo {
    width: 30px; height: 30px; border-radius: 8px; background: #fff;
    display: flex; align-items: center; justify-content: center;
    box-shadow: 0 2px 10px rgba(10,132,255,.28); flex-shrink: 0;
  }
  .brand-txt { display: flex; flex-direction: column; min-width: 0; }
  .brand-title { font-weight: 700; font-size: 16px; letter-spacing: -0.2px; line-height: 1.15; white-space: nowrap; }
  .brand-sub { font-size: 11px; color: var(--text-3); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .top-actions { display: flex; align-items: center; gap: 7px; flex-shrink: 0; }

  .pill-btn, .icon-btn, select.ios-select {
    appearance: none;
    border: 0.5px solid var(--border);
    background: rgba(255, 255, 255, 0.08);
    color: var(--text);
    border-radius: 999px;
    font-family: inherit;
    font-size: 13px;
    font-weight: 500;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 5px;
    text-decoration: none;
    transition: background .15s, transform .12s, border-color .15s;
  }
  .pill-btn { padding: 7px 13px; }
  .icon-btn { width: 34px; height: 34px; padding: 0; }
  select.ios-select {
    padding: 7px 28px 7px 13px;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 24 24' fill='none' stroke='%23aeb4be' stroke-width='2.4' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpolyline points='6 9 12 15 18 9'/%3E%3C/svg%3E");
    background-repeat: no-repeat;
    background-position: right 10px center;
  }
  select.ios-select option { background: #1c1c1e; color: #fff; }
  .pill-btn:active, .icon-btn:active { transform: scale(0.95); }
  .pill-btn:disabled, .icon-btn:disabled { opacity: 0.36; cursor: not-allowed; transform: none; }
  .pill-blue { background: var(--blue); border-color: rgba(255,255,255,.15); color: #fff; font-weight: 600; }
  .pill-green { background: var(--green); border-color: rgba(255,255,255,.15); color: #05220d; font-weight: 700; }
  .pill-red { background: rgba(255,69,58,.18); border-color: rgba(255,69,58,.42); color: #ff6961; font-weight: 600; }
  .pill-red-solid { background: var(--red); border-color: transparent; color: #fff; font-weight: 600; }
  .pill-amber { background: rgba(255,159,10,.20); border-color: rgba(255,159,10,.45); color: #ffd426; font-weight: 600; }

  /* Secondary Category Strip */
  .sub-tabs {
    display: flex; gap: 6px; overflow-x: auto; padding-top: 10px; scrollbar-width: none;
  }
  .sub-tabs::-webkit-scrollbar { display: none; }
  .chip {
    flex: 0 0 auto;
    border: 0.5px solid transparent;
    background: rgba(255, 255, 255, 0.06);
    color: var(--text-2);
    padding: 6px 13px;
    border-radius: 999px;
    font-size: 13px;
    font-weight: 500;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    transition: all .16s ease;
  }
  .chip.active {
    background: #ffffff;
    color: #000000;
    font-weight: 600;
    box-shadow: 0 2px 10px rgba(255,255,255,.18);
  }
  .chip .cnt {
    font-size: 11px; padding: 1px 6px; border-radius: 999px;
    background: rgba(255,69,58,.24); color: #ff6961; font-weight: 600;
  }
  .chip.active .cnt { background: rgba(255,69,58,.15); color: #d70015; }

  /* iOS Spotlight Search Bar */
  .search-drawer {
    max-width: 1380px; margin: 0 auto;
    padding: 10px 14px 2px;
    display: none;
  }
  .search-drawer.open { display: block; }
  @media (min-width: 840px) { .search-drawer.allow { display: block; } }
  .search-box {
    display: flex; align-items: center; gap: 8px;
    background: var(--surface);
    border: 0.5px solid var(--border);
    border-radius: 14px;
    padding: 4px 6px 4px 12px;
    transition: border-color .15s, box-shadow .15s;
  }
  .search-box:focus-within { border-color: var(--blue); box-shadow: 0 0 0 3px rgba(10,132,255,.22); }
  .search-box input {
    flex: 1; background: transparent; border: none; color: var(--text);
    font-size: 14px; padding: 7px 0; outline: none; font-family: inherit;
  }
  .search-box input::placeholder { color: var(--text-3); }

  /* Main Container */
  main { max-width: 1380px; margin: 0 auto; padding-bottom: calc(108px + var(--safe-b)); }

  /* Apple Photos Memory Hero Banner */
  .memory-hero {
    position: relative;
    margin: 12px 14px 10px;
    height: 196px;
    border-radius: 22px;
    overflow: hidden;
    background: linear-gradient(135deg, #1b2238 0%, #10121a 100%);
    border: 0.5px solid var(--border-strong);
    box-shadow: 0 18px 40px rgba(0, 0, 0, 0.55);
    display: none;
    cursor: pointer;
  }
  @media (min-width: 720px) { .memory-hero { height: 248px; } }
  .memory-hero.show { display: block; }
  .memory-hero img.hero-bg {
    position: absolute; inset: 0; width: 100%; height: 100%;
    object-fit: cover; filter: brightness(0.76) saturate(1.12);
    transform: scale(1.02); transition: transform .6s ease;
  }
  .memory-hero:hover img.hero-bg { transform: scale(1.06); }
  .memory-hero::after {
    content: ""; position: absolute; inset: 0;
    background: linear-gradient(180deg, rgba(0,0,0,0.08) 0%, rgba(0,0,0,0.22) 45%, rgba(0,0,0,0.86) 100%);
  }
  .hero-content {
    position: absolute; inset: 0; z-index: 2; padding: 18px 20px;
    display: flex; flex-direction: column; justify-content: flex-end; gap: 6px;
  }
  .hero-kicker { font-size: 11px; font-weight: 700; letter-spacing: 1px; text-transform: uppercase; color: #93c5fd; }
  .hero-title { font-size: 26px; font-weight: 800; letter-spacing: -0.4px; line-height: 1.15; text-shadow: 0 2px 14px rgba(0,0,0,.5); }
  .hero-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
  .hero-sub { font-size: 13px; color: rgba(255,255,255,.80); }
  .hero-btns { display: flex; gap: 8px; }
  .hero-play {
    background: rgba(255,255,255,.92); color: #000; border: none; border-radius: 999px;
    padding: 7px 14px; font-size: 13px; font-weight: 700; cursor: pointer;
    display: inline-flex; align-items: center; gap: 5px;
  }
  .hero-glass {
    background: rgba(255,255,255,.16); backdrop-filter: blur(16px); color: #fff;
    border: 0.5px solid rgba(255,255,255,.28); border-radius: 999px;
    padding: 7px 13px; font-size: 13px; font-weight: 600; cursor: pointer;
    display: inline-flex; align-items: center; gap: 5px;
  }

  /* Controls & Meta Bar */
  .controls {
    display: flex; flex-wrap: wrap; gap: 8px; padding: 10px 14px 4px;
    align-items: center; justify-content: space-between;
  }
  .controls-left, .controls-right { display: flex; flex-wrap: wrap; gap: 7px; align-items: center; }
  .meta-bar {
    padding: 4px 14px 10px; font-size: 12px; color: var(--text-3);
    display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px;
  }

  /* Edge-to-Edge Apple Photos Grid */
  .grid {
    display: grid;
    grid-template-columns: repeat(var(--grid-cols-m), 1fr);
    gap: 2px;
    padding: 0 2px;
  }
  @media (min-width: 720px) {
    .grid { grid-template-columns: repeat(var(--grid-cols-d), 1fr); gap: 4px; padding: 0 14px; }
  }
  .tile {
    position: relative;
    aspect-ratio: 1 / 1;
    background: #141418;
    overflow: hidden;
    cursor: pointer;
    border-radius: 2px;
  }
  @media (min-width: 720px) { .tile { border-radius: 8px; } }
  .tile img {
    width: 100%; height: 100%; object-fit: cover; display: block;
    transition: transform .25s ease, opacity .25s ease;
  }
  @media (hover: hover) { .tile:hover img { transform: scale(1.04); } }
  .tile.selected img, .tile.selected .video-ph { transform: scale(0.88); border-radius: 10px; opacity: 0.72; }
  .tile.selected::after {
    content: ""; position: absolute; inset: 0; border: 2.5px solid var(--blue); border-radius: inherit; pointer-events: none;
  }
  .tile .sel-ring {
    position: absolute; top: 7px; right: 7px; width: 24px; height: 24px;
    border-radius: 50%; border: 2px solid rgba(255,255,255,.9);
    background: rgba(0,0,0,.35); color: #fff;
    display: none; align-items: center; justify-content: center;
    font-size: 13px; font-weight: 700; z-index: 4;
    box-shadow: 0 2px 8px rgba(0,0,0,.45);
  }
  body.select-mode .tile .sel-ring { display: flex; }
  .tile.selected .sel-ring { background: var(--blue); border-color: var(--blue); }

  .tile-scrim {
    position: absolute; left: 0; right: 0; bottom: 0; height: 34%;
    background: linear-gradient(180deg, transparent, rgba(0,0,0,.68));
    pointer-events: none;
  }
  .tile .tag {
    position: absolute; bottom: 5px; left: 6px; color: rgba(255,255,255,.92);
    font-size: 10px; font-weight: 600; text-shadow: 0 1px 4px rgba(0,0,0,.85);
    pointer-events: none;
  }
  .tile .exact-pill {
    position: absolute; top: 6px; left: 6px; background: var(--orange); color: #000;
    font-size: 9px; font-weight: 800; padding: 2px 6px; border-radius: 999px;
  }
  .tile .fav-badge {
    position: absolute; bottom: 5px; right: 6px; color: var(--pink);
    filter: drop-shadow(0 1px 4px rgba(0,0,0,.85)); pointer-events: none;
  }
  .video-ph {
    width: 100%; height: 100%; display: flex; flex-direction: column;
    align-items: center; justify-content: center; gap: 6px;
    background: radial-gradient(circle at 30% 25%, #23304d, #0f131d);
    transition: transform .22s ease, opacity .22s ease;
  }
  .play-orb {
    width: 40px; height: 40px; border-radius: 50%;
    background: rgba(255,255,255,.16); backdrop-filter: blur(12px);
    border: 1px solid rgba(255,255,255,.28); color: #fff;
    display: flex; align-items: center; justify-content: center;
  }
  .video-sz { font-size: 11px; color: rgba(255,255,255,.76); font-weight: 500; }

  /* Inline Pager (sits gracefully above floating dock) */
  .pager-wrap {
    display: flex; justify-content: center; align-items: center; gap: 12px;
    padding: 20px 14px 8px;
  }

  /* Floating iOS Bottom Dock */
  .dock-wrap {
    position: fixed;
    left: 0; right: 0;
    bottom: calc(12px + var(--safe-b));
    z-index: 25;
    display: flex;
    justify-content: center;
    padding: 0 14px;
    pointer-events: none;
  }
  .dock {
    pointer-events: auto;
    display: flex;
    align-items: center;
    gap: 4px;
    padding: 6px 8px;
    border-radius: 999px;
    background: rgba(28, 28, 32, 0.84);
    backdrop-filter: saturate(190%) blur(26px);
    -webkit-backdrop-filter: saturate(190%) blur(26px);
    border: 0.5px solid var(--border-strong);
    box-shadow: 0 12px 36px rgba(0, 0, 0, 0.65);
    max-width: 100%;
  }
  .dock-btn {
    border: none; background: transparent; color: var(--text-2);
    border-radius: 999px; padding: 7px 13px; cursor: pointer;
    display: flex; flex-direction: column; align-items: center; gap: 2px;
    font-family: inherit; font-size: 10px; font-weight: 600;
    transition: background .16s, color .16s, transform .12s;
    min-width: 58px;
  }
  .dock-btn.active { background: rgba(10, 132, 255, 0.22); color: #5ac8fa; }
  .dock-btn:active { transform: scale(0.93); }

  /* Floating Batch Action Bar */
  .batch-dock {
    pointer-events: auto;
    display: none;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 9px 14px;
    border-radius: 20px;
    background: rgba(18, 28, 46, 0.94);
    backdrop-filter: saturate(180%) blur(24px);
    border: 1px solid rgba(10, 132, 255, 0.48);
    box-shadow: 0 14px 38px rgba(0, 0, 0, 0.72);
    width: 100%;
    max-width: 680px;
    flex-wrap: wrap;
  }
  .batch-dock.open { display: flex; }

  /* Immersive Apple Photos Lightbox */
  .lb {
    position: fixed; inset: 0; background: #000000; z-index: 60;
    display: none; flex-direction: column; touch-action: none;
    transition: background .2s ease;
  }
  .lb.open { display: flex; }
  .lb-hud { transition: opacity .22s ease, transform .22s ease; }
  .lb.chrome-hidden .lb-hud { opacity: 0; pointer-events: none; }
  .lb-top {
    position: absolute; top: 0; left: 0; right: 0; z-index: 5;
    padding: calc(12px + var(--safe-t)) 14px 14px;
    background: linear-gradient(180deg, rgba(0,0,0,.78) 0%, transparent 100%);
    display: flex; justify-content: space-between; align-items: center; gap: 10px;
  }
  .lb-meta-top { display: flex; flex-direction: column; min-width: 0; }
  .lb-date { font-size: 15px; font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .lb-sub { font-size: 11px; color: rgba(255,255,255,.72); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .lb-stage {
    flex: 1; display: flex; align-items: center; justify-content: center;
    overflow: hidden; position: relative; user-select: none;
  }
  .lb-stage img, .lb-stage video {
    max-width: 100%; max-height: 100%; object-fit: contain;
    transition: transform .18s ease-out, opacity .18s ease-out;
  }
  .lb-arrow {
    position: absolute; top: 50%; transform: translateY(-50%); z-index: 4;
    width: 44px; height: 44px; border-radius: 50%;
    background: rgba(28, 28, 32, 0.65); backdrop-filter: blur(14px);
    border: 0.5px solid rgba(255,255,255,.18); color: #fff;
    cursor: pointer; display: none; align-items: center; justify-content: center;
  }
  @media (min-width: 720px) { .lb-arrow { display: flex; } }
  .lb-arrow.prev { left: 18px; }
  .lb-arrow.next { right: 18px; }
  .lb-bottom {
    position: absolute; bottom: 0; left: 0; right: 0; z-index: 5;
    padding: 16px 14px calc(14px + var(--safe-b));
    background: linear-gradient(0deg, rgba(0,0,0,.85) 0%, transparent 100%);
    display: flex; justify-content: center;
  }
  .lb-dock {
    display: flex; align-items: center; gap: 6px; padding: 6px 10px;
    border-radius: 999px; background: rgba(34, 34, 40, 0.78);
    backdrop-filter: saturate(180%) blur(24px);
    border: 0.5px solid rgba(255,255,255,.16);
    flex-wrap: wrap; justify-content: center;
  }
  .lb-btn {
    border: none; background: transparent; color: #fff;
    border-radius: 999px; padding: 8px 13px; font-size: 13px; font-weight: 500;
    cursor: pointer; display: inline-flex; align-items: center; gap: 5px;
    text-decoration: none; font-family: inherit;
    transition: background .15s, transform .12s;
  }
  .lb-btn:hover { background: rgba(255,255,255,.12); }
  .lb-btn:active { transform: scale(0.92); }
  .lb-btn.fav-on { color: var(--pink); }
  .lb-btn.danger { color: #ff6961; }
  .lb-btn.playing { background: rgba(10,132,255,.28); color: #64d2ff; }

  /* Slide-Up iOS Info Sheet inside Lightbox */
  .info-sheet {
    position: absolute; left: 50%; transform: translateX(-50%) translateY(115%);
    bottom: calc(76px + var(--safe-b)); z-index: 6;
    width: calc(100% - 28px); max-width: 460px;
    background: rgba(28, 28, 32, 0.94); backdrop-filter: blur(28px);
    border: 0.5px solid var(--border-strong); border-radius: 20px;
    padding: 16px 18px; transition: transform .24s cubic-bezier(.2,.8,.2,1);
    box-shadow: 0 20px 50px rgba(0,0,0,.75);
  }
  .info-sheet.open { transform: translateX(-50%) translateY(0); }
  .info-row { display: flex; justify-content: space-between; gap: 12px; padding: 7px 0; border-bottom: 0.5px solid var(--border); font-size: 13px; }
  .info-row:last-child { border-bottom: none; }
  .info-k { color: var(--text-3); flex-shrink: 0; }
  .info-v { color: var(--text); text-align: right; word-break: break-all; }

  /* iOS Settings Grouped Panel */
  .panel { padding: 14px; max-width: 780px; margin: 0 auto; display: none; }
  .panel.open { display: block; }
  .sec-title {
    font-size: 12px; font-weight: 700; letter-spacing: 0.6px; text-transform: uppercase;
    color: var(--text-3); padding: 14px 14px 6px;
  }
  .ios-card {
    background: var(--surface); border: 0.5px solid var(--border);
    border-radius: 18px; padding: 16px; margin-bottom: 12px;
  }
  .ios-card h3 { margin: 0 0 10px; font-size: 16px; font-weight: 700; display: flex; align-items: center; gap: 8px; }
  .kv {
    display: flex; justify-content: space-between; align-items: center; gap: 10px;
    padding: 9px 0; border-bottom: 0.5px solid var(--border); font-size: 13px;
  }
  .kv:last-child { border-bottom: none; }
  .storage-bar {
    height: 10px; border-radius: 999px; background: var(--surface-2); overflow: hidden; margin: 10px 0 8px;
  }
  .storage-fill { height: 100%; background: linear-gradient(90deg, #0a84ff, #5ac8fa); border-radius: 999px; }
  .bento-4 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; margin-top: 10px; }
  @media (min-width: 560px) { .bento-4 { grid-template-columns: repeat(4, 1fr); } }
  .bento-stat { background: var(--surface-2); border-radius: 14px; padding: 11px 12px; }
  .bento-stat .k { font-size: 11px; color: var(--text-3); }
  .bento-stat .v { font-size: 18px; font-weight: 700; margin-top: 3px; }
  .ios-input {
    width: 100%; background: #0e0e11; color: #fff; border: 0.5px solid var(--border-strong);
    border-radius: 12px; padding: 11px 13px; font-size: 14px; font-family: inherit; outline: none;
  }
  .ios-input:focus { border-color: var(--blue); box-shadow: 0 0 0 3px rgba(10,132,255,.22); }
  .form-row { display: flex; flex-direction: column; gap: 5px; margin-bottom: 10px; }
  .form-row label { font-size: 12px; color: var(--text-2); }

  /* Floating iOS Dynamic Island Style Toast */
  .toast {
    position: fixed; top: calc(14px + var(--safe-t)); left: 50%; transform: translateX(-50%) translateY(-120%);
    background: rgba(34, 34, 40, 0.94); backdrop-filter: blur(20px);
    border: 0.5px solid var(--border-strong); color: #fff;
    padding: 10px 18px; border-radius: 999px; font-size: 13px; font-weight: 600;
    z-index: 95; box-shadow: 0 10px 30px rgba(0,0,0,.6);
    transition: transform .26s cubic-bezier(.2,.9,.3,1); max-width: 90vw; text-align: center;
    pointer-events: none;
  }
  .toast.show { transform: translateX(-50%) translateY(0); }

  .empty-box {
    grid-column: 1 / -1; text-align: center; padding: 64px 20px; color: var(--text-3);
    display: flex; flex-direction: column; align-items: center; gap: 10px;
  }
</style>
</head>
<body>

<header>
  <div class="nav-inner">
    <div class="top-row">
      <div class="brand">
        <div class="app-logo">
          <svg width="22" height="22" viewBox="0 0 100 100">
            <rect x="41" y="10" width="18" height="34" rx="9" fill="#ff9f0a"/>
            <rect x="41" y="56" width="18" height="34" rx="9" fill="#0a84ff"/>
            <rect x="10" y="41" width="34" height="18" rx="9" fill="#ff375f"/>
            <rect x="56" y="41" width="34" height="18" rx="9" fill="#30d158"/>
            <rect x="41" y="10" width="18" height="34" rx="9" fill="#ffd60a" transform="rotate(45 50 50)"/>
            <rect x="41" y="10" width="18" height="34" rx="9" fill="#32ade6" transform="rotate(135 50 50)"/>
            <rect x="41" y="10" width="18" height="34" rx="9" fill="#af52de" transform="rotate(225 50 50)"/>
            <rect x="41" y="10" width="18" height="34" rx="9" fill="#ff453a" transform="rotate(315 50 50)"/>
          </svg>
        </div>
        <div class="brand-txt">
          <span class="brand-title">QNAP 家庭相簿</span>
          <span class="brand-sub" id="diskSub">正在同步 NAS 相簿...</span>
        </div>
      </div>
      <div class="top-actions">
        <button class="icon-btn" id="toggleSearchBtn" onclick="toggleSearch()" title="搜尋相片">
          <svg class="ic" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
        </button>
        <label class="pill-btn pill-green" style="cursor:pointer;" title="從手機挑選照片上傳備份">
          <svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>
          <span>備份</span>
          <input id="uploadInput" type="file" multiple accept="image/*,video/*" style="display:none">
        </label>
        <button class="icon-btn" onclick="doLogout()" title="登出">
          <svg class="ic" viewBox="0 0 24 24"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>
        </button>
      </div>
    </div>

    <div class="sub-tabs" id="subTabs">
      <button class="chip active" data-mode="random">隨機回憶</button>
      <button class="chip" data-mode="onthisday">那年今日</button>
      <button class="chip" data-mode="year">年份時間軸</button>
      <button class="chip" data-mode="videos">影片</button>
      <button class="chip" data-mode="favorites">已收藏</button>
      <button class="chip" data-mode="feature">無日期分類</button>
      <button class="chip" data-mode="recent">最新備份</button>
      <button class="chip" data-mode="trashed" id="tabTrashed">待刪暫存</button>
      <button class="chip" data-mode="backup" id="tabBackup">設定與成員</button>
    </div>
  </div>
</header>

<div class="search-drawer allow" id="searchDrawer">
  <div class="search-box">
    <svg class="ic ic-sm" style="color:var(--text-3)" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
    <input id="searchInput" type="search" placeholder="搜尋相機型號、檔名或年月（例如 Canon、iPhone、2011-05）">
    <button class="icon-btn" id="clearSearchBtn" style="display:none;width:28px;height:28px;" title="清除">✕</button>
    <button class="pill-btn pill-blue" style="padding:6px 13px;font-size:12px;" id="searchBtn">搜尋</button>
  </div>
</div>

<main>
  <div class="memory-hero" id="memoryHero"></div>
  <div class="controls" id="controls"></div>
  <div class="meta-bar" id="metaBar"></div>
  <div class="grid" id="grid"></div>
  <div class="pager-wrap" id="pager">
    <button class="pill-btn" id="prevPage">◀ 上一頁</button>
    <span id="pageInfo" style="font-size:12px;color:var(--text-3);"></span>
    <button class="pill-btn pill-blue" id="nextPage">下一頁 ▶</button>
  </div>
  <div class="panel" id="backupPanel"></div>
</main>

<!-- Floating iOS Bottom Dock & Batch Dock -->
<div class="dock-wrap">
  <nav class="dock" id="bottomDock">
    <button class="dock-btn active" data-mode="random">
      <svg class="ic" viewBox="0 0 24 24"><path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/></svg>
      <span>回憶</span>
    </button>
    <button class="dock-btn" data-mode="onthisday">
      <svg class="ic" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="18" rx="3"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>
      <span>那年今日</span>
    </button>
    <button class="dock-btn" data-mode="year">
      <svg class="ic" viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>
      <span>年份</span>
    </button>
    <button class="dock-btn" data-mode="favorites">
      <svg class="ic" viewBox="0 0 24 24"><path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/></svg>
      <span>收藏</span>
    </button>
    <button class="dock-btn" data-mode="backup" id="dockSettings">
      <svg class="ic" viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>
      <span>設定</span>
    </button>
  </nav>

  <div class="batch-dock" id="batchBar">
    <div style="display:flex;align-items:center;gap:8px;">
      <b id="batchCount" style="font-size:13px;color:#64d2ff;">已選 0 張</b>
      <button class="pill-btn" style="padding:5px 10px;font-size:12px;" onclick="selectAllPage()">全選</button>
      <button class="pill-btn" style="padding:5px 10px;font-size:12px;" onclick="exitSelectMode()">完成</button>
    </div>
    <div id="batchActions" style="display:flex;gap:6px;flex-wrap:wrap;"></div>
  </div>
</div>

<!-- Immersive Fullscreen Apple Photos Lightbox -->
<div class="lb" id="lightbox">
  <div class="lb-top lb-hud">
    <div class="lb-meta-top">
      <span class="lb-date" id="lbDate"></span>
      <span class="lb-sub" id="lbSub"></span>
    </div>
    <div style="display:flex;align-items:center;gap:8px;flex-shrink:0;">
      <span id="lbCounter" style="font-size:12px;color:rgba(255,255,255,.7);"></span>
      <button class="icon-btn" onclick="closeLb()" title="關閉">✕</button>
    </div>
  </div>

  <div class="lb-stage" id="lbStage"></div>

  <div class="info-sheet" id="infoSheet"></div>

  <div class="lb-bottom lb-hud">
    <div class="lb-dock" id="lbActions"></div>
  </div>
</div>

<div class="toast" id="toast"></div>

<script>
const NOW = new Date();
let state = {
  mode:'random', year:'', ym:'', category:'', q:'',
  month: NOW.getMonth() + 1, day: NOW.getDate(), otdShuffle: false,
  offset:0, limit:42, items:[], total:0, stats:null, curIdx:-1,
  selectMode:false, selectedIds: new Set(),
  role:'admin', isAdmin:true, canDelete:true,
  dense:false, zoomed:false, infoOpen:false, slideshowTimer:null, otdYears:[]
};

function toast(msg){
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(window._tt);
  window._tt = setTimeout(()=>t.classList.remove('show'), 2600);
}
function fmtSize(b){
  const u=['B','KB','MB','GB','TB']; let i=0, v=Number(b||0);
  while(v>=1024 && i<u.length-1){ v/=1024; i++; }
  return v.toFixed(1)+' '+u[i];
}
function fmtHumanYm(ym, yr){
  if(ym && ym.length===7 && ym[4]==='-'){
    const [y,m] = ym.split('-');
    return `${y} 年 ${Number(m)} 月`;
  }
  return yr ? `${yr} 年` : '未標記日期';
}
function escHtml(s){
  return String(s||'').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
async function api(url, opts){
  const r = await fetch(url, opts);
  if(r.status===401){
    toast('登入已過期，正在返回登入頁...');
    setTimeout(()=>location.reload(), 650);
    throw new Error('401');
  }
  return r.json();
}

function toggleSearch(){
  const d = document.getElementById('searchDrawer');
  d.classList.toggle('open');
  if(d.classList.contains('open')) document.getElementById('searchInput').focus();
}
function toggleDensity(){
  state.dense = !state.dense;
  document.documentElement.style.setProperty('--grid-cols-m', state.dense ? '4' : '3');
  document.documentElement.style.setProperty('--grid-cols-d', state.dense ? '8' : '6');
  renderControls();
}

async function doLogout(){
  if(!confirm('確定要登出嗎？（下次需重新輸入密碼）')) return;
  await fetch('/api/auth/logout', {method:'POST'});
  location.href = '/';
}

async function init(){
  const qs = new URLSearchParams(location.search);
  if(qs.get('mode')) state.mode = qs.get('mode');
  if(qs.get('year')) state.year = qs.get('year');
  if(qs.get('ym')) state.ym = qs.get('ym');
  if(qs.get('q')){
    state.q = qs.get('q');
    document.getElementById('searchInput').value = state.q;
    document.getElementById('searchDrawer').classList.add('open');
  }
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
    document.getElementById('dockSettings').style.display = 'none';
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
  const roleTag = state.role==='admin' ? '管理員' : (state.role==='editor' ? '家人完整權限' : '家人瀏覽模式');
  document.getElementById('diskSub').textContent = `${data.total.toLocaleString()} 檔 · 剩餘 ${data.disk_free_human} · ${roleTag}`;
  const tt = document.getElementById('tabTrashed');
  tt.innerHTML = data.trashed > 0 ? `待刪暫存 <span class="cnt">${data.trashed}</span>` : '待刪暫存';
}

document.getElementById('subTabs').addEventListener('click', e=>{
  const btn = e.target.closest('.chip');
  if(!btn) return;
  exitSelectMode();
  selectTab(btn.dataset.mode, true);
});
document.getElementById('bottomDock').addEventListener('click', e=>{
  const btn = e.target.closest('.dock-btn');
  if(!btn) return;
  exitSelectMode();
  selectTab(btn.dataset.mode, true);
  window.scrollTo({top:0, behavior:'smooth'});
});

function runSearch(){
  state.q = document.getElementById('searchInput').value.trim();
  state.offset = 0;
  document.getElementById('clearSearchBtn').style.display = state.q ? 'inline-flex' : 'none';
  if(state.mode === 'backup'){ selectTab('random', false); return; }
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
  document.querySelectorAll('.chip').forEach(b=>b.classList.toggle('active', b.dataset.mode===mode));
  document.querySelectorAll('.dock-btn').forEach(b=>b.classList.toggle('active', b.dataset.mode===mode));
  const isBackup = mode === 'backup';
  document.getElementById('searchDrawer').classList.toggle('allow', !isBackup);
  if(isBackup) document.getElementById('searchDrawer').classList.remove('open');
  document.getElementById('grid').style.display = isBackup ? 'none' : 'grid';
  document.getElementById('pager').style.display = (isBackup || state.selectMode) ? 'none' : 'flex';
  document.getElementById('backupPanel').classList.toggle('open', isBackup);
  document.getElementById('memoryHero').classList.remove('show');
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
    leftHtml = `<button class="pill-btn pill-blue" onclick="loadItems()">✨ 再換一批回憶</button>`;
  } else if(state.mode === 'onthisday'){
    let mOpts = '';
    for(let m=1; m<=12; m++){
      mOpts += `<option value="${m}" ${m===state.month?'selected':''}>歷年 ${m} 月</option>`;
    }
    leftHtml = `
      <select class="ios-select" id="selOtdMonth">${mOpts}</select>
      <button class="pill-btn ${state.otdShuffle?'pill-blue':''}" id="btnOtdShuffle">🎲 隨機抽樣</button>
    `;
  } else if(state.mode === 'year'){
    const years = state.stats ? state.stats.years : [];
    if(!state.year && years.length) state.year = years[0].year;
    let yOpts = years.map(y=>`<option value="${y.year}" ${y.year===state.year?'selected':''}>${y.year} 年 (${y.count.toLocaleString()})</option>`).join('');
    leftHtml = `<select class="ios-select" id="selYear">${yOpts}</select><select class="ios-select" id="selMonth"><option value="">全部月份</option></select>`;
  } else if(state.mode === 'feature'){
    const cats = state.stats ? state.stats.feature_categories : [];
    if(!state.category && cats.length) state.category = cats[0].category;
    let cOpts = cats.map(c=>{
      const label = c.category.replace('01_相片_依特徵_無日期/','');
      return `<option value="${escHtml(c.category)}" ${c.category===state.category?'selected':''}>${escHtml(label)} (${c.count.toLocaleString()})</option>`;
    }).join('');
    leftHtml = `<select class="ios-select" id="selCat">${cOpts}</select>`;
  } else if(state.mode === 'trashed'){
    const trCnt = state.stats ? state.stats.trashed : 0;
    const trBytes = state.stats ? state.stats.trashed_bytes : 0;
    leftHtml = `<button class="pill-btn pill-red-solid" onclick="purgeAllTrash()" ${trCnt===0?'disabled':''}>🔥 一鍵清空待刪 (${trCnt} 檔 · ${fmtSize(trBytes)})</button>`;
  }

  const selLabel = state.selectMode ? '完成選取' : '選取';
  const densLabel = state.dense ? '大格' : '密格';
  box.innerHTML = `
    <div class="controls-left">${leftHtml}</div>
    <div class="controls-right">
      <button class="pill-btn" onclick="toggleDensity()" title="切換縮圖密度">${densLabel}</button>
      <button class="pill-btn ${state.selectMode?'pill-amber':''}" onclick="toggleSelectMode()">${selLabel}</button>
    </div>
  `;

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

function renderMemoryHero(){
  const hero = document.getElementById('memoryHero');
  const firstPhoto = state.items.find(it=>it.media_kind === 'photo');
  if((state.mode !== 'random' && state.mode !== 'onthisday') || state.q || !firstPhoto){
    hero.classList.remove('show');
    return;
  }
  const isOtd = state.mode === 'onthisday';
  const kicker = isOtd ? `ON THIS DAY · 歷年 ${state.month} 月回憶` : 'FOR YOU · 精選家庭回憶';
  const title = isOtd ? `${state.month} 月的珍貴時光` : '重溫最美瞬間';
  const yrs = state.otdYears || [];
  const sub = isOtd
    ? (yrs.length ? `橫跨 ${yrs[yrs.length-1]}–${yrs[0]}（${yrs.length} 個年份 · 共 ${state.total.toLocaleString()} 檔）` : `共 ${state.total.toLocaleString()} 檔回憶`)
    : `從 ${(state.stats?state.stats.photos:0).toLocaleString()} 張相片中為你隨機精選`;

  hero.innerHTML = `
    <img class="hero-bg" src="/media/raw/${firstPhoto.id}" alt="">
    <div class="hero-content">
      <div class="hero-kicker">${escHtml(kicker)}</div>
      <div class="hero-title">${escHtml(title)}</div>
      <div class="hero-row">
        <div class="hero-sub">${escHtml(sub)}</div>
        <div class="hero-btns">
          <button class="hero-play" onclick="event.stopPropagation();startSlideshowFrom(0)">▶ 幻燈片</button>
          <button class="hero-glass" onclick="event.stopPropagation();loadItems()">✨ 換一批</button>
        </div>
      </div>
    </div>
  `;
  hero.onclick = ()=>openLb(0);
  hero.classList.add('show');
}

function toggleSelectMode(){
  if(state.selectMode){ exitSelectMode(); return; }
  state.selectMode = true;
  state.selectedIds.clear();
  document.body.classList.add('select-mode');
  document.getElementById('bottomDock').style.display = 'none';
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
  document.getElementById('bottomDock').style.display = 'flex';
  if(state.mode !== 'backup') renderControls();
  renderGridSelection();
}
function selectAllPage(){
  const allSel = state.items.length > 0 && state.items.every(it=>state.selectedIds.has(it.id));
  if(allSel) state.items.forEach(it=>state.selectedIds.delete(it.id));
  else state.items.forEach(it=>state.selectedIds.add(it.id));
  updateBatchBar();
  renderGridSelection();
}
function updateBatchBar(){
  const n = state.selectedIds.size;
  document.getElementById('batchCount').textContent = `已選 ${n} 張`;
  const act = document.getElementById('batchActions');
  if(state.mode === 'trashed'){
    act.innerHTML = `
      <button class="pill-btn pill-green" style="padding:5px 11px;font-size:12px;" onclick="runBatch('restore')" ${n===0?'disabled':''}>↩️ 還原</button>
      <button class="pill-btn pill-red-solid" style="padding:5px 11px;font-size:12px;" onclick="runBatch('purge')" ${n===0?'disabled':''}>🔥 永久刪除</button>
    `;
  } else {
    const delBtn = state.canDelete ? `<button class="pill-btn pill-red" style="padding:5px 11px;font-size:12px;" onclick="runBatch('trash')" ${n===0?'disabled':''}>待刪</button>` : '';
    act.innerHTML = `
      <button class="pill-btn pill-blue" style="padding:5px 11px;font-size:12px;" onclick="runBatch('favorite')" ${n===0?'disabled':''}>❤️ 收藏</button>
      <button class="pill-btn" style="padding:5px 11px;font-size:12px;" onclick="runBatch('unfavorite')" ${n===0?'disabled':''}>取消收藏</button>
      ${delBtn}
    `;
  }
}
function renderGridSelection(){
  document.querySelectorAll('.tile[data-id]').forEach(el=>{
    const id = Number(el.dataset.id);
    const sel = state.selectedIds.has(id);
    el.classList.toggle('selected', sel);
    const ring = el.querySelector('.sel-ring');
    if(ring) ring.textContent = sel ? '✓' : '';
  });
}

async function runBatch(action){
  const ids = Array.from(state.selectedIds);
  if(!ids.length) return;
  if(action === 'purge' && !confirm(`確定要「永久刪除」選取的 ${ids.length} 個檔案嗎？此動作無法還原！`)) return;
  const r = await api('/api/batch', {
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body: JSON.stringify({action, ids})
  });
  if(!r.ok){ toast('⚠️ '+(r.error||'操作失敗')); return; }
  const m = {
    favorite:`❤️ 已收藏 ${r.processed} 項`,
    unfavorite:`🤍 已取消收藏 ${r.processed} 項`,
    trash:`🗑️ 已移至待刪暫存區 ${r.processed} 項`,
    restore:`↩️ 已還原 ${r.processed} 項`,
    purge:`🔥 已永久刪除 ${r.processed} 項，釋放 ${r.freed_human}`
  };
  toast(m[action] || '✅ 操作完成');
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
  if(!confirm(`⚠️ 確定要永久清空全部 ${trCnt} 個待刪檔案（${fmtSize(trBytes)}）嗎？`)) return;
  if(!confirm(`最後確認：刪除後無法復原，確定清空並釋放 ${fmtSize(trBytes)}？`)) return;
  const r = await api('/api/trash/purge', {
    method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({all:true})
  });
  toast(`🔥 已清空 ${r.purged} 檔，釋放 ${r.freed_human}`);
  await refreshStats(); await renderControls(); await loadItems();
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
  state.otdYears = (data.years || []).map(y=>y.year);

  renderMemoryHero();

  let leftMeta = `共 ${state.total.toLocaleString()} 個項目`;
  if(state.q) leftMeta += ` · 搜尋「${escHtml(state.q)}」`;
  document.getElementById('metaBar').innerHTML = `<span>${leftMeta}</span><span>${state.selectMode ? '點選照片勾選' : '點擊檢視全螢幕大圖'}</span>`;

  const grid = document.getElementById('grid');
  grid.innerHTML = state.items.map((it, idx)=>{
    const label = it.exif_ym || it.exif_year || (it.media_kind==='video'?'影片':'');
    const fav = it.favorite ? `<div class="fav-badge"><svg class="ic ic-sm ic-fill" viewBox="0 0 24 24"><path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z"/></svg></div>` : '';
    const exact = it.exact_day ? `<div class="exact-pill">今日</div>` : '';
    const selCls = state.selectedIds.has(it.id) ? 'selected' : '';
    const selMark = state.selectedIds.has(it.id) ? '✓' : '';
    const body = it.media_kind === 'video'
      ? `<div class="video-ph"><div class="play-orb"><svg class="ic ic-fill" viewBox="0 0 24 24"><polygon points="8 5 19 12 8 19 8 5"/></svg></div><span class="video-sz">${fmtSize(it.size)}</span></div>`
      : `<img loading="lazy" src="/media/thumb/${it.id}" alt="">`;
    return `<div class="tile ${selCls}" data-id="${it.id}" onclick="onTileClick(${idx})"><div class="sel-ring">${selMark}</div>${body}<div class="tile-scrim"></div><div class="tag">${escHtml(label)}</div>${fav}${exact}</div>`;
  }).join('') || `<div class="empty-box"><svg class="ic" style="width:40px;height:40px;opacity:.45" viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/></svg><div>這個分類或搜尋條件目前沒有項目</div></div>`;

  const isRandomMode = (state.mode==='random' && !state.q) || (state.mode==='onthisday' && state.otdShuffle);
  const page = Math.floor(state.offset / state.limit) + 1;
  const pages = Math.max(1, Math.ceil(state.total / state.limit));
  document.getElementById('pageInfo').textContent = isRandomMode ? '隨機探索模式' : `第 ${page} / ${pages} 頁`;
  document.getElementById('prevPage').disabled = isRandomMode || state.offset <= 0;
  document.getElementById('nextPage').textContent = isRandomMode ? '✨ 換一批' : '下一頁 ▶';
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
  if(state.offset>0){ state.offset=Math.max(0,state.offset-state.limit); loadItems(); window.scrollTo({top:0,behavior:'smooth'}); }
};
document.getElementById('nextPage').onclick = ()=>{
  const isRandomMode = (state.mode==='random' && !state.q) || (state.mode==='onthisday' && state.otdShuffle);
  if(isRandomMode){ loadItems(); window.scrollTo({top:0,behavior:'smooth'}); }
  else { state.offset+=state.limit; loadItems(); window.scrollTo({top:0,behavior:'smooth'}); }
};

/* --- Immersive Apple Photos Lightbox --- */
function preloadNeighbors(idx){
  for(const d of [-1, 1]){
    const it = state.items[idx + d];
    if(it && it.media_kind === 'photo'){ const im = new Image(); im.src = '/media/raw/' + it.id; }
  }
}

function openLb(idx){
  state.curIdx = idx;
  state.zoomed = false;
  const it = state.items[idx];
  if(!it) return;
  const lb = document.getElementById('lightbox');
  lb.classList.add('open');
  lb.classList.remove('chrome-hidden');
  document.getElementById('lbDate').textContent = fmtHumanYm(it.exif_ym, it.exif_year);
  document.getElementById('lbSub').textContent = `${it.camera_model || '相簿珍藏'} · ${fmtSize(it.size)}`;
  document.getElementById('lbCounter').textContent = `${idx + 1} / ${state.items.length}`;

  const stage = document.getElementById('lbStage');
  const mediaHtml = it.media_kind === 'video'
    ? `<video controls autoplay playsinline src="/media/raw/${it.id}"></video>`
    : `<img id="lbMediaEl" src="/media/raw/${it.id}" alt="">`;
  stage.innerHTML = `
    <button class="lb-arrow prev lb-hud" onclick="event.stopPropagation();navLb(-1)" ${idx<=0?'style="opacity:.25"':''}>‹</button>
    ${mediaHtml}
    <button class="lb-arrow next lb-hud" onclick="event.stopPropagation();navLb(1)" ${idx>=state.items.length-1?'style="opacity:.25"':''}>›</button>
  `;

  document.getElementById('infoSheet').innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
      <b style="font-size:15px;">相片詳細資訊</b>
      <button class="icon-btn" style="width:28px;height:28px;" onclick="toggleInfoSheet(false)">✕</button>
    </div>
    <div class="info-row"><span class="info-k">拍攝年月</span><span class="info-v">${escHtml(fmtHumanYm(it.exif_ym, it.exif_year))}</span></div>
    <div class="info-row"><span class="info-k">相機型號</span><span class="info-v">${escHtml(it.camera_model || '未記錄')}</span></div>
    <div class="info-row"><span class="info-k">解析度</span><span class="info-v">${it.width||'?'} × ${it.height||'?'}</span></div>
    <div class="info-row"><span class="info-k">檔案大小</span><span class="info-v">${fmtSize(it.size)}</span></div>
    <div class="info-row"><span class="info-k">NAS 路徑</span><span class="info-v" style="font-size:11px;color:var(--text-2);">${escHtml(it.rel_path)}</span></div>
  `;
  toggleInfoSheet(false);

  const trashBtns = !state.canDelete ? '' : (
    it.trashed
      ? `<button class="lb-btn" style="color:var(--green)" onclick="doRestore(${it.id})">↩️ 還原</button>
         <button class="lb-btn danger" onclick="doPurgeOne(${it.id})">🔥 永久刪除</button>`
      : `<button class="lb-btn danger" onclick="doTrash(${it.id})">🗑️ 待刪</button>`
  );
  const playCls = state.slideshowTimer ? 'playing' : '';
  const playLbl = state.slideshowTimer ? '⏸ 暫停' : '▶ 幻燈片';
  document.getElementById('lbActions').innerHTML = `
    <button class="lb-btn ${it.favorite?'fav-on':''}" onclick="doFav(${it.id})">${it.favorite?'❤️ 已收藏':'🤍 收藏'}</button>
    <button class="lb-btn" onclick="toggleInfoSheet()">ⓘ 資訊</button>
    <button class="lb-btn ${playCls}" onclick="toggleSlideshow()">${playLbl}</button>
    <a class="lb-btn" href="/media/raw/${it.id}?download=1">⬇️ 原檔</a>
    ${trashBtns}
  `;
  preloadNeighbors(idx);
}

function toggleInfoSheet(force){
  state.infoOpen = typeof force === 'boolean' ? force : !state.infoOpen;
  document.getElementById('infoSheet').classList.toggle('open', state.infoOpen);
}
function stopSlideshow(){
  if(state.slideshowTimer){ clearInterval(state.slideshowTimer); state.slideshowTimer = null; }
}
function startSlideshowFrom(idx){
  if(!state.items.length) return;
  openLb(idx);
  toggleSlideshow(true);
}
function toggleSlideshow(forceOn){
  if(state.slideshowTimer && !forceOn){
    stopSlideshow();
    toast('⏸ 已暫停幻燈片');
    if(state.curIdx >= 0) openLb(state.curIdx);
    return;
  }
  stopSlideshow();
  toast('▶ 幻燈片播放中（每 4 秒切換）');
  state.slideshowTimer = setInterval(()=>{
    if(state.curIdx + 1 < state.items.length) openLb(state.curIdx + 1);
    else { stopSlideshow(); toast('✅ 本頁幻燈片播放完畢'); openLb(state.curIdx); }
  }, 4000);
  if(state.curIdx >= 0) openLb(state.curIdx);
}
function closeLb(){
  stopSlideshow();
  toggleInfoSheet(false);
  document.getElementById('lbStage').innerHTML = '';
  document.getElementById('lightbox').classList.remove('open');
  state.curIdx = -1;
}
function navLb(delta){
  const n = state.curIdx + delta;
  if(n >= 0 && n < state.items.length) openLb(n);
  else toast(delta > 0 ? '已是本頁最後一張' : '已是本頁第一張');
}

// 燈箱手勢：單擊隱藏介面、雙擊放大、左右滑動切圖、下滑關閉
(function bindLightboxGestures(){
  const stage = document.getElementById('lbStage');
  const lb = document.getElementById('lightbox');
  let sx=0, sy=0, dx=0, dy=0, tracking=false, lastTap=0;
  stage.addEventListener('touchstart', e=>{
    if(e.touches.length !== 1) return;
    sx = e.touches[0].clientX; sy = e.touches[0].clientY; dx = 0; dy = 0; tracking = true;
  }, {passive:true});
  stage.addEventListener('touchmove', e=>{
    if(!tracking || e.touches.length !== 1 || state.zoomed) return;
    dx = e.touches[0].clientX - sx;
    dy = e.touches[0].clientY - sy;
    const el = document.getElementById('lbMediaEl');
    if(!el) return;
    if(Math.abs(dx) > Math.abs(dy) && Math.abs(dx) > 10){
      el.style.transition = 'none';
      el.style.transform = `translateX(${Math.max(-180, Math.min(180, dx * 0.72))}px)`;
    } else if(dy > 16 && Math.abs(dy) > Math.abs(dx)){
      el.style.transition = 'none';
      const sc = Math.max(0.75, 1 - dy / 520);
      el.style.transform = `translateY(${dy * 0.65}px) scale(${sc})`;
      lb.style.background = `rgba(0,0,0,${Math.max(0.25, 1 - dy / 340)})`;
    }
  }, {passive:true});
  stage.addEventListener('touchend', e=>{
    if(!tracking) return;
    tracking = false;
    lb.style.background = '#000000';
    const el = document.getElementById('lbMediaEl');
    if(el){ el.style.transition = 'transform .18s ease-out'; el.style.transform = state.zoomed ? 'scale(2.1)' : 'none'; }
    if(!state.zoomed && Math.abs(dx) >= 48 && Math.abs(dx) > Math.abs(dy) * 1.15){
      navLb(dx < 0 ? 1 : -1);
      return;
    }
    if(!state.zoomed && dy >= 95 && Math.abs(dy) > Math.abs(dx) * 1.3){
      closeLb();
      return;
    }
    if(Math.abs(dx) < 10 && Math.abs(dy) < 10 && e.target.tagName !== 'VIDEO' && e.target.tagName !== 'BUTTON'){
      const now = Date.now();
      if(now - lastTap < 280 && el){
        state.zoomed = !state.zoomed;
        el.style.transform = state.zoomed ? 'scale(2.1)' : 'none';
        lastTap = 0;
      } else {
        lastTap = now;
        setTimeout(()=>{ if(lastTap === now && !state.infoOpen) lb.classList.toggle('chrome-hidden'); }, 290);
      }
    }
  }, {passive:true});
  stage.addEventListener('click', e=>{
    if(e.target === stage || e.target.id === 'lbMediaEl'){
      if(state.infoOpen) toggleInfoSheet(false);
    }
  });
})();

document.addEventListener('keydown', e=>{
  if(!document.getElementById('lightbox').classList.contains('open')) return;
  if(e.key === 'ArrowLeft') navLb(-1);
  else if(e.key === 'ArrowRight') navLb(1);
  else if(e.key === 'Escape') closeLb();
  else if((e.key === 'f' || e.key === 'F') && state.items[state.curIdx]) doFav(state.items[state.curIdx].id);
  else if(e.key === 'i' || e.key === 'I') toggleInfoSheet();
  else if(e.key === ' '){ e.preventDefault(); toggleSlideshow(); }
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
  toast(r.ok ? '↩️ 已還原回原相簿' : '⚠️ '+r.message);
  closeLb(); await refreshStats(); await renderControls(); await loadItems();
}
async function doPurgeOne(id){
  if(!confirm('⚠️ 確定要永久刪除這張檔案嗎？此動作無法還原！')) return;
  const r = await api('/api/purge/'+id, {method:'POST'});
  toast(r.ok ? `🔥 已永久刪除（釋放 ${r.freed_human}）` : '⚠️ '+r.message);
  closeLb(); await refreshStats(); await renderControls(); await loadItems();
}

// 手機直傳備份
document.getElementById('uploadInput').addEventListener('change', async e=>{
  const files = Array.from(e.target.files || []);
  if(!files.length) return;
  let ok=0, dup=0, err=0;
  toast(`📤 正在備份 ${files.length} 個檔案...`);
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
  toast(`✅ 備份完成：新增 ${ok} 檔・略過重複 ${dup} 檔`+(err?`・失敗 ${err}`:''));
  await refreshStats();
  if(state.mode==='recent' || state.mode==='backup') selectTab(state.mode, false);
});

async function renderBackupPanel(){
  const [d, authSt, famData] = await Promise.all([
    api('/api/backup/status'),
    api('/api/auth/status'),
    state.isAdmin ? api('/api/line/users') : Promise.resolve({users:[]})
  ]);
  const st = state.stats || {total:0,photos:0,videos:0,favorites:0,trashed:0,total_bytes:0,disk_free_bytes:0,disk_total_bytes:1,disk_free_human:'-'};
  const usedPct = st.disk_total_bytes > 0 ? Math.min(98, Math.max(2, Math.round(((st.disk_total_bytes - st.disk_free_bytes) / st.disk_total_bytes) * 100))) : 10;

  const roleMap = {admin:'👑 管理員', editor:'⭐ 家人（完整權限）', viewer:'👀 家人（瀏覽＋備份）'};
  const stMap = {approved:'✅ 已授權', pending:'⏳ 待審核', revoked:'🚫 已停權'};
  const famRows = (famData.users || []).map(u=>{
    const avatar = u.picture_url
      ? `<img src="${escHtml(u.picture_url)}" style="width:38px;height:38px;border-radius:50%;object-fit:cover;">`
      : `<div style="width:38px;height:38px;border-radius:50%;background:var(--surface-2);display:flex;align-items:center;justify-content:center;font-size:17px;">👤</div>`;
    let btns = '';
    if(u.role === 'admin'){
      btns = `<span class="pill-btn" style="padding:4px 10px;font-size:11px;cursor:default;">最高管理員</span>`;
    } else if(u.status === 'pending'){
      btns = `<button class="pill-btn pill-green" style="padding:5px 10px;font-size:11px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','approved','viewer')">✅ 核准(瀏覽)</button>
              <button class="pill-btn pill-blue" style="padding:5px 10px;font-size:11px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','approved','editor')">⭐ 完整</button>
              <button class="pill-btn pill-red" style="padding:5px 10px;font-size:11px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','revoked','viewer')">拒絕</button>`;
    } else if(u.status === 'approved'){
      const nxtRole = u.role === 'viewer' ? 'editor' : 'viewer';
      const nxtLbl = u.role === 'viewer' ? '⭐ 升完整' : '👀 改僅瀏覽';
      btns = `<button class="pill-btn" style="padding:5px 10px;font-size:11px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','approved','${nxtRole}')">${nxtLbl}</button>
              <button class="pill-btn pill-red" style="padding:5px 10px;font-size:11px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','revoked','${escHtml(u.role)}')">停用</button>`;
    } else {
      btns = `<button class="pill-btn pill-green" style="padding:5px 10px;font-size:11px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','approved','viewer')">↩️ 重新授權</button>`;
    }
    return `<div class="kv" style="flex-wrap:wrap;">
      <div style="display:flex;align-items:center;gap:11px;">
        ${avatar}
        <div>
          <div style="font-weight:600;font-size:14px;">${escHtml(u.display_name || '未命名成員')}</div>
          <div style="font-size:11px;color:var(--text-3);">${stMap[u.status]||u.status} · ${roleMap[u.role]||u.role}</div>
        </div>
      </div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;">${btns}</div>
    </div>`;
  }).join('') || '<div style="color:var(--text-3);font-size:13px;padding:6px 0;">尚無其他成員申請（家人加入 LINE 官方帳號後將自動顯示於此）</div>';

  const runsHtml = (d.recent_runs || []).map(r=>
    `<div class="kv"><span>${escHtml(r.run_at)} · ${escHtml(r.source)}</span><span style="color:var(--text-2)">+${r.archived_photos}照 / +${r.archived_videos}影 / 略過${r.duplicates}</span></div>`
  ).join('') || '<div style="color:var(--text-3);font-size:13px;">尚無自動備份紀錄</div>';

  const srcMap = {
    custom_file: '✅ 自訂加密密碼（PBKDF2-SHA256）',
    env_web_password: '✅ 獨立登入密碼（.env）',
    fallback_access_token: '⚠️ 沿用預設 Token',
    disabled: '未啟用'
  };

  document.getElementById('backupPanel').innerHTML = `
    <div class="sec-title">NAS 儲存空間總覽</div>
    <div class="ios-card">
      <div style="display:flex;justify-content:space-between;align-items:baseline;">
        <b style="font-size:16px;">QNAP TS-131P 主資料區</b>
        <span style="font-size:13px;color:var(--green);font-weight:600;">剩餘 ${escHtml(st.disk_free_human)}</span>
      </div>
      <div class="storage-bar"><div class="storage-fill" style="width:${usedPct}%"></div></div>
      <div style="display:flex;justify-content:space-between;font-size:12px;color:var(--text-3);">
        <span>已使用 ${usedPct}%（相簿佔用 ${fmtSize(st.total_bytes)}）</span>
        <span>總容量 ${fmtSize(st.disk_total_bytes)}</span>
      </div>
      <div class="bento-4">
        <div class="bento-stat"><div class="k">📷 相片正本</div><div class="v">${st.photos.toLocaleString()}</div></div>
        <div class="bento-stat"><div class="k">🎬 影片正本</div><div class="v" style="color:#64d2ff">${st.videos.toLocaleString()}</div></div>
        <div class="bento-stat"><div class="k">❤️ 已收藏</div><div class="v" style="color:var(--pink)">${st.favorites.toLocaleString()}</div></div>
        <div class="bento-stat"><div class="k">🗑️ 待刪暫存</div><div class="v" style="color:var(--orange)">${st.trashed.toLocaleString()}</div></div>
      </div>
    </div>

    <div class="sec-title">家庭共享與 LINE 授權管理</div>
    <div class="ios-card">
      <p style="font-size:12px;color:var(--text-3);margin:0 0 10px;line-height:1.5;">
        家人加入 LINE 官方帳號後將自動送出審核請求，核准後即可共用回憶並傳圖備份；停用將立即中斷 LINE 與網頁連線。
      </p>
      ${famRows}
    </div>

    <div class="sec-title">帳號與密碼安全</div>
    <div class="ios-card">
      <div class="kv"><span>帳密分離保護</span><b style="color:var(--green)">${authSt.separated ? '✅ 已分離（改密碼不影響自動備份）' : '⚠️ 未分離'}</b></div>
      <div class="kv"><span>目前密碼機制</span><span>${srcMap[authSt.password_source] || authSt.password_source}</span></div>
      <div class="kv"><span>防暴力破解</span><span>10 分鐘失敗 10 次自動鎖定</span></div>
      <form style="margin-top:14px;" onsubmit="submitPasswordChange(event)">
        <div class="form-row"><label>目前登入密碼</label><input class="ios-input" id="curPw" type="password" autocomplete="current-password" placeholder="輸入目前密碼" required></div>
        <div class="form-row"><label>新自訂密碼（至少 6 碼）</label><input class="ios-input" id="newPw" type="password" autocomplete="new-password" minlength="6" maxlength="128" placeholder="輸入新密碼" required></div>
        <div class="form-row"><label>再次確認新密碼</label><input class="ios-input" id="cfmPw" type="password" autocomplete="new-password" minlength="6" maxlength="128" placeholder="再輸入一次新密碼" required></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:4px;">
          <button type="submit" class="pill-btn pill-blue">💾 更新登入密碼</button>
          <button type="button" class="pill-btn" onclick="togglePwVis()">👁️ 顯示／隱藏</button>
        </div>
      </form>
    </div>

    <div class="sec-title">iPhone 捷徑全自動備份與 LINE 狀態</div>
    <div class="ios-card">
      <div class="kv"><span>LINE Bot 狀態</span><b style="color:${d.line_configured?'var(--green)':'var(--orange)'}">${d.line_configured ? '✅ 已連線啟用' : '⏳ 未設定'}</b></div>
      <div class="kv"><span>背景收件匣待處理</span><b>${d.inbox_pending} 檔（每 ${Math.round(d.interval_seconds/60)} 分鐘自動掃描）</b></div>
      <div class="kv" style="flex-direction:column;align-items:stretch;gap:6px;">
        <span style="color:var(--text-2)">🔗 iPhone 捷徑自動同步網址（POST 檔案）</span>
        <div style="display:flex;gap:6px;">
          <input class="ios-input" readonly value="${escHtml(d.auto_sync_url)}" style="font-size:11px;padding:8px 10px;color:#93c5fd;">
          <button class="pill-btn pill-blue" onclick="copyText('${escHtml(d.auto_sync_url)}')">複製</button>
        </div>
      </div>
      <div class="kv" style="flex-direction:column;align-items:stretch;gap:6px;">
        <span style="color:var(--text-2)">🔔 完成通知網址（POST 觸發 LINE 結報）</span>
        <div style="display:flex;gap:6px;">
          <input class="ios-input" readonly value="${escHtml(d.auto_sync_finish_url)}" style="font-size:11px;padding:8px 10px;color:#86efac;">
          <button class="pill-btn pill-green" onclick="copyText('${escHtml(d.auto_sync_finish_url)}')">複製</button>
        </div>
      </div>
      <div style="margin-top:12px;">
        <button class="pill-btn pill-blue" onclick="triggerBackup()">🚀 立即掃描歸檔 Mobile_Inbox</button>
      </div>
    </div>

    <div class="sec-title">最近備份紀錄</div>
    <div class="ios-card">${runsHtml}</div>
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
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({current_password: cur, new_password: nw})
  });
  if(!r.ok){ toast('❌ ' + (r.message || '修改失敗')); return; }
  toast('✅ ' + r.message);
  await renderBackupPanel();
}
function copyText(txt){
  if(navigator.clipboard) navigator.clipboard.writeText(txt).then(()=>toast('✅ 已複製到剪貼簿'));
  else prompt('請手動複製：', txt);
}
async function triggerBackup(){
  toast('🔄 正在掃描 Mobile_Inbox 並去重歸檔...');
  const r = await api('/api/backup/trigger', {method:'POST'});
  toast(`✅ 新增 ${r.archived_photos} 照 / ${r.archived_videos} 影，略過 ${r.duplicates} 重複`);
  await refreshStats(); await renderBackupPanel();
}

init();
</script>
</body>
</html>
""".replace("__FAVICON__", FAVICON_SVG)
)


LOGIN_HTML = (
    r"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="theme-color" content="#07080d">
<link rel="icon" href="__FAVICON__">
<link rel="apple-touch-icon" href="__FAVICON__">
<title>QNAP 家庭相簿 · 解鎖登入</title>
<style>
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  body {
    margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 24px;
    background:
      radial-gradient(640px 460px at 18% 20%, rgba(94, 92, 230, 0.28), transparent 70%),
      radial-gradient(620px 460px at 82% 80%, rgba(10, 132, 255, 0.26), transparent 70%),
      radial-gradient(480px 380px at 78% 18%, rgba(255, 55, 95, 0.16), transparent 70%),
      #07080d;
    color: #fff;
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "SF Pro TC", "PingFang TC", "Microsoft JhengHei UI", "Noto Sans TC", sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  .card {
    width: 100%; max-width: 368px;
    background: rgba(28, 28, 34, 0.78);
    backdrop-filter: saturate(180%) blur(28px);
    -webkit-backdrop-filter: saturate(180%) blur(28px);
    border: 0.5px solid rgba(255, 255, 255, 0.16);
    border-radius: 28px;
    padding: 34px 26px 28px;
    text-align: center;
    box-shadow: 0 28px 64px rgba(0, 0, 0, 0.65);
  }
  .app-icon {
    width: 72px; height: 72px; margin: 0 auto 18px; border-radius: 20px; background: #fff;
    display: flex; align-items: center; justify-content: center;
    box-shadow: 0 12px 30px rgba(10, 132, 255, 0.30);
  }
  h1 { margin: 0 0 8px; font-size: 22px; font-weight: 700; letter-spacing: -0.3px; }
  p { margin: 0 0 22px; color: rgba(235, 235, 245, 0.62); font-size: 13px; line-height: 1.55; }
  .pw-wrap { position: relative; margin-bottom: 14px; }
  input {
    width: 100%; padding: 14px 44px 14px 16px; border-radius: 14px;
    border: 0.5px solid rgba(255, 255, 255, 0.16);
    background: rgba(0, 0, 0, 0.42); color: #fff;
    font-size: 16px; text-align: center; font-family: inherit; outline: none;
    transition: border-color .15s, box-shadow .15s;
  }
  input:focus { border-color: #0a84ff; box-shadow: 0 0 0 3px rgba(10, 132, 255, 0.28); }
  .eye {
    position: absolute; right: 10px; top: 50%; transform: translateY(-50%);
    background: none; border: none; color: rgba(235,235,245,.55);
    font-size: 16px; cursor: pointer; padding: 6px;
  }
  button.submit {
    width: 100%; padding: 14px; border-radius: 14px; border: none;
    background: linear-gradient(180deg, #1b8fff 0%, #0a84ff 100%);
    color: #fff; font-size: 15px; font-weight: 600; font-family: inherit;
    cursor: pointer; box-shadow: 0 8px 22px rgba(10, 132, 255, 0.36);
    transition: transform .12s, filter .15s;
  }
  button.submit:active { transform: scale(0.97); }
  .err { color: #ff6961; font-size: 13px; margin-top: 14px; min-height: 18px; font-weight: 500; }
  .foot { margin-top: 14px; font-size: 11px; color: rgba(235,235,245,.38); }
</style>
</head>
<body>
  <div class="card">
    <div class="app-icon">
      <svg width="50" height="50" viewBox="0 0 100 100">
        <rect x="41" y="10" width="18" height="34" rx="9" fill="#ff9f0a"/>
        <rect x="41" y="56" width="18" height="34" rx="9" fill="#0a84ff"/>
        <rect x="10" y="41" width="34" height="18" rx="9" fill="#ff375f"/>
        <rect x="56" y="41" width="34" height="18" rx="9" fill="#30d158"/>
        <rect x="41" y="10" width="18" height="34" rx="9" fill="#ffd60a" transform="rotate(45 50 50)"/>
        <rect x="41" y="10" width="18" height="34" rx="9" fill="#32ade6" transform="rotate(135 50 50)"/>
        <rect x="41" y="10" width="18" height="34" rx="9" fill="#af52de" transform="rotate(225 50 50)"/>
        <rect x="41" y="10" width="18" height="34" rx="9" fill="#ff453a" transform="rotate(315 50 50)"/>
      </svg>
    </div>
    <h1>QNAP 家庭相簿</h1>
    <p>請輸入私人相簿密碼解鎖<br>登入後裝置將自動記住 30 天</p>
    <form method="POST" action="/login">
      <div class="pw-wrap">
        <input id="pw" type="password" name="token" placeholder="輸入存取密碼" autocomplete="current-password" autofocus required>
        <button type="button" class="eye" onclick="const i=document.getElementById('pw');i.type=i.type==='password'?'text':'password'">👁️</button>
      </div>
      <button class="submit" type="submit">解鎖進入相簿</button>
    </form>
    <div class="err">__ERR__</div>
    <div class="foot">🔒 端對端 HTTPS 加密 · 家庭成員可由 LINE 一鍵登入</div>
  </div>
</body>
</html>
""".replace("__FAVICON__", FAVICON_SVG)
)
