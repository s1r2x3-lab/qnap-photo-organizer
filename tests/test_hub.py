#!/usr/bin/env python3
"""單元測試：涵蓋 hub/db.py、hub/backup_engine.py、hub/line_bot.py 與 hub/server.py 核心邏輯。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HUB_DIR = ROOT / "hub"
for p in (str(ROOT), str(HUB_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

# 確保 server.py 在測試環境使用暫存目錄，不依賴 NAS /share 路徑
_TMP_ENV = tempfile.TemporaryDirectory()
os.environ["PHOTO_ROOT"] = str(Path(_TMP_ENV.name) / "photos")
os.environ["INBOX_DIR"] = str(Path(_TMP_ENV.name) / "inbox")
os.environ["DATA_DIR"] = str(Path(_TMP_ENV.name) / "data")
os.environ["ACCESS_TOKEN"] = "test-access-token"
os.environ["SIGNING_SECRET"] = "test-signing-secret"
os.environ["ORGANIZER_DIR"] = str(ROOT)

import backup_engine  # noqa: E402
import db as hub_db  # noqa: E402
import line_bot  # noqa: E402
import server  # noqa: E402


def _make_minimal_valid_jpeg() -> bytes:
    # Minimal valid JPEG with SOI, APP0, SOF0 (640x480), SOS, EOI
    sof0 = (
        b"\xff\xc0\x00\x11\x08"
        b"\x01\xe0"  # height = 480
        b"\x02\x80"  # width = 640
        b"\x03\x01\x11\x00\x02\x11\x01\x03\x11\x01"
    )
    payload = b"\x00" * 40000
    return b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + sof0 + b"\xff\xda\x00\x08\x01\x01\x00\x00?\x00" + payload + b"\xff\xd9"


class TestHub(unittest.TestCase):
    def test_detect_ext_from_bytes(self) -> None:
        self.assertEqual(server.detect_ext_from_bytes(b"\xff\xd8\xff\xe0"), ".jpg")
        self.assertEqual(server.detect_ext_from_bytes(b"\x89PNG\r\n\x1a\nxxxx"), ".png")
        self.assertEqual(server.detect_ext_from_bytes(b"GIF89a123456"), ".gif")
        self.assertEqual(server.detect_ext_from_bytes(b"RIFF\x00\x00\x00\x00WEBP"), ".webp")
        self.assertEqual(server.detect_ext_from_bytes(b"RIFF\x00\x00\x00\x00AVI "), ".avi")
        self.assertEqual(server.detect_ext_from_bytes(b"\x00\x00\x00\x18ftypheic"), ".heic")
        self.assertEqual(server.detect_ext_from_bytes(b"\x00\x00\x00\x14ftypqt  "), ".mov")
        self.assertEqual(server.detect_ext_from_bytes(b"\x00\x00\x00\x18ftypisom"), ".mp4")

    def test_hmac_media_signature(self) -> None:
        exp = int(time.time()) + 300
        sig = server.make_sig(42, "thumb", exp)
        self.assertTrue(server.verify_sig(42, "thumb", sig, str(exp)))
        self.assertFalse(server.verify_sig(43, "thumb", sig, str(exp)))
        self.assertFalse(server.verify_sig(42, "raw", sig, str(exp)))
        self.assertFalse(server.verify_sig(42, "thumb", sig, str(int(time.time()) - 10)))

    def test_db_and_backup_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "organized"
            inbox = Path(td) / "inbox"
            root.mkdir()
            inbox.mkdir()
            db = hub_db.HubDB(Path(td) / "hub.db", root)
            eng = backup_engine.BackupEngine(db=db, photo_root=root, inbox_dir=inbox)

            jpg_bytes = _make_minimal_valid_jpeg()
            f1 = inbox / "IMG_20250701_120000.jpg"
            f1.write_bytes(jpg_bytes)
            r1 = eng.ingest_file(f1, source_label="phone_autosync")
            self.assertEqual(r1["status"], "archived")
            self.assertEqual(db.count_media(), 1)

            # Second identical photo must be detected as duplicate by SHA-256
            f2 = inbox / "IMG_20250701_120000_copy.jpg"
            f2.write_bytes(jpg_bytes)
            r2 = eng.ingest_file(f2, source_label="phone_autosync")
            self.assertEqual(r2["status"], "duplicate")
            self.assertEqual(db.count_media(), 1)

            # Favorite toggle
            mid = int(r1["id"])
            self.assertEqual(db.toggle_favorite(mid), 1)
            self.assertEqual(db.toggle_favorite(mid), 0)

    def test_line_signature_verification(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "organized"
            inbox = Path(td) / "inbox"
            root.mkdir()
            inbox.mkdir()
            db = hub_db.HubDB(Path(td) / "hub.db", root)
            eng = backup_engine.BackupEngine(db=db, photo_root=root, inbox_dir=inbox)
            bot = line_bot.LineBot(
                db=db,
                backup_engine=eng,
                photo_root=root,
                channel_secret="my_secret_123",
                channel_access_token="my_token_abc",
                allowed_user_ids=set(),
                notify_user_id="",
                public_base_url="https://example.ts.net",
                access_token="tok",
                sign_url_fn=lambda mid, k: f"https://example.ts.net/media/{k}/{mid}",
                trash_fn=lambda mid: (True, "ok"),
                restore_fn=lambda mid: (True, "ok"),
            )
            body = b'{"events":[]}'
            good_sig = base64.b64encode(hmac.new(b"my_secret_123", body, hashlib.sha256).digest()).decode("ascii")
            self.assertTrue(bot.verify_signature(body, good_sig))
            self.assertFalse(bot.verify_signature(body + b"x", good_sig))
            self.assertFalse(bot.verify_signature(body, "bad_sig"))


if __name__ == "__main__":
    unittest.main()
