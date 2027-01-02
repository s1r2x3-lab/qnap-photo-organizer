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
SKIP_DIRS = {"@Recycle", ".@__thumb", ".streams", "@Recently-Snapshot", "_整理報告與還原紀錄", "_待刪暫存區", "_重複略過紀錄", "group_pending"}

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

    def close(self) -> None:
        """關閉目前執行緒的 SQLite 連線（方便跨平台測試清理與優雅關閉）。"""
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            try:
                conn.close()
            finally:
                self._local.conn = None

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

                CREATE TABLE IF NOT EXISTS line_users (
                    user_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL DEFAULT '',
                    picture_url TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    role TEXT NOT NULL DEFAULT 'viewer',
                    requested_at INTEGER NOT NULL DEFAULT 0,
                    approved_at INTEGER NOT NULL DEFAULT 0,
                    approved_by TEXT NOT NULL DEFAULT '',
                    last_seen_at INTEGER NOT NULL DEFAULT 0,
                    last_notified_at INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_line_users_status ON line_users (status, requested_at DESC);

                CREATE TABLE IF NOT EXISTS line_groups (
                    group_id TEXT PRIMARY KEY,
                    group_name TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    approved_by TEXT NOT NULL DEFAULT '',
                    created_at INTEGER NOT NULL DEFAULT 0,
                    active_trip_name TEXT NOT NULL DEFAULT '',
                    active_trip_date TEXT NOT NULL DEFAULT '',
                    active_trip_updated_at INTEGER NOT NULL DEFAULT 0,
                    awaiting_album_until INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS pending_group_media (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_id TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    media_kind TEXT NOT NULL DEFAULT 'photo',
                    size INTEGER NOT NULL DEFAULT 0,
                    created_at INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_pending_grp ON pending_group_media (group_id, id);
                """
            )
            # 安全平滑升級舊版 media / line_groups 表（O(1) 新增欄位）
            existing_cols = {str(r["name"]) for r in c.execute("PRAGMA table_info(media)").fetchall()}
            for col_name, col_def in (
                ("trip_name", "TEXT NOT NULL DEFAULT ''"),
                ("source_group_id", "TEXT NOT NULL DEFAULT ''"),
                ("taken_date", "TEXT NOT NULL DEFAULT ''"),
            ):
                if col_name not in existing_cols:
                    c.execute(f"ALTER TABLE media ADD COLUMN {col_name} {col_def}")
            grp_cols = {str(r["name"]) for r in c.execute("PRAGMA table_info(line_groups)").fetchall()}
            if "awaiting_album_until" not in grp_cols:
                c.execute("ALTER TABLE line_groups ADD COLUMN awaiting_album_until INTEGER NOT NULL DEFAULT 0")
            c.execute("CREATE INDEX IF NOT EXISTS idx_media_trip ON media (trashed, trip_name)")
            c.commit()

    def get_kv(self, key: str, default: str = "") -> str:
        row = self._conn().execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
        return str(row["v"]) if row else default

    def set_kv(self, key: str, value: str) -> None:
        with self._write_lock:
            c = self._conn()
            c.execute("INSERT INTO kv (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, value))
            c.commit()

    # --- LINE 家人成員與授權管理 ---

    def ensure_line_admins(self, admin_ids: set[str]) -> None:
        now = int(time.time())
        clean = [u.strip() for u in admin_ids if u and u.strip()]
        if not clean:
            return
        with self._write_lock:
            c = self._conn()
            for uid in clean:
                c.execute(
                    """
                    INSERT INTO line_users (user_id, display_name, status, role, requested_at, approved_at, approved_by, last_seen_at)
                    VALUES (?, '管理員', 'approved', 'admin', ?, ?, 'system', ?)
                    ON CONFLICT(user_id) DO UPDATE SET status='approved', role='admin'
                    """,
                    (uid, now, now, now),
                )
            c.commit()

    def get_line_user(self, user_id: str) -> dict[str, Any] | None:
        if not user_id:
            return None
        row = self._conn().execute("SELECT * FROM line_users WHERE user_id=?", (user_id,)).fetchone()
        return dict(row) if row else None

    def upsert_line_user_request(
        self,
        user_id: str,
        display_name: str = "",
        picture_url: str = "",
        default_status: str = "pending",
        default_role: str = "viewer",
    ) -> dict[str, Any]:
        now = int(time.time())
        with self._write_lock:
            c = self._conn()
            existing = c.execute("SELECT * FROM line_users WHERE user_id=?", (user_id,)).fetchone()
            if existing is None:
                c.execute(
                    """
                    INSERT INTO line_users (
                        user_id, display_name, picture_url, status, role,
                        requested_at, approved_at, last_seen_at, last_notified_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                    """,
                    (
                        user_id,
                        display_name or "新成員",
                        picture_url or "",
                        default_status,
                        default_role,
                        now,
                        now if default_status == "approved" else 0,
                        now,
                    ),
                )
            else:
                new_name = display_name or existing["display_name"]
                new_pic = picture_url or existing["picture_url"]
                c.execute(
                    "UPDATE line_users SET display_name=?, picture_url=?, last_seen_at=? WHERE user_id=?",
                    (new_name, new_pic, now, user_id),
                )
            c.commit()
            row = c.execute("SELECT * FROM line_users WHERE user_id=?", (user_id,)).fetchone()
            return dict(row)

    def mark_line_user_notified(self, user_id: str) -> None:
        with self._write_lock:
            c = self._conn()
            c.execute("UPDATE line_users SET last_notified_at=? WHERE user_id=?", (int(time.time()), user_id))
            c.commit()

    def set_line_user_access(
        self,
        user_id: str,
        status: str,
        role: str | None = None,
        actor: str = "admin",
    ) -> dict[str, Any] | None:
        if status not in ("approved", "pending", "revoked"):
            return None
        now = int(time.time())
        with self._write_lock:
            c = self._conn()
            row = c.execute("SELECT * FROM line_users WHERE user_id=?", (user_id,)).fetchone()
            if not row:
                return None
            # 不允許透過此方法降級或停用系統管理員
            if row["role"] == "admin" and (status != "approved" or (role and role != "admin")):
                return dict(row)
            new_role = role if role in ("admin", "editor", "viewer") else row["role"]
            approved_at = now if status == "approved" else int(row["approved_at"] or 0)
            c.execute(
                "UPDATE line_users SET status=?, role=?, approved_at=?, approved_by=? WHERE user_id=?",
                (status, new_role, approved_at, actor, user_id),
            )
            c.commit()
            updated = c.execute("SELECT * FROM line_users WHERE user_id=?", (user_id,)).fetchone()
            return dict(updated) if updated else None

    def list_line_users(self) -> list[dict[str, Any]]:
        rows = self._conn().execute(
            """
            SELECT * FROM line_users
            ORDER BY
              CASE status WHEN 'pending' THEN 0 WHEN 'approved' THEN 1 ELSE 2 END,
              CASE role WHEN 'admin' THEN 0 WHEN 'editor' THEN 1 ELSE 2 END,
              last_seen_at DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]

    def count_line_users_by_status(self) -> dict[str, int]:
        rows = self._conn().execute("SELECT status, COUNT(*) AS c FROM line_users GROUP BY status").fetchall()
        out = {"pending": 0, "approved": 0, "revoked": 0}
        for r in rows:
            out[str(r["status"])] = int(r["c"])
        return out

    # --- LINE 家庭群組與當日出遊行程管理 ---

    def get_line_group(self, group_id: str) -> dict[str, Any] | None:
        if not group_id:
            return None
        row = self._conn().execute("SELECT * FROM line_groups WHERE group_id=?", (group_id,)).fetchone()
        return dict(row) if row else None

    def upsert_line_group(
        self,
        group_id: str,
        *,
        group_name: str = "",
        default_status: str = "pending",
        approved_by: str = "",
    ) -> dict[str, Any]:
        now = int(time.time())
        with self._write_lock:
            c = self._conn()
            existing = c.execute("SELECT * FROM line_groups WHERE group_id=?", (group_id,)).fetchone()
            if existing is None:
                c.execute(
                    """
                    INSERT INTO line_groups (group_id, group_name, status, approved_by, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (group_id, group_name or "家庭群組", default_status, approved_by, now),
                )
            elif group_name and group_name != existing["group_name"]:
                c.execute("UPDATE line_groups SET group_name=? WHERE group_id=?", (group_name, group_id))
            c.commit()
            row = c.execute("SELECT * FROM line_groups WHERE group_id=?", (group_id,)).fetchone()
            return dict(row)

    def set_line_group_status(self, group_id: str, status: str, actor: str = "admin") -> dict[str, Any] | None:
        if status not in ("approved", "pending", "revoked"):
            return None
        with self._write_lock:
            c = self._conn()
            row = c.execute("SELECT * FROM line_groups WHERE group_id=?", (group_id,)).fetchone()
            if not row:
                return None
            c.execute("UPDATE line_groups SET status=?, approved_by=? WHERE group_id=?", (status, actor, group_id))
            c.commit()
            updated = c.execute("SELECT * FROM line_groups WHERE group_id=?", (group_id,)).fetchone()
            return dict(updated) if updated else None

    def set_group_active_trip(self, group_id: str, trip_date: str, trip_name: str) -> dict[str, Any] | None:
        now = int(time.time())
        with self._write_lock:
            c = self._conn()
            row = c.execute("SELECT * FROM line_groups WHERE group_id=?", (group_id,)).fetchone()
            if not row:
                return None
            c.execute(
                "UPDATE line_groups SET active_trip_date=?, active_trip_name=?, active_trip_updated_at=? WHERE group_id=?",
                (trip_date, trip_name, now, group_id),
            )
            c.commit()
            updated = c.execute("SELECT * FROM line_groups WHERE group_id=?", (group_id,)).fetchone()
            return dict(updated) if updated else None

    def set_group_awaiting_album(self, group_id: str, until_ts: int) -> None:
        with self._write_lock:
            c = self._conn()
            c.execute("UPDATE line_groups SET awaiting_album_until=? WHERE group_id=?", (int(until_ts), group_id))
            c.commit()

    def add_pending_group_media(self, group_id: str, file_path: str, media_kind: str, size: int) -> int:
        with self._write_lock:
            c = self._conn()
            cur = c.execute(
                "INSERT INTO pending_group_media (group_id, file_path, media_kind, size, created_at) VALUES (?, ?, ?, ?, ?)",
                (group_id, file_path, media_kind, int(size), int(time.time())),
            )
            c.commit()
            return int(cur.lastrowid or 0)

    def get_pending_group_media(self, group_id: str) -> list[dict[str, Any]]:
        rows = self._conn().execute(
            "SELECT * FROM pending_group_media WHERE group_id=? ORDER BY id ASC",
            (group_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def clear_pending_group_media(self, group_id: str) -> int:
        with self._write_lock:
            c = self._conn()
            cur = c.execute("DELETE FROM pending_group_media WHERE group_id=?", (group_id,))
            c.commit()
            return int(cur.rowcount or 0)

    def list_line_groups(self) -> list[dict[str, Any]]:
        rows = self._conn().execute(
            "SELECT * FROM line_groups ORDER BY CASE status WHEN 'pending' THEN 0 WHEN 'approved' THEN 1 ELSE 2 END, created_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def list_trips(self) -> list[dict[str, Any]]:
        rows = self._conn().execute(
            """
            SELECT
                trip_name,
                COUNT(*) AS count,
                MAX(taken_date) AS trip_date,
                MAX(id) AS cover_id
            FROM media
            WHERE trashed=0 AND trip_name != ''
            GROUP BY trip_name
            ORDER BY trip_date DESC, cover_id DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]

    def get_group_day_media(self, group_id: str, taken_date: str) -> list[dict[str, Any]]:
        rows = self._conn().execute(
            "SELECT * FROM media WHERE trashed=0 AND source_group_id=? AND taken_date=? ORDER BY id ASC",
            (group_id, taken_date),
        ).fetchall()
        return [dict(r) for r in rows]

    def update_media_trip_location(self, media_id: int, new_rel_path: str, new_category: str, new_trip_name: str) -> None:
        with self._write_lock:
            c = self._conn()
            c.execute(
                "UPDATE media SET rel_path=?, category=?, trip_name=? WHERE id=?",
                (new_rel_path, new_category, new_trip_name, media_id),
            )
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
                    favorite, trashed, trashed_from, added_at,
                    trip_name, source_group_id, taken_date
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, '', ?, ?, ?, ?)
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
                    trip_name=CASE WHEN excluded.trip_name != '' THEN excluded.trip_name ELSE media.trip_name END,
                    source_group_id=CASE WHEN excluded.source_group_id != '' THEN excluded.source_group_id ELSE media.source_group_id END,
                    taken_date=CASE WHEN excluded.taken_date != '' THEN excluded.taken_date ELSE media.taken_date END,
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
                    item.get("trip_name", ""),
                    item.get("source_group_id", ""),
                    item.get("taken_date", ""),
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

    def batch_set_favorite(self, media_ids: list[int], value: int) -> int:
        clean_ids = [int(i) for i in media_ids if int(i) > 0]
        if not clean_ids:
            return 0
        val = 1 if value else 0
        placeholders = ",".join("?" for _ in clean_ids)
        with self._write_lock:
            c = self._conn()
            cur = c.execute(
                f"UPDATE media SET favorite=? WHERE trashed=0 AND id IN ({placeholders})",
                (val, *clean_ids),
            )
            c.commit()
            return int(cur.rowcount or 0)

    def delete_media(self, media_id: int) -> bool:
        """永久移除資料庫紀錄（僅應於確認檔案已自待刪暫存區刪除後呼叫）。"""
        with self._write_lock:
            c = self._conn()
            cur = c.execute("DELETE FROM media WHERE id=?", (media_id,))
            c.commit()
            return bool(cur.rowcount)

    def get_all_trashed(self) -> list[dict[str, Any]]:
        rows = self._conn().execute(
            "SELECT * FROM media WHERE trashed=1 ORDER BY id DESC"
        ).fetchall()
        return [dict(r) for r in rows]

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
            "trips": self.list_trips(),
        }

    def get_months_for_year(self, year: str) -> list[dict[str, Any]]:
        rows = self._conn().execute(
            "SELECT exif_ym, COUNT(*) AS c FROM media WHERE trashed=0 AND exif_year=? AND exif_ym != '' GROUP BY exif_ym ORDER BY exif_ym DESC",
            (year,),
        ).fetchall()
        return [{"ym": r["exif_ym"], "count": r["c"]} for r in rows]

    @staticmethod
    def _escape_like(term: str) -> str:
        return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    def query_media(
        self,
        *,
        mode: str = "random",
        year: str = "",
        ym: str = "",
        category: str = "",
        media_kind: str = "",
        q: str = "",
        trip: str = "",
        month: int = 0,
        day: int = 0,
        shuffle: bool = False,
        limit: int = 30,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        c = self._conn()
        limit = max(1, min(limit, 100))
        offset = max(0, offset)
        q_tokens = [tok for tok in q.strip().split() if tok][:6]

        def _append_search(where_list: list[str], param_list: list[Any]) -> None:
            for tok in q_tokens:
                pat = f"%{self._escape_like(tok)}%"
                where_list.append(
                    "(rel_path LIKE ? ESCAPE '\\' OR camera_model LIKE ? ESCAPE '\\' OR exif_ym LIKE ? ESCAPE '\\' OR category LIKE ? ESCAPE '\\' OR trip_name LIKE ? ESCAPE '\\')"
                )
                param_list.extend([pat, pat, pat, pat, pat])

        if mode == "trashed":
            where_t = ["trashed=1"]
            params_t: list[Any] = []
            _append_search(where_t, params_t)
            ws_t = " AND ".join(where_t)
            total = int(c.execute(f"SELECT COUNT(*) FROM media WHERE {ws_t}", params_t).fetchone()[0])
            rows = c.execute(
                f"SELECT * FROM media WHERE {ws_t} ORDER BY id DESC LIMIT ? OFFSET ?",
                (*params_t, limit, offset),
            ).fetchall()
            return [dict(r) for r in rows], total

        if mode == "onthisday":
            from datetime import datetime
            now = datetime.now()
            mm = month if 1 <= month <= 12 else now.month
            dd = day if 1 <= day <= 31 else now.day
            mm_s = f"{mm:02d}"
            dd_s = f"{dd:02d}"
            where_o = ["trashed=0", "exif_ym LIKE ?"]
            params_o: list[Any] = [f"%-{mm_s}"]
            if media_kind in ("photo", "video", "raw"):
                where_o.append("media_kind=?")
                params_o.append(media_kind)
            _append_search(where_o, params_o)
            ws_o = " AND ".join(where_o)
            total = int(c.execute(f"SELECT COUNT(*) FROM media WHERE {ws_o}", params_o).fetchone()[0])
            if total == 0:
                return [], 0
            # 若檔名包含精確月日（如 IMG_20250102 / 2025-01-02 / 2025_01_02），優先排在最前方
            exact_p1 = f"%{mm_s}{dd_s}%"
            exact_p2 = f"%-{mm_s}-{dd_s}%"
            exact_p3 = f"%_{mm_s}_{dd_s}%"
            if shuffle:
                rows = c.execute(
                    f"""
                    SELECT *,
                      CASE WHEN (rel_path LIKE ? OR rel_path LIKE ? OR rel_path LIKE ?) THEN 1 ELSE 0 END AS exact_day
                    FROM media WHERE {ws_o}
                    ORDER BY exact_day DESC, RANDOM()
                    LIMIT ?
                    """,
                    (exact_p1, exact_p2, exact_p3, *params_o, limit),
                ).fetchall()
            else:
                rows = c.execute(
                    f"""
                    SELECT *,
                      CASE WHEN (rel_path LIKE ? OR rel_path LIKE ? OR rel_path LIKE ?) THEN 1 ELSE 0 END AS exact_day
                    FROM media WHERE {ws_o}
                    ORDER BY exact_day DESC, exif_ym DESC, id DESC
                    LIMIT ? OFFSET ?
                    """,
                    (exact_p1, exact_p2, exact_p3, *params_o, limit, offset),
                ).fetchall()
            return [dict(r) for r in rows], total

        where = ["trashed=0"]
        params: list[Any] = []
        if mode == "favorites":
            where.append("favorite=1")
        elif mode == "videos":
            where.append("media_kind='video'")
        elif mode == "trips":
            where.append("trip_name != ''")
            if trip:
                where.append("trip_name=?")
                params.append(trip)
        elif mode in ("recent", "search"):
            pass

        if trip and mode != "trips":
            where.append("trip_name=?")
            params.append(trip)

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
        _append_search(where, params)

        where_sql = " AND ".join(where)
        total = int(c.execute(f"SELECT COUNT(*) FROM media WHERE {where_sql}", params).fetchone()[0])

        if mode == "random" and not q_tokens:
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

    def get_years_for_month(self, month: int) -> list[dict[str, Any]]:
        mm_s = f"{month:02d}"
        rows = self._conn().execute(
            "SELECT exif_year, COUNT(*) AS c FROM media WHERE trashed=0 AND exif_ym LIKE ? AND exif_year != '' GROUP BY exif_year ORDER BY exif_year DESC",
            (f"%-{mm_s}",),
        ).fetchall()
        return [{"year": r["exif_year"], "count": r["c"]} for r in rows]

    def pick_on_this_day_photos(self, month: int, day: int, count: int = 1) -> list[dict[str, Any]]:
        mm_s = f"{month:02d}"
        dd_s = f"{day:02d}"
        rows = self._conn().execute(
            """
            SELECT * FROM media
            WHERE trashed=0 AND media_kind='photo' AND ext IN ('.jpg','.jpeg','.png')
              AND exif_ym LIKE ?
            ORDER BY
              CASE WHEN (rel_path LIKE ? OR rel_path LIKE ? OR rel_path LIKE ?) THEN 0 ELSE 1 END,
              RANDOM()
            LIMIT ?
            """,
            (f"%-{mm_s}", f"%{mm_s}{dd_s}%", f"%-{mm_s}-{dd_s}%", f"%_{mm_s}_{dd_s}%", count),
        ).fetchall()
        return [dict(r) for r in rows]

    def pick_favorite_photos(self, count: int = 5) -> tuple[list[dict[str, Any]], int]:
        c = self._conn()
        total = int(c.execute("SELECT COUNT(*) FROM media WHERE trashed=0 AND favorite=1").fetchone()[0])
        rows = c.execute(
            """
            SELECT * FROM media
            WHERE trashed=0 AND favorite=1 AND media_kind='photo' AND ext IN ('.jpg','.jpeg','.png')
            ORDER BY id DESC LIMIT ?
            """,
            (count,),
        ).fetchall()
        return [dict(r) for r in rows], total

    def search_photos_for_line(self, q: str, count: int = 5) -> tuple[list[dict[str, Any]], int]:
        q_tokens = [tok for tok in q.strip().split() if tok][:6]
        if not q_tokens:
            return [], 0
        where = ["trashed=0", "media_kind='photo'", "ext IN ('.jpg','.jpeg','.png')"]
        params: list[Any] = []
        for tok in q_tokens:
            pat = f"%{self._escape_like(tok)}%"
            where.append(
                "(rel_path LIKE ? ESCAPE '\\' OR camera_model LIKE ? ESCAPE '\\' OR exif_ym LIKE ? ESCAPE '\\' OR category LIKE ? ESCAPE '\\' OR trip_name LIKE ? ESCAPE '\\')"
            )
            params.extend([pat, pat, pat, pat, pat])
        ws = " AND ".join(where)
        c = self._conn()
        total = int(c.execute(f"SELECT COUNT(*) FROM media WHERE {ws}", params).fetchone()[0])
        rows = c.execute(
            f"SELECT * FROM media WHERE {ws} ORDER BY exif_ym DESC, id DESC LIMIT ?",
            (*params, count),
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
