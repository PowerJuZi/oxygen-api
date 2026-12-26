"""认证、会话、密码哈希与基础限速。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time

from fastapi import Depends, HTTPException, Request, Response

from . import config, db

PBKDF2_ITERS = 260000
SESSION_MAX_AGE = config.SESSION_DAYS * 86400

# ---------------------------------------------------------------- 密码


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERS)
    return f"pbkdf2_sha256${PBKDF2_ITERS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters_s, salt_hex, hash_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iters_s)
        )
        return hmac.compare_digest(dk.hex(), hash_hex)
    except (ValueError, TypeError):
        return False


def dummy_verify(password: str) -> None:
    """用户不存在时也跑一遍 PBKDF2，避免响应时间暴露用户名是否存在。"""
    hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), b"workbuddy-relay-dummy", PBKDF2_ITERS)


# ---------------------------------------------------------------- 会话签名


def _secret() -> bytes:
    try:
        raw = config.SECRET_FILE.read_bytes().strip()
        if raw:
            return raw
    except OSError:
        pass
    key = secrets.token_bytes(32)
    try:
        config.SECRET_FILE.write_bytes(key)
    except OSError:
        pass
    return key


def ensure_secret() -> None:
    _secret()


def sign_session(user: dict) -> str:
    payload = {
        "uid": int(user["id"]),
        "sv": int(user["sv"]),
        "exp": int(time.time()) + SESSION_MAX_AGE,
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).rstrip(b"=")
    sig = hmac.new(_secret(), b64, hashlib.sha256).digest()
    return b64.decode("ascii") + "." + base64.urlsafe_b64encode(sig).rstrip(b"=").decode("ascii")


def verify_session(value: str) -> dict | None:
    try:
        b64, sig_b64 = value.split(".", 1)
        expected = hmac.new(_secret(), b64.encode("ascii"), hashlib.sha256).digest()
        given = base64.urlsafe_b64decode(sig_b64 + "=" * (-len(sig_b64) % 4))
        if not hmac.compare_digest(expected, given):
            return None
        payload = json.loads(base64.urlsafe_b64decode(b64 + "=" * (-len(b64) % 4)))
        if not isinstance(payload, dict):
            return None
        if int(payload.get("exp") or 0) < int(time.time()):
            return None
        return payload
    except Exception:  # noqa: BLE001
        return None


def set_session_cookie(response: Response, user: dict, request: Request) -> None:
    response.set_cookie(
        config.SESSION_COOKIE,
        sign_session(user),
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=cookie_secure(request),
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(config.SESSION_COOKIE, path="/")


def cookie_secure(request: Request) -> bool:
    setting = config.secure_cookie_setting()
    if setting == "1":
        return True
    if setting == "0":
        return False
    if request.url.scheme == "https":
        return True
    if config.TRUST_PROXY:
        proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
        if proto == "https":
            return True
    return False


# ---------------------------------------------------------------- 客户端 IP


def client_ip(request: Request) -> str:
    if config.TRUST_PROXY:
        xff = request.headers.get("x-forwarded-for", "")
        if xff:
            return xff.split(",")[0].strip()
        xri = request.headers.get("x-real-ip", "")
        if xri:
            return xri.strip()
    if request.client and request.client.host:
        return request.client.host
    return ""


# ---------------------------------------------------------------- 依赖


def current_user(request: Request) -> dict:
    raw = request.cookies.get(config.SESSION_COOKIE, "")
    if raw:
        payload = verify_session(raw)
        if payload:
            row = db.query_one("SELECT * FROM users WHERE id = ?", (payload.get("uid"),))
            if row and row["enabled"] and int(row["sv"]) == int(payload.get("sv") or 0):
                return row
    raise HTTPException(status_code=401, detail="未登录或会话已过期")


def require_admin(user: dict = Depends(current_user)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user


# ---------------------------------------------------------------- 简单限速（进程内）


_attempts: dict[str, list[float]] = {}
_attempts_lock = threading.Lock()


def _prune(key: str, window: float) -> list[float]:
    now = time.time()
    items = [t for t in _attempts.get(key, []) if now - t < window]
    _attempts[key] = items
    return items


def rate_peek(bucket: str, key: str, limit: int, window: float) -> bool:
    """已超过限制则返回 True。"""
    with _attempts_lock:
        return len(_prune(f"{bucket}:{key}", window)) >= limit


def rate_record(bucket: str, key: str, window: float) -> None:
    with _attempts_lock:
        items = _prune(f"{bucket}:{key}", window)
        items.append(time.time())


def rate_clear(bucket: str, key: str) -> None:
    with _attempts_lock:
        _attempts.pop(f"{bucket}:{key}", None)


# ---------------------------------------------------------------- 审计


def audit(actor: str, action: str, target: str = "", detail: str = "", ip: str = "") -> None:
    try:
        db.execute(
            "INSERT INTO audit_logs(ts, actor, action, target, detail, ip) VALUES (?,?,?,?,?,?)",
            (int(time.time()), str(actor)[:64], str(action)[:64], str(target)[:160], str(detail)[:600], str(ip)[:64]),
        )
    except Exception:  # noqa: BLE001
        pass
