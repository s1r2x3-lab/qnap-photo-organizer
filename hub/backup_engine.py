#!/usr/bin/env python3
"""自動備份與智慧歸檔引擎：監控 Mobile_Inbox、手機自動同步與 LINE 上傳，自動去重、依年月歸檔並寫入 manifest.csv。"""
from __future__ import annotations

import csv
import os
import re
import shutil
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable


def sanitize_trip_folder_name(name: str) -> str:
    """清理出遊行程名稱成為跨平台安全資料夾名稱（保留中文、英文、數字、底線與連字號）。"""
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", (name or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._")
    return cleaned[:40]

# 優先載入專案根目錄（或環境變數指定目錄）的 photo_organizer.py
_CANDIDATE_DIRS = [
    os.environ.get("ORGANIZER_DIR", ""),
    str(Path(__file__).resolve().parent.parent),
    "/share/CACHEDEV1_DATA/PhotoOrganizer",
]
for _d in _CANDIDATE_DIRS:
    if _d and (Path(_d) / "photo_organizer.py").is_file():
        if _d not in sys.path:
            sys.path.insert(0, _d)
        break

import photo_organizer as po  # type: ignore
from db import HubDB, SKIP_DIRS


class BackupEngine:
    def __init__(
        self,
        db: HubDB,
        photo_root: Path,
        inbox_dir: Path,
        interval_seconds: int = 600,
        on_notify: Callable[[dict[str, Any]], None] | None = None,
    ):
        self.db = db
        self.photo_root = photo_root.resolve()
        self.inbox_dir = inbox_dir.resolve()
        self.dup_dir = self.photo_root / "_重複略過紀錄"
        self.manifest_path = self.photo_root / "_整理報告與還原紀錄" / "manifest.csv"
        self.interval_seconds = max(60, interval_seconds)
        self.on_notify = on_notify
        self._scan_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self.inbox_dir.mkdir(parents=True, exist_ok=True)
        self.dup_dir.mkdir(parents=True, exist_ok=True)

    def start_background(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="inbox-auto-backup", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        if self._stop_event.wait(30):
            return
        while not self._stop_event.is_set():
            try:
                res = self.scan_inbox(min_age_seconds=30, source="auto_inbox")
                if res["archived_photos"] + res["archived_videos"] > 0 and self.on_notify:
                    self.on_notify(res)
            except Exception as exc:
                print(f"[BackupEngine] auto scan error: {exc}", flush=True)
            self._stop_event.wait(self.interval_seconds)

    def count_inbox_pending(self) -> int:
        cnt = 0
        if not self.inbox_dir.exists():
            return 0
        for root, dirs, files in os.walk(self.inbox_dir):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for fn in files:
                if not fn.startswith("."):
                    cnt += 1
        return cnt

    def ingest_file(
        self,
        src_path: Path,
        source_label: str = "inbox",
        *,
        trip_name: str = "",
        trip_date: str = "",
        source_group_id: str = "",
    ) -> dict[str, Any]:
        """將單一相片／影片去重、依 EXIF/日期（與選填當日出遊行程名稱）分類並原子搬移歸檔至相簿。"""
        info = po.inspect_media_file(src_path)
        if info is None:
            return {"status": "ignored", "reason": "非支援的媒體格式", "src": str(src_path)}

        if info.is_corrupted:
            return {"status": "corrupted", "reason": info.corrupt_reason, "src": str(src_path)}

        sha = po.compute_sha256(src_path)
        existing = self.db.find_by_sha256(sha)
        if existing:
            self.dup_dir.mkdir(parents=True, exist_ok=True)
            dup_dest = po._unique_dest_path(self.dup_dir, src_path.name)
            shutil.move(str(src_path), str(dup_dest))
            return {
                "status": "duplicate",
                "existing_rel": existing["rel_path"],
                "dup_dest": str(dup_dest),
                "media_kind": info.media_kind,
                "size": info.size,
                "sha256": sha,
            }

        now = datetime.now()
        clean_trip = sanitize_trip_folder_name(trip_name)
        effective_date = trip_date if (trip_date and re.fullmatch(r"\d{4}-\d{2}-\d{2}", trip_date)) else now.strftime("%Y-%m-%d")

        # 若指定了出遊行程或來自 LINE／手機同步且無 EXIF，補齊日期以便歸入當日行程資料夾
        if clean_trip:
            info.exif_year = effective_date[:4]
            info.exif_ym = effective_date[:7]
        elif not info.exif_year and source_label in ("line", "line_group", "web_upload", "phone_autosync"):
            info.exif_year = effective_date[:4]
            info.exif_ym = effective_date[:7]

        trip_label = f"{effective_date} {clean_trip}" if clean_trip else ""
        if clean_trip:
            folder_seg = f"{effective_date}_{clean_trip}"
            if info.media_kind == "video":
                cat_rel = f"02_影片/{effective_date[:4]}/{folder_seg}"
                reason = f"LINE群組出遊影片({trip_label})"
            elif info.media_kind == "raw":
                cat_rel = f"03_RAW原始檔/{effective_date[:4]}/{folder_seg}"
                reason = f"LINE群組出遊RAW({trip_label})"
            else:
                cat_rel = f"01_相片_依年份/{effective_date[:4]}/{effective_date[:7]}/{folder_seg}"
                reason = f"LINE群組出遊相片({trip_label})"
        else:
            cat_rel, reason = po.classify_photo_feature_folder(info)

        target_dir = self.photo_root / cat_rel
        target_dir.mkdir(parents=True, exist_ok=True)
        final_dest = po._unique_dest_path(target_dir, src_path.name)
        shutil.move(str(src_path), str(final_dest))

        rel_path = str(final_dest.relative_to(self.photo_root)).replace("\\", "/")
        media_id = self.db.upsert_media(
            {
                "rel_path": rel_path,
                "category": cat_rel,
                "exif_year": info.exif_year,
                "exif_ym": info.exif_ym,
                "camera_model": info.camera_model,
                "media_kind": info.media_kind,
                "ext": info.ext,
                "size": info.size,
                "width": info.width,
                "height": info.height,
                "sha256": sha,
                "added_at": int(time.time()),
                "trip_name": trip_label,
                "source_group_id": source_group_id,
                "taken_date": effective_date,
            }
        )
        self._append_manifest(source_label, str(src_path), str(final_dest), cat_rel, reason, info, sha)

        return {
            "status": "archived",
            "id": media_id,
            "rel_path": rel_path,
            "category": cat_rel,
            "media_kind": info.media_kind,
            "exif_ym": info.exif_ym,
            "camera_model": info.camera_model,
            "trip_name": trip_label,
            "taken_date": effective_date,
            "size": info.size,
            "sha256": sha,
        }

    def move_group_day_to_trip(self, group_id: str, trip_date: str, trip_name: str) -> dict[str, Any]:
        """事後補命名出遊行程：將該群組當日已上傳的所有照片／影片自動搬移歸納至新的「YYYY-MM-DD_行程名稱」資料夾！"""
        clean_trip = sanitize_trip_folder_name(trip_name)
        if not clean_trip or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", trip_date):
            return {"moved": 0, "trip_label": ""}
        trip_label = f"{trip_date} {clean_trip}"
        folder_seg = f"{trip_date}_{clean_trip}"
        items = self.db.get_group_day_media(group_id, trip_date)
        moved = 0
        old_dirs: set[Path] = set()
        for it in items:
            if it.get("trip_name") == trip_label:
                continue
            src = (self.photo_root / it["rel_path"]).resolve()
            if not src.is_file():
                continue
            mk = it.get("media_kind", "photo")
            if mk == "video":
                new_cat = f"02_影片/{trip_date[:4]}/{folder_seg}"
            elif mk == "raw":
                new_cat = f"03_RAW原始檔/{trip_date[:4]}/{folder_seg}"
            else:
                new_cat = f"01_相片_依年份/{trip_date[:4]}/{trip_date[:7]}/{folder_seg}"
            dst_dir = self.photo_root / new_cat
            dst_dir.mkdir(parents=True, exist_ok=True)
            dst = po._unique_dest_path(dst_dir, src.name)
            old_dirs.add(src.parent)
            shutil.move(str(src), str(dst))
            new_rel = str(dst.relative_to(self.photo_root)).replace("\\", "/")
            self.db.update_media_trip_location(int(it["id"]), new_rel, new_cat, trip_label)
            moved += 1
        # 清理搬空後的舊暫時行程目錄（若為空）
        for od in old_dirs:
            try:
                if od != self.photo_root and od.exists() and not any(od.iterdir()):
                    od.rmdir()
            except OSError:
                pass
        return {"moved": moved, "trip_label": trip_label, "folder_seg": folder_seg}

    def _append_manifest(
        self,
        action_prefix: str,
        src_str: str,
        dest_str: str,
        cat_rel: str,
        reason: str,
        info: Any,
        sha: str,
    ) -> None:
        try:
            self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
            exists = self.manifest_path.exists()
            with self.manifest_path.open("a", newline="", encoding="utf-8-sig") as mf:
                writer = csv.writer(mf)
                if not exists:
                    writer.writerow(
                        [
                            "action", "src_path", "dest_path", "category", "reason",
                            "size_bytes", "width", "height", "exif_ym", "camera_model", "sha256",
                        ]
                    )
                writer.writerow(
                    [
                        f"backup:{action_prefix}",
                        src_str,
                        dest_str,
                        cat_rel,
                        reason,
                        info.size,
                        info.width,
                        info.height,
                        info.exif_ym,
                        info.camera_model,
                        sha,
                    ]
                )
        except Exception as exc:
            print(f"[BackupEngine] manifest append warn: {exc}", flush=True)

    def scan_inbox(self, min_age_seconds: int = 30, source: str = "manual_inbox") -> dict[str, Any]:
        """掃描 Mobile_Inbox 並批次去重歸檔所有已上傳完成的媒體檔案。"""
        with self._scan_lock:
            now = time.time()
            scanned = 0
            archived_photos = 0
            archived_videos = 0
            duplicates = 0
            errors = 0
            archived_ids: list[int] = []
            sample_paths: list[str] = []

            if self.inbox_dir.exists():
                for root, dirs, files in os.walk(self.inbox_dir):
                    dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
                    for fn in files:
                        if fn.startswith("."):
                            continue
                        p = Path(root) / fn
                        try:
                            st = p.stat()
                        except OSError:
                            continue
                        if now - st.st_mtime < min_age_seconds:
                            continue
                        scanned += 1
                        try:
                            res = self.ingest_file(p, source_label=source)
                            if res["status"] == "archived":
                                if res["media_kind"] == "video":
                                    archived_videos += 1
                                else:
                                    archived_photos += 1
                                archived_ids.append(int(res["id"]))
                                if len(sample_paths) < 5:
                                    sample_paths.append(res["rel_path"])
                            elif res["status"] == "duplicate":
                                duplicates += 1
                        except Exception as exc:
                            errors += 1
                            print(f"[BackupEngine] error processing {p}: {exc}", flush=True)

                for root, dirs, files in os.walk(self.inbox_dir, topdown=False):
                    rp = Path(root)
                    if rp == self.inbox_dir:
                        continue
                    if any(part in SKIP_DIRS for part in rp.relative_to(self.inbox_dir).parts):
                        continue
                    try:
                        rp.rmdir()
                    except OSError:
                        pass

            result = {
                "source": source,
                "scanned": scanned,
                "archived_photos": archived_photos,
                "archived_videos": archived_videos,
                "duplicates": duplicates,
                "errors": errors,
                "archived_ids": archived_ids[:10],
                "sample_paths": sample_paths,
            }
            if scanned > 0 or source != "auto_inbox":
                detail = "; ".join(sample_paths)
                self.db.log_backup_run(
                    source=source,
                    scanned=scanned,
                    archived_photos=archived_photos,
                    archived_videos=archived_videos,
                    duplicates=duplicates,
                    errors=errors,
                    detail=detail,
                )
            return result
