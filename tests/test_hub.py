#!/usr/bin/env python3
"""單元測試：涵蓋 hub/auth.py、hub/db.py、hub/backup_engine.py、hub/line_bot.py 與 hub/server.py 核心邏輯。"""
from __future__ import annotations

import atexit
import base64
import hashlib
import hmac
import http.client
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from http.server import ThreadingHTTPServer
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
os.environ["ACCESS_TOKEN"] = "test-api-backup-token-999"
os.environ["WEB_PASSWORD"] = "initial-web-pass"
os.environ["SIGNING_SECRET"] = "test-signing-secret"
os.environ["ORGANIZER_DIR"] = str(ROOT)

import auth as hub_auth  # noqa: E402
import backup_engine  # noqa: E402
import db as hub_db  # noqa: E402
import line_bot  # noqa: E402
import server  # noqa: E402
import setup_rich_menu  # noqa: E402


def _cleanup_module_env() -> None:
    try:
        server.db.close()
    except Exception:
        pass
    try:
        _TMP_ENV.cleanup()
    except Exception:
        pass


atexit.register(_cleanup_module_env)


def _make_minimal_valid_jpeg(salt: bytes = b"") -> bytes:
    sof0 = (
        b"\xff\xc0\x00\x11\x08"
        b"\x01\xe0"  # height = 480
        b"\x02\x80"  # width = 640
        b"\x03\x01\x11\x00\x02\x11\x01\x03\x11\x01"
    )
    payload = (salt + b"\x00" * 40000)[:40000]
    return (
        b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
        + sof0
        + b"\xff\xda\x00\x08\x01\x01\x00\x00?\x00"
        + payload
        + b"\xff\xd9"
    )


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

    def test_auth_separation_password_change_and_rate_limit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            am = hub_auth.AuthManager(
                data_dir=Path(td),
                api_token="api-secret-token",
                signing_secret="sign-secret",
                env_web_password="my-web-password",
            )
            self.assertTrue(am.is_separated)
            self.assertEqual(am.password_source, "env_web_password")
            self.assertTrue(am.verify_web_password("my-web-password"))
            self.assertFalse(am.verify_web_password("api-secret-token"))
            self.assertTrue(am.verify_api_token("api-secret-token"))

            old_cookie = am.create_session_cookie_value()
            self.assertTrue(am.verify_session_cookie(old_cookie))

            # Wrong current password must fail
            ok, _ = am.set_custom_password("wrong-old", "new-strong-pw")
            self.assertFalse(ok)

            # Too short new password must fail
            ok, _ = am.set_custom_password("my-web-password", "123")
            self.assertFalse(ok)

            # Valid password change rotates session epoch & persists PBKDF2 hash
            ok, _ = am.set_custom_password("my-web-password", "new-strong-pw")
            self.assertTrue(ok)
            self.assertEqual(am.password_source, "custom_file")
            self.assertTrue(am.verify_web_password("new-strong-pw"))
            self.assertFalse(am.verify_web_password("my-web-password"))
            # Old session cookie must be invalidated; API token remains unchanged!
            self.assertFalse(am.verify_session_cookie(old_cookie))
            self.assertTrue(am.verify_api_token("api-secret-token"))

            # Reload from disk verifies persistence
            am2 = hub_auth.AuthManager(
                data_dir=Path(td),
                api_token="api-secret-token",
                signing_secret="sign-secret",
                env_web_password="my-web-password",
            )
            self.assertTrue(am2.verify_web_password("new-strong-pw"))
            self.assertFalse(am2.verify_web_password("my-web-password"))

            # Rate limiting after RATE_LIMIT_MAX_ATTEMPTS failures
            for _ in range(hub_auth.RATE_LIMIT_MAX_ATTEMPTS):
                am2.record_login_failure("1.2.3.4")
            allowed, retry = am2.check_rate_limit("1.2.3.4")
            self.assertFalse(allowed)
            self.assertGreater(retry, 0)
            am2.clear_login_failures("1.2.3.4")
            allowed2, _ = am2.check_rate_limit("1.2.3.4")
            self.assertTrue(allowed2)

    def test_db_search_onthisday_batch_and_backup_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "organized"
            inbox = Path(td) / "inbox"
            root.mkdir()
            inbox.mkdir()
            db = hub_db.HubDB(Path(td) / "hub.db", root)
            try:
                eng = backup_engine.BackupEngine(db=db, photo_root=root, inbox_dir=inbox)

                jpg_bytes = _make_minimal_valid_jpeg(b"A")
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

                # Insert extra records for search & On This Day testing
                id_canon = db.upsert_media(
                    {
                        "rel_path": "01_相片_依年份/2011/2011-01/IMG_20110102_090000.jpg",
                        "category": "01_相片_依年份/2011/2011-01",
                        "exif_year": "2011",
                        "exif_ym": "2011-01",
                        "camera_model": "Canon IXUS 80",
                        "media_kind": "photo",
                        "ext": ".jpg",
                        "size": 50000,
                    }
                )
                id_sony = db.upsert_media(
                    {
                        "rel_path": "01_相片_依年份/2015/2015-01/File000123.jpg",
                        "category": "01_相片_依年份/2015/2015-01",
                        "exif_year": "2015",
                        "exif_ym": "2015-01",
                        "camera_model": "SONY RX100",
                        "media_kind": "photo",
                        "ext": ".jpg",
                        "size": 60000,
                    }
                )

                # Keyword search (multi-token)
                found, total = db.query_media(mode="search", q="Canon 2011-01")
                self.assertEqual(total, 1)
                self.assertEqual(found[0]["id"], id_canon)

                # On This Day: month=1, day=2 -> exact_day match (20110102) sorted first!
                otd_items, otd_total = db.query_media(mode="onthisday", month=1, day=2)
                self.assertEqual(otd_total, 2)
                self.assertEqual(otd_items[0]["id"], id_canon)
                self.assertEqual(otd_items[0]["exact_day"], 1)
                self.assertEqual(otd_items[1]["id"], id_sony)

                # Batch favorite & unfavorite
                self.assertEqual(db.batch_set_favorite([id_canon, id_sony], 1), 2)
                favs, fav_total = db.query_media(mode="favorites")
                self.assertEqual(fav_total, 2)
                self.assertEqual(db.batch_set_favorite([id_canon], 0), 1)
                _, fav_total2 = db.query_media(mode="favorites")
                self.assertEqual(fav_total2, 1)
            finally:
                db.close()

    def test_line_signature_verification(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "organized"
            inbox = Path(td) / "inbox"
            root.mkdir()
            inbox.mkdir()
            db = hub_db.HubDB(Path(td) / "hub.db", root)
            try:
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

                # Test Apple Photos Flex Carousel, Years Hub, and Storage Dashboard builders
                mid = db.upsert_media(
                    {
                        "rel_path": "01_相片_依年份/2015/2015-01/IMG_20150102.jpg",
                        "category": "01_相片_依年份/2015/2015-01",
                        "exif_year": "2015",
                        "exif_ym": "2015-01",
                        "camera_model": "iPhone 6",
                        "media_kind": "photo",
                        "ext": ".jpg",
                        "size": 204800,
                        "width": 1920,
                        "height": 1080,
                    }
                )
                item = db.get_media(mid)
                assert item is not None
                car = bot._build_photo_carousel(
                    [item],
                    alt_text="test",
                    badge_text="✨ 隨機回憶",
                    badge_color=line_bot.IOS_INDIGO,
                    more_title="more",
                    more_sub="sub",
                    web_query="mode=random",
                    next_postback="action=carousel_random",
                )
                self.assertEqual(car["type"], "flex")
                self.assertEqual(car["contents"]["type"], "carousel")
                self.assertEqual(len(car["contents"]["contents"]), 2)  # 1 photo + 1 end card
                self.assertTrue(car["contents"]["contents"][0]["hero"]["url"].startswith("https://"))

                years_card = bot._build_years_hub()
                self.assertEqual(years_card["contents"]["type"], "bubble")

                dash_card = bot._build_status_dashboard()
                self.assertEqual(dash_card["contents"]["type"], "bubble")
            finally:
                db.close()

    def test_rich_menu_spec_and_asset(self) -> None:
        spec = setup_rich_menu.build_rich_menu_spec("https://example.ts.net", "tok123")
        self.assertEqual(spec["size"], {"width": 2500, "height": 1686})
        self.assertEqual(len(spec["areas"]), 6)
        self.assertEqual(spec["areas"][0]["action"]["data"], "action=carousel_random")
        # Tile 6 must use postback (never leak raw ACCESS_TOKEN in public Rich Menu)
        self.assertEqual(spec["areas"][5]["action"]["type"], "postback")
        self.assertEqual(spec["areas"][5]["action"]["data"], "action=open_album")
        self.assertNotIn("tok123", json.dumps(spec))
        asset = HUB_DIR / "assets" / "rich_menu_ghibli.jpg"
        self.assertTrue(asset.is_file())
        self.assertLess(asset.stat().st_size, 1024 * 1024)

    def test_family_authorization_rbac_and_magic_link(self) -> None:
        # 1) Seed admin + pending family member in server.db
        server.db.ensure_line_admins({"U_admin_001"})
        fam = server.db.upsert_line_user_request("U_family_001", display_name="Amanda", default_status="pending", default_role="viewer")
        self.assertEqual(fam["status"], "pending")
        self.assertEqual(fam["role"], "viewer")

        # 2) Simulate LineBot approval workflow (with mocked push/reply)
        sent_replies: list[tuple[str, list]] = []
        sent_pushes: list[tuple[str, list]] = []
        bot = line_bot.LineBot(
            db=server.db,
            backup_engine=server.backup_engine,
            photo_root=server.PHOTO_ROOT,
            channel_secret="sec",
            channel_access_token="tok",
            allowed_user_ids={"U_admin_001"},
            notify_user_id="U_admin_001",
            public_base_url="https://example.ts.net",
            access_token="api-tok",
            sign_url_fn=lambda mid, k: f"https://example.ts.net/media/{k}/{mid}",
            trash_fn=server.trash_media,
            restore_fn=server.restore_media,
            magic_link_fn=lambda r, u: server.auth.create_magic_link_token(r, u),
        )
        bot.reply = lambda rt, msgs, **kw: sent_replies.append((rt, msgs))  # type: ignore[method-assign]
        bot.push = lambda uid, msgs: (sent_pushes.append((uid, msgs)) or (True, "ok"))  # type: ignore[method-assign]

        # Pending family member taps Rich Menu -> gets pending notice & pushes approval card to admin
        bot._handle_event({"type": "postback", "replyToken": "rt1", "source": {"userId": "U_family_001"}, "postback": {"data": "action=carousel_random"}})
        self.assertEqual(len(sent_replies), 1)
        self.assertIn("等待管理員審核", json.dumps(sent_replies[0][1], ensure_ascii=False))
        self.assertEqual(len(sent_pushes), 1)
        self.assertEqual(sent_pushes[0][0], "U_admin_001")
        self.assertIn("action=admin_approve&uid=U_family_001&role=viewer", json.dumps(sent_pushes[0][1], ensure_ascii=False))

        # Pending member magic link must be rejected until approved
        ml_viewer = server.auth.create_magic_link_token("viewer", "U_family_001")
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.HubHandler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", f"/api/stats?ml={urllib.parse.quote(ml_viewer)}")
            self.assertEqual(conn.getresponse().status, 401)
            conn.close()

            # Admin approves U_family_001 as viewer -> family member gets welcome push
            bot._handle_event({"type": "postback", "replyToken": "rt2", "source": {"userId": "U_admin_001"}, "postback": {"data": "action=admin_approve&uid=U_family_001&role=viewer"}})
            self.assertEqual(server.db.get_line_user("U_family_001")["status"], "approved")
            self.assertTrue(any(uid == "U_family_001" for uid, _ in sent_pushes))

            # Viewer redeems magic link -> gets viewer session cookie
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", f"/?ml={urllib.parse.quote(ml_viewer)}")
            resp = conn.getresponse()
            self.assertEqual(resp.status, 302)
            viewer_cookie = (resp.getheader("Set-Cookie") or "").split(";", 1)[0]
            conn.close()

            # Viewer CAN access /api/stats and /api/auth/status (can_delete=False, is_admin=False)
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/api/auth/status", headers={"Cookie": viewer_cookie})
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            st = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(st["current_role"], "viewer")
            self.assertFalse(st["is_admin"])
            self.assertFalse(st["can_delete"])
            conn.close()

            # Viewer BLOCKED (403) from admin & destructive endpoints
            for method, ep, payload in [
                ("GET", "/api/line/users", None),
                ("GET", "/api/backup/status", None),
                ("POST", "/api/trash/1", None),
                ("POST", "/api/trash/purge", json.dumps({"all": True})),
                ("POST", "/api/batch", json.dumps({"action": "trash", "ids": [1]})),
                ("POST", "/api/auth/password", json.dumps({"current_password": "x", "new_password": "yyyyyy"})),
            ]:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                hdrs = {"Cookie": viewer_cookie}
                if payload is not None:
                    hdrs["Content-Type"] = "application/json"
                conn.request(method, ep, body=payload, headers=hdrs)
                self.assertEqual(conn.getresponse().status, 403, f"Expected 403 for viewer on {method} {ep}")
                conn.close()

            # Admin revokes U_family_001 -> existing viewer session cookie IMMEDIATELY invalidated (401)!
            bot._handle_event({"type": "postback", "replyToken": "rt3", "source": {"userId": "U_admin_001"}, "postback": {"data": "action=admin_revoke&uid=U_family_001"}})
            self.assertEqual(server.db.get_line_user("U_family_001")["status"], "revoked")
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/api/stats", headers={"Cookie": viewer_cookie})
            self.assertEqual(conn.getresponse().status, 401)
            conn.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_line_group_trip_archiving_and_retroactive_rename(self) -> None:
        # 1) Parse natural Chinese trip naming commands
        t1 = line_bot.parse_trip_command("行程 淡水老街一日遊")
        self.assertIsNotNone(t1)
        assert t1 is not None
        self.assertEqual(t1[1], "淡水老街一日遊")

        t2 = line_bot.parse_trip_command("行程 2027-01-02 九份老街")
        self.assertEqual(t2, ("2027-01-02", "九份老街"))

        t3 = line_bot.parse_trip_command("#陽明山賞花")
        self.assertIsNotNone(t3)
        assert t3 is not None
        self.assertEqual(t3[1], "陽明山賞花")

        self.assertIsNone(line_bot.parse_trip_command("今天晚餐吃什麼？"))

        # 2) Ingest photo in group BEFORE naming trip, then retroactively name trip!
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "organized"
            inbox = Path(td) / "inbox"
            root.mkdir()
            inbox.mkdir()
            db = hub_db.HubDB(Path(td) / "hub.db", root)
            try:
                eng = backup_engine.BackupEngine(db=db, photo_root=root, inbox_dir=inbox)
                gid = "C_family_group_01"
                db.upsert_line_group(gid, group_name="賴家出遊群", default_status="approved", approved_by="admin")

                f1 = inbox / "trip_photo_1.jpg"
                f1.write_bytes(_make_minimal_valid_jpeg(b"TRIP_1"))
                r1 = eng.ingest_file(f1, source_label="line_group", trip_name="賴家出遊群", trip_date="2027-01-02", source_group_id=gid)
                self.assertEqual(r1["status"], "archived")
                self.assertIn("2027-01-02_賴家出遊群", r1["rel_path"])

                # Retroactively name today's trip -> photo 1 moves to 2027-01-02_阿里山看日出!
                mv = eng.move_group_day_to_trip(gid, "2027-01-02", "阿里山看日出")
                self.assertEqual(mv["moved"], 1)
                self.assertEqual(mv["trip_label"], "2027-01-02 阿里山看日出")

                # Second photo arrives after trip is named
                f2 = inbox / "trip_photo_2.jpg"
                f2.write_bytes(_make_minimal_valid_jpeg(b"TRIP_2"))
                r2 = eng.ingest_file(f2, source_label="line_group", trip_name="阿里山看日出", trip_date="2027-01-02", source_group_id=gid)
                self.assertIn("2027-01-02_阿里山看日出", r2["rel_path"])

                # Verify both photos live under the named trip album in DB and on disk
                items, total = db.query_media(mode="trips", trip="2027-01-02 阿里山看日出")
                self.assertEqual(total, 2)
                for it in items:
                    self.assertTrue((root / it["rel_path"]).is_file())
                    self.assertIn("2027-01-02_阿里山看日出", it["rel_path"])
                trips = db.list_trips()
                self.assertEqual(len(trips), 1)
                self.assertEqual(trips[0]["trip_name"], "2027-01-02 阿里山看日出")
                self.assertEqual(trips[0]["count"], 2)
            finally:
                db.close()

    def test_group_stage_prompt_pick_existing_create_new_and_discard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "organized"
            inbox = Path(td) / "inbox"
            root.mkdir()
            inbox.mkdir()
            db = hub_db.HubDB(Path(td) / "hub.db", root)
            try:
                eng = backup_engine.BackupEngine(db=db, photo_root=root, inbox_dir=inbox)
                gid = "C_stage_group_01"
                db.upsert_line_group(gid, group_name="賴家旅遊團", default_status="approved", approved_by="U_admin")

                replies: list[list] = []
                pushes: list[tuple[str, list]] = []
                bot = line_bot.LineBot(
                    db=db,
                    backup_engine=eng,
                    photo_root=root,
                    channel_secret="sec",
                    channel_access_token="tok",
                    allowed_user_ids={"U_admin"},
                    notify_user_id="U_admin",
                    public_base_url="https://example.ts.net",
                    access_token="api-tok",
                    sign_url_fn=lambda mid, k: f"https://example.ts.net/media/{k}/{mid}",
                    trash_fn=lambda mid: (True, "ok"),
                    restore_fn=lambda mid: (True, "ok"),
                )
                bot.group_prompt_delay_seconds = 0.0  # trigger picker manually in test
                bot.reply = lambda rt, msgs, **kw: replies.append(msgs)  # type: ignore[method-assign]
                bot.push = lambda to, msgs: (pushes.append((to, msgs)) or (True, "ok"))  # type: ignore[method-assign]

                counter = [0]
                def fake_dl(mid: str, ext: str, subdir: str = "line_uploads") -> Path:
                    counter[0] += 1
                    d = inbox / subdir
                    d.mkdir(parents=True, exist_ok=True)
                    p = d / f"img_{counter[0]}{ext}"
                    p.write_bytes(_make_minimal_valid_jpeg(f"STAGE_{counter[0]}".encode()))
                    return p

                bot._download_line_media = fake_dl  # type: ignore[method-assign]

                # 1) Send photo 1 in group -> staged ONLY, NOT yet archived in NAS!
                bot._handle_event({"type": "message", "replyToken": "r1", "source": {"type": "group", "groupId": gid, "userId": "U_admin"}, "message": {"type": "image", "id": "m1"}})
                self.assertEqual(db.count_media(), 0)
                self.assertEqual(len(db.get_pending_group_media(gid)), 1)

                # Background inbox scanner must NOT steal group_pending files!
                scan_res = eng.scan_inbox(min_age_seconds=0, source="auto_inbox")
                self.assertEqual(scan_res["scanned"], 0)
                self.assertEqual(db.count_media(), 0)

                # 2) Trigger album picker -> offers New Album + Existing Date Directory + Discard
                bot._push_group_album_picker(gid)
                self.assertEqual(len(pushes), 1)
                picker_json = json.dumps(pushes[0][1], ensure_ascii=False)
                self.assertIn("新建出遊相簿目錄", picker_json)
                self.assertIn("現有日期目錄", picker_json)
                self.assertIn("這次先不存", picker_json)

                # 3) Tap "新建出遊相簿目錄", then type plain album name "九份老街一日遊"
                bot._handle_event({"type": "postback", "replyToken": "r2", "source": {"type": "group", "groupId": gid, "userId": "U_admin"}, "postback": {"data": f"action=grp_new&gid={gid}"}})
                bot._handle_event({"type": "message", "replyToken": "r3", "source": {"type": "group", "groupId": gid, "userId": "U_admin"}, "message": {"type": "text", "text": "九份老街一日遊"}})
                self.assertEqual(db.count_media(), 1)
                self.assertEqual(len(db.get_pending_group_media(gid)), 0)
                trips = db.list_trips()
                self.assertEqual(len(trips), 1)
                self.assertIn("九份老街一日遊", trips[0]["trip_name"])

                # 4) Send photo 2 -> picker now lists existing folder "九份老街一日遊" as index 0!
                bot._handle_event({"type": "message", "replyToken": "r4", "source": {"type": "group", "groupId": gid, "userId": "U_admin"}, "message": {"type": "image", "id": "m2"}})
                self.assertEqual(db.count_media(), 1)
                bot._push_group_album_picker(gid)
                self.assertIn("九份老街一日遊", json.dumps(pushes[-1][1], ensure_ascii=False))

                # 5) Tap existing folder index 0 -> photo 2 archived into the same existing album!
                bot._handle_event({"type": "postback", "replyToken": "r5", "source": {"type": "group", "groupId": gid, "userId": "U_admin"}, "postback": {"data": f"action=grp_pick&gid={gid}&i=0"}})
                self.assertEqual(db.count_media(), 2)
                self.assertEqual(db.list_trips()[0]["count"], 2)

                # 6) Send photo 3 (meme) -> tap Discard -> removed from staging, NOT stored in NAS!
                bot._handle_event({"type": "message", "replyToken": "r6", "source": {"type": "group", "groupId": gid, "userId": "U_admin"}, "message": {"type": "image", "id": "m3"}})
                self.assertEqual(len(db.get_pending_group_media(gid)), 1)
                bot._handle_event({"type": "postback", "replyToken": "r7", "source": {"type": "group", "groupId": gid, "userId": "U_admin"}, "postback": {"data": f"action=grp_discard&gid={gid}"}})
                self.assertEqual(len(db.get_pending_group_media(gid)), 0)
                self.assertEqual(db.count_media(), 2)

                # 7) 1-on-1 chat photo also stages FIRST, prompts picker, and saves on New Album!
                pscope = "user:U_admin"
                bot._handle_event({"type": "message", "replyToken": "r8", "source": {"type": "user", "userId": "U_admin"}, "message": {"type": "image", "id": "m4"}})
                self.assertEqual(db.count_media(), 2)  # NOT yet saved before user chooses!
                self.assertEqual(len(db.get_pending_group_media(pscope)), 1)
                bot._push_group_album_picker(pscope, push_target="U_admin")
                self.assertEqual(pushes[-1][0], "U_admin")
                self.assertIn("新建出遊相簿目錄", json.dumps(pushes[-1][1], ensure_ascii=False))
                bot._handle_event({"type": "postback", "replyToken": "r9", "source": {"type": "user", "userId": "U_admin"}, "postback": {"data": f"action=grp_new&gid={pscope}"}})
                bot._handle_event({"type": "message", "replyToken": "r10", "source": {"type": "user", "userId": "U_admin"}, "message": {"type": "text", "text": "柴犬散步日記"}})
                self.assertEqual(db.count_media(), 3)
                self.assertTrue(any("柴犬散步日記" in t["trip_name"] for t in db.list_trips()))
            finally:
                db.close()

    def test_http_endpoints_login_password_batch_and_purge(self) -> None:
        # Ingest 2 distinct photos into module-level server.backup_engine
        f_a = server.INBOX_DIR / "IMG_20240102_100000.jpg"
        f_b = server.INBOX_DIR / "IMG_20230102_110000.jpg"
        f_a.write_bytes(_make_minimal_valid_jpeg(b"PHOTO_A"))
        f_b.write_bytes(_make_minimal_valid_jpeg(b"PHOTO_B"))
        ra = server.backup_engine.ingest_file(f_a, source_label="web_upload")
        rb = server.backup_engine.ingest_file(f_b, source_label="web_upload")
        id_a, id_b = int(ra["id"]), int(rb["id"])

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.HubHandler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            # 1) Unauthenticated API call -> 401
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/api/stats")
            self.assertEqual(conn.getresponse().status, 401)
            conn.close()

            # 2) Login with WEB_PASSWORD -> 302 + signed nas_photo_session cookie
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            body = urllib.parse.urlencode({"token": "initial-web-pass"})
            conn.request("POST", "/login", body=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
            resp = conn.getresponse()
            self.assertEqual(resp.status, 302)
            set_cookie = resp.getheader("Set-Cookie") or ""
            self.assertIn("nas_photo_session=", set_cookie)
            cookie_pair = set_cookie.split(";", 1)[0]
            conn.close()

            # 3) Change password via /api/auth/password
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "POST",
                "/api/auth/password",
                body=json.dumps({"current_password": "initial-web-pass", "new_password": "custom-new-pass"}),
                headers={"Content-Type": "application/json", "Cookie": cookie_pair},
            )
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            new_cookie = (resp.getheader("Set-Cookie") or "").split(";", 1)[0]
            self.assertTrue(new_cookie.startswith("nas_photo_session="))
            self.assertNotEqual(new_cookie, cookie_pair)
            conn.close()

            # Old cookie must now be rejected (401), while API token still works!
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/api/auth/status", headers={"Cookie": cookie_pair})
            self.assertEqual(conn.getresponse().status, 401)
            conn.close()

            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/api/auth/status", headers={"X-Access-Token": "test-api-backup-token-999"})
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            st = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(st["separated"])
            self.assertEqual(st["password_source"], "custom_file")
            conn.close()

            # 4) Safety guard: cannot purge active (non-trashed) photo
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", f"/api/purge/{id_a}", headers={"Cookie": new_cookie})
            self.assertEqual(conn.getresponse().status, 400)
            conn.close()

            # 5) Batch trash both photos, then empty trash via /api/trash/purge
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "POST",
                "/api/batch",
                body=json.dumps({"action": "trash", "ids": [id_a, id_b]}),
                headers={"Content-Type": "application/json", "Cookie": new_cookie},
            )
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            res_trash = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(res_trash["processed"], 2)
            conn.close()

            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "POST",
                "/api/trash/purge",
                body=json.dumps({"all": True}),
                headers={"Content-Type": "application/json", "Cookie": new_cookie},
            )
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            res_purge = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(res_purge["purged"], 2)
            self.assertGreater(res_purge["freed_bytes"], 70000)
            self.assertIsNone(server.db.get_media(id_a))
            self.assertIsNone(server.db.get_media(id_b))
            conn.close()

            # 6) Logout clears cookie
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/api/auth/logout", headers={"Cookie": new_cookie})
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            self.assertIn("Max-Age=0", resp.getheader("Set-Cookie") or "")
            conn.close()
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
