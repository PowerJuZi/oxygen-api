"""用户侧接口：概览、我的令牌、模型、调用日志。"""
from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from .. import config, db, security, services
from ..manager_client import ManagerError

router = APIRouter(prefix="/api", tags=["user"])


class TokenCreateIn(BaseModel):
    name: str = ""
    quota_credit: float | None = 0
    quota_tokens: int | None = 0
    daily_quota: int | None = 0
    expires_at: int | None = None
    models: list[str] | None = None


class TokenPatchIn(BaseModel):
    name: str | None = None
    enabled: bool | None = None
    quota_credit: float | None = None
    quota_tokens: int | None = None
    daily_quota: int | None = None
    expires_at: int | None = None
    models: list[str] | None = None


# ---------------------------------------------------------------- 概览


@router.get("/dashboard")
async def dashboard(request: Request, user: dict = Depends(security.current_user)) -> dict:
    uid = int(user["id"])
    tokens = db.query("SELECT id FROM tokens WHERE user_id = ?", (uid,))
    await asyncio.gather(*[services.sync_token_usage(int(t["id"]), force=False) for t in tokens], return_exceptions=True)
    fresh = db.query_one("SELECT * FROM users WHERE id = ?", (uid,)) or user
    prof = services.profile(fresh)

    today = date.today()
    days = [(today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    rows = db.query(
        "SELECT strftime('%Y-%m-%d', ts, 'unixepoch', 'localtime') AS d, COUNT(*) AS n, "
        "COALESCE(SUM(total_tokens), 0) AS t, COALESCE(SUM(credit), 0) AS c "
        "FROM usage_logs WHERE user_id = ? AND ts >= ? GROUP BY d",
        (uid, services.day_start() - 6 * 86400),
    )
    by_day = {str(r["d"]): r for r in rows}
    series = []
    for d in days:
        r = by_day.get(d) or {}
        series.append({
            "date": d,
            "requests": int(r.get("n") or 0),
            "tokens": int(r.get("t") or 0),
            "credit": round(float(r.get("c") or 0), 6),
        })

    recent = _query_logs("l.user_id = ?", [uid], 1, 8)
    models = services.model_public_catalog()
    return {
        "profile": prof,
        "series": series,
        "recent_logs": recent["items"],
        "models_count": len(models),
        "base_url": _base_url(request),
    }
def _base_url(request: Request | None = None) -> str:
    configured = (db.get_setting("relay_public_url", "") or config.PUBLIC_BASE_URL or "").rstrip("/")
    if configured:
        return configured
    if request is not None:
        return f"{request.url.scheme}://{request.headers.get('host') or request.url.netloc}"
    return ""


# ---------------------------------------------------------------- 模型


@router.get("/models")
async def my_models(request: Request, user: dict = Depends(security.current_user)) -> dict:
    items = services.model_public_catalog()
    cfg = services.models_config()
    return {
        "items": items,
        "mode": cfg["mode"],
        "cache_at": services.models_cache_at(),
        "base_url": _base_url(request),
    }


# ---------------------------------------------------------------- 令牌


async def _list_tokens_for(user_id: int) -> list[dict]:
    rows = db.query("SELECT * FROM tokens WHERE user_id = ? ORDER BY id DESC", (user_id,))
    await asyncio.gather(*[services.sync_token_usage(int(r["id"]), force=False) for r in rows], return_exceptions=True)
    rows = db.query("SELECT * FROM tokens WHERE user_id = ? ORDER BY id DESC", (user_id,))
    return [services.token_public(r, services.today_tokens_of_token(int(r["id"]))) for r in rows]


@router.get("/tokens")
async def list_tokens(user: dict = Depends(security.current_user)) -> dict:
    items = await _list_tokens_for(int(user["id"]))
    return {"items": items}


@router.post("/tokens")
async def create_token(body: TokenCreateIn, request: Request, user: dict = Depends(security.current_user)) -> dict:
    ip = security.client_ip(request)
    data: dict[str, Any] = body.model_dump()
    if not (data.get("name") or "").strip():
        raise HTTPException(status_code=400, detail="请填写令牌名称")
    try:
        fields = services.validate_token_fields(data, partial=False)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    token_str = services.new_station_token()
    now = db.now_ts()
    try:
        with db.tx() as conn:
            cur = conn.execute(
                "INSERT INTO tokens(user_id, name, token, prefix, enabled, expires_at, quota_credit, quota_tokens, "
                "daily_quota, models, created_at) VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)",
                (
                    int(user["id"]), fields["name"], token_str, token_str[:12], fields.get("expires_at"),
                    float(fields.get("quota_credit") or 0), int(fields.get("quota_tokens") or 0),
                    int(fields.get("daily_quota") or 0),
                    json.dumps(fields.get("models") or [], ensure_ascii=False), now,
                ),
            )
            tid = int(cur.lastrowid)
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=500, detail="生成令牌失败，请重试") from None

    try:
        row = await services.provision_manager_key(tid)
    except ManagerError as exc:
        db.execute("DELETE FROM tokens WHERE id = ?", (tid,))
        raise HTTPException(
            status_code=503,
            detail="令牌签发服务暂时不可用，请稍后重试或联系管理员",
        ) from None

    refreshed = await services.sync_token_usage(tid, force=True) or row
    security.audit(user["username"], "create_token", f"#{tid} {fields['name']}",
                   f"Oxygen 号池密钥 id={refreshed.get('manager_key_id')}；来源 {ip}", ip=ip)
    return {
        "ok": True,
        "token": token_str,
        "item": services.token_public(refreshed, 0),
    }


def _own_token(token_id: int, user_id: int) -> dict:
    row = db.query_one("SELECT * FROM tokens WHERE id = ? AND user_id = ?", (token_id, user_id))
    if not row:
        raise HTTPException(status_code=404, detail="令牌不存在")
    return row


@router.patch("/tokens/{token_id}")
async def patch_token(token_id: int, body: TokenPatchIn, request: Request,
                      user: dict = Depends(security.current_user)) -> dict:
    row = _own_token(token_id, int(user["id"]))
    patch = body.model_dump(exclude_unset=True)
    try:
        fields = services.validate_token_fields(patch, partial=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    row = services.apply_token_patch(row, fields)
    ok, warning = await services.push_manager_key(token_id)
    row = db.query_one("SELECT * FROM tokens WHERE id = ?", (token_id,)) or row
    if fields:
        security.audit(user["username"], "update_token", f"#{token_id} {row['name']}",
                       f"更新字段 {', '.join(fields.keys())}；上游同步 {'成功' if ok else '失败'}；来源 {security.client_ip(request)}",
                       ip=security.client_ip(request))
    return {
        "ok": True,
        "item": services.token_public(row, services.today_tokens_of_token(token_id)),
        "warning": None if ok else "令牌已保存，但同步到上游服务失败，请稍后重试或联系管理员",
    }


@router.post("/tokens/{token_id}/reveal")
def reveal_token(token_id: int, request: Request, user: dict = Depends(security.current_user)) -> dict:
    row = _own_token(token_id, int(user["id"]))
    security.audit(user["username"], "reveal_token", f"#{token_id} {row['name']}",
                   f"来源 {security.client_ip(request)}", ip=security.client_ip(request))
    return {"ok": True, "token": row["token"]}


@router.delete("/tokens/{token_id}")
async def delete_token(token_id: int, request: Request, user: dict = Depends(security.current_user)) -> dict:
    row = _own_token(token_id, int(user["id"]))
    await services.revoke_manager_key(row)
    db.execute("DELETE FROM tokens WHERE id = ?", (token_id,))
    security.audit(user["username"], "delete_token", f"#{token_id} {row['name']}",
                   f"同步吊销 Oxygen 号池密钥 id={row.get('manager_key_id')}；来源 {security.client_ip(request)}",
                   ip=security.client_ip(request))
    return {"ok": True}


@router.post("/tokens/{token_id}/reset-usage")
def reset_token_usage(token_id: int, request: Request, user: dict = Depends(security.require_admin)) -> dict:
    raise HTTPException(status_code=501, detail="该令牌的用量已同步锁定，请联系管理员重置对应密钥用量")


# ---------------------------------------------------------------- 日志


def _query_logs(where: str, params: list[Any], page: int, page_size: int) -> dict:
    base_from = (
        "FROM usage_logs l LEFT JOIN tokens t ON t.id = l.token_id LEFT JOIN users u ON u.id = l.user_id "
        f"WHERE {where}"
    )
    total = int(db.scalar(f"SELECT COUNT(*) {base_from}", tuple(params), 0) or 0)
    offset = (page - 1) * page_size
    rows = db.query(
        "SELECT l.*, t.name AS token_name, u.username AS username "
        f"{base_from} ORDER BY l.ts DESC, l.id DESC LIMIT ? OFFSET ?",
        tuple(params) + (page_size, offset),
    )
    return {"items": rows, "total": total, "page": page, "page_size": page_size}


@router.get("/logs")
def my_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    token_id: int | None = None,
    model: str | None = None,
    status: str | None = None,
    user: dict = Depends(security.current_user),
) -> dict:
    where = "l.user_id = ?"
    params: list[Any] = [int(user["id"])]
    return _build_logs(where, params, page, page_size, token_id, model, status)


def _build_logs(where: str, params: list[Any], page: int, page_size: int,
                token_id: int | None, model: str | None, status: str | None) -> dict:
    if token_id is not None:
        where += " AND l.token_id = ?"
        params.append(token_id)
    if model and model.strip():
        where += " AND l.model LIKE ?"
        params.append(f"%{model.strip()[:64]}%")
    if status == "ok":
        where += " AND l.status >= 200 AND l.status < 400"
    elif status == "error":
        where += " AND l.status >= 400"
    return _query_logs(where, params, page, page_size)
