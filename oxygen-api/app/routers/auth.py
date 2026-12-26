"""注册（邀请码）/ 登录 / 会话。"""
from __future__ import annotations

import re
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .. import config, db, security, services

router = APIRouter(prefix="/api", tags=["auth"])

USERNAME_RE = re.compile(r"^[a-z0-9_-]{3,24}$")
CODE_RE = re.compile(r"^[A-Za-z0-9-]{4,40}$")


class RegisterIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)
    invite_code: str = Field(max_length=64)


class LoginIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


class PasswordIn(BaseModel):
    old_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


def _check_username(raw: str) -> str:
    username = (raw or "").strip().lower()
    if not USERNAME_RE.match(username):
        raise HTTPException(status_code=400, detail="用户名需为 3–24 位，仅限字母、数字、下划线、连字符")
    return username


def _check_password(raw: str, label: str = "密码") -> str:
    password = raw or ""
    if not (6 <= len(password) <= 128):
        raise HTTPException(status_code=400, detail=f"{label}长度需为 6–128 位")
    return password


def _meta() -> dict:
    return {
        "site_name": db.get_setting("site_name", config.SITE_NAME) or config.SITE_NAME,
        "announcement": db.get_setting("announcement", ""),
        "registration_open": db.get_setting("registration_open", "1") == "1",
        "public_base_url": (db.get_setting("relay_public_url", "") or config.PUBLIC_BASE_URL or "").rstrip("/"),
        "version": config.VERSION,
    }


@router.get("/meta")
def meta() -> dict:
    return _meta()


@router.post("/auth/register")
def register(body: RegisterIn, request: Request, response: Response) -> dict:
    ip = security.client_ip(request)
    if security.rate_peek("register", ip, 10, 600):
        raise HTTPException(status_code=429, detail="注册尝试过于频繁，请稍后再试")

    if db.get_setting("registration_open", "1") != "1":
        raise HTTPException(status_code=403, detail="当前已关闭注册")

    username = _check_username(body.username)
    password = _check_password(body.password, "密码")
    code = (body.invite_code or "").strip().upper()
    if not CODE_RE.match(code):
        security.rate_record("register", ip, 600)
        raise HTTPException(status_code=400, detail="邀请码格式不正确")

    now = db.now_ts()
    pwd_hash = security.hash_password(password)
    try:
        with db.tx() as conn:
            row = conn.execute("SELECT * FROM invites WHERE code = ?", (code,)).fetchone()
            if not row:
                raise HTTPException(status_code=400, detail="邀请码无效")
            inv = dict(row)
            if not inv["enabled"]:
                raise HTTPException(status_code=400, detail="该邀请码已被停用")
            if inv["expires_at"] and now > int(inv["expires_at"]):
                raise HTTPException(status_code=400, detail="该邀请码已过期")
            if int(inv["max_uses"]) > 0 and int(inv["used_count"]) >= int(inv["max_uses"]):
                raise HTTPException(status_code=400, detail="该邀请码使用次数已用完")
            upd = conn.execute(
                "UPDATE invites SET used_count = used_count + 1 "
                "WHERE id = ? AND enabled = 1 AND (max_uses = 0 OR used_count < max_uses)",
                (int(inv["id"]),),
            )
            if upd.rowcount != 1:
                raise HTTPException(status_code=400, detail="该邀请码使用次数已用完")
            try:
                cur = conn.execute(
                    "INSERT INTO users(username, pwd_hash, role, enabled, quota_credit, quota_tokens, daily_quota, "
                    "sv, invite_code, created_at) VALUES (?, ?, 'user', 1, ?, ?, ?, 1, ?, ?)",
                    (
                        username, pwd_hash,
                        float(inv["grant_credit"] or 0), int(inv["grant_tokens"] or 0),
                        int(inv["daily_quota"] or 0), code, now,
                    ),
                )
            except sqlite3.IntegrityError:
                raise HTTPException(status_code=409, detail="该用户名已被注册") from None
            user_id = int(cur.lastrowid)
    except HTTPException as exc:
        if exc.status_code == 400:
            security.rate_record("register", ip, 600)
        raise

    user = db.query_one("SELECT * FROM users WHERE id = ?", (user_id,))
    assert user is not None
    db.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now, user_id))
    user = db.query_one("SELECT * FROM users WHERE id = ?", (user_id,)) or user
    security.set_session_cookie(response, user, request)
    security.audit(username, "register", username, f"邀请码 {code}；来源 {ip}", ip=ip)
    return {"ok": True, "user": services.profile(user)}


@router.post("/auth/login")
def login(body: LoginIn, request: Request, response: Response) -> dict:
    ip = security.client_ip(request)
    username = (body.username or "").strip().lower()
    password = body.password or ""

    key_user = f"{ip}|{username}"
    if security.rate_peek("login", key_user, 12, 600) or security.rate_peek("login_ip", ip, 40, 600):
        raise HTTPException(status_code=429, detail="登录失败次数过多，请 10 分钟后再试")

    user = db.query_one("SELECT * FROM users WHERE username = ?", (username,))
    if user:
        ok = security.verify_password(password, user["pwd_hash"])
    else:
        security.dummy_verify(password)
        ok = False
    if not ok:
        security.rate_record("login", key_user, 600)
        security.rate_record("login_ip", ip, 600)
        security.audit(username or "(空)", "login_failed", username, f"来源 {ip}", ip=ip)
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    if not user["enabled"]:
        raise HTTPException(status_code=403, detail="该账号已被停用，请联系管理员")
    security.rate_clear("login", key_user)
    now = db.now_ts()
    db.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now, int(user["id"])))
    user = db.query_one("SELECT * FROM users WHERE id = ?", (int(user["id"]),)) or user
    security.set_session_cookie(response, user, request)
    security.audit(user["username"], "login", user["username"], f"来源 {ip}", ip=ip)
    return {"ok": True, "user": services.profile(user)}


@router.post("/auth/logout")
def logout(response: Response) -> dict:
    security.clear_session_cookie(response)
    return {"ok": True}


@router.get("/auth/me")
def me(user: dict = Depends(security.current_user)) -> dict:
    return {"user": services.profile(user)}


@router.post("/auth/password")
def change_password(body: PasswordIn, request: Request, response: Response,
                    user: dict = Depends(security.current_user)) -> dict:
    if not security.verify_password(body.old_password or "", user["pwd_hash"]):
        raise HTTPException(status_code=400, detail="原密码不正确")
    new_password = _check_password(body.new_password, "新密码")
    new_sv = int(user["sv"]) + 1
    db.execute(
        "UPDATE users SET pwd_hash = ?, sv = ? WHERE id = ?",
        (security.hash_password(new_password), new_sv, int(user["id"])),
    )
    fresh = db.query_one("SELECT * FROM users WHERE id = ?", (int(user["id"]),))
    assert fresh is not None
    security.set_session_cookie(response, fresh, request)
    security.audit(user["username"], "change_password", user["username"],
                   f"来源 {security.client_ip(request)}", ip=security.client_ip(request))
    return {"ok": True, "message": "密码已修改"}
