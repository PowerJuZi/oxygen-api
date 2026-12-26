"""管理端接口：概览、邀请码、用户、令牌、日志、联动设置、模型管理、系统设置、审计。"""
from __future__ import annotations

import secrets
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from .. import bootstrap, config, db, security, services
from ..manager_client import ManagerClient, ManagerError, ManagerNotFound, manager
from .user import _build_logs, _query_logs, _list_tokens_for

router = APIRouter(prefix="/api/admin", tags=["admin"])


# ================================================================ 概览


@router.get("/overview")
async def overview(user: dict = Depends(security.require_admin)) -> dict:
    ts = services.day_start()
    today = db.query_one(
        "SELECT COUNT(*) AS n, COALESCE(SUM(total_tokens), 0) AS t, COALESCE(SUM(credit), 0) AS c "
        "FROM usage_logs WHERE ts >= ?", (ts,),
    ) or {}
    total = db.query_one(
        "SELECT COUNT(*) AS n, COALESCE(SUM(total_tokens), 0) AS t, COALESCE(SUM(credit), 0) AS c FROM usage_logs"
    ) or {}
    users = db.query_one("SELECT COUNT(*) AS n, COALESCE(SUM(enabled), 0) AS active FROM users") or {}
    tokens = db.query_one("SELECT COUNT(*) AS n, COALESCE(SUM(enabled), 0) AS active FROM tokens") or {}
    invites = db.query_one("SELECT COUNT(*) AS n FROM invites") or {}
    credit_rows = db.query(
        "SELECT u.quota_credit AS quota, COALESCE(SUM(t.used_credit), 0) AS used_credit "
        "FROM users u LEFT JOIN tokens t ON t.user_id = u.id GROUP BY u.id"
    )
    credit_quota_total = 0.0
    credit_used_total = 0.0
    credit_remaining_total = 0.0
    unlimited_users = 0
    for r in credit_rows:
        q = float(r.get("quota") or 0)
        used = float(r.get("used_credit") or 0)
        credit_used_total += used
        if q > 0:
            credit_quota_total += q
            credit_remaining_total += max(0.0, q - used)
        else:
            unlimited_users += 1
    credits_summary = {
        "quota_total": round(credit_quota_total, 6),
        "used_total": round(credit_used_total, 6),
        "remaining_total": round(credit_remaining_total, 6),
        "unlimited_users": unlimited_users,
        "quota_exhausted_users": sum(
            1 for r in credit_rows
            if float(r.get("quota") or 0) > 0 and float(r.get("used_credit") or 0) >= float(r.get("quota") or 0)
        ),
    }
    health = await manager.health(1.5)
    connected = False
    detail = health.get("message") or ""
    if health.get("ok"):
        if not manager.cfg()[2]:
            detail = "Oxygen 号池在线，但尚未配置管理员连接"
        else:
            try:
                await manager.list_keys()
                connected = True
                detail = "已连接"
            except ManagerError as exc:
                detail = exc.message
    return {
        "users": {"total": int(users.get("n") or 0), "active": int(users.get("active") or 0)},
        "tokens": {"total": int(tokens.get("n") or 0), "active": int(tokens.get("active") or 0)},
        "invites": {"total": int(invites.get("n") or 0)},
        "today": {"requests": int(today.get("n") or 0), "tokens": int(today.get("t") or 0),
                  "credit": round(float(today.get("c") or 0), 6)},
        "total": {"requests": int(total.get("n") or 0), "tokens": int(total.get("t") or 0),
                  "credit": round(float(total.get("c") or 0), 6)},
        "credits": credits_summary,
        "manager": {
            "url": db.get_setting("manager_base_url", config.DEFAULT_MANAGER_URL),
            "health": health,
            "connected": connected,
            "detail": detail,
        },
    }


# ================================================================ 邀请码

_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _gen_invite_code() -> str:
    def part(n: int) -> str:
        return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(n))
    return f"WBR-{part(4)}-{part(4)}"


class InviteIn(BaseModel):
    max_uses: int = 1
    expires_at: int | None = None
    grant_credit: float = 0
    grant_tokens: int = 0
    daily_quota: int = 0
    note: str = ""


class InvitePatchIn(BaseModel):
    enabled: bool | None = None
    max_uses: int | None = None
    expires_at: int | None = None
    note: str | None = None


def _invite_status(inv: dict) -> str:
    if not inv["enabled"]:
        return "disabled"
    if inv["expires_at"] and int(inv["expires_at"]) < db.now_ts():
        return "expired"
    if int(inv["max_uses"]) > 0 and int(inv["used_count"]) >= int(inv["max_uses"]):
        return "used_up"
    return "active"


def _invite_public(inv: dict) -> dict:
    out = dict(inv)
    out["enabled"] = bool(inv["enabled"])
    out["status"] = _invite_status(inv)
    return out


@router.get("/invites")
def list_invites(user: dict = Depends(security.require_admin)) -> dict:
    rows = db.query("SELECT * FROM invites ORDER BY id DESC")
    return {"items": [_invite_public(r) for r in rows]}


@router.post("/invites")
def create_invite(body: InviteIn, request: Request, user: dict = Depends(security.require_admin)) -> dict:
    if body.max_uses < 1 or body.max_uses > 100000:
        raise HTTPException(status_code=400, detail="可使用次数需为 1–100000（留 0 不代表不限次）")
    if body.grant_credit < 0 or body.grant_credit > 1e9:
        raise HTTPException(status_code=400, detail="赠送积分额度不合法")
    if body.grant_tokens < 0 or body.daily_quota < 0:
        raise HTTPException(status_code=400, detail="额度不能为负数")
    expires_at = int(body.expires_at) if body.expires_at and body.expires_at > 0 else None
    if expires_at is not None and expires_at <= db.now_ts():
        raise HTTPException(status_code=400, detail="过期时间必须晚于当前时间")
    note = (body.note or "").strip()[:120]
    now = db.now_ts()
    code = ""
    for _ in range(5):
        code = _gen_invite_code()
        try:
            inv_id = db.execute(
                "INSERT INTO invites(code, max_uses, used_count, expires_at, grant_credit, grant_tokens, daily_quota, "
                "note, enabled, created_by, created_at) VALUES (?, ?, 0, ?, ?, ?, ?, ?, 1, ?, ?)",
                (code, int(body.max_uses), expires_at, round(float(body.grant_credit), 6),
                 int(body.grant_tokens), int(body.daily_quota), note, int(user["id"]), now),
            )
            break
        except Exception:  # noqa: BLE001
            inv_id = 0
    if not inv_id:
        raise HTTPException(status_code=500, detail="生成邀请码失败，请重试")
    ip = security.client_ip(request)
    security.audit(user["username"], "create_invite", code,
                   f"次数={body.max_uses}；赠送积分={body.grant_credit}；赠送Token={body.grant_tokens}；来源 {ip}", ip=ip)
    row = db.query_one("SELECT * FROM invites WHERE id = ?", (inv_id,))
    return {"ok": True, "item": _invite_public(row or {})}


@router.patch("/invites/{invite_id}")
def patch_invite(invite_id: int, body: InvitePatchIn, user: dict = Depends(security.require_admin)) -> dict:
    inv = db.query_one("SELECT * FROM invites WHERE id = ?", (invite_id,))
    if not inv:
        raise HTTPException(status_code=404, detail="邀请码不存在")
    patch = body.model_dump(exclude_unset=True)
    sets: list[str] = []
    vals: list[Any] = []
    if "enabled" in patch and patch["enabled"] is not None:
        sets.append("enabled = ?")
        vals.append(1 if patch["enabled"] else 0)
    if "max_uses" in patch and patch["max_uses"] is not None:
        if patch["max_uses"] < 1:
            raise HTTPException(status_code=400, detail="可使用次数不能小于 1")
        sets.append("max_uses = ?")
        vals.append(int(patch["max_uses"]))
    if "expires_at" in patch:
        v = patch["expires_at"]
        sets.append("expires_at = ?")
        vals.append(int(v) if v and int(v) > 0 else None)
    if "note" in patch and patch["note"] is not None:
        sets.append("note = ?")
        vals.append(str(patch["note"]).strip()[:120])
    if sets:
        vals.append(invite_id)
        db.execute(f"UPDATE invites SET {', '.join(sets)} WHERE id = ?", tuple(vals))
    row = db.query_one("SELECT * FROM invites WHERE id = ?", (invite_id,))
    return {"ok": True, "item": _invite_public(row or inv)}


@router.delete("/invites/{invite_id}")
def delete_invite(invite_id: int, request: Request, user: dict = Depends(security.require_admin)) -> dict:
    inv = db.query_one("SELECT * FROM invites WHERE id = ?", (invite_id,))
    if not inv:
        raise HTTPException(status_code=404, detail="邀请码不存在")
    db.execute("DELETE FROM invites WHERE id = ?", (invite_id,))
    security.audit(user["username"], "delete_invite", inv["code"], f"来源 {security.client_ip(request)}",
                   ip=security.client_ip(request))
    return {"ok": True}


# ================================================================ 用户


def _admin_user_public(row: dict) -> dict:
    uid = int(row["id"])
    agg = services.user_aggregate(uid)
    qc = float(row["quota_credit"] or 0)
    qt = int(row["quota_tokens"] or 0)
    return {
        "id": uid,
        "username": row["username"],
        "role": row["role"],
        "enabled": bool(row["enabled"]),
        "quota_credit": qc,
        "quota_tokens": qt,
        "daily_quota": int(row["daily_quota"] or 0),
        "remaining_credit": round(max(0.0, qc - agg["used_credit"]), 6) if qc > 0 else None,
        "remaining_tokens": max(0, qt - agg["used_tokens"]) if qt > 0 else None,
        "used_credit": agg["used_credit"],
        "used_tokens": agg["used_tokens"],
        "today_tokens": agg["today_tokens"],
        "today_requests": agg["today_requests"],
        "token_count": agg["token_count"],
        "active_token_count": agg["active_token_count"],
        "invite_code": row.get("invite_code") or "",
        "note": row.get("note") or "",
        "created_at": int(row["created_at"]),
        "last_login_at": row.get("last_login_at"),
    }


@router.get("/users")
def list_users(q: str = "", user: dict = Depends(security.require_admin)) -> dict:
    if q.strip():
        rows = db.query("SELECT * FROM users WHERE username LIKE ? ORDER BY id DESC", (f"%{q.strip()[:32]}%",))
    else:
        rows = db.query("SELECT * FROM users ORDER BY id DESC")
    return {"items": [_admin_user_public(r) for r in rows]}


class UserPatchIn(BaseModel):
    role: str | None = None
    enabled: bool | None = None
    quota_credit: float | None = None
    quota_tokens: int | None = None
    daily_quota: int | None = None
    note: str | None = None


@router.patch("/users/{user_id}")
def patch_user(user_id: int, body: UserPatchIn, request: Request, admin: dict = Depends(security.require_admin)) -> dict:
    row = db.query_one("SELECT * FROM users WHERE id = ?", (user_id,))
    if not row:
        raise HTTPException(status_code=404, detail="用户不存在")
    patch = body.model_dump(exclude_unset=True)
    is_self = int(row["id"]) == int(admin["id"])
    sets: list[str] = []
    vals: list[Any] = []
    if "role" in patch and patch["role"] is not None:
        if patch["role"] not in ("user", "admin"):
            raise HTTPException(status_code=400, detail="角色只能是 user 或 admin")
        if row["role"] == "admin" and patch["role"] != "admin":
            if is_self:
                raise HTTPException(status_code=400, detail="不能取消自己的管理员权限")
            admins = int(db.scalar("SELECT COUNT(*) FROM users WHERE role = 'admin' AND enabled = 1", (), 0) or 0)
            if admins <= 1:
                raise HTTPException(status_code=400, detail="至少需要保留一名管理员")
        sets.append("role = ?")
        vals.append(patch["role"])
    if "enabled" in patch and patch["enabled"] is not None:
        if is_self and not patch["enabled"]:
            raise HTTPException(status_code=400, detail="不能停用自己")
        sets.append("enabled = ?")
        vals.append(1 if patch["enabled"] else 0)
    if "quota_credit" in patch and patch["quota_credit"] is not None:
        if patch["quota_credit"] < 0:
            raise HTTPException(status_code=400, detail="积分额度不能为负")
        sets.append("quota_credit = ?")
        vals.append(round(float(patch["quota_credit"]), 6))
    if "quota_tokens" in patch and patch["quota_tokens"] is not None:
        if patch["quota_tokens"] < 0:
            raise HTTPException(status_code=400, detail="Token 额度不能为负")
        sets.append("quota_tokens = ?")
        vals.append(int(patch["quota_tokens"]))
    if "daily_quota" in patch and patch["daily_quota"] is not None:
        if patch["daily_quota"] < 0:
            raise HTTPException(status_code=400, detail="每日上限不能为负")
        sets.append("daily_quota = ?")
        vals.append(int(patch["daily_quota"]))
    if "note" in patch and patch["note"] is not None:
        sets.append("note = ?")
        vals.append(str(patch["note"]).strip()[:120])
    if sets:
        vals.append(user_id)
        db.execute(f"UPDATE users SET {', '.join(sets)} WHERE id = ?", tuple(vals))
        security.audit(admin["username"], "update_user", row["username"],
                       f"更新字段 {', '.join(k for k in patch.keys())}；来源 {security.client_ip(request)}",
                       ip=security.client_ip(request))
    fresh = db.query_one("SELECT * FROM users WHERE id = ?", (user_id,)) or row
    return {"ok": True, "item": _admin_user_public(fresh)}


class UserPasswordIn(BaseModel):
    new_password: str = ""


@router.post("/users/{user_id}/password")
def reset_user_password(user_id: int, body: UserPasswordIn, request: Request,
                        admin: dict = Depends(security.require_admin)) -> dict:
    row = db.query_one("SELECT * FROM users WHERE id = ?", (user_id,))
    if not row:
        raise HTTPException(status_code=404, detail="用户不存在")
    pwd = body.new_password or ""
    if not (6 <= len(pwd) <= 128):
        raise HTTPException(status_code=400, detail="新密码长度需为 6–128 位")
    db.execute(
        "UPDATE users SET pwd_hash = ?, sv = sv + 1 WHERE id = ?",
        (security.hash_password(pwd), user_id),
    )
    security.audit(admin["username"], "reset_user_password", row["username"],
                   f"来源 {security.client_ip(request)}", ip=security.client_ip(request))
    return {"ok": True}


@router.delete("/users/{user_id}")
async def delete_user(user_id: int, request: Request, admin: dict = Depends(security.require_admin)) -> dict:
    row = db.query_one("SELECT * FROM users WHERE id = ?", (user_id,))
    if not row:
        raise HTTPException(status_code=404, detail="用户不存在")
    if int(row["id"]) == int(admin["id"]):
        raise HTTPException(status_code=400, detail="不能删除自己")
    if row["role"] == "admin":
        admins = int(db.scalar("SELECT COUNT(*) FROM users WHERE role = 'admin' AND enabled = 1", (), 0) or 0)
        if admins <= 1:
            raise HTTPException(status_code=400, detail="至少需要保留一名管理员")
    tokens = db.query("SELECT * FROM tokens WHERE user_id = ?", (user_id,))
    for t in tokens:
        await services.revoke_manager_key(t)
    db.execute("DELETE FROM users WHERE id = ?", (user_id,))
    security.audit(admin["username"], "delete_user", row["username"],
                   f"同时删除 {len(tokens)} 把令牌及其上游密钥；来源 {security.client_ip(request)}",
                   ip=security.client_ip(request))
    return {"ok": True}


# ================================================================ 全部令牌


@router.get("/tokens")
async def admin_tokens(user: dict = Depends(security.require_admin)) -> dict:
    rows = db.query(
        "SELECT t.*, u.username AS username FROM tokens t LEFT JOIN users u ON u.id = t.user_id ORDER BY t.id DESC"
    )
    await __import__("asyncio").gather(*[services.sync_token_usage(int(r["id"]), force=False) for r in rows], return_exceptions=True)
    rows = db.query(
        "SELECT t.*, u.username AS username FROM tokens t LEFT JOIN users u ON u.id = t.user_id ORDER BY t.id DESC"
    )
    items = []
    for r in rows:
        item = services.token_public(r, services.today_tokens_of_token(int(r["id"])))
        item["username"] = r.get("username") or ""
        items.append(item)
    return {"items": items}


@router.patch("/tokens/{token_id}")
async def admin_patch_token(token_id: int, body: dict, request: Request,
                            admin: dict = Depends(security.require_admin)) -> dict:
    row = db.query_one("SELECT * FROM tokens WHERE id = ?", (token_id,))
    if not row:
        raise HTTPException(status_code=404, detail="令牌不存在")
    allowed = {"name", "enabled", "quota_credit", "quota_tokens", "daily_quota", "expires_at", "models"}
    patch = {k: v for k, v in (body or {}).items() if k in allowed}
    try:
        fields = services.validate_token_fields(patch, partial=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    row = services.apply_token_patch(row, fields)
    ok, warning = await services.push_manager_key(token_id)
    row = db.query_one("SELECT * FROM tokens WHERE id = ?", (token_id,)) or row
    security.audit(admin["username"], "admin_update_token", f"#{token_id} {row['name']}",
                   f"更新字段 {', '.join(fields.keys())}；上游同步 {'成功' if ok else '失败'}；来源 {security.client_ip(request)}",
                   ip=security.client_ip(request))
    return {
        "ok": True,
        "item": services.token_public(row, services.today_tokens_of_token(token_id)),
        "warning": None if ok else f"本地已保存，但同步到 Oxygen 号池失败：{warning}",
    }


@router.delete("/tokens/{token_id}")
async def admin_delete_token(token_id: int, request: Request, admin: dict = Depends(security.require_admin)) -> dict:
    row = db.query_one("SELECT * FROM tokens WHERE id = ?", (token_id,))
    if not row:
        raise HTTPException(status_code=404, detail="令牌不存在")
    await services.revoke_manager_key(row)
    db.execute("DELETE FROM tokens WHERE id = ?", (token_id,))
    security.audit(admin["username"], "admin_delete_token", f"#{token_id} {row['name']}",
                   f"来源 {security.client_ip(request)}", ip=security.client_ip(request))
    return {"ok": True}


@router.post("/tokens/{token_id}/reset-usage")
async def admin_reset_token_usage(token_id: int, request: Request, admin: dict = Depends(security.require_admin)) -> dict:
    row = db.query_one("SELECT * FROM tokens WHERE id = ?", (token_id,))
    if not row:
        raise HTTPException(status_code=404, detail="令牌不存在")
    if row.get("manager_key_id"):
        try:
            r = await manager._request("POST", f"/api/keys/{int(row['manager_key_id'])}/reset-usage")
            if r.status_code >= 400:
                raise ManagerError(f"重置失败（HTTP {r.status_code}）")
        except ManagerError as exc:
            raise HTTPException(status_code=502, detail=f"重置 Oxygen 号池密钥用量失败：{exc}") from None
    db.execute("UPDATE tokens SET used_credit = 0, used_tokens = 0, daily_used_tokens = 0 WHERE id = ?", (token_id,))
    security.audit(admin["username"], "reset_token_usage", f"#{token_id} {row['name']}",
                   f"来源 {security.client_ip(request)}", ip=security.client_ip(request))
    return {"ok": True}


# ================================================================ 日志


@router.get("/logs")
def admin_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=100),
    username: str | None = None,
    token_id: int | None = None,
    model: str | None = None,
    status: str | None = None,
    user: dict = Depends(security.require_admin),
) -> dict:
    where = "1 = 1"
    params: list[Any] = []
    if username and username.strip():
        where += " AND u.username LIKE ?"
        params.append(f"%{username.strip()[:32]}%")
    return _build_logs(where, params, page, page_size, token_id, model, status)


# ================================================================ 联动（Oxygen 号池）


class IntegrationIn(BaseModel):
    manager_base_url: str = ""
    manager_admin_username: str = "admin"
    manager_admin_password: str | None = None


async def _integration_state() -> dict:
    base, uname, pwd = manager.cfg()
    health = await manager.health(1.5)
    connected = False
    detail = health.get("message") or ""
    if health.get("ok"):
        if not pwd:
            detail = "Oxygen 号池在线，但尚未配置管理员连接"
        else:
            try:
                await manager.list_keys()
                connected = True
                detail = "已连接，管理会话正常"
            except ManagerError as exc:
                detail = exc.message
    cfg = services.models_config()
    linked = db.query(
        "SELECT t.id, t.name, t.enabled, t.manager_key_id, t.manager_key_plain, u.username "
        "FROM tokens t LEFT JOIN users u ON u.id = t.user_id WHERE t.manager_key_id IS NOT NULL ORDER BY t.id DESC"
    )
    linked_items = [{
        "token_id": int(r["id"]),
        "name": r["name"],
        "username": r.get("username") or "",
        "enabled": bool(r["enabled"]),
        "manager_key_id": r["manager_key_id"],
        "manager_key_name": services.manager_key_name(int(r["id"]), r.get("username") or "", r["name"]),
        "has_plain": bool(r.get("manager_key_plain")),
    } for r in linked]
    return {
        "manager_base_url": base,
        "manager_admin_username": uname,
        "has_password": bool(pwd),
        "health": health,
        "connected": connected,
        "detail": detail,
        "models_count": len(cfg["cache"]),
        "models_cache_at": services.models_cache_at(),
        "linked": linked_items,
    }


@router.get("/integration")
async def get_integration(user: dict = Depends(security.require_admin)) -> dict:
    return await _integration_state()


@router.put("/integration")
async def put_integration(body: IntegrationIn, request: Request, admin: dict = Depends(security.require_admin)) -> dict:
    base = (body.manager_base_url or "").strip().rstrip("/")
    if not (base.startswith("http://") or base.startswith("https://")):
        raise HTTPException(status_code=400, detail="上游地址需以 http:// 或 https:// 开头")
    uname = (body.manager_admin_username or "").strip() or "admin"
    pwd = body.manager_admin_password or ""
    if not pwd:
        pwd = db.get_setting("manager_admin_password", "")
    if not pwd:
        raise HTTPException(status_code=400, detail="请填写 Oxygen 号池管理员密码")
    res = await ManagerClient.login(base, uname, pwd)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=f"连接失败：{res.get('message')}")
    db.set_setting("manager_base_url", base)
    db.set_setting("manager_admin_username", uname)
    db.set_setting("manager_admin_password", pwd)
    manager.reset_session()
    security.audit(admin["username"], "save_integration", base, f"用户名={uname}；来源 {security.client_ip(request)}",
                   ip=security.client_ip(request))
    return {"ok": True, "message": "连接成功", "state": await _integration_state()}


@router.post("/integration/test")
async def test_integration(user: dict = Depends(security.require_admin)) -> dict:
    base, uname, pwd = manager.cfg()
    health = await manager.health(2.0)
    if not health.get("ok"):
        return {"ok": False, "message": f"Oxygen 号池不可达：{health.get('message')}"}
    if not pwd:
        return {"ok": False, "message": "尚未配置管理员密码"}
    res = await ManagerClient.login(base, uname, pwd)
    if res.get("ok"):
        manager.reset_session()
        return {"ok": True, "message": "Oxygen 号池在线，管理员登录成功"}
    return {"ok": False, "message": res.get("message") or "登录失败"}


@router.post("/integration/auto")
async def auto_integration(request: Request, admin: dict = Depends(security.require_admin)) -> dict:
    res = await bootstrap.auto_connect_manager(force=True)
    security.audit(admin["username"], "auto_connect", "manager", res.get("message") or "",
                   ip=security.client_ip(request))
    return res


@router.post("/integration/sync-models")
async def sync_models(request: Request, admin: dict = Depends(security.require_admin)) -> dict:
    try:
        items, source = await services.fetch_manager_models()
    except ManagerError as exc:
        raise HTTPException(status_code=502, detail=f"同步模型失败：{exc}") from None
    seen: set[str] = set()
    cache: list[dict] = []
    for m in items:
        mid = str(m.get("id") or "")
        if not mid or mid in seen:
            continue
        seen.add(mid)
        entry = {
            "id": mid,
            "owned_by": str(m.get("owned_by") or "workbuddy"),
            "created": int(m.get("created") or 0),
        }
        for k in ManagerClient._CAP_KEYS:
            if m.get(k) is not None:
                entry[k] = m[k]
        cache.append(entry)
    db.set_json("models_cache", cache)
    db.set_setting("models_cache_at", str(db.now_ts()))
    security.audit(admin["username"], "sync_models", f"{len(cache)} 个模型", f"来源={source}；来源IP {security.client_ip(request)}",
                   ip=security.client_ip(request))
    return {"ok": True, "count": len(cache), "source": source, "models": cache}


@router.get("/manager-accounts")
async def manager_accounts(user: dict = Depends(security.require_admin)) -> dict:
    """上游号池：每个纳管账号的积分余额 + 汇总（来自 Oxygen 号池 /api/accounts）。"""
    try:
        data = await manager.list_accounts()
    except ManagerError as exc:
        raise HTTPException(status_code=502, detail=f"读取 Oxygen 号池账号列表失败：{exc}") from None
    accounts = data.get("accounts") if isinstance(data, dict) else None
    rows: list[dict] = []
    total_credits = 0
    synced = 0
    for a in accounts or []:
        if not isinstance(a, dict):
            continue
        credits = a.get("credits")
        credits_int = int(credits) if isinstance(credits, (int, float)) else None
        if credits_int is not None:
            total_credits += credits_int
            synced += 1
        uid = str(a.get("uid") or "")
        rows.append({
            "uid_masked": (uid[:6] + "…" + uid[-4:]) if len(uid) > 12 else (uid or "—"),
            "nickname": str(a.get("nickname") or "未命名"),
            "realm": str(a.get("realm") or "cn"),
            "credits": credits_int,
            "is_expired": bool(a.get("is_expired")),
            "disabled": bool(a.get("disabled_by_panel") or a.get("disabled")),
            "cooling": bool(a.get("cooling")),
            "needs_relogin": bool(a.get("needs_relogin")),
            "in_pool": bool(a.get("in_pool", False)),
            "note": str(a.get("note") or ""),
        })
    rows.sort(key=lambda r: (r["credits"] is None, -(r["credits"] or 0), r["nickname"]))
    return {
        "count": len(rows),
        "synced": synced,
        "total_credits": total_credits,
        "pool_available": bool(data.get("pool_available")) if isinstance(data, dict) else False,
        "accounts": rows,
    }


@router.get("/manager-keys")
async def manager_keys(user: dict = Depends(security.require_admin)) -> dict:
    """上游网关密钥列表（只读概览，用于核对中转站令牌与上游密钥的映射）。"""
    try:
        rows = await manager.list_keys()
    except ManagerError as exc:
        raise HTTPException(status_code=502, detail=f"读取 Oxygen 号池密钥列表失败：{exc}") from None
    out = []
    for k in rows:
        if not isinstance(k, dict):
            continue
        out.append({
            "id": k.get("id"),
            "name": k.get("name"),
            "enabled": bool(k.get("enabled", True)),
            "prefix": k.get("prefix") or "",
            "used_tokens": int(k.get("used_tokens") or 0),
            "used_credit": round(float(k.get("used_credit") or 0), 6),
            "quota": int(k.get("quota") or 0),
            "quota_credit": float(k.get("quota_credit") or 0),
            "last_used_at": k.get("last_used_at"),
            "created_at": k.get("created_at"),
        })
    out.sort(key=lambda r: (r["id"] is None, -(int(r["id"] or 0))))
    return {"items": out}


# ================================================================ 模型管理


class ModelsAdminIn(BaseModel):
    mode: str = "all"
    whitelist: list[str] = []


@router.get("/models")
def admin_get_models(user: dict = Depends(security.require_admin)) -> dict:
    cfg = services.models_config()
    return {
        "mode": cfg["mode"],
        "whitelist": cfg["whitelist"],
        "cache": cfg["cache"],
        "cache_at": services.models_cache_at(),
    }


@router.put("/models")
def admin_put_models(body: ModelsAdminIn, request: Request, admin: dict = Depends(security.require_admin)) -> dict:
    if body.mode not in ("all", "whitelist"):
        raise HTTPException(status_code=400, detail="模式只能是 all 或 whitelist")
    clean: list[str] = []
    for m in body.whitelist or []:
        s = str(m).strip()
        if s and s not in clean:
            clean.append(s[:128])
    if body.mode == "whitelist" and not clean:
        raise HTTPException(status_code=400, detail="白名单模式至少需要填写一个模型 ID")
    db.set_setting("models_mode", body.mode)
    db.set_json("models_whitelist", clean)
    security.audit(admin["username"], "update_models", body.mode, f"白名单 {len(clean)} 个；来源 {security.client_ip(request)}",
                   ip=security.client_ip(request))
    return {"ok": True, "mode": body.mode, "whitelist": clean}


# ================================================================ 系统设置


class SettingsIn(BaseModel):
    site_name: str = ""
    announcement: str = ""
    registration_open: bool = True
    relay_public_url: str = ""


@router.get("/settings")
def get_settings(user: dict = Depends(security.require_admin)) -> dict:
    return {
        "site_name": db.get_setting("site_name", config.SITE_NAME),
        "announcement": db.get_setting("announcement", ""),
        "registration_open": db.get_setting("registration_open", "1") == "1",
        "relay_public_url": db.get_setting("relay_public_url", ""),
    }


@router.put("/settings")
def put_settings(body: SettingsIn, request: Request, admin: dict = Depends(security.require_admin)) -> dict:
    site_name = (body.site_name or "").strip()[:40]
    if not site_name:
        raise HTTPException(status_code=400, detail="站点名称不能为空")
    announcement = (body.announcement or "").strip()[:500]
    public_url = (body.relay_public_url or "").strip().rstrip("/")[:200]
    if public_url and not (public_url.startswith("http://") or public_url.startswith("https://")):
        raise HTTPException(status_code=400, detail="对外访问地址需以 http:// 或 https:// 开头")
    db.set_setting("site_name", site_name)
    db.set_setting("announcement", announcement)
    db.set_setting("registration_open", "1" if body.registration_open else "0")
    db.set_setting("relay_public_url", public_url)
    security.audit(admin["username"], "update_settings", site_name,
                   f"开放注册={'是' if body.registration_open else '否'}；来源 {security.client_ip(request)}",
                   ip=security.client_ip(request))
    return {"ok": True}


# ================================================================ 审计日志


@router.get("/audit")
def audit_logs(user: dict = Depends(security.require_admin), limit: int = Query(100, ge=1, le=500)) -> dict:
    rows = db.query("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,))
    return {"items": rows}
