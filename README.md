# 📸 QNAP TS-131P 資料救援相片特徵整理系統（`qnap-photo-organizer`）

專為 **QNAP TS-131P（ARMv7 / 1 GB RAM）** 與 **10,000+ 張資料救援後四散的相片／影片** 打造的極輕量整理工具。

- **純 Python 3 標準函式庫、零外部套件**（免裝 Pillow / OpenCV / pip，直接在 NAS 上跑）
- **極低記憶體、兩階段快速去重**：用 SQLite 記錄索引，先比對檔案大小，同大小才串流計算 `SHA-256`
- **純二進位標頭解析**：自動驗證完整性、讀取寬高、解析 EXIF 原始拍攝日期（支援 Little/Big-Endian）與相機型號
- **零刪檔安全設計**：預設先「純掃描預覽」不動原檔，實際整理會產生 `manifest.csv`，支援 **`--undo` 一鍵無損還原**
- **自動略過 QNAP 系統目錄**：自動跳過 `@Recycle`、`.@__thumb`、`.streams`、`@Recently-Snapshot`

---

## 📁 整理後的資料夾結構

```text
<你的資料夾>_已整理/
├── 01_相片_依年份/           # 有 EXIF 或檔名拍攝日期的正常相片（依 年/年-月 分層）
├── 01_相片_依特徵_無日期/     # 無日期的正常相片，自動依畫面特徵分類：
│   ├── 橫向高畫質相片/
│   ├── 直向高畫質相片/
│   ├── 方形高畫質相片/
│   ├── 手機截圖與長圖/
│   └── 社群壓縮與中等畫質/
├── 02_影片/                  # MP4 / MOV / AVI 等影片
├── 03_RAW原始檔/             # CR2 / NEF / ARW / DNG 等 RAW 檔
├── 91_極小縮圖_疑殘留檔/      # 資料救援最常見的 <30KB 或 <=300px 內嵌縮圖
├── 92_重複檔案/              # SHA-256 完全相同副本（優先保留原檔名較佳者）
├── 93_損毀無法開啟/          # 0-byte、檔頭錯誤或結尾截斷的損毀圖檔
└── _整理報告與還原紀錄/
    ├── summary_report.txt    # 完整中文統計報告（張數、省下空間、相機型號分布）
    └── manifest.csv          # 完整搬移清冊（支援一鍵無損還原）
```

---

## 🚀 在 QNAP TS-131P 上一鍵啟動（SSH）

SSH 連進你的 QNAP TS-131P 後，貼上以下指令：

```sh
mkdir -p /share/PhotoOrganizer
curl -fsSL https://raw.githubusercontent.com/s1r2x3-lab/qnap-photo-organizer/main/photo_organizer.py -o /share/PhotoOrganizer/photo_organizer.py
curl -fsSL https://raw.githubusercontent.com/s1r2x3-lab/qnap-photo-organizer/main/organize_photos.sh -o /share/PhotoOrganizer/organize_photos.sh
chmod +x /share/PhotoOrganizer/photo_organizer.py /share/PhotoOrganizer/organize_photos.sh
sh /share/PhotoOrganizer/organize_photos.sh
```

精靈會自動偵測 NAS 本機 `python3`（或自動借用 Container Station 裡的 Python 容器），並：
1. 先執行**純掃描預覽**（完全不動任何原檔）
2. 印出中文統計報告，讓你確認後再選擇整理模式（`move` / `hardlink` / `copy`）

---

## ⏪ 一鍵無損還原

若以 `move` 模式整理後想全部搬回原本位置：

```sh
python3 /share/PhotoOrganizer/photo_organizer.py --undo "<輸出目錄>/_整理報告與還原紀錄/manifest.csv"
```

---

## 🧪 本機測試

```bash
python3 -m unittest discover -s tests -v
```
