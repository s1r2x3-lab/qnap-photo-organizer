#!/usr/bin/env python3
"""SQLite 索引資料庫管理（專為 QNAP TS-131P 低記憶體最佳化）。"""
from __future__ import annotations

import csv
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

MEDIA_ROOT_PREFIXES = ("01_相片_依年份", "01_相片_依特徵_無日期", "02_影片", "03_RAW原始檔")
SKIP_DIRS = {"@Recycle", ".@__thumb", ".streams", "@Recently-Snapshot", "_整理報告與還原紀錄", "_待刪暫存區", "_重複略過紀錄"}

PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".heic", ".heif"}
VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".m4v", ".3gp", ".mts", ".m2ts", ".wmv", ".mpg", ".mpeg"}
RAW_EXTS = {".cr2", ".cr3", ".nef", ".arw", ".dng", ".orf", ".rw2", ".raf", ".pef", ".srw"}


def guess_media_kind(ext: str) -> str:
    e = ext.lower()
    if e in PHOTO_EXTS:
        return "photo"
    if e in VIDEO_EXTS:
        return "video"
    if e in RAW_EXTS:
        return "raw"
    return "other"


class HubDB:
    def __init__(self, db_path: Path, photo_root: Path):
        self.db_path = db_path
        self.photo_root = photo_root.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._write_lock = threading.Lock()
        self._init_schema()

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA temp_store=MEMORY;")
            self._local.conn = conn
        return conn

    def _init_schema(self) -> None:
        with self._write_lock:
            c = self._conn()
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS media (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    rel_path TEXT NOT NULL UNIQUE,
                    category TEXT NOT NULL DEFAULT '',
                    exif_year TEXT NOT NULL DEFAULT '',
                    exif_ym TEXT NOT NULL DEFAULT '',
                    camera_model TEXT NOT NULL DEFAULT '',
                    media_kind TEXT NOT NULL DEFAULT 'photo',
                    ext TEXT NOT NULL DEFAULT '',
                    size INTEGER NOT NULL DEFAULT 0,
                    width INTEGER NOT NULL DEFAULT 0,
                    height INTEGER NOT NULL DEFAULT 0,
                    sha256 TEXT NOT NULL DEFAULT '',
                    favorite INTEGER NOT NULL DEFAULT 0,
                    trashed INTEGER NOT NULL DEFAULT 0,
                    trashed_from TEXT NOT NULL DEFAULT '',
                    added_at INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_media_browse ON media (trashed, media_kind, exif_year, exif_ym);
                CREATE INDEX IF NOT EXISTS idx_media_cat ON media (trashed, category);
                CREATE INDEX IF NOT EXISTS idx_media_fav ON media (trashed, favorite);
                CREATE INDEX IF NOT EXISTS idx_media_sha ON media (sha256);

                CREATE TABLE IF NOT EXISTS backup_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_at TEXT NOT NULL,
                    source TEXT NOT NULL,
                    scanned INTEGER NOT NULL DEFAULT 0,
                    archived_photos INTEGER NOT NULL DEFAULT 0,
                    archived_videos INTEGER NOT NULL DEFAULT 0,
                    duplicates INTEGER NOT NULL DEFAULT 0,
                    errors INTEGER NOT NULL DEFAULT 0,
                    detail TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS kv (
                    k TEXT PRIMARY KEY,
                    v TEXT NOT NULL
                );
                """
            )
            c.commit()

    def get_kv(self, key: str, default: str = "") -> str:
        row = self._conn().execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
        return str(row["v"]) if row else default

    def set_kv(self, key: str, value: str) -> None:
        with self._write_lock:
            c = self._conn()
            c.execute("INSERT INTO kv (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, value))
            c.commit()

    def count_media(self) -> int:
        row = self._conn().execute("SELECT COUNT(*) AS c FROM media WHERE trashed=0").fetchone()
        return int(row["c"]) if row else 0

    def find_by_sha256(self, sha256: str) -> dict[str, Any] | None:
        if not sha256:
            return None
        row = self._conn().execute(
            "SELECT * FROM media WHERE sha256=? AND trashed=0 LIMIT 1", (sha256,)
        ).fetchone()
        return dict(row) if row else None

    def get_media(self, media_id: int) -> dict[str, Any] | None:
        row = self._conn().execute("SELECT * FROM media WHERE id=?", (media_id,)).fetchone()
        return dict(row) if row else None

    def upsert_media(self, item: dict[str, Any]) -> int:
        with self._write_lock:
            c = self._conn()
            c.execute(
                """
                INSERT INTO media (
                    rel_path, category, exif_year, exif_ym, camera_model,
                    media_kind, ext, size, width, height, sha256,
                    favorite, trashed, trashed_from, added_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, '', ?)
                ON CONFLICT(rel_path) DO UPDATE SET
                    category=excluded.category,
                    exif_year=excluded.exif_year,
                    exif_ym=excluded.exif_ym,
                    camera_model=excluded.camera_model,
                    media_kind=excluded.media_kind,
                    ext=excluded.ext,
                    size=excluded.size,
                    width=excluded.width,
                    height=excluded.height,
                    sha256=CASE WHEN excluded.sha256 != '' THEN excluded.sha256 ELSE media.sha256 END,
                    trashed=0
                """,
                (
                    item["rel_path"],
                    item.get("category", ""),
                    item.get("exif_year", ""),
                    item.get("exif_ym", ""),
                    item.get("camera_model", ""),
                    item.get("media_kind", "photo"),
                    item.get("ext", ""),
                    int(item.get("size", 0)),
                    int(item.get("width", 0)),
                    int(item.get("height", 0)),
                    item.get("sha256", ""),
                    int(item.get("added_at", time.time())),
                ),
            )
            c.commit()
            row = c.execute("SELECT id FROM media WHERE rel_path=?", (item["rel_path"],)).fetchone()
            return int(row["id"])

    def toggle_favorite(self, media_id: int, force: int | None = None) -> int | None:
        with self._write_lock:
            c = self._conn()
            row = c.execute("SELECT favorite FROM media WHERE id=?", (media_id,)).fetchone()
            if not row:
                return None
            new_val = (1 - int(row["favorite"])) if force is None else (1 if force else 0)
            c.execute("UPDATE media SET favorite=? WHERE id=?", (new_val, media_id))
            c.commit()
            return new_val

    def mark_trashed(self, media_id: int, new_rel_path: str, old_rel_path: str) -> None:
        with self._write_lock:
            c = self._conn()
            c.execute(
                "UPDATE media SET trashed=1, trashed_from=?, rel_path=? WHERE id=?",
                (old_rel_path, new_rel_path, media_id),
            )
            c.commit()

    def mark_restored(self, media_id: int, restored_rel_path: str) -> None:
        with self._write_lock:
            c = self._conn()
            c.execute(
                "UPDATE media SET trashed=0, trashed_from='', rel_path=? WHERE id=?",
                (restored_rel_path, media_id),
            )
            c.commit()

    def get_summary_stats(self) -> dict[str, Any]:
        c = self._conn()
        row = c.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN media_kind='photo' THEN 1 ELSE 0 END) AS photos,
                SUM(CASE WHEN media_kind='video' THEN 1 ELSE 0 END) AS videos,
                SUM(CASE WHEN favorite=1 THEN 1 ELSE 0 END) AS favorites,
                COALESCE(SUM(size), 0) AS total_bytes
            FROM media WHERE trashed=0
            """
        ).fetchone()
        trashed_row = c.execute("SELECT COUNT(*) AS c, COALESCE(SUM(size),0) AS s FROM media WHERE trashed=1").fetchone()
        years = [
            {"year": r["exif_year"], "count": r["c"]}
            for r in c.execute(
                "SELECT exif_year, COUNT(*) AS c FROM media WHERE trashed=0 AND exif_year != '' GROUP BY exif_year ORDER BY exif_year DESC"
            ).fetchall()
        ]
        feature_cats = [
            {"category": r["category"], "count": r["c"]}
            for r in c.execute(
                "SELECT category, COUNT(*) AS c FROM media WHERE trashed=0 AND category LIKE '01_相片_依特徵_無日期/%' GROUP BY category ORDER BY c DESC"
            ).fetchall()
        ]
        return {
            "total": int(row["total"] or 0),
            "photos": int(row["photos"] or 0),
            "videos": int(row["videos"] or 0),
            "favorites": int(row["favorites"] or 0),
            "total_bytes": int(row["total_bytes"] or 0),
            "trashed": int(trashed_row["c"] or 0),
            "trashed_bytes": int(trashed_row["s"] or 0),
            "years": years,
            "feature_categories": feature_cats,
        }

    def get_months_for_year(self, year: str) -> list[dict[str, Any]]:
        rows = self._conn().execute(
            "SELECT exif_ym, COUNT(*) AS c FROM media WHERE trashed=0 AND exif_year=? AND exif_ym != '' GROUP BY exif_ym ORDER BY exif_ym DESC",
            (year,),
        ).fetchall()
        return [{"ym": r["exif_ym"], "count": r["c"]} for r in rows]

    def query_media(
        self,
        *,
        mode: str = "random",
        year: str = "",
        ym: str = "",
        category: str = "",
        media_kind: str = "",
        limit: int = 30,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        c = self._conn()
        limit = max(1, min(limit, 100))
        offset = max(0, offset)

        if mode == "trashed":
            total = int(c.execute("SELECT COUNT(*) FROM media WHERE trashed=1").fetchone()[0])
            rows = c.execute(
                "SELECT * FROM media WHERE trashed=1 ORDER BY id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
            return [dict(r) for r in rows], total

        where = ["trashed=0"]
        params: list[Any] = []
        if mode == "favorites":
            where.append("favorite=1")
        elif mode == "videos":
            where.append("media_kind='video'")
        elif mode == "recent":
            pass

        if media_kind in ("photo", "video", "raw"):
            where.append("media_kind=?")
            params.append(media_kind)
        if ym:
            where.append("exif_ym=?")
            params.append(ym)
        elif year:
            where.append("exif_year=?")
            params.append(year)
        if category:
            where.append("category=?")
            params.append(category)

        where_sql = " AND ".join(where)
        total = int(c.execute(f"SELECT COUNT(*) FROM media WHERE {where_sql}", params).fetchone()[0])

        if mode == "random":
            # Fast random sampling without full-table sort on 114k rows
            if total == 0:
                return [], 0
            # Pick random IDs within range when unfiltered, else ORDER BY RANDOM() on smaller filtered set
            if len(where) == 1 and not media_kind:
                rows = c.execute(
                    """
                    SELECT * FROM media
                    WHERE trashed=0 AND media_kind='photo'
                    AND id IN (
                        SELECT id FROM media WHERE trashed=0 AND media_kind='photo'
                        ORDER BY RANDOM() LIMIT ?
                    )
                    """,
                    (limit,),
                ).fetchall()
            else:
                rows = c.execute(
                    f"SELECT * FROM media WHERE {where_sql} ORDER BY RANDOM() LIMIT ?",
                    (*params, limit),
                ).fetchall()
            return [dict(r) for r in rows], total

        order = "added_at DESC, id DESC" if mode == "recent" else "exif_ym DESC, id DESC"
        rows = c.execute(
            f"SELECT * FROM media WHERE {where_sql} ORDER BY {order} LIMIT ? OFFSET ?",
            (*params, limit, offset),
        ).fetchall()
        return [dict(r) for r in rows], total

    def pick_random_photos(self, count: int = 1, year: str = "", ym: str = "") -> list[dict[str, Any]]:
        c = self._conn()
        where = ["trashed=0", "media_kind='photo'", "ext IN ('.jpg','.jpeg','.png')"]
        params: list[Any] = []
        if ym:
            where.append("exif_ym=?")
            params.append(ym)
        elif year:
            where.append("exif_year=?")
            params.append(year)
        where_sql = " AND ".join(where)
        rows = c.execute(
            f"SELECT * FROM media WHERE {where_sql} ORDER BY RANDOM() LIMIT ?",
            (*params, count),
        ).fetchall()
        return [dict(r) for r in rows]

    def log_backup_run(
        self,
        source: str,
        scanned: int,
        archived_photos: int,
        archived_videos: int,
        duplicates: int,
        errors: int,
        detail: str = "",
    ) -> None:
        from datetime import datetime
        with self._write_lock:
            c = self._conn()
            c.execute(
                """
                INSERT INTO backup_runs (run_at, source, scanned, archived_photos, archived_videos, duplicates, errors, detail)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    source,
                    scanned,
                    archived_photos,
                    archived_videos,
                    duplicates,
                    errors,
                    detail[:1000],
                ),
            )
            c.commit()

    def recent_backup_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self._conn().execute(
            "SELECT * FROM backup_runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]

    def bootstrap_from_manifest(self) -> dict[str, int]:
        """從 _整理報告與還原紀錄/manifest.csv 高速匯入現有 11.4 萬檔索引（約 5 秒完成）。"""
        manifest_path = self.photo_root / "_整理報告與還原紀錄" / "manifest.csv"
        imported = 0
        skipped = 0
        now_ts = int(time.time())
        root_str = str(self.photo_root)

        if manifest_path.is_file():
            batch: list[tuple[Any, ...]] = []
            with manifest_path.open("r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    cat = row.get("category", "")
                    if not cat.startswith(MEDIA_ROOT_PREFIXES):
                        skipped += 1
                        continue
                    dest = row.get("dest_path", "")
                    if not dest:
                        continue
                    # Compute relative path under photo_root
                    if dest.startswith(root_str + "/"):
                        rel = dest[len(root_str) + 1 :]
                    else:
                        try:
                            rel = str(Path(dest).relative_to(self.photo_root))
                        except ValueError:
                            continue
                    ext = os.path.splitext(rel)[1].lower()
                    ym = row.get("exif_ym", "") or ""
                    yr = ym[:4] if len(ym) >= 4 and ym[:4].isdigit() else ""
                    if not yr and cat.startswith("02_影片/"):
                        part = cat.split("/", 1)[1]
                        if len(part) == 4 and part.isdigit():
                            yr = part
                    mk = guess_media_kind(ext)
                    batch.append(
                        (
                            rel,
                            cat,
                            yr,
                            ym,
                            row.get("camera_model", "") or "",
                            mk,
                            ext,
                            int(row.get("size_bytes") or 0),
                            int(row.get("width") or 0),
                            int(row.get("height") or 0),
                            row.get("sha256", "") or "",
                            now_ts,
                        )
                    )
                    if len(batch) >= 2000:
                        self._bulk_insert(batch)
                        imported += len(batch)
                        batch.clear()
            if batch:
                self._bulk_insert(batch)
                imported += len(batch)
                batch.clear()
        return {"imported": imported, "skipped": skipped}

    def _bulk_insert(self, batch: list[tuple[Any, ...]]) -> None:
        with self._write_lock:
            c = self._conn()
            c.executemany(
                """
                INSERT OR IGNORE INTO media (
                    rel_path, category, exif_year, exif_ym, camera_model,
                    media_kind, ext, size, width, height, sha256,
                    favorite, trashed, trashed_from, added_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, '', ?)
                """,
                batch,
            )
            c.commit()
