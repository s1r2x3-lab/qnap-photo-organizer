#!/usr/bin/env python3
"""吉卜力溫暖繪本風格網頁相簿 PWA（與 LINE 介面視覺 100% 統一：暖米白和紙、森林松綠、晴空水藍、視窗平衡字體與直覺操作）。"""
from __future__ import annotations

FAVICON_SVG = (
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E"
    "%3Crect width='64' height='64' rx='18' fill='%23fcf8f0'/%3E"
    "%3Crect x='10' y='16' width='44' height='34' rx='10' fill='%23e6f0e8' stroke='%232e6b5e' stroke-width='3.2'/%3E"
    "%3Cpath d='M12 42l12-12 9 9 8-7 11 10v2a6 6 0 0 1-6 6H18a6 6 0 0 1-6-6v-2z' fill='%235e9c74'/%3E"
    "%3Ccircle cx='24' cy='26' r='5' fill='%23efa84a'/%3E"
    "%3C/svg%3E"
)

INDEX_HTML = (
    r"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="apple-mobile-web-app-title" content="家庭相簿">
<meta name="theme-color" content="#faf5e8">
<link rel="icon" href="__FAVICON__">
<link rel="apple-touch-icon" href="__FAVICON__">
<title>🌿 家庭回憶相簿</title>
<style>
  :root {
    --bg-base: #f6f0e2;
    --paper: #fcf8f0;
    --parchment: #f2e9d8;
    --meadow: #eaf3ea;
    --glass: rgba(252, 248, 240, 0.88);
    --border: rgba(138, 114, 86, 0.18);
    --border-strong: rgba(138, 114, 86, 0.28);
    --shadow-soft: 0 8px 24px rgba(94, 74, 48, 0.10);
    --shadow-card: 0 4px 14px rgba(94, 74, 48, 0.09);
    --ink: #3a2e25;
    --ink-2: #6e5d4f;
    --ink-3: #968574;
    --forest: #4e8763;
    --forest-deep: #35694e;
    --teal: #3c7d8c;
    --terracotta: #d67052;
    --rose: #d45d79;
    --honey: #c98a2e;
    --clay: #c65a52;
    --safe-t: env(safe-area-inset-top, 0px);
    --safe-b: env(safe-area-inset-bottom, 0px);
    --grid-cols-m: 3;
    --grid-cols-d: 5;
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html, body {
    margin: 0;
    padding: 0;
    min-height: 100%;
    color: var(--ink);
    background:
      radial-gradient(900px 520px at 12% 0%, rgba(255, 236, 179, 0.55), transparent 68%),
      radial-gradient(820px 520px at 90% 8%, rgba(196, 230, 236, 0.45), transparent 68%),
      radial-gradient(900px 580px at 85% 96%, rgba(188, 219, 189, 0.42), transparent 68%),
      linear-gradient(180deg, #faf5e8 0%, #f4ecdb 52%, #edf2e6 100%);
    background-attachment: fixed;
    font-family: "PingFang TC", "Hiragino Sans", -apple-system, BlinkMacSystemFont, "Microsoft JhengHei UI", "Noto Sans TC", sans-serif;
    -webkit-font-smoothing: antialiased;
    font-variant-numeric: tabular-nums;
    overscroll-behavior-y: none;
  }
  svg.ic { width: 18px; height: 18px; stroke: currentColor; fill: none; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; flex-shrink: 0; }
  svg.ic-sm { width: 15px; height: 15px; }
  svg.ic-fill { fill: currentColor; stroke: none; }

  /* Warm Translucent Rice-Paper Header */
  header {
    position: sticky;
    top: 0;
    z-index: 30;
    padding: calc(11px + var(--safe-t)) 14px 10px;
    background: var(--glass);
    backdrop-filter: saturate(160%) blur(20px);
    -webkit-backdrop-filter: saturate(160%) blur(20px);
    border-bottom: 1px solid var(--border);
  }
  .nav-inner { max-width: 1280px; margin: 0 auto; }
  .top-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  .brand { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .app-logo {
    width: 36px; height: 36px; border-radius: 12px;
    background: linear-gradient(145deg, #fffdf7 0%, #efe4cd 100%);
    border: 1px solid rgba(255,255,255,0.9);
    display: flex; align-items: center; justify-content: center;
    box-shadow: 0 4px 12px rgba(96, 74, 48, 0.14);
    flex-shrink: 0;
  }
  .brand-txt { display: flex; flex-direction: column; min-width: 0; }
  .brand-title { font-weight: 800; font-size: 17px; letter-spacing: 0.3px; color: var(--ink); line-height: 1.18; white-space: nowrap; }
  .brand-sub { font-size: 12px; color: var(--ink-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .top-actions { display: flex; align-items: center; gap: 7px; flex-shrink: 0; }

  .pill-btn, .icon-btn, select.gh-select {
    appearance: none;
    border: 1px solid var(--border);
    background: var(--paper);
    color: var(--ink);
    border-radius: 999px;
    font-family: inherit;
    font-size: 14px;
    font-weight: 600;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 5px;
    text-decoration: none;
    box-shadow: 0 2px 6px rgba(94, 74, 48, 0.06);
    transition: background .15s, transform .12s, border-color .15s, box-shadow .15s;
  }
  .pill-btn { padding: 8px 15px; }
  .icon-btn { width: 38px; height: 38px; padding: 0; }
  select.gh-select {
    padding: 8px 32px 8px 14px;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='13' height='13' viewBox='0 0 24 24' fill='none' stroke='%236e5d4f' stroke-width='2.4' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpolyline points='6 9 12 15 18 9'/%3E%3C/svg%3E");
    background-repeat: no-repeat;
    background-position: right 11px center;
  }
  .pill-btn:active, .icon-btn:active { transform: scale(0.96); }
  .pill-btn:disabled, .icon-btn:disabled { opacity: 0.42; cursor: not-allowed; transform: none; }
  .pill-forest { background: var(--forest); border-color: var(--forest); color: #fffaf0; }
  .pill-teal { background: var(--teal); border-color: var(--teal); color: #fffaf0; }
  .pill-terra { background: var(--terracotta); border-color: var(--terracotta); color: #fffaf0; }
  .pill-rose { background: var(--rose); border-color: var(--rose); color: #fffaf0; }
  .pill-honey { background: #fdf1d6; border-color: #e6c17a; color: #8c5a14; }
  .pill-clay { background: #fceae8; border-color: #e6b3ae; color: #a83c35; }
  .pill-clay-solid { background: var(--clay); border-color: var(--clay); color: #fffaf0; }

  /* Friendly Category Pills */
  .sub-tabs {
    display: flex; gap: 7px; overflow-x: auto; padding-top: 10px; scrollbar-width: none;
  }
  .sub-tabs::-webkit-scrollbar { display: none; }
  .chip {
    flex: 0 0 auto;
    border: 1px solid var(--border);
    background: rgba(255, 252, 245, 0.78);
    color: var(--ink-2);
    padding: 7px 14px;
    border-radius: 999px;
    font-size: 13.5px;
    font-weight: 600;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    transition: all .16s ease;
  }
  .chip.active {
    background: var(--forest);
    border-color: var(--forest);
    color: #fffaf0;
    box-shadow: 0 4px 12px rgba(78, 135, 99, 0.28);
  }
  .chip .cnt {
    font-size: 11px; padding: 1px 6px; border-radius: 999px;
    background: #f8ddd9; color: #a83c35; font-weight: 700;
  }
  .chip.active .cnt { background: rgba(255,255,255,.24); color: #fffaf0; }

  /* Warm Search Bar */
  .search-drawer {
    max-width: 1280px; margin: 0 auto;
    padding: 12px 14px 2px;
    display: none;
  }
  .search-drawer.open { display: block; }
  @media (min-width: 840px) { .search-drawer.allow { display: block; } }
  .search-box {
    display: flex; align-items: center; gap: 8px;
    background: var(--paper);
    border: 1.5px solid var(--border);
    border-radius: 16px;
    padding: 5px 6px 5px 14px;
    box-shadow: var(--shadow-card);
    transition: border-color .15s, box-shadow .15s;
  }
  .search-box:focus-within { border-color: var(--teal); box-shadow: 0 0 0 4px rgba(60, 125, 140, 0.16); }
  .search-box input {
    flex: 1; background: transparent; border: none; color: var(--ink);
    font-size: 15px; padding: 7px 0; outline: none; font-family: inherit;
  }
  .search-box input::placeholder { color: var(--ink-3); }

  /* Main Container */
  main { max-width: 1280px; margin: 0 auto; padding-bottom: calc(114px + var(--safe-b)); }

  /* Warm Ghibli Memory Storybook Hero */
  .memory-hero {
    position: relative;
    margin: 14px 14px 10px;
    height: 204px;
    border-radius: 26px;
    overflow: hidden;
    background: #dcd2be;
    border: 3px solid rgba(255, 252, 245, 0.92);
    box-shadow: 0 14px 34px rgba(92, 72, 48, 0.18);
    display: none;
    cursor: pointer;
  }
  @media (min-width: 720px) { .memory-hero { height: 260px; } }
  .memory-hero.show { display: block; }
  .memory-hero img.hero-bg {
    position: absolute; inset: 0; width: 100%; height: 100%;
    object-fit: cover; filter: brightness(0.84) saturate(1.06);
    transform: scale(1.01); transition: transform .6s ease;
  }
  .memory-hero:hover img.hero-bg { transform: scale(1.05); }
  .memory-hero::after {
    content: ""; position: absolute; inset: 0;
    background: linear-gradient(180deg, rgba(46,35,24,0.06) 0%, rgba(46,35,24,0.22) 45%, rgba(40,30,20,0.84) 100%);
  }
  .hero-content {
    position: absolute; inset: 0; z-index: 2; padding: 20px 22px;
    display: flex; flex-direction: column; justify-content: flex-end; gap: 6px;
  }
  .hero-kicker { font-size: 12px; font-weight: 700; letter-spacing: 0.8px; color: #fce4a6; }
  .hero-title { font-size: 26px; font-weight: 800; color: #fffaf0; line-height: 1.18; text-shadow: 0 2px 12px rgba(32,24,16,.55); }
  .hero-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
  .hero-sub { font-size: 13.5px; color: rgba(255,250,240,.90); }
  .hero-btns { display: flex; gap: 8px; }
  .hero-play {
    background: #fffaf0; color: var(--ink); border: none; border-radius: 999px;
    padding: 8px 16px; font-size: 13.5px; font-weight: 700; cursor: pointer;
    box-shadow: 0 4px 12px rgba(32,24,16,.28);
  }
  .hero-glass {
    background: rgba(255,250,240,.22); backdrop-filter: blur(14px); color: #fffaf0;
    border: 1px solid rgba(255,250,240,.42); border-radius: 999px;
    padding: 8px 14px; font-size: 13.5px; font-weight: 600; cursor: pointer;
  }

  /* Controls & Meta */
  .controls {
    display: flex; flex-wrap: wrap; gap: 8px; padding: 10px 14px 4px;
    align-items: center; justify-content: space-between;
  }
  .controls-left, .controls-right { display: flex; flex-wrap: wrap; gap: 7px; align-items: center; }
  .meta-bar {
    padding: 4px 16px 10px; font-size: 13px; color: var(--ink-2);
    display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px;
  }

  /* Warm Scrapbook Photo Grid */
  .grid {
    display: grid;
    grid-template-columns: repeat(var(--grid-cols-m), 1fr);
    gap: 6px;
    padding: 0 10px;
  }
  @media (min-width: 720px) {
    .grid { grid-template-columns: repeat(var(--grid-cols-d), 1fr); gap: 10px; padding: 0 14px; }
  }
  .tile {
    position: relative;
    aspect-ratio: 1 / 1;
    background: var(--parchment);
    overflow: hidden;
    cursor: pointer;
    border-radius: 12px;
    border: 2px solid rgba(255, 252, 245, 0.90);
    box-shadow: var(--shadow-card);
    transition: transform .18s ease, box-shadow .18s ease;
  }
  @media (hover: hover) {
    .tile:hover { transform: translateY(-2px); box-shadow: 0 10px 24px rgba(94, 74, 48, 0.16); }
  }
  .tile img {
    width: 100%; height: 100%; object-fit: cover; display: block;
    transition: transform .25s ease, opacity .25s ease;
  }
  .tile.selected { border-color: var(--forest); box-shadow: 0 0 0 2px var(--forest); }
  .tile.selected img, .tile.selected .video-ph { transform: scale(0.90); border-radius: 8px; opacity: 0.78; }
  .tile .sel-ring {
    position: absolute; top: 7px; right: 7px; width: 26px; height: 26px;
    border-radius: 50%; border: 2px solid #fffaf0;
    background: rgba(58,46,37,.45); color: #fffaf0;
    display: none; align-items: center; justify-content: center;
    font-size: 14px; font-weight: 800; z-index: 4;
    box-shadow: 0 2px 8px rgba(0,0,0,.3);
  }
  body.select-mode .tile .sel-ring { display: flex; }
  .tile.selected .sel-ring { background: var(--forest); border-color: var(--forest); }

  .tile-scrim {
    position: absolute; left: 0; right: 0; bottom: 0; height: 34%;
    background: linear-gradient(180deg, transparent, rgba(42,32,24,.66));
    pointer-events: none;
  }
  .tile .tag {
    position: absolute; bottom: 6px; left: 8px; color: #fffaf0;
    font-size: 11px; font-weight: 600; text-shadow: 0 1px 4px rgba(32,24,16,.8);
    pointer-events: none;
  }
  .tile .exact-pill {
    position: absolute; top: 7px; left: 7px; background: var(--terracotta); color: #fffaf0;
    font-size: 10px; font-weight: 700; padding: 2px 7px; border-radius: 999px;
    box-shadow: 0 2px 6px rgba(0,0,0,.25);
  }
  .tile .fav-badge {
    position: absolute; bottom: 6px; right: 7px; color: #ff6b8b;
    filter: drop-shadow(0 1px 4px rgba(32,24,16,.75)); pointer-events: none;
  }
  .video-ph {
    width: 100%; height: 100%; display: flex; flex-direction: column;
    align-items: center; justify-content: center; gap: 6px;
    background: linear-gradient(145deg, #4b7f8d 0%, #2f5b66 100%);
    transition: transform .22s ease, opacity .22s ease;
  }
  .play-orb {
    width: 44px; height: 44px; border-radius: 50%;
    background: rgba(255,250,240,.22); backdrop-filter: blur(10px);
    border: 1.5px solid rgba(255,250,240,.55); color: #fffaf0;
    display: flex; align-items: center; justify-content: center;
  }
  .video-sz { font-size: 12px; color: #fffaf0; font-weight: 600; }

  .pager-wrap {
    display: flex; justify-content: center; align-items: center; gap: 14px;
    padding: 22px 14px 8px;
  }

  /* Warm Floating Bottom Navigation Dock */
  .dock-wrap {
    position: fixed;
    left: 0; right: 0;
    bottom: calc(12px + var(--safe-b));
    z-index: 25;
    display: flex;
    justify-content: center;
    padding: 0 12px;
    pointer-events: none;
  }
  .dock {
    pointer-events: auto;
    display: flex;
    align-items: center;
    gap: 4px;
    padding: 6px 8px;
    border-radius: 999px;
    background: rgba(252, 248, 240, 0.94);
    backdrop-filter: saturate(160%) blur(22px);
    -webkit-backdrop-filter: saturate(160%) blur(22px);
    border: 1px solid rgba(138, 114, 86, 0.22);
    box-shadow: 0 12px 32px rgba(84, 64, 42, 0.18);
    max-width: 100%;
  }
  .dock-btn {
    border: none; background: transparent; color: var(--ink-2);
    border-radius: 999px; padding: 7px 13px; cursor: pointer;
    display: flex; flex-direction: column; align-items: center; gap: 2px;
    font-family: inherit; font-size: 11px; font-weight: 700;
    transition: background .16s, color .16s, transform .12s;
    min-width: 60px;
  }
  .dock-btn.active { background: var(--meadow); color: var(--forest-deep); }
  .dock-btn:active { transform: scale(0.94); }

  /* Floating Batch Action Bar */
  .batch-dock {
    pointer-events: auto;
    display: none;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 10px 14px;
    border-radius: 22px;
    background: var(--paper);
    border: 2px solid var(--forest);
    box-shadow: 0 14px 36px rgba(72, 56, 36, 0.24);
    width: 100%;
    max-width: 680px;
    flex-wrap: wrap;
  }
  .batch-dock.open { display: flex; }

  /* Warm Espresso Theater Lightbox (Gentle on Eyes + Photos Glow!) */
  .lb {
    position: fixed; inset: 0; background: #1d1814; z-index: 60;
    display: none; flex-direction: column; touch-action: none;
    transition: background .2s ease;
  }
  .lb.open { display: flex; }
  .lb-hud { transition: opacity .22s ease; }
  .lb.chrome-hidden .lb-hud { opacity: 0; pointer-events: none; }
  .lb-top {
    position: absolute; top: 0; left: 0; right: 0; z-index: 5;
    padding: calc(12px + var(--safe-t)) 14px 16px;
    background: linear-gradient(180deg, rgba(29,24,20,.82) 0%, transparent 100%);
    display: flex; justify-content: space-between; align-items: center; gap: 10px;
    color: #fffaf0;
  }
  .lb-meta-top { display: flex; flex-direction: column; min-width: 0; }
  .lb-date { font-size: 16px; font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .lb-sub { font-size: 12px; color: rgba(255,250,240,.78); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .lb-close {
    width: 38px; height: 38px; border-radius: 50%; border: 1px solid rgba(255,250,240,.25);
    background: rgba(255,250,240,.14); color: #fffaf0; font-size: 16px; cursor: pointer;
    display: flex; align-items: center; justify-content: center;
  }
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
    width: 46px; height: 46px; border-radius: 50%;
    background: rgba(252, 248, 240, 0.88);
    border: 1px solid rgba(255,255,255,.9); color: var(--ink);
    font-size: 24px; cursor: pointer; display: none; align-items: center; justify-content: center;
    box-shadow: 0 6px 18px rgba(0,0,0,.35);
  }
  @media (min-width: 720px) { .lb-arrow { display: flex; } }
  .lb-arrow.prev { left: 18px; }
  .lb-arrow.next { right: 18px; }
  .lb-bottom {
    position: absolute; bottom: 0; left: 0; right: 0; z-index: 5;
    padding: 16px 14px calc(14px + var(--safe-b));
    background: linear-gradient(0deg, rgba(29,24,20,.86) 0%, transparent 100%);
    display: flex; justify-content: center;
  }
  .lb-dock {
    display: flex; align-items: center; gap: 6px; padding: 7px 10px;
    border-radius: 999px; background: rgba(252, 248, 240, 0.94);
    border: 1px solid rgba(255,255,255,.95);
    box-shadow: 0 10px 28px rgba(0,0,0,.45);
    flex-wrap: wrap; justify-content: center;
  }
  .lb-btn {
    border: none; background: transparent; color: var(--ink);
    border-radius: 999px; padding: 8px 13px; font-size: 13.5px; font-weight: 700;
    cursor: pointer; display: inline-flex; align-items: center; gap: 5px;
    text-decoration: none; font-family: inherit;
    transition: background .15s, transform .12s;
  }
  .lb-btn:hover { background: var(--parchment); }
  .lb-btn:active { transform: scale(0.93); }
  .lb-btn.fav-on { color: var(--rose); }
  .lb-btn.danger { color: var(--clay); }
  .lb-btn.playing { background: var(--meadow); color: var(--forest-deep); }

  /* Warm Rice-Paper Slide-Up EXIF Info Sheet */
  .info-sheet {
    position: absolute; left: 50%; transform: translateX(-50%) translateY(120%);
    bottom: calc(82px + var(--safe-b)); z-index: 6;
    width: calc(100% - 28px); max-width: 460px;
    background: var(--paper); color: var(--ink);
    border: 1px solid var(--border-strong); border-radius: 22px;
    padding: 18px 20px; transition: transform .24s cubic-bezier(.2,.8,.2,1);
    box-shadow: 0 20px 50px rgba(0,0,0,.55);
  }
  .info-sheet.open { transform: translateX(-50%) translateY(0); }
  .info-row { display: flex; justify-content: space-between; gap: 12px; padding: 8px 0; border-bottom: 1px solid var(--parchment); font-size: 13.5px; }
  .info-row:last-child { border-bottom: none; }
  .info-k { color: var(--ink-2); flex-shrink: 0; font-weight: 600; }
  .info-v { color: var(--ink); text-align: right; word-break: break-all; }

  /* Warm Cottage Settings & Family Management Panel */
  .panel { padding: 14px; max-width: 780px; margin: 0 auto; display: none; }
  .panel.open { display: block; }
  .sec-title {
    font-size: 13px; font-weight: 800; letter-spacing: 0.4px;
    color: var(--forest-deep); padding: 14px 10px 6px;
  }
  .gh-card {
    background: var(--paper); border: 1px solid var(--border);
    border-radius: 22px; padding: 18px; margin-bottom: 12px;
    box-shadow: var(--shadow-soft);
  }
  .kv {
    display: flex; justify-content: space-between; align-items: center; gap: 10px;
    padding: 10px 0; border-bottom: 1px solid var(--parchment); font-size: 14px;
  }
  .kv:last-child { border-bottom: none; }
  .storage-bar {
    height: 12px; border-radius: 999px; background: var(--parchment); overflow: hidden; margin: 10px 0 8px;
  }
  .storage-fill { height: 100%; background: linear-gradient(90deg, #4e8763, #72b084); border-radius: 999px; }
  .bento-4 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 9px; margin-top: 12px; }
  @media (min-width: 560px) { .bento-4 { grid-template-columns: repeat(4, 1fr); } }
  .bento-stat { background: var(--parchment); border-radius: 16px; padding: 12px 14px; }
  .bento-stat .k { font-size: 12px; color: var(--ink-2); font-weight: 600; }
  .bento-stat .v { font-size: 20px; font-weight: 800; margin-top: 4px; color: var(--ink); }
  .gh-input {
    width: 100%; background: #fffdf8; color: var(--ink); border: 1.5px solid var(--border);
    border-radius: 12px; padding: 11px 14px; font-size: 14.5px; font-family: inherit; outline: none;
  }
  .gh-input:focus { border-color: var(--teal); box-shadow: 0 0 0 3px rgba(60, 125, 140, 0.16); }
  .form-row { display: flex; flex-direction: column; gap: 5px; margin-bottom: 11px; }
  .form-row label { font-size: 13px; color: var(--ink-2); font-weight: 600; }

  /* Warm Floating Toast */
  .toast {
    position: fixed; top: calc(14px + var(--safe-t)); left: 50%; transform: translateX(-50%) translateY(-130%);
    background: var(--ink); color: #fffaf0;
    padding: 11px 20px; border-radius: 999px; font-size: 14px; font-weight: 600;
    z-index: 95; box-shadow: 0 10px 28px rgba(58, 46, 37, 0.34);
    transition: transform .26s cubic-bezier(.2,.9,.3,1); max-width: 90vw; text-align: center;
    pointer-events: none;
  }
  .toast.show { transform: translateX(-50%) translateY(0); }

  .empty-box {
    grid-column: 1 / -1; text-align: center; padding: 64px 20px; color: var(--ink-2);
    display: flex; flex-direction: column; align-items: center; gap: 10px; font-size: 15px;
  }
</style>
</head>
<body>

<header>
  <div class="nav-inner">
    <div class="top-row">
      <div class="brand">
        <div class="app-logo">
          <svg width="26" height="26" viewBox="0 0 64 64" fill="none">
            <rect x="10" y="16" width="44" height="34" rx="10" fill="#e6f0e8" stroke="#2e6b5e" stroke-width="3.5"/>
            <path d="M12 42l12-12 9 9 8-7 11 10v2a6 6 0 0 1-6 6H18a6 6 0 0 1-6-6v-2z" fill="#5e9c74"/>
            <circle cx="24" cy="26" r="5" fill="#efa84a"/>
          </svg>
        </div>
        <div class="brand-txt">
          <span class="brand-title">家庭回憶相簿</span>
          <span class="brand-sub" id="diskSub">正在打開相簿...</span>
        </div>
      </div>
      <div class="top-actions">
        <button class="icon-btn" id="toggleSearchBtn" onclick="toggleSearch()" title="搜尋相片">
          <svg class="ic" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
        </button>
        <label class="pill-btn pill-forest" style="cursor:pointer;" title="挑選手機裡的照片存進家裡 NAS">
          <svg class="ic ic-sm" viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>
          <span>存照片</span>
          <input id="uploadInput" type="file" multiple accept="image/*,video/*" style="display:none">
        </label>
        <button class="icon-btn" onclick="doLogout()" title="登出">
          <svg class="ic" viewBox="0 0 24 24"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>
        </button>
      </div>
    </div>

    <div class="sub-tabs" id="subTabs">
      <button class="chip active" data-mode="random">☀️ 看隨機回憶</button>
      <button class="chip" data-mode="onthisday">🌿 那年今日</button>
      <button class="chip" data-mode="trips">🗺️ 出遊行程</button>
      <button class="chip" data-mode="year">📖 選年份看</button>
      <button class="chip" data-mode="videos">🎬 家庭影片</button>
      <button class="chip" data-mode="favorites">❤️ 我的最愛</button>
      <button class="chip" data-mode="feature">🖼️ 其他相片</button>
      <button class="chip" data-mode="recent">☁️ 最新存檔</button>
      <button class="chip" data-mode="trashed" id="tabTrashed">🗑️ 待刪暫存</button>
      <button class="chip" data-mode="backup" id="tabBackup">🏡 小管家設定</button>
    </div>
  </div>
</header>

<div class="search-drawer allow" id="searchDrawer">
  <div class="search-box">
    <svg class="ic ic-sm" style="color:var(--ink-3)" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
    <input id="searchInput" type="search" placeholder="輸入年份、月份或相機名稱找照片（例如：2011-05、Canon、iPhone）">
    <button class="icon-btn" id="clearSearchBtn" style="display:none;width:30px;height:30px;box-shadow:none;border:none;" title="清除">✕</button>
    <button class="pill-btn pill-teal" style="padding:7px 15px;font-size:13.5px;" id="searchBtn">找照片</button>
  </div>
</div>

<main>
  <div class="memory-hero" id="memoryHero"></div>
  <div class="controls" id="controls"></div>
  <div class="meta-bar" id="metaBar"></div>
  <div class="grid" id="grid"></div>
  <div class="pager-wrap" id="pager">
    <button class="pill-btn" id="prevPage">◀ 上一頁</button>
    <span id="pageInfo" style="font-size:13px;color:var(--ink-2);font-weight:600;"></span>
    <button class="pill-btn pill-forest" id="nextPage">下一頁 ▶</button>
  </div>
  <div class="panel" id="backupPanel"></div>
</main>

<!-- Warm Floating Bottom Dock & Batch Dock -->
<div class="dock-wrap">
  <nav class="dock" id="bottomDock">
    <button class="dock-btn active" data-mode="random">
      <svg class="ic" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><line x1="12" y1="2" x2="12" y2="5"/><line x1="12" y1="19" x2="12" y2="22"/><line x1="2" y1="12" x2="5" y2="12"/><line x1="19" y1="12" x2="22" y2="12"/></svg>
      <span>回憶</span>
    </button>
    <button class="dock-btn" data-mode="onthisday">
      <svg class="ic" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="18" rx="3"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>
      <span>那年今日</span>
    </button>
    <button class="dock-btn" data-mode="year">
      <svg class="ic" viewBox="0 0 24 24"><path d="M2.5 6.5c2.8-1.4 6.5-1.2 9.5.8 3-2 6.7-2.2 9.5-.8v12c-2.8-1.3-6.5-1.1-9.5.8-3-1.9-6.7-2.1-9.5-.8v-12z"/><line x1="12" y1="7.3" x2="12" y2="19.3"/></svg>
      <span>選年份</span>
    </button>
    <button class="dock-btn" data-mode="favorites">
      <svg class="ic" viewBox="0 0 24 24"><path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/></svg>
      <span>最愛</span>
    </button>
    <button class="dock-btn" data-mode="backup" id="dockSettings">
      <svg class="ic" viewBox="0 0 24 24"><path d="M3 10.5L12 3l9 7.5V20a1.5 1.5 0 0 1-1.5 1.5H4.5A1.5 1.5 0 0 1 3 20v-9.5z"/><polyline points="9 21.5 9 13 15 13 15 21.5"/></svg>
      <span>小管家</span>
    </button>
  </nav>

  <div class="batch-dock" id="batchBar">
    <div style="display:flex;align-items:center;gap:8px;">
      <b id="batchCount" style="font-size:14px;color:var(--forest-deep);">已勾選 0 張</b>
      <button class="pill-btn" style="padding:6px 12px;font-size:13px;" onclick="selectAllPage()">全選</button>
      <button class="pill-btn" style="padding:6px 12px;font-size:13px;" onclick="exitSelectMode()">完成</button>
    </div>
    <div id="batchActions" style="display:flex;gap:6px;flex-wrap:wrap;"></div>
  </div>
</div>

<!-- Immersive Warm Theater Lightbox -->
<div class="lb" id="lightbox">
  <div class="lb-top lb-hud">
    <div class="lb-meta-top">
      <span class="lb-date" id="lbDate"></span>
      <span class="lb-sub" id="lbSub"></span>
    </div>
    <div style="display:flex;align-items:center;gap:10px;flex-shrink:0;">
      <span id="lbCounter" style="font-size:13px;color:rgba(255,250,240,.8);"></span>
      <button class="lb-close" onclick="closeLb()" title="關閉">✕</button>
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
  mode:'random', year:'', ym:'', category:'', trip:'', q:'',
  month: NOW.getMonth() + 1, day: NOW.getDate(), otdShuffle: false,
  offset:0, limit:40, items:[], total:0, stats:null, curIdx:-1,
  selectMode:false, selectedIds: new Set(),
  role:'admin', isAdmin:true, canDelete:true,
  dense:false, zoomed:false, infoOpen:false, slideshowTimer:null, otdYears:[]
};

function toast(msg){
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(window._tt);
  window._tt = setTimeout(()=>t.classList.remove('show'), 2700);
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
  return yr ? `${yr} 年` : '溫暖回憶';
}
function escHtml(s){
  return String(s||'').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
async function api(url, opts){
  const r = await fetch(url, opts);
  if(r.status===401){
    toast('登入已逾時，請重新解鎖');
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
  document.documentElement.style.setProperty('--grid-cols-d', state.dense ? '7' : '5');
  renderControls();
}

async function doLogout(){
  if(!confirm('確定要登出嗎？（下次開啟需重新輸入密碼）')) return;
  await fetch('/api/auth/logout', {method:'POST'});
  location.href = '/';
}

async function init(){
  const qs = new URLSearchParams(location.search);
  if(qs.get('mode')) state.mode = qs.get('mode');
  if(qs.get('year')) state.year = qs.get('year');
  if(qs.get('ym')) state.ym = qs.get('ym');
  if(qs.get('trip')) state.trip = qs.get('trip');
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
  document.getElementById('diskSub').textContent = `${data.total.toLocaleString()} 個回憶 · 剩餘 ${data.disk_free_human} · ${roleTag}`;
  const tt = document.getElementById('tabTrashed');
  tt.innerHTML = data.trashed > 0 ? `🗑️ 待刪暫存 <span class="cnt">${data.trashed}</span>` : '🗑️ 待刪暫存';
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
  if(resetFilter){ state.year=''; state.ym=''; state.category=''; state.trip=''; state.otdShuffle=false; }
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
    leftHtml = `<button class="pill-btn pill-terra" onclick="loadItems()">☀️ 再換一批回憶</button>`;
  } else if(state.mode === 'onthisday'){
    let mOpts = '';
    for(let m=1; m<=12; m++){
      mOpts += `<option value="${m}" ${m===state.month?'selected':''}>歷年 ${m} 月</option>`;
    }
    leftHtml = `
      <select class="gh-select" id="selOtdMonth">${mOpts}</select>
      <button class="pill-btn ${state.otdShuffle?'pill-forest':''}" id="btnOtdShuffle">🌿 隨機抽看</button>
    `;
  } else if(state.mode === 'trips'){
    const trips = state.stats ? (state.stats.trips || []) : [];
    if(!state.trip && trips.length) state.trip = trips[0].trip_name;
    if(trips.length){
      let tOpts = `<option value="">全部出遊行程 (${trips.length})</option>` + trips.map(t=>`<option value="${escHtml(t.trip_name)}" ${t.trip_name===state.trip?'selected':''}>🗺️ ${escHtml(t.trip_name)} (${t.count.toLocaleString()} 張)</option>`).join('');
      leftHtml = `<select class="gh-select" id="selTrip">${tOpts}</select><button class="pill-btn pill-forest" onclick="startSlideshowFrom(0)">▶ 行程幻燈片</button>`;
    } else {
      leftHtml = `<span style="font-size:13px;color:var(--ink-2);">💡 在 LINE 家庭群組輸入「行程 地點名稱」傳照片，就會自動建立出遊相簿喔！</span>`;
    }
  } else if(state.mode === 'year'){
    const years = state.stats ? state.stats.years : [];
    if(!state.year && years.length) state.year = years[0].year;
    let yOpts = years.map(y=>`<option value="${y.year}" ${y.year===state.year?'selected':''}>${y.year} 年 (${y.count.toLocaleString()})</option>`).join('');
    leftHtml = `<select class="gh-select" id="selYear">${yOpts}</select><select class="gh-select" id="selMonth"><option value="">全部月份</option></select>`;
  } else if(state.mode === 'feature'){
    const cats = state.stats ? state.stats.feature_categories : [];
    if(!state.category && cats.length) state.category = cats[0].category;
    let cOpts = cats.map(c=>{
      const label = c.category.replace('01_相片_依特徵_無日期/','');
      return `<option value="${escHtml(c.category)}" ${c.category===state.category?'selected':''}>${escHtml(label)} (${c.count.toLocaleString()})</option>`;
    }).join('');
    leftHtml = `<select class="gh-select" id="selCat">${cOpts}</select>`;
  } else if(state.mode === 'trashed'){
    const trCnt = state.stats ? state.stats.trashed : 0;
    const trBytes = state.stats ? state.stats.trashed_bytes : 0;
    leftHtml = `<button class="pill-btn pill-clay-solid" onclick="purgeAllTrash()" ${trCnt===0?'disabled':''}>🔥 清空待刪暫存（${trCnt} 檔 · ${fmtSize(trBytes)}）</button>`;
  }

  const selLabel = state.selectMode ? '✅ 完成勾選' : '☑️ 批次勾選';
  const densLabel = state.dense ? '大格檢視' : '多格檢視';
  box.innerHTML = `
    <div class="controls-left">${leftHtml}</div>
    <div class="controls-right">
      <button class="pill-btn" onclick="toggleDensity()">${densLabel}</button>
      <button class="pill-btn ${state.selectMode?'pill-honey':''}" onclick="toggleSelectMode()">${selLabel}</button>
    </div>
  `;

  if(state.mode === 'onthisday'){
    document.getElementById('selOtdMonth').onchange = e=>{ state.month=Number(e.target.value); state.offset=0; loadItems(); };
    document.getElementById('btnOtdShuffle').onclick = ()=>{ state.otdShuffle = !state.otdShuffle; state.offset=0; renderControls(); loadItems(); };
  } else if(state.mode === 'trips'){
    const stEl = document.getElementById('selTrip');
    if(stEl) stEl.onchange = e=>{ state.trip=e.target.value; state.offset=0; loadItems(); };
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
  const kicker = isOtd ? `🌿 那年今日 · 歷年 ${state.month} 月回憶` : '☀️ 家庭回憶精選';
  const title = isOtd ? `${state.month} 月的溫暖時光` : '翻開家人的美好瞬間';
  const yrs = state.otdYears || [];
  const sub = isOtd
    ? (yrs.length ? `橫跨 ${yrs[yrs.length-1]}–${yrs[0]}（${yrs.length} 個年份 · 共 ${state.total.toLocaleString()} 張）` : `共 ${state.total.toLocaleString()} 張回憶`)
    : `從 ${(state.stats?state.stats.photos:0).toLocaleString()} 張珍藏照片中為你隨機挑選`;

  hero.innerHTML = `
    <img class="hero-bg" src="/media/raw/${firstPhoto.id}" alt="">
    <div class="hero-content">
      <div class="hero-kicker">${escHtml(kicker)}</div>
      <div class="hero-title">${escHtml(title)}</div>
      <div class="hero-row">
        <div class="hero-sub">${escHtml(sub)}</div>
        <div class="hero-btns">
          <button class="hero-play" onclick="event.stopPropagation();startSlideshowFrom(0)">▶ 幻燈片播放</button>
          <button class="hero-glass" onclick="event.stopPropagation();loadItems()">☀️ 換一批</button>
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
  document.getElementById('batchCount').textContent = `已勾選 ${n} 張`;
  const act = document.getElementById('batchActions');
  if(state.mode === 'trashed'){
    act.innerHTML = `
      <button class="pill-btn pill-forest" style="padding:6px 12px;font-size:13px;" onclick="runBatch('restore')" ${n===0?'disabled':''}>↩️ 放回原位</button>
      <button class="pill-btn pill-clay-solid" style="padding:6px 12px;font-size:13px;" onclick="runBatch('purge')" ${n===0?'disabled':''}>🔥 永久刪除</button>
    `;
  } else {
    const delBtn = state.canDelete ? `<button class="pill-btn pill-clay" style="padding:6px 12px;font-size:13px;" onclick="runBatch('trash')" ${n===0?'disabled':''}>🗑️ 先移待刪</button>` : '';
    act.innerHTML = `
      <button class="pill-btn pill-rose" style="padding:6px 12px;font-size:13px;" onclick="runBatch('favorite')" ${n===0?'disabled':''}>❤️ 加最愛</button>
      <button class="pill-btn" style="padding:6px 12px;font-size:13px;" onclick="runBatch('unfavorite')" ${n===0?'disabled':''}>取消最愛</button>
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
  if(action === 'purge' && !confirm(`確定要永久刪除勾選的 ${ids.length} 個檔案嗎？刪除後無法復原喔！`)) return;
  const r = await api('/api/batch', {
    method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({action, ids})
  });
  if(!r.ok){ toast('⚠️ '+(r.error||'操作失敗')); return; }
  const m = {
    favorite:`❤️ 已把 ${r.processed} 張收進最愛`,
    unfavorite:`🤍 已從最愛移除 ${r.processed} 張`,
    trash:`🗑️ 已先移至待刪暫存區 ${r.processed} 張`,
    restore:`↩️ 已放回原相簿 ${r.processed} 張`,
    purge:`🔥 已永久刪除 ${r.processed} 張，釋放 ${r.freed_human}`
  };
  toast(m[action] || '✅ 操作完成');
  state.selectedIds.clear();
  updateBatchBar();
  await refreshStats(); await renderControls(); await loadItems();
}

async function purgeAllTrash(){
  const trCnt = state.stats ? state.stats.trashed : 0;
  const trBytes = state.stats ? state.stats.trashed_bytes : 0;
  if(trCnt === 0) return;
  if(!confirm(`確定要永久清空全部 ${trCnt} 個待刪檔案（共 ${fmtSize(trBytes)}）嗎？`)) return;
  if(!confirm(`最後確認一次：清空後無法復原，確定釋放 ${fmtSize(trBytes)} 空間嗎？`)) return;
  const r = await api('/api/trash/purge', {
    method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({all:true})
  });
  toast(`🔥 已清空 ${r.purged} 個檔案，釋放 ${r.freed_human} 空間`);
  await refreshStats(); await renderControls(); await loadItems();
}

async function loadItems(){
  const p = new URLSearchParams({
    mode: state.mode, year: state.year, ym: state.ym, category: state.category, trip: state.trip,
    q: state.q, month: state.month, day: state.day, shuffle: state.otdShuffle ? '1' : '0',
    limit: state.limit, offset: state.offset
  });
  const data = await api('/api/media?'+p.toString());
  state.items = data.items || [];
  state.total = data.total || 0;
  state.otdYears = (data.years || []).map(y=>y.year);

  renderMemoryHero();

  let leftMeta = `共 ${state.total.toLocaleString()} 張回憶`;
  if(state.q) leftMeta += ` · 搜尋「${escHtml(state.q)}」`;
  document.getElementById('metaBar').innerHTML = `<span>${leftMeta}</span><span>${state.selectMode ? '點照片勾選或取消' : '點照片放大欣賞（支援左右滑動）'}</span>`;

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
  }).join('') || `<div class="empty-box">🌿 這裡目前沒有符合條件的照片喔</div>`;

  const isRandomMode = (state.mode==='random' && !state.q) || (state.mode==='onthisday' && state.otdShuffle);
  const page = Math.floor(state.offset / state.limit) + 1;
  const pages = Math.max(1, Math.ceil(state.total / state.limit));
  document.getElementById('pageInfo').textContent = isRandomMode ? '隨機回憶模式' : `第 ${page} / ${pages} 頁`;
  document.getElementById('prevPage').disabled = isRandomMode || state.offset <= 0;
  document.getElementById('nextPage').textContent = isRandomMode ? '☀️ 再換一批' : '下一頁 ▶';
  document.getElementById('nextPage').disabled = !isRandomMode && (state.offset + state.limit >= state.total);
}

function onTileClick(idx){
  const it = state.items[idx];
  if(!it) return;
  if(state.selectMode){
    if(state.selectedIds.has(it.id)) state.selectedIds.delete(it.id);
    else state.selectedIds.add(it.id);
    updateBatchBar(); renderGridSelection();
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

/* --- Lightbox --- */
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
  document.getElementById('lbDate').textContent = it.trip_name ? `🗺️ ${it.trip_name}` : fmtHumanYm(it.exif_ym, it.exif_year);
  document.getElementById('lbSub').textContent = `${it.camera_model || '家庭珍藏相片'} · ${fmtSize(it.size)}`;
  document.getElementById('lbCounter').textContent = `${idx + 1} / ${state.items.length}`;

  const stage = document.getElementById('lbStage');
  const mediaHtml = it.media_kind === 'video'
    ? `<video controls autoplay playsinline src="/media/raw/${it.id}"></video>`
    : `<img id="lbMediaEl" src="/media/raw/${it.id}" alt="">`;
  stage.innerHTML = `
    <button class="lb-arrow prev lb-hud" onclick="event.stopPropagation();navLb(-1)" ${idx<=0?'style="opacity:.3"':''}>‹</button>
    ${mediaHtml}
    <button class="lb-arrow next lb-hud" onclick="event.stopPropagation();navLb(1)" ${idx>=state.items.length-1?'style="opacity:.3"':''}>›</button>
  `;

  document.getElementById('infoSheet').innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
      <b style="font-size:15px;">🌿 相片小檔案</b>
      <button class="icon-btn" style="width:30px;height:30px;" onclick="toggleInfoSheet(false)">✕</button>
    </div>
    <div class="info-row"><span class="info-k">拍攝時間</span><span class="info-v">${escHtml(fmtHumanYm(it.exif_ym, it.exif_year))}</span></div>
    ${it.trip_name ? `<div class="info-row"><span class="info-k">出遊行程</span><span class="info-v">${escHtml(it.trip_name)}</span></div>` : ''}
    <div class="info-row"><span class="info-k">拍攝相機</span><span class="info-v">${escHtml(it.camera_model || '未記錄')}</span></div>
    <div class="info-row"><span class="info-k">相片尺寸</span><span class="info-v">${it.width||'?'} × ${it.height||'?'}</span></div>
    <div class="info-row"><span class="info-k">檔案大小</span><span class="info-v">${fmtSize(it.size)}</span></div>
    <div class="info-row"><span class="info-k">存放位置</span><span class="info-v" style="font-size:12px;color:var(--ink-2);">${escHtml(it.rel_path)}</span></div>
  `;
  toggleInfoSheet(false);

  const trashBtns = !state.canDelete ? '' : (
    it.trashed
      ? `<button class="lb-btn" style="color:var(--forest)" onclick="doRestore(${it.id})">↩️ 放回原位</button>
         <button class="lb-btn danger" onclick="doPurgeOne(${it.id})">🔥 永久刪除</button>`
      : `<button class="lb-btn danger" onclick="doTrash(${it.id})">🗑️ 待刪</button>`
  );
  const playCls = state.slideshowTimer ? 'playing' : '';
  const playLbl = state.slideshowTimer ? '⏸ 暫停' : '▶ 幻燈片';
  document.getElementById('lbActions').innerHTML = `
    <button class="lb-btn ${it.favorite?'fav-on':''}" onclick="doFav(${it.id})">${it.favorite?'❤️ 已是最愛':'🤍 加最愛'}</button>
    <button class="lb-btn" onclick="toggleInfoSheet()">ⓘ 資訊</button>
    <button class="lb-btn ${playCls}" onclick="toggleSlideshow()">${playLbl}</button>
    <a class="lb-btn" href="/media/raw/${it.id}?download=1">⬇️ 下載</a>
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
  openLb(idx); toggleSlideshow(true);
}
function toggleSlideshow(forceOn){
  if(state.slideshowTimer && !forceOn){
    stopSlideshow(); toast('⏸ 已暫停幻燈片');
    if(state.curIdx >= 0) openLb(state.curIdx);
    return;
  }
  stopSlideshow();
  toast('▶ 溫暖幻燈片播放中（每 4 秒自動換張）');
  state.slideshowTimer = setInterval(()=>{
    if(state.curIdx + 1 < state.items.length) openLb(state.curIdx + 1);
    else { stopSlideshow(); toast('🌿 本頁回憶欣賞完畢'); openLb(state.curIdx); }
  }, 4000);
  if(state.curIdx >= 0) openLb(state.curIdx);
}
function closeLb(){
  stopSlideshow(); toggleInfoSheet(false);
  document.getElementById('lbStage').innerHTML = '';
  document.getElementById('lightbox').classList.remove('open');
  state.curIdx = -1;
}
function navLb(delta){
  const n = state.curIdx + delta;
  if(n >= 0 && n < state.items.length) openLb(n);
  else toast(delta > 0 ? '已是本頁最後一張囉' : '已是本頁第一張囉');
}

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
    dx = e.touches[0].clientX - sx; dy = e.touches[0].clientY - sy;
    const el = document.getElementById('lbMediaEl');
    if(!el) return;
    if(Math.abs(dx) > Math.abs(dy) && Math.abs(dx) > 10){
      el.style.transition = 'none';
      el.style.transform = `translateX(${Math.max(-180, Math.min(180, dx * 0.72))}px)`;
    } else if(dy > 16 && Math.abs(dy) > Math.abs(dx)){
      el.style.transition = 'none';
      const sc = Math.max(0.75, 1 - dy / 520);
      el.style.transform = `translateY(${dy * 0.65}px) scale(${sc})`;
      lb.style.background = `rgba(29,24,20,${Math.max(0.28, 1 - dy / 340)})`;
    }
  }, {passive:true});
  stage.addEventListener('touchend', e=>{
    if(!tracking) return;
    tracking = false;
    lb.style.background = '#1d1814';
    const el = document.getElementById('lbMediaEl');
    if(el){ el.style.transition = 'transform .18s ease-out'; el.style.transform = state.zoomed ? 'scale(2.1)' : 'none'; }
    if(!state.zoomed && Math.abs(dx) >= 48 && Math.abs(dx) > Math.abs(dy) * 1.15){ navLb(dx < 0 ? 1 : -1); return; }
    if(!state.zoomed && dy >= 95 && Math.abs(dy) > Math.abs(dx) * 1.3){ closeLb(); return; }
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
    if(e.target === stage || e.target.id === 'lbMediaEl'){ if(state.infoOpen) toggleInfoSheet(false); }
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
  toast(r.favorite ? '❤️ 已收進我的最愛' : '🤍 已從最愛移除');
  openLb(state.curIdx); loadItems();
}
async function doTrash(id){
  const r = await api('/api/trash/'+id, {method:'POST'});
  toast(r.ok ? '🗑️ 已先移至待刪暫存區（隨時可放回）' : '⚠️ '+r.message);
  closeLb(); await refreshStats(); await loadItems();
}
async function doRestore(id){
  const r = await api('/api/restore/'+id, {method:'POST'});
  toast(r.ok ? '↩️ 已放回原本的相簿囉' : '⚠️ '+r.message);
  closeLb(); await refreshStats(); await renderControls(); await loadItems();
}
async function doPurgeOne(id){
  if(!confirm('確定要永久刪除這張檔案嗎？刪除後無法復原喔！')) return;
  const r = await api('/api/purge/'+id, {method:'POST'});
  toast(r.ok ? `🔥 已永久刪除（釋放 ${r.freed_human}）` : '⚠️ '+r.message);
  closeLb(); await refreshStats(); await renderControls(); await loadItems();
}

document.getElementById('uploadInput').addEventListener('change', async e=>{
  const files = Array.from(e.target.files || []);
  if(!files.length) return;
  let ok=0, dup=0, err=0;
  toast(`☁️ 正在把 ${files.length} 個檔案存進家裡 NAS...`);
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
  toast(`✅ 存檔完成：新增 ${ok} 檔 · 略過重複 ${dup} 檔`+(err?` · 失敗 ${err}`:''));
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

  const roleMap = {admin:'👑 管理員', editor:'⭐ 家人（可協助整理）', viewer:'🌿 家人（看照片＋傳照片）'};
  const stMap = {approved:'✅ 已通過授權', pending:'⏳ 等待同意', revoked:'🚫 目前未開放'};
  const famRows = (famData.users || []).map(u=>{
    const avatar = u.picture_url
      ? `<img src="${escHtml(u.picture_url)}" style="width:40px;height:40px;border-radius:50%;object-fit:cover;border:2px solid #fff;">`
      : `<div style="width:40px;height:40px;border-radius:50%;background:var(--parchment);display:flex;align-items:center;justify-content:center;font-size:18px;">👤</div>`;
    let btns = '';
    if(u.role === 'admin'){
      btns = `<span class="pill-btn" style="padding:5px 12px;font-size:12px;cursor:default;background:var(--meadow);color:var(--forest-deep);">最高管理員</span>`;
    } else if(u.status === 'pending'){
      btns = `<button class="pill-btn pill-forest" style="padding:6px 11px;font-size:12px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','approved','viewer')">✅ 同意(看+傳)</button>
              <button class="pill-btn pill-teal" style="padding:6px 11px;font-size:12px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','approved','editor')">⭐ 完整</button>
              <button class="pill-btn pill-clay" style="padding:6px 11px;font-size:12px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','revoked','viewer')">暫不開放</button>`;
    } else if(u.status === 'approved'){
      const nxtRole = u.role === 'viewer' ? 'editor' : 'viewer';
      const nxtLbl = u.role === 'viewer' ? '⭐ 升完整' : '🌿 改看+傳';
      btns = `<button class="pill-btn" style="padding:6px 11px;font-size:12px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','approved','${nxtRole}')">${nxtLbl}</button>
              <button class="pill-btn pill-clay" style="padding:6px 11px;font-size:12px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','revoked','${escHtml(u.role)}')">暫停權限</button>`;
    } else {
      btns = `<button class="pill-btn pill-forest" style="padding:6px 11px;font-size:12px;" onclick="updateFamilyUser('${escHtml(u.user_id)}','approved','viewer')">↩️ 重新開放</button>`;
    }
    return `<div class="kv" style="flex-wrap:wrap;">
      <div style="display:flex;align-items:center;gap:12px;">
        ${avatar}
        <div>
          <div style="font-weight:700;font-size:15px;">${escHtml(u.display_name || '家人')}</div>
          <div style="font-size:12px;color:var(--ink-2);">${stMap[u.status]||u.status} · ${roleMap[u.role]||u.role}</div>
        </div>
      </div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;">${btns}</div>
    </div>`;
  }).join('') || '<div style="color:var(--ink-2);font-size:14px;padding:6px 0;">尚無其他家人申請（家人加入 LINE 官方帳號後會自動顯示在這裡）</div>';

  const grpRows = (famData.groups || []).map(g=>{
    const activeTrip = g.active_trip_name ? `🗺️ 目前行程：${g.active_trip_date} ${g.active_trip_name}` : '尚未設定今日行程';
    const gBtn = g.status === 'approved'
      ? `<button class="pill-btn pill-clay" style="padding:6px 11px;font-size:12px;" onclick="updateFamilyGroup('${escHtml(g.group_id)}','revoked')">暫停收圖</button>`
      : `<button class="pill-btn pill-forest" style="padding:6px 11px;font-size:12px;" onclick="updateFamilyGroup('${escHtml(g.group_id)}','approved')">✅ 開通群組</button>`;
    return `<div class="kv" style="flex-wrap:wrap;">
      <div>
        <div style="font-weight:700;font-size:15px;">💬 ${escHtml(g.group_name || '家庭群組')}</div>
        <div style="font-size:12px;color:var(--ink-2);">${stMap[g.status]||g.status} · ${escHtml(activeTrip)}</div>
      </div>
      <div>${gBtn}</div>
    </div>`;
  }).join('') || '<div style="color:var(--ink-2);font-size:13.5px;padding:6px 0;">尚無已加入的 LINE 群組（將官方帳號邀請進家庭群組即可自動建立出遊行程相簿）</div>';

  const runsHtml = (d.recent_runs || []).map(r=>
    `<div class="kv"><span>${escHtml(r.run_at)} · ${escHtml(r.source)}</span><span style="color:var(--ink-2);font-weight:600;">+${r.archived_photos}照 / +${r.archived_videos}影 / 略過${r.duplicates}</span></div>`
  ).join('') || '<div style="color:var(--ink-2);font-size:14px;">尚無自動備份紀錄</div>';

  const srcMap = {
    custom_file: '✅ 自訂加密密碼（PBKDF2-SHA256）',
    env_web_password: '✅ 獨立登入密碼（.env）',
    fallback_access_token: '⚠️ 沿用預設金鑰',
    disabled: '未啟用'
  };

  document.getElementById('backupPanel').innerHTML = `
    <div class="sec-title">🏡 家裡 NAS 空間總覽</div>
    <div class="gh-card">
      <div style="display:flex;justify-content:space-between;align-items:baseline;">
        <b style="font-size:17px;">QNAP TS-131P 主硬碟</b>
        <span style="font-size:14px;color:var(--forest);font-weight:700;">剩餘 ${escHtml(st.disk_free_human)}</span>
      </div>
      <div class="storage-bar"><div class="storage-fill" style="width:${usedPct}%"></div></div>
      <div style="display:flex;justify-content:space-between;font-size:13px;color:var(--ink-2);">
        <span>已使用 ${usedPct}%（相簿佔用 ${fmtSize(st.total_bytes)}）</span>
        <span>總容量 ${fmtSize(st.disk_total_bytes)}</span>
      </div>
      <div class="bento-4">
        <div class="bento-stat"><div class="k">📷 珍藏相片</div><div class="v">${st.photos.toLocaleString()}</div></div>
        <div class="bento-stat"><div class="k">🎬 家庭影片</div><div class="v" style="color:var(--teal)">${st.videos.toLocaleString()}</div></div>
        <div class="bento-stat"><div class="k">❤️ 我的最愛</div><div class="v" style="color:var(--rose)">${st.favorites.toLocaleString()}</div></div>
        <div class="bento-stat"><div class="k">🗑️ 待刪暫存</div><div class="v" style="color:var(--honey)">${st.trashed.toLocaleString()}</div></div>
      </div>
    </div>

    <div class="sec-title">👨‍👩‍👧‍👦 家人授權與成員管理</div>
    <div class="gh-card">
      <p style="font-size:13px;color:var(--ink-2);margin:0 0 10px;line-height:1.55;">
        家人加入 LINE 官方帳號後會自動通知你審核；停用權限後會立刻中斷對方的 LINE 與網頁存取。
      </p>
      ${famRows}
    </div>

    <div class="sec-title">🗺️ LINE 家庭群組與出遊行程</div>
    <div class="gh-card">
      <p style="font-size:13px;color:var(--ink-2);margin:0 0 10px;line-height:1.55;">
        在已開通的家庭群組裡輸入「<b>行程 地點名稱</b>」（例：<code>行程 淡水老街一日遊</code>），當天大家傳的照片就會自動歸納成專屬出遊資料夾（事後補命名也會自動整理稍早傳的照片）。
      </p>
      ${grpRows}
    </div>

    <div class="sec-title">🔒 帳號與密碼安全</div>
    <div class="gh-card">
      <div class="kv"><span>帳密分離保護</span><b style="color:var(--forest)">${authSt.separated ? '✅ 已分離（改密碼不影響自動備份）' : '⚠️ 未分離'}</b></div>
      <div class="kv"><span>目前密碼機制</span><span>${srcMap[authSt.password_source] || authSt.password_source}</span></div>
      <div class="kv"><span>防暴力破解</span><span>10 分鐘失敗 10 次自動鎖定</span></div>
      <form style="margin-top:14px;" onsubmit="submitPasswordChange(event)">
        <div class="form-row"><label>目前登入密碼</label><input class="gh-input" id="curPw" type="password" autocomplete="current-password" placeholder="輸入目前密碼" required></div>
        <div class="form-row"><label>新自訂密碼（至少 6 碼）</label><input class="gh-input" id="newPw" type="password" autocomplete="new-password" minlength="6" maxlength="128" placeholder="輸入你想設定的新密碼" required></div>
        <div class="form-row"><label>再確認一次新密碼</label><input class="gh-input" id="cfmPw" type="password" autocomplete="new-password" minlength="6" maxlength="128" placeholder="再輸入一次新密碼" required></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:4px;">
          <button type="submit" class="pill-btn pill-forest">💾 更新登入密碼</button>
          <button type="button" class="pill-btn" onclick="togglePwVis()">👁️ 顯示／隱藏</button>
        </div>
      </form>
    </div>

    <div class="sec-title">📱 iPhone 定期自動備份 1 分鐘設定精靈</div>
    <div class="gh-card">
      <div class="kv"><span>LINE 結報推播</span><b style="color:${d.line_configured?'var(--forest)':'var(--honey)'}">${d.line_configured ? '✅ 已連線就緒' : '⏳ 尚未設定'}</b></div>
      <div class="kv"><span>背景收件匣（Qfile Pro）</span><b>${d.inbox_pending} 檔待歸檔（每 ${Math.round(d.interval_seconds/60)} 分鐘自動整理）</b></div>

      <div style="margin:12px 0;padding:14px;background:var(--meadow);border-radius:16px;font-size:13.5px;line-height:1.65;color:var(--ink);">
        <div style="font-weight:800;color:var(--forest-deep);margin-bottom:6px;">🌟 方案 1：iPhone 內建「捷徑」每天充電全自動備份（免裝 App）</div>
        <div><b>1.</b> 點下方打開捷徑 → 底部「自動化」→「＋」→ 選「充電器已連接」或「每天 23:30」→ 勾選<b>「立即執行」</b>→「新增空白自動化」。</div>
        <div><b>2.</b> 加入動作<b>「尋找相片」</b>（過濾：拍攝日期在最近 <b>3 天內</b>）→ 加入<b>「重複執行每一項目」</b>。</div>
        <div><b>3.</b> 加入<b>「取得 URL 的內容」</b>拖進迴圈內 → 貼上「自動備份網址」→ 方法選 <b>POST</b> → 要求內文選 <b>檔案 → 重複項目</b>。</div>
        <div><b>4.</b> 在「結束重複」下方再加<b>「取得 URL 的內容」</b>→ 貼上「完成通知網址」→ 方法選 <b>POST</b>（跑完 LINE 通知你）。</div>
        <div style="font-size:12px;color:var(--ink-2);margin-top:6px;">💡 記得到 iPhone「設定 → App → 捷徑 → 進階」開啟<b>允許分享大量資料</b>。</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;">
          <a class="pill-btn pill-forest" href="shortcuts://">📱 直接打開 iPhone 捷徑 App</a>
          <button class="pill-btn pill-teal" onclick="testAutoSync()">🧪 測試 NAS 備份通道</button>
        </div>
      </div>

      <div class="kv" style="flex-direction:column;align-items:stretch;gap:6px;">
        <span style="color:var(--ink-2);font-weight:700;">① 自動備份網址（放進迴圈內，POST 檔案）</span>
        <div style="display:flex;gap:6px;">
          <input class="gh-input" readonly value="${escHtml(d.auto_sync_url)}" style="font-size:12px;padding:8px 10px;color:var(--teal);">
          <button class="pill-btn pill-teal" onclick="copyText('${escHtml(d.auto_sync_url)}')">複製</button>
        </div>
      </div>
      <div class="kv" style="flex-direction:column;align-items:stretch;gap:6px;">
        <span style="color:var(--ink-2);font-weight:700;">② 完成通知網址（放在結束重複下方，POST）</span>
        <div style="display:flex;gap:6px;">
          <input class="gh-input" readonly value="${escHtml(d.auto_sync_finish_url)}" style="font-size:12px;padding:8px 10px;color:var(--forest);">
          <button class="pill-btn pill-forest" onclick="copyText('${escHtml(d.auto_sync_finish_url)}')">複製</button>
        </div>
      </div>

      <div style="margin:12px 0 8px;padding:12px 14px;background:var(--parchment);border-radius:14px;font-size:13px;line-height:1.6;">
        <b>📦 方案 2（首次搬運數千張舊照）：Qfile Pro 背景上傳</b><br>
        在 Qfile Pro「自動上傳」將目標資料夾設為 <code>/Multimedia/Mobile_Inbox</code>，NAS 每 10 分鐘自動去重歸檔並通知 LINE。
        <div style="margin-top:8px;display:flex;gap:8px;flex-wrap:wrap;">
          <button class="pill-btn" style="padding:6px 12px;font-size:12.5px;" onclick="copyText('/Multimedia/Mobile_Inbox')">📋 複製收件匣路徑</button>
          <button class="pill-btn pill-forest" style="padding:6px 12px;font-size:12.5px;" onclick="triggerBackup()">☁️ 立即掃描歸檔收件匣</button>
        </div>
      </div>
    </div>

    <div class="sec-title">🕒 最近備份紀錄</div>
    <div class="gh-card">${runsHtml}</div>
  `;
}

async function updateFamilyGroup(groupId, status){
  const r = await api('/api/line/groups/update', {
    method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({group_id: groupId, status})
  });
  toast(r.ok ? '✅ 已更新群組狀態' : '⚠️ '+(r.error||'更新失敗'));
  await renderBackupPanel();
}
async function updateFamilyUser(userId, status, role){
  const r = await api('/api/line/users/update', {
    method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({user_id: userId, status, role})
  });
  toast(r.ok ? '✅ 已更新家人權限' : '⚠️ '+(r.error||'更新失敗'));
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
  if(nw !== cf){ toast('❌ 兩次輸入的新密碼不一致喔'); return; }
  const r = await api('/api/auth/password', {
    method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({current_password: cur, new_password: nw})
  });
  if(!r.ok){ toast('❌ ' + (r.message || '修改失敗')); return; }
  toast('✅ ' + r.message);
  await renderBackupPanel();
}
function copyText(txt){
  if(navigator.clipboard) navigator.clipboard.writeText(txt).then(()=>toast('✅ 已複製到剪貼簿'));
  else prompt('請手動複製：', txt);
}
async function testAutoSync(){
  toast('🧪 正在檢測 NAS 備份與 LINE 推播通道...');
  const r = await api('/api/auto-sync/test', {method:'POST'});
  if(r.ok){
    toast(`✅ 備份通道正常！剩餘 ${r.disk_free_human} · 背景巡邏${r.watcher_alive?'運行中':'待機'} · LINE ${r.line_configured?'已連線':'未設'}`);
  } else {
    toast('⚠️ 收件匣權限異常，請檢查 NAS 設定');
  }
}
async function triggerBackup(){
  toast('☁️ 正在掃描新照片並自動去重歸檔...');
  const r = await api('/api/backup/trigger', {method:'POST'});
  toast(`✅ 完成：新增 ${r.archived_photos} 照 / ${r.archived_videos} 影，略過 ${r.duplicates} 重複`);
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
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="theme-color" content="#faf5e8">
<link rel="icon" href="__FAVICON__">
<link rel="apple-touch-icon" href="__FAVICON__">
<title>🌿 家庭回憶相簿 · 解鎖進入</title>
<style>
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  body {
    margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 24px;
    position: relative; overflow: hidden;
    background:
      radial-gradient(640px 440px at 14% 12%, rgba(255, 236, 179, 0.78), transparent 68%),
      radial-gradient(620px 460px at 86% 18%, rgba(196, 230, 236, 0.65), transparent 68%),
      radial-gradient(660px 460px at 82% 92%, rgba(182, 217, 184, 0.70), transparent 68%),
      linear-gradient(170deg, #faf5e8 0%, #f3ead6 55%, #e8efe2 100%);
    color: #3a2e25;
    font-family: "PingFang TC", "Hiragino Sans", -apple-system, BlinkMacSystemFont, "Microsoft JhengHei UI", "Noto Sans TC", sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  .hills {
    position: fixed; inset: 0; width: 100%; height: 100%; pointer-events: none; z-index: 0;
  }
  .card {
    position: relative; z-index: 2;
    width: 100%; max-width: 380px;
    background: rgba(252, 248, 240, 0.90);
    backdrop-filter: saturate(150%) blur(22px);
    -webkit-backdrop-filter: saturate(150%) blur(22px);
    border: 2px solid rgba(255, 255, 255, 0.94);
    border-radius: 30px;
    padding: 36px 28px 30px;
    text-align: center;
    box-shadow: 0 24px 56px rgba(96, 74, 48, 0.16), 0 4px 14px rgba(96, 74, 48, 0.08);
  }
  .medallion {
    width: 82px; height: 82px; margin: 0 auto 18px; border-radius: 50%;
    background: linear-gradient(145deg, #fffdf7 0%, #f0e4cc 100%);
    border: 2px solid #ffffff;
    display: flex; align-items: center; justify-content: center;
    box-shadow: 0 10px 24px rgba(78, 135, 99, 0.22);
  }
  h1 { margin: 0 0 8px; font-size: 24px; font-weight: 800; color: #3a2e25; letter-spacing: 0.5px; }
  p { margin: 0 0 22px; color: #6e5d4f; font-size: 14px; line-height: 1.6; }
  .pw-wrap { position: relative; margin-bottom: 14px; }
  input {
    width: 100%; padding: 14px 44px 14px 16px; border-radius: 16px;
    border: 1.5px solid rgba(138, 114, 86, 0.26);
    background: #fffdf8; color: #3a2e25;
    font-size: 16px; text-align: center; font-family: inherit; outline: none;
    transition: border-color .15s, box-shadow .15s;
  }
  input:focus { border-color: #4e8763; box-shadow: 0 0 0 4px rgba(78, 135, 99, 0.18); }
  .eye {
    position: absolute; right: 10px; top: 50%; transform: translateY(-50%);
    background: none; border: none; color: #8c7a69;
    font-size: 17px; cursor: pointer; padding: 6px;
  }
  button.submit {
    width: 100%; padding: 14px; border-radius: 16px; border: none;
    background: linear-gradient(180deg, #5a966f 0%, #467d5b 100%);
    color: #fffaf0; font-size: 16px; font-weight: 700; font-family: inherit;
    cursor: pointer; box-shadow: 0 8px 20px rgba(70, 125, 91, 0.30);
    transition: transform .12s;
  }
  button.submit:active { transform: scale(0.97); }
  .err { color: #c65a52; font-size: 13.5px; margin-top: 14px; min-height: 18px; font-weight: 600; }
  .foot { margin-top: 14px; font-size: 12px; color: #8c7a69; line-height: 1.5; }
</style>
</head>
<body>
  <svg class="hills" viewBox="0 0 1440 900" preserveAspectRatio="none">
    <ellipse cx="260" cy="110" rx="180" ry="44" fill="#ffffff" opacity="0.65"/>
    <ellipse cx="1180" cy="145" rx="210" ry="50" fill="#ffffff" opacity="0.58"/>
    <path d="M0,740 Q360,650 760,720 T1440,680 L1440,900 L0,900 Z" fill="#c7ddc1" opacity="0.55"/>
    <path d="M0,810 Q480,745 960,805 T1440,770 L1440,900 L0,900 Z" fill="#a8c9a5" opacity="0.45"/>
  </svg>
  <div class="card">
    <div class="medallion">
      <svg width="50" height="50" viewBox="0 0 64 64" fill="none">
        <rect x="10" y="16" width="44" height="34" rx="10" fill="#e6f0e8" stroke="#2e6b5e" stroke-width="3.2"/>
        <path d="M12 42l12-12 9 9 8-7 11 10v2a6 6 0 0 1-6 6H18a6 6 0 0 1-6-6v-2z" fill="#5e9c74"/>
        <circle cx="24" cy="26" r="5" fill="#efa84a"/>
        <path d="M44 12c3 0 6 2 6 5-3 0-6-2-6-5z" fill="#4e8763"/>
        <path d="M51 11c2 2 2 6 0 8-2-2-2-6 0-8z" fill="#74b282"/>
      </svg>
    </div>
    <h1>家庭回憶相簿</h1>
    <p>輸入密碼打開溫暖的家庭相簿<br>登入後手機會自動記住 30 天</p>
    <form method="POST" action="/login">
      <div class="pw-wrap">
        <input id="pw" type="password" name="token" placeholder="輸入相簿密碼" autocomplete="current-password" autofocus required>
        <button type="button" class="eye" onclick="const i=document.getElementById('pw');i.type=i.type==='password'?'text':'password'">👁️</button>
      </div>
      <button class="submit" type="submit">🌿 打開家庭相簿</button>
    </form>
    <div class="err">__ERR__</div>
    <div class="foot">🔒 HTTPS 加密保護 · 家人也可直接由 LINE 一鍵進入</div>
  </div>
</body>
</html>
""".replace("__FAVICON__", FAVICON_SVG)
)
