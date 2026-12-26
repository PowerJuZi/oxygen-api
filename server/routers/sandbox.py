"""实例沙盒 API（设置 → 实例沙盒）。

开关与同步只作用于账号文件与 `data/sandboxes/`，**不改上游调度逻辑**：
开启后每个纳管账号获得独立沙盒目录与独立出口线路（有线路池时轮流分配），
上游本身会按 uid 稳定派生各不相同的设备/会话标识。
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request

from .. import config, security
from ..iputil import client_ip
from ..services import sandbox as sandbox_svc
from . import accounts as accounts_router

router = APIRouter(prefix='/api', tags=['sandbox'])


def _auth_dir(upstream_id: int | None) -> Path:
    try:
        group = accounts_router._group(upstream_id)  # noqa: SLF001 —— 与代理线路路由同一口径
        directory = accounts_router._group_dir(group)  # noqa: SLF001
        if directory is not None:
            return Path(directory)
    except Exception:  # noqa: BLE001
        pass
    return Path(config.AUTH_DIR)


@router.get('/sandbox')
def get_sandbox(upstream_id: int | None = Query(None),
                user: dict = Depends(security.current_user)) -> dict:
    """沙盒状态 + 每个账号的沙盒清单（开启中会顺带补齐新账号的沙盒）。"""
    return sandbox_svc.sync(_auth_dir(upstream_id), apply_routes=None)


@router.put('/sandbox')
def put_sandbox(request: Request, body: dict = Body(...),
                upstream_id: int | None = Query(None),
                user: dict = Depends(security.require_admin)) -> dict:
    """开关实例沙盒：{"enabled": true|false}。"""
    if not isinstance(body, dict) or not isinstance(body.get('enabled'), bool):
        raise HTTPException(status_code=400, detail='enabled 必须是布尔值')
    enabled = bool(body['enabled'])
    result = sandbox_svc.set_enabled(enabled, _auth_dir(upstream_id))
    security.audit(
        user, 'sandbox_enable' if enabled else 'sandbox_disable', 'enabled' if enabled else 'disabled',
        f"{len(result.get('accounts') or [])} 个账号；分配/解绑线路 {result.get('changed', 0)} 条；"
        f"线路池 {len(result.get('routes') or [])} 条；来源 {client_ip(request)}",
    )
    return {'ok': True, **result}


@router.post('/sandbox/sync')
def post_sandbox_sync(request: Request, upstream_id: int | None = Query(None),
                      user: dict = Depends(security.require_admin)) -> dict:
    """立即同步：为新增账号补建沙盒目录与线路，清理已删除账号的登记。"""
    result = sandbox_svc.sync(_auth_dir(upstream_id), apply_routes=None)
    security.audit(
        user, 'sandbox_sync', 'manual',
        f"{len(result.get('accounts') or [])} 个账号；变更线路 {result.get('changed', 0)} 条；"
        f"来源 {client_ip(request)}",
    )
    return {'ok': True, **result}
