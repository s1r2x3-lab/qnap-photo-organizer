#!/usr/bin/env python3
"""帳密分離、PBKDF2-SHA256 密碼雜湊、簽章 Session Cookie 與登入防暴力破解模組（純標準函式庫）。"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any

PBKDF2_ITERATIONS = 120_000
SESSION_TTL_SECONDS = 30 * 86400  # 30 天
RATE_LIMIT_WINDOW_SECONDS = 600   # 10 分鐘
RATE_LIMIT_MAX_ATTEMPTS = 10      # 最多連續失敗 10 次
MIN_PASSWORD_LENGTH = 6
MAX_PASSWORD_LENGTH = 128


def _hash_password(password: str, salt_hex: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt_hex),
        iterations,
    )
    return dk.hex()


class AuthManager:
    """管理網頁登入密碼（與 API 自動備份 Token 完全分離）、簽章 Session 與防暴力破解。"""

    def __init__(
        self,
        data_dir: Path,
        api_token: str,
        signing_secret: str,
        env_web_password: str = "",
    ) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.auth_file = self.data_dir / "auth.json"
        self.api_token = api_token.strip()
        self.signing_secret = (signing_secret or "nas-photo-sign-default").strip()
        self.env_web_password = env_web_password.strip()

        self._lock = threading.Lock()
        self._state: dict[str, Any] = self._load_state()
        self._failed_attempts: dict[str, list[float]] = {}

    def _load_state(self) -> dict[str, Any]:
        if self.auth_file.is_file():
            try:
                data = json.loads(self.auth_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception as exc:
                print(f"[Auth] warn reading auth.json: {exc}", flush=True)
        return {"session_epoch": "0"}

    def _save_state(self) -> None:
        tmp = self.auth_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._state, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(self.auth_file)
        try:
            os.chmod(self.auth_file, 0o600)
        except OSError:
            pass

    @property
    def auth_enabled(self) -> bool:
        return bool(self.api_token or self.env_web_password or self._state.get("password_hash"))

    @property
    def password_source(self) -> str:
        with self._lock:
            if self._state.get("password_hash"):
                return "custom_file"
        if self.env_web_password:
            return "env_web_password"
        if self.api_token:
            return "fallback_access_token"
        return "disabled"

    @property
    def is_separated(self) -> bool:
        """是否已將網頁登入密碼與 API 自動備份 Token 分離。"""
        src = self.password_source
        return src in ("custom_file", "env_web_password")

    def verify_api_token(self, token: str) -> bool:
        if not self.api_token:
            return not self.auth_enabled
        return bool(token) and hmac.compare_digest(token.strip(), self.api_token)

    def verify_web_password(self, password: str) -> bool:
        if not self.auth_enabled:
            return True
        if not password:
            return False
        with self._lock:
            pw_hash = str(self._state.get("password_hash") or "")
            pw_salt = str(self._state.get("password_salt") or "")
            iters = int(self._state.get("iterations") or PBKDF2_ITERATIONS)
        if pw_hash and pw_salt:
            calc = _hash_password(password, pw_salt, iters)
            return hmac.compare_digest(calc, pw_hash)
        if self.env_web_password:
            return hmac.compare_digest(password, self.env_web_password)
        if self.api_token:
            return hmac.compare_digest(password, self.api_token)
        return False

    def set_custom_password(self, current_password: str, new_password: str) -> tuple[bool, str]:
        """驗證目前密碼後，以 PBKDF2-SHA256 加密儲存新密碼並輪替 Session（不影響 API Token）。"""
        if self.auth_enabled and not self.verify_web_password(current_password):
            return False, "目前密碼不正確，請重新確認"
        new_pw = new_password.strip()
        if len(new_pw) < MIN_PASSWORD_LENGTH:
            return False, f"新密碼至少需要 {MIN_PASSWORD_LENGTH} 個字元"
        if len(new_pw) > MAX_PASSWORD_LENGTH:
            return False, f"新密碼不可超過 {MAX_PASSWORD_LENGTH} 個字元"

        salt_hex = secrets.token_hex(16)
        pw_hash = _hash_password(new_pw, salt_hex, PBKDF2_ITERATIONS)
        new_epoch = secrets.token_hex(8)
        with self._lock:
            self._state["password_salt"] = salt_hex
            self._state["password_hash"] = pw_hash
            self._state["iterations"] = PBKDF2_ITERATIONS
            self._state["session_epoch"] = new_epoch
            self._state["updated_at"] = int(time.time())
            self._save_state()
        return True, "登入密碼已更新並加密儲存（iPhone 自動備份金鑰不受影響）"

    def _session_key(self) -> bytes:
        with self._lock:
            epoch = str(self._state.get("session_epoch") or "0")
        return f"{self.signing_secret}:session:{epoch}".encode("utf-8")

    def create_session_cookie_value(
        self,
        ttl: int = SESSION_TTL_SECONDS,
        role: str = "admin",
        uid: str = "web_admin",
    ) -> str:
        exp = int(time.time()) + ttl
        clean_role = role if role in ("admin", "editor", "viewer") else "viewer"
        clean_uid = "".join(ch for ch in (uid or "web_admin") if ch.isalnum() or ch in ("_", "-"))[:64] or "web_admin"
        nonce = secrets.token_hex(8)
        payload = f"v2.{exp}.{clean_role}.{clean_uid}.{nonce}"
        sig = hmac.new(self._session_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
        return f"{payload}.{sig}"

    def parse_session_cookie(self, value: str) -> dict[str, str] | None:
        if not self.auth_enabled:
            return {"role": "admin", "uid": "web_admin"}
        if not value:
            return None
        parts = value.split(".")
        if len(parts) == 6 and parts[0] == "v2" and parts[1].isdigit():
            exp = int(parts[1])
            if exp < int(time.time()):
                return None
            role, uid = parts[2], parts[3]
            if role not in ("admin", "editor", "viewer"):
                return None
            payload = f"{parts[0]}.{parts[1]}.{role}.{uid}.{parts[4]}"
            expected = hmac.new(self._session_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
            if hmac.compare_digest(expected, parts[5]):
                return {"role": role, "uid": uid}
            return None
        # Backward compatible v1 admin session
        if len(parts) == 4 and parts[0] == "v1" and parts[1].isdigit():
            exp = int(parts[1])
            if exp < int(time.time()):
                return None
            payload = f"{parts[0]}.{parts[1]}.{parts[2]}"
            expected = hmac.new(self._session_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
            if hmac.compare_digest(expected, parts[3]):
                return {"role": "admin", "uid": "web_admin"}
        return None

    def verify_session_cookie(self, value: str) -> bool:
        return self.parse_session_cookie(value) is not None

    def create_magic_link_token(self, role: str, uid: str, ttl: int = 86400) -> str:
        """產生限時角色簽章連結（給已授權家人在 LINE 內一鍵開啟相簿，不暴露 API Token）。"""
        exp = int(time.time()) + ttl
        clean_role = role if role in ("admin", "editor", "viewer") else "viewer"
        clean_uid = "".join(ch for ch in (uid or "member") if ch.isalnum() or ch in ("_", "-"))[:64] or "member"
        payload = f"ml1.{exp}.{clean_role}.{clean_uid}"
        key = f"{self.signing_secret}:magic-link".encode("utf-8")
        sig = hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:28]
        return f"{payload}.{sig}"

    def verify_magic_link_token(self, token: str) -> dict[str, str] | None:
        if not token:
            return None
        parts = token.split(".")
        if len(parts) != 5 or parts[0] != "ml1" or not parts[1].isdigit():
            return None
        exp = int(parts[1])
        if exp < int(time.time()):
            return None
        role, uid = parts[2], parts[3]
        if role not in ("admin", "editor", "viewer"):
            return None
        payload = f"{parts[0]}.{parts[1]}.{role}.{uid}"
        key = f"{self.signing_secret}:magic-link".encode("utf-8")
        expected = hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:28]
        if hmac.compare_digest(expected, parts[4]):
            return {"role": role, "uid": uid}
        return None

    def verify_legacy_token_cookie(self, value: str) -> bool:
        """向下相容舊版 Cookie：一旦設定獨立密碼或輪替 Session 即自動失效。"""
        with self._lock:
            if self._state.get("password_hash") or str(self._state.get("session_epoch") or "0") != "0":
                return False
        if self.env_web_password:
            return False
        return bool(self.api_token and value and hmac.compare_digest(value, self.api_token))

    # --- 防暴力破解速率限制 ---

    def check_rate_limit(self, client_ip: str) -> tuple[bool, int]:
        """回傳 (是否允許嘗試, 剩餘封鎖秒數)。"""
        now = time.time()
        cutoff = now - RATE_LIMIT_WINDOW_SECONDS
        with self._lock:
            hist = [t for t in self._failed_attempts.get(client_ip, []) if t > cutoff]
            if hist:
                self._failed_attempts[client_ip] = hist
            elif client_ip in self._failed_attempts:
                del self._failed_attempts[client_ip]
            if len(hist) >= RATE_LIMIT_MAX_ATTEMPTS:
                retry_after = max(1, int(hist[0] + RATE_LIMIT_WINDOW_SECONDS - now))
                return False, retry_after
        return True, 0

    def record_login_failure(self, client_ip: str) -> int:
        now = time.time()
        cutoff = now - RATE_LIMIT_WINDOW_SECONDS
        with self._lock:
            hist = [t for t in self._failed_attempts.get(client_ip, []) if t > cutoff]
            hist.append(now)
            self._failed_attempts[client_ip] = hist
            return max(0, RATE_LIMIT_MAX_ATTEMPTS - len(hist))

    def clear_login_failures(self, client_ip: str) -> None:
        with self._lock:
            self._failed_attempts.pop(client_ip, None)

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            updated_at = int(self._state.get("updated_at") or 0)
        return {
            "auth_enabled": self.auth_enabled,
            "separated": self.is_separated,
            "password_source": self.password_source,
            "has_api_token": bool(self.api_token),
            "password_updated_at": updated_at,
        }
