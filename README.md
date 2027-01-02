# 📸 QNAP TS-131P 資料救援相片整理、手機 Review 與 LINE 自動備份系統（`qnap-photo-organizer`）

專為 **QNAP TS-131P（ARMv7 / 1 GB RAM）** 打造的極輕量相片整理與全自動手機備份整合專案——**100% 純 Python 3.12 標準函式庫、零外部套件、免裝 Pillow / OpenCV / pip**。

本專案包含兩大模組：
1. **離線相片資料救援整理系統（`photo_organizer.py`）**：實戰通過 **929,879 檔（1.25 TB）零錯誤** 整理與去重，支援 `--undo` 一鍵無損還原。
2. **手機相簿 Review ＋ 自動備份 ＋ LINE Bot 整合中心（`hub/`）**：記憶體僅約 **25–48 MB**，支援手機網頁相簿、HTTP Range 影片串流、iPhone 原生「捷徑」免裝 App 自動備份、`Qfile Pro` 背景收件匣、LINE 抽看回憶／收藏／待刪／傳圖備份，以及 **Tailscale Funnel 永久免費 HTTPS 短網址**。

---

## 📁 專案目錄結構

```text
qnap-photo-organizer/
├── photo_organizer.py          # 核心資料救援相片／影片去重分類引擎（純標準函式庫）
├── organize_photos.sh          # QNAP 一鍵互動式掃描預覽與整理精靈
├── hub/                        # 手機相簿 Review + 自動備份 + LINE Bot 服務（Port 8095）
│   ├── auth.py                 # 帳密分離、PBKDF2-SHA256 密碼雜湊、簽章 Session Cookie 與防暴力破解
│   ├── web_ui.py               # Apple Photos / iOS 18 深色玻璃風格網頁相簿 PWA（雙擊縮放、幻燈片、動態浮動 Dock）
│   ├── server.py               # 輕量 HTTP 伺服器、EXIF 縮圖、Range 影片串流、角色權限 API 與自動同步端點
│   ├── db.py                   # SQLite WAL 高速相簿索引（11 萬+ 檔毫秒級查詢）
│   ├── backup_engine.py        # Mobile_Inbox / 手機同步 / LINE 傳圖 SHA-256 自動去重歸檔引擎
│   ├── line_bot.py             # LINE Messaging API Apple iOS 風格互動（5 張滑動回憶輪播、時間軸年份卡、空間儀表板）
│   ├── setup_rich_menu.py      # 一鍵部署 iPhone 風格 2500×1686 LINE 底部固定圖文選單（Rich Menu）
│   ├── assets/                 # iOS Bento 深色玻璃風 Rich Menu 設計稿與高清圖檔
│   ├── .env.example            # 環境變數範本（實際 .env 僅留存於 NAS，絕不進 Git）
│   ├── start_hub.sh            # NAS 容器啟動腳本（--restart unless-stopped）
│   ├── start_tailscale.sh      # NAS Tailscale Userspace 永久免費 HTTPS 短網址腳本
│   ├── start_tunnel.sh         # 選配 Cloudflare Tunnel HTTPS 腳本
│   ├── deploy_from_pc.ps1      # 跨電腦一鍵部署至 NAS（Windows PowerShell）
│   └── deploy_from_pc.sh       # 跨電腦一鍵部署至 NAS（macOS / Linux）
├── tests/
│   ├── test_photo_organizer.py # 相片整理引擎單元測試
│   └── test_hub.py             # Hub 索引、自動備份去重、HMAC 簽章、LINE Webhook 測試
└── .github/workflows/ci.yml    # GitHub Actions 自動語法檢查與單元測試
```

---

## 第一部分：資料救援相片整理系統

### 整理後的資料夾結構

```text
<輸出資料夾>/
├── 01_相片_依年份/           # 有 EXIF 或檔名拍攝日期的正常相片（依 年/年-月 分層）
├── 01_相片_依特徵_無日期/     # 無日期的正常相片，自動依畫面特徵分類：
│   ├── 橫向高畫質相片/
│   ├── 直向高畫質相片/
│   ├── 方形高畫質相片/
│   ├── 手機截圖與長圖/
│   └── 社群壓縮與中等畫質/
├── 02_影片/                  # MP4 / MOV / AVI 等影片
├── 03_RAW原始檔/             # CR2 / NEF / ARW / DNG 等 RAW 檔
├── 91_極小縮圖_疑殘留檔/      # 資料救援常見的 <30KB 或 <=300px 內嵌縮圖
├── 92_重複檔案/              # SHA-256 完全相同副本（優先保留原檔名較佳者）
├── 93_損毀無法開啟/          # 0-byte、檔頭錯誤或結尾截斷的損毀圖檔
└── _整理報告與還原紀錄/
    ├── summary_report.txt    # 完整中文統計報告
    └── manifest.csv          # 完整搬移清冊（支援 --undo 一鍵無損還原）
```

### 在 QNAP TS-131P 上啟動整理（SSH）

```sh
mkdir -p /share/PhotoOrganizer
curl -fsSL https://raw.githubusercontent.com/s1r2x3-lab/qnap-photo-organizer/main/photo_organizer.py -o /share/PhotoOrganizer/photo_organizer.py
curl -fsSL https://raw.githubusercontent.com/s1r2x3-lab/qnap-photo-organizer/main/organize_photos.sh -o /share/PhotoOrganizer/organize_photos.sh
chmod +x /share/PhotoOrganizer/photo_organizer.py /share/PhotoOrganizer/organize_photos.sh
sh /share/PhotoOrganizer/organize_photos.sh
```

> ⚠️ **QNAP 磁碟提醒**：`/share` 根目錄為 16 MB tmpfs，輸出目錄務必設在 `/share/CACHEDEV1_DATA/...`（例如 `/share/Multimedia/Public_已整理`）以確保同磁碟原子搬移且不爆空間。

### 一鍵無損還原

```sh
python3 /share/PhotoOrganizer/photo_organizer.py --undo "<輸出目錄>/_整理報告與還原紀錄/manifest.csv"
```

---

## 第二部分：手機相簿 Review ＋ 自動備份 ＋ LINE Bot（`hub/`）

### 主要功能
- **📱 手機專屬 Web Review（Port 8095）**：支援隨機回憶、**📆 那年今日（歷年同月回憶）**、依年份／月份、無日期分類、影片（HTTP `206` Range 拖拉串流）、❤️ 收藏、🗑️ 安全待刪暫存區（支援單張還原、批次還原與**雙重確認一鍵清空**）。
- **👆 流暢手機互動與效率管理**：燈箱支援**手指左右滑動切圖／下滑關閉**與鍵盤快捷鍵、`🔍 關鍵字即時搜尋`（檔名、相機型號、年月）、`☑️ 批次多選`（批次收藏／取消收藏／移至待刪／還原／永久刪除）。
- **🔐 帳密分離與安全防護**：將「網頁登入密碼（`WEB_PASSWORD`）」與「iPhone 自動備份 API Token（`ACCESS_TOKEN`）」完全分離；支援於網頁內直接修改自訂密碼（PBKDF2-SHA256 加密儲存於 `data/auth.json` 並自動登出其他舊裝置，且**不影響 iPhone 自動備份**）、簽章 `HttpOnly` Session Cookie、一鍵登出與登入防暴力破解鎖定。
- **🔄 三軌全自動備份（皆自動 SHA-256 去重＋依年月歸檔）**：
  1. **iPhone 原生「捷徑」自動化（免裝 App）**：定時／充電時 POST 原檔至 `/api/auto-sync?token=...`（自動從檔頭辨識 HEIC/JPG/MOV/MP4），結束呼叫 `/api/auto-sync/finish` 觸發 LINE 結報推播。
  2. **Qfile Pro 背景收件匣**：自動上傳至 `/share/Multimedia/Mobile_Inbox`，NAS 背景排程每 10 分鐘自動歸檔並推播 LINE 通知。
  3. **LINE 聊天室隨手傳圖／影片**：傳給 LINE Bot 立即下載並去重歸檔。
- **💬 LINE Messaging API Apple iOS 級互動介面（`/line/webhook` ＋ 2500×1686 Rich Menu）**：
  - **固定底部 iPhone 控制面板（Rich Menu）**：6 格 iOS 深色玻璃 Bento 卡片（`隨機回憶`、`那年今日`、`時間軸年份`、`我的收藏`、`備份與狀態`、`開啟相簿 App`），免打字一鍵操作。
  - **5 張橫向滑動回憶輪播（Flex Carousel）**：像 iPhone 相簿一樣左右滑動看圖、一鍵 `❤️ 收藏`／`🗑️ 待刪`（附誤按復原卡）、點擊相片直開原檔，以及直接輸入相機／關鍵字搜尋。
  - **視覺化時間軸與空間儀表板**：3 欄快速選年按鈕、仿 iPhone 儲存空間進度條、傳圖備份即時預覽通知卡。
  - **👨‍👩‍👧‍👦 家人授權審核與角色分級**：新家人加入官方帳號後自動進入「待審核」並即時推送附頭像的 iOS 審核卡給管理員；支援一鍵核准為「瀏覽＋備份（不可刪檔）」或「完整權限」，停用後立即中斷其 LINE 與網頁相簿存取（限時簽章 Magic Link，絕不外洩 API Token）。
- **🔒 永久免費短網址（Tailscale Funnel）**：`hub/start_tailscale.sh` 採 Userspace 模式（免 `/dev/net/tun`、免改路由器 Port），自動配發 Let's Encrypt HTTPS 憑證。

---

## 🤝 多電腦 GitHub 協作與一鍵部署流程

任何一台已設定 NAS 免密碼 SSH 金鑰的電腦，皆可直接拉取專案共同開發並一鍵更新 NAS（**`.env` 憑證與資料庫僅保存在 NAS，絕不會被覆蓋或上傳至 GitHub**）：

```bash
# 1. 在另一台電腦下載（或更新）專案
git clone https://github.com/s1r2x3-lab/qnap-photo-organizer.git
cd qnap-photo-organizer
git pull origin main

# 2. 執行本機單元測試
python3 -m unittest discover -s tests -v
```

### 一鍵同步最新程式碼到 QNAP NAS 並平滑重啟

- **Windows（PowerShell）**：
  ```powershell
  .\hub\deploy_from_pc.ps1 -NasHost <你的NAS內網IP> -NasUser admin
  ```
- **macOS / Linux**：
  ```sh
  sh hub/deploy_from_pc.sh admin@<你的NAS內網IP>
  ```

首次部署至全新 NAS 時，請先在 NAS 建立 `/share/CACHEDEV1_DATA/Container/nas-photo-line-hub/.env`（參考 `hub/.env.example` 並設定 `chmod 600`），再執行 `sh start_hub.sh` 與 `sh start_tailscale.sh`。
