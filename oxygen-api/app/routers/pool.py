"""号池管理：Oxygen Api 管理后台统一管理纳管账号、扫码添加、积分、出口线路与实例沙盒。

所有操作都经同目录的号池引擎（默认 http://127.0.0.1:7864）管理端 API 转发，
中转站管理员只面对 Oxygen Api 一套后台 · 一套会话，不再需要单独登录号池引擎界面。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from .. import security
from ..manager_client import ManagerError, ManagerNotFound, manager

router = APIRouter(prefix="/api/admin/pool", tags=["pool"])


def _fail(exc: ManagerError, prefix: str = "") -> HTTPException:
    """把号池引擎错误转成对前台安全的 HTTP 错误。

    上游 401/403 表示管理会话异常，不能原样回给浏览器，否则 Oxygen Api 会把当前
    已登录的管理员当成会话失效踢回登录页 —— 统一折成 502。
    """
    status = exc.status if isinstance(exc.status, int) and 400 <= exc.status < 600 else 502
    if status in (401, 403):
        status = 502
    detail = (prefix + exc.message) if prefix else exc.message
    return HTTPException(status_code=status, detail=detail)


def _mask_uid(uid: str) -> str:
    uid = uid or ""
    if not uid:
        return "—"
    if len(uid) > 12:
        return uid[:6] + "…" + uid[-4:]
    return uid


# ================================================================ 概览：账号 / 状态

@router.get("/accounts")
async def pool_accounts(user: dict = Depends(security.require_admin)) -> dict:
    """纳管账号列表（含每个账号积分余额、线路与状态）。"""
    try:
        data = await manager.list_accounts()
    except ManagerError as exc:
        raise _fail(exc) from None
    # 账号列表里的 credits 是上游 /status 的旧快照（可能滞后数小时甚至一直是 0）；
    # 这里顺带向号池引擎查一次实时余额（force=False 会命中其 60s 缓存，不会每次打上游）。
    live: dict[str, Any] = {}
    try:
        rc = await manager.refresh_credits(force=False)
        if isinstance(rc.get("credits"), dict):
            live = rc["credits"]
    except ManagerError:
        live = {}
    rows: list[dict] = []
    total = 0
    synced = 0
    for a in data.get("accounts") or []:
        if not isinstance(a, dict):
            continue
        uid = str(a.get("uid") or "")
        raw_credits = live.get(uid) if uid in live else a.get("credits")
        credits_int = int(raw_credits) if isinstance(raw_credits, (int, float)) else None
        if credits_int is not None:
            total += credits_int
            synced += 1
        checkin_ts = a.get("checkin_today")
        checkin_ts = int(checkin_ts) if isinstance(checkin_ts, (int, float)) and checkin_ts else None
        rows.append({
            "file": str(a.get("file") or ""),
            "uid": uid,
            "uid_masked": _mask_uid(uid),
            "nickname": str(a.get("nickname") or "未命名"),
            "realm": str(a.get("realm") or "cn"),
            "credits": credits_int,
            "credits_live": uid in live,
            "checkin_today": bool(checkin_ts),
            "checkin_at": checkin_ts,
            "checkin_supported": a.get("checkin_supported") is not False,
            "skip_tasks": bool(a.get("skip_tasks")),
            "in_pool": bool(a.get("in_pool")),
            "needs_relogin": bool(a.get("needs_relogin")),
            "manual_disabled": bool(a.get("manual_disabled")),
            "disabled": bool(a.get("disabled_by_panel") or a.get("manual_disabled") or a.get("disabled")),
            "is_expired": bool(a.get("is_expired")),
            "cooling": bool(a.get("cooling")),
            "cold": bool(a.get("cold")),
            "cold_until": a.get("cold_until") if isinstance(a.get("cold_until"), str) else None,
            "cold_remaining_sec": int(a.get("cold_remaining_sec")) if isinstance(a.get("cold_remaining_sec"), (int, float)) and a.get("cold_remaining_sec") > 0 else None,
            "duty_today": bool(a.get("duty_today")),
            "proxy": str(a.get("proxy") or ""),
            "note": str(a.get("note") or ""),
            "invalid_reason": str(a.get("invalid_reason") or a.get("disabled_reason") or ""),
        })
    rows.sort(key=lambda r: (r["credits"] is None, -(r["credits"] or 0), r["nickname"]))
    upstream = data.get("upstream") if isinstance(data.get("upstream"), dict) else {}
    return {
        "count": len(rows),
        "synced": synced,
        "total_credits": total,
        "credits_live": bool(live),
        "checked_today": sum(1 for r in rows if r["checkin_today"]),
        "pool_available": bool(data.get("pool_available")),
        "cold_days": int(data.get("cold_days") or 0),
        "manageable": bool(data.get("manageable", True)),
        "upstream": {
            "id": upstream.get("id"),
            "name": str(upstream.get("name") or "默认分组"),
            "is_default": bool(upstream.get("is_default")),
        },
        "accounts": rows,
    }


@router.get("/status")
async def pool_status(user: dict = Depends(security.require_admin)) -> dict:
    """上游运行时状态（号池调度服务是否在线、已加载账号数等，原样透传号池引擎返回）。"""
    try:
        data = await manager.upstream_status()
    except ManagerError as exc:
        raise _fail(exc) from None
    out = data if isinstance(data, dict) else {}
    err = str(out.get("error") or "")
    if err and ("ConnectError" in err or "All connection attempts" in err or "Connection refused" in err):
        out = {**out, "error": "调度服务未启动（上游端口无响应）"}
    return out


# ================================================================ 扫码添加账号

class AuthStartIn(BaseModel):
    realm: str = "cn"
    region: str = ""
    proxy: str = ""
    uid: str = ""


@router.post("/accounts/auth/start")
async def pool_auth_start(body: AuthStartIn, request: Request,
                          admin: dict = Depends(security.require_admin)) -> dict:
    """开始扫码登录：返回 state 与 authUrl（前端渲染二维码）。uid 非空 = 重登该账号。"""
    realm = "global" if str(body.realm or "").strip().lower() == "global" else "cn"
    payload: dict[str, Any] = {"realm": realm}
    region = (body.region or "").strip().upper()
    if region:
        payload["region"] = region
    proxy = (body.proxy or "").strip()
    if proxy:
        payload["proxy"] = proxy
    uid = (body.uid or "").strip()
    if uid:
        payload["uid"] = uid
    try:
        data = await manager.start_account_login(payload)
    except ManagerError as exc:
        raise _fail(exc) from None
    security.audit(
        admin["username"], "pool_login_start", realm,
        f"线路 {proxy or '默认'}；来源 {security.client_ip(request)}",
        ip=security.client_ip(request),
    )
    return {
        "state": str(data.get("state") or ""),
        "authUrl": str(data.get("authUrl") or ""),
        "realm": str(data.get("realm") or realm),
        "proxy": str(data.get("proxy") or ""),
    }


@router.get("/accounts/auth/poll")
async def pool_auth_poll(state: str = Query(""), realm: str = Query("cn"),
                         region: str = Query(""),
                         user: dict = Depends(security.require_admin)) -> dict:
    """轮询扫码结果：waiting / success / expired / invalid / realm_mismatch / account_mismatch。"""
    if not state:
        return {"status": "invalid"}
    try:
        data = await manager.poll_account_login(
            state, "global" if str(realm).lower() == "global" else "cn", (region or "").strip().upper()
        )
    except ManagerError as exc:
        raise _fail(exc) from None
    return data if isinstance(data, dict) else {"status": "invalid"}


# ================================================================ 积分刷新

@router.post("/accounts/refresh-credits")
async def pool_refresh_credits(request: Request,
                               admin: dict = Depends(security.require_admin)) -> dict:
    """强制向号池引擎查询全部账号的实时积分余额（绕过缓存，直接问上游）。"""
    try:
        data = await manager.refresh_credits(force=True)
    except ManagerError as exc:
        raise _fail(exc) from None
    total = int(data.get("total") or 0)
    succeeded = int(data.get("succeeded") or 0)
    failed = data.get("failed") or []
    security.audit(
        admin["username"], "pool_refresh_credits", "manual",
        f"成功 {succeeded} / {total} 个账号；来源 {security.client_ip(request)}",
        ip=security.client_ip(request),
    )
    return {
        "ok": True,
        "total": total,
        "succeeded": succeeded,
        "failed": failed,
        "credits": data.get("credits") or {},
    }


# ================================================================ 每日签到（号池账号）

class CheckinPlanIn(BaseModel):
    enabled: bool = False
    hour: int = 9


@router.get("/checkin")
async def pool_checkin_state(user: dict = Depends(security.require_admin)) -> dict:
    """号池每日签到状态：面板自动签到计划、上游调度是否已自动签到、最近签到记录。"""
    out: dict[str, Any] = {"plan": None, "upstream": {}, "panel": {}, "logs": [], "errors": {}}
    try:
        sched = await manager.task_scheduler()
        out["upstream"] = sched.get("upstream") if isinstance(sched.get("upstream"), dict) else {}
        out["panel"] = sched.get("panel") if isinstance(sched.get("panel"), dict) else {}
        out["conflicts"] = sched.get("conflicts") or []
    except ManagerError as exc:
        out["errors"]["scheduler"] = exc.message
    try:
        plan = await manager.daily_plan()
        ci = plan.get("checkin")
        out["plan"] = ci if isinstance(ci, dict) else None
    except ManagerError as exc:
        out["errors"]["plan"] = exc.message
    try:
        logs = await manager.checkin_logs(limit=10)
        items = []
        for it in logs.get("items") or []:
            if not isinstance(it, dict):
                continue
            items.append({
                "ts": int(it.get("ts") or 0),
                "nickname": str(it.get("nickname") or ""),
                "source": str(it.get("source") or ""),
                "auto": bool(it.get("auto")),
                "success": bool(it.get("success")),
                "code": it.get("code"),
                "message": str(it.get("message") or ""),
            })
        out["logs"] = items
    except ManagerError as exc:
        out["errors"]["logs"] = exc.message
    return out


@router.put("/checkin/plan")
async def pool_checkin_plan(body: CheckinPlanIn, request: Request,
                            admin: dict = Depends(security.require_admin)) -> dict:
    """设置面板的「每日自动签到」计划（开关 + 整点小时 0-23）。"""
    hour = int(body.hour)
    if hour < 0 or hour > 23:
        raise HTTPException(status_code=400, detail="签到时间必须是 0-23 的整点")
    try:
        cur = await manager.daily_plan()
    except ManagerError as exc:
        raise _fail(exc) from None
    tasks = ("checkin", "compensation", "claim", "full")
    payload: dict[str, Any] = {}
    for t in tasks:
        v = cur.get(t) if isinstance(cur.get(t), dict) else {}
        payload[t] = {
            "enabled": bool(v.get("enabled", False)),
            "hour": int(v.get("hour", 9 if t == "checkin" else 10)),
        }
    payload["checkin"] = {"enabled": bool(body.enabled), "hour": hour}
    try:
        plan = await manager.save_daily_plan(payload)
    except ManagerError as exc:
        raise _fail(exc) from None
    ci = plan.get("checkin") if isinstance(plan.get("checkin"), dict) else payload["checkin"]
    security.audit(
        admin["username"], "pool_checkin_plan", "auto",
        f"{'开启' if ci.get('enabled') else '关闭'}，每日 {ci.get('hour')} 点；来源 {security.client_ip(request)}",
        ip=security.client_ip(request),
    )
    return {"ok": True, "plan": ci, "full_plan": plan}


@router.post("/checkin/run")
async def pool_checkin_run(request: Request,
                           admin: dict = Depends(security.require_admin)) -> dict:
    """立即为号池全部账号执行一次签到（每个账号每日签到可领 100 积分）。"""
    try:
        data = await manager.run_daily_checkin()
    except ManagerError as exc:
        raise _fail(exc) from None
    ok = bool(data.get("ok"))
    message = str(data.get("message") or "")
    refreshed = False
    try:
        await manager.refresh_credits(force=True)
        refreshed = True
    except ManagerError:
        pass
    security.audit(
        admin["username"], "pool_checkin_run", "manual",
        f"{'成功' if ok else '失败'}：{message}；来源 {security.client_ip(request)}",
        ip=security.client_ip(request),
    )
    return {"ok": ok, "message": message, "task": "checkin", "credits_refreshed": refreshed}


@router.post("/accounts/{filename}/checkin")
async def pool_account_checkin(filename: str, request: Request,
                               admin: dict = Depends(security.require_admin)) -> dict:
    """对单个号池账号执行签到。"""
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="账号文件名不合法")
    try:
        data = await manager.checkin_account(filename)
    except ManagerNotFound:
        raise HTTPException(status_code=404, detail="账号不存在或已被删除") from None
    except ManagerError as exc:
        raise _fail(exc) from None
    code = data.get("code")
    ok = code in (0, 10001) and not data.get("skipped")
    message = str(data.get("message") or ("签到成功" if ok else "签到失败"))
    security.audit(
        admin["username"], "pool_account_checkin", filename,
        f"{'成功' if ok else '失败'}：{message}；来源 {security.client_ip(request)}",
        ip=security.client_ip(request),
    )
    out: dict[str, Any] = {"ok": ok, "message": message, "result": data}
    if ok:
        try:
            await manager.refresh_credits(force=True)
            out["credits_refreshed"] = True
        except ManagerError:
            out["credits_refreshed"] = False
    return out


# ================================================================ 删除账号

@router.delete("/accounts/{filename}")
async def pool_delete_account(filename: str, request: Request,
                              admin: dict = Depends(security.require_admin)) -> dict:
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="账号文件名不合法")
    try:
        await manager.delete_account(filename)
    except ManagerNotFound:
        raise HTTPException(status_code=404, detail="账号不存在或已被删除") from None
    except ManagerError as exc:
        raise _fail(exc) from None
    security.audit(
        admin["username"], "pool_account_delete", filename,
        f"来源 {security.client_ip(request)}", ip=security.client_ip(request),
    )
    return {"ok": True}


# ================================================================ 出口线路（代理池）

@router.get("/routes")
async def pool_routes(user: dict = Depends(security.require_admin)) -> dict:
    try:
        data = await manager.list_proxy_routes()
    except ManagerError as exc:
        raise _fail(exc) from None
    rows: list[dict] = []
    for r in data.get("routes") or []:
        if not isinstance(r, dict):
            continue
        rows.append({
            "name": str(r.get("name") or ""),
            "scheme": str(r.get("scheme") or ""),
            "host": str(r.get("host") or ""),
            "port": r.get("port"),
            "masked": str(r.get("masked") or ""),
            "has_auth": bool(r.get("has_auth")),
            "weight": int(r.get("weight") or 100),
            "enabled": bool(r.get("enabled", True)),
            "bound": int(r.get("bound") or 0),
            "local": bool(r.get("local")),
        })
    return {
        "routes": rows,
        "default": str(data.get("default") or ""),
        "schemes": data.get("schemes") or ["http", "https", "socks5", "socks5h"],
        "bound_total": int(data.get("bound_total") or 0),
    }


class RouteIn(BaseModel):
    name: str = ""
    url: str = ""


@router.post("/routes")
async def pool_create_route(body: RouteIn, request: Request,
                            admin: dict = Depends(security.require_admin)) -> dict:
    name = (body.name or "").strip()
    url = (body.url or "").strip()
    if not name or not url:
        raise HTTPException(status_code=400, detail="请填写线路名称与代理地址")
    try:
        item = await manager.create_proxy_route({"name": name, "url": url})
    except ManagerError as exc:
        raise _fail(exc) from None
    security.audit(
        admin["username"], "pool_route_create", name,
        f"地址 {item.get('masked') or '已脱敏'}；来源 {security.client_ip(request)}",
        ip=security.client_ip(request),
    )
    return {"ok": True, "item": item}


@router.put("/routes/{name}")
async def pool_update_route(name: str, body: RouteIn, request: Request,
                            admin: dict = Depends(security.require_admin)) -> dict:
    url = (body.url or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="请填写新的代理地址")
    try:
        item = await manager.update_proxy_route(name, {"url": url})
    except ManagerError as exc:
        raise _fail(exc) from None
    security.audit(
        admin["username"], "pool_route_update", name,
        f"来源 {security.client_ip(request)}", ip=security.client_ip(request),
    )
    return {"ok": True, "item": item}


@router.delete("/routes/{name}")
async def pool_delete_route(name: str, request: Request,
                            admin: dict = Depends(security.require_admin)) -> dict:
    try:
        await manager.delete_proxy_route(name)
    except ManagerNotFound:
        raise HTTPException(status_code=404, detail="线路不存在或已被删除") from None
    except ManagerError as exc:
        raise _fail(exc) from None
    security.audit(
        admin["username"], "pool_route_delete", name,
        f"来源 {security.client_ip(request)}", ip=security.client_ip(request),
    )
    return {"ok": True}


# ================================================================ 实例沙盒

@router.get("/sandbox")
async def pool_sandbox(user: dict = Depends(security.require_admin)) -> dict:
    """沙盒状态 + 每个账号的沙盒登记（默认分组）。"""
    try:
        data = await manager.get_sandbox()
    except ManagerError as exc:
        raise _fail(exc) from None
    return data if isinstance(data, dict) else {}


class SandboxIn(BaseModel):
    enabled: bool | None = None


@router.put("/sandbox")
async def pool_sandbox_set(body: SandboxIn, request: Request,
                           admin: dict = Depends(security.require_admin)) -> dict:
    if body.enabled is None:
        raise HTTPException(status_code=400, detail="enabled 必须是布尔值")
    try:
        data = await manager.set_sandbox(bool(body.enabled))
    except ManagerError as exc:
        raise _fail(exc) from None
    security.audit(
        admin["username"], "pool_sandbox_enable" if body.enabled else "pool_sandbox_disable",
        "enabled" if body.enabled else "disabled",
        f"{len(data.get('accounts') or [])} 个账号；来源 {security.client_ip(request)}",
        ip=security.client_ip(request),
    )
    return {"ok": True, **data}


@router.post("/sandbox/sync")
async def pool_sandbox_sync(request: Request,
                            admin: dict = Depends(security.require_admin)) -> dict:
    try:
        data = await manager.sync_sandbox()
    except ManagerError as exc:
        raise _fail(exc) from None
    security.audit(
        admin["username"], "pool_sandbox_sync", "manual",
        f"{len(data.get('accounts') or [])} 个账号；来源 {security.client_ip(request)}",
        ip=security.client_ip(request),
    )
    return {"ok": True, **data}


# ================================================================ 冷号轮休（pool.cold_days）

class ColdDaysIn(BaseModel):
    cold_days: int = 0


@router.put("/cold")
async def pool_cold_set(body: ColdDaysIn, request: Request,
                        admin: dict = Depends(security.require_admin)) -> dict:
    """设置冷号轮休天数：0 = 关闭，1-30 = 每个号当班一天后从次日起连休 N 天。

    保存后号池引擎会重启上游调度使其生效（通常数秒）。冷号期间只跳过对话选号，
    每日签到/保活等定时任务照常运行。
    """
    days = int(body.cold_days)
    if days < 0 or days > 30:
        raise HTTPException(status_code=400, detail="冷号休息天数需在 0-30 之间（0 = 关闭）")
    try:
        data = await manager.set_cold_days(days)
    except ManagerError as exc:
        raise _fail(exc) from None
    ok = bool(data.get("ok"))
    security.audit(
        admin["username"], "pool_cold_set", str(days),
        f"冷号轮休 {'开启，连休 ' + str(days) + ' 天' if days > 0 else '关闭'}；"
        f"{'重启并验证成功' if ok else ('已保存，但生效验证失败：' + str(data.get('message') or ''))}；"
        f"来源 {security.client_ip(request)}",
        ip=security.client_ip(request),
    )
    if not ok:
        raise HTTPException(status_code=502, detail=str(data.get("message") or "冷号设置已保存，但上游重启/生效验证失败，请稍后刷新查看"))
    return data
