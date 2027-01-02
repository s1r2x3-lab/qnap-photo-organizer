#!/usr/bin/env python3
"""自動備份與智慧歸檔引擎：監控 Mobile_Inbox、手機自動同步與 LINE 上傳，自動去重、依年月歸檔並寫入 manifest.csv。"""
from __future__ import annotations

import csv
import os
import shutil
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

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

    def ingest_file(self, src_path: Path, source_label: str = "inbox") -> dict[str, Any]:
        """將單一相片／影片去重、依 EXIF/日期分類並原子搬移歸檔至相簿。"""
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

        # 若無 EXIF 日期且來自 LINE／手機自動同步／網頁上傳，依當下年月補齊以便歸檔
        if not info.exif_year and source_label in ("line", "web_upload", "phone_autosync"):
            now = datetime.now()
            info.exif_year = now.strftime("%Y")
            info.exif_ym = now.strftime("%Y-%m")

        cat_rel, reason = po.classify_photo_feature_folder(info)
        target_dir = self.photo_root / cat_rel
        target_dir.mkdir(parents=True, exist_ok=True)
        final_dest = po._unique_dest_path(target_dir, src_path.name)
        shutil.move(str(src_path), str(final_dest))

        rel_path = str(final_dest.relative_to(self.photo_root))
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
            "size": info.size,
            "sha256": sha,
        }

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
