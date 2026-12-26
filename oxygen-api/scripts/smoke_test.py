#!/usr/bin/env python3
"""中转站冒烟测试：对着运行中的 relay + WorkBuddyManager 走一遍主流程。

用法：
    ../.runtime/python/python.exe scripts/smoke_test.py
（需要 relay 与 WorkBuddyManager 都在运行；会创建并清理测试用邀请码/用户/令牌）
"""
from __future__ import annotations

import json
import sys
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:8020"


def ok(msg: str) -> None:
    print(f"  [PASS] {msg}")


def main() -> int:
    pwd_file = ROOT / "data" / "initial-admin-password.txt"
    if not pwd_file.exists():
        print("未找到初始管理员密码文件，请手动在脚本里填写管理员密码")
        return 2
    admin_pwd = pwd_file.read_text(encoding="utf-8").strip()

    c = httpx.Client(base_url=BASE, timeout=30.0, follow_redirects=False)

    # 1) 基础
    r = c.get("/api/healthz")
    assert r.status_code == 200 and r.json().get("ok"), r.text
    ok("healthz")
    r = c.get("/")
    assert r.status_code == 200 and "text/html" in r.headers.get("content-type", "")
    ok("前端首页")

    # 2) 管理员登录
    r = c.post("/api/auth/login", json={"username": "admin", "password": admin_pwd})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["role"] == "admin"
    ok("管理员登录")

    # 3) 联动状态
    r = c.get("/api/admin/integration")
    assert r.status_code == 200, r.text
    st = r.json()
    print(f"         manager={st['manager_base_url']} health={st['health']} connected={st['connected']} detail={st['detail']}")
    if not st["connected"]:
        r = c.post("/api/admin/integration/auto")
        print("         auto-connect:", r.status_code, r.text[:200])
        st = c.get("/api/admin/integration").json()
    assert st["connected"], f"WorkBuddyManager 未连通: {st['detail']}"
    ok("WorkBuddyManager 联动已连接")

    # 4) 同步模型（号池为空时预期失败，不阻塞）
    r = c.post("/api/admin/integration/sync-models")
    print(f"         sync-models: HTTP {r.status_code} {r.text[:160]}")
    if r.status_code == 200:
        ok(f"模型同步 {r.json()['count']} 个（来源 {r.json()['source']}）")

    # 5) 邀请码 -> 注册
    r = c.post("/api/admin/invites", json={"max_uses": 2, "grant_credit": 12.5, "grant_tokens": 0, "note": "smoke"})
    assert r.status_code == 200, r.text
    invite_id = r.json()["item"]["id"]
    code = r.json()["item"]["code"]

    u = httpx.Client(base_url=BASE, timeout=30.0)
    r = u.post("/api/auth/register", json={"username": "smoke_" + uuid.uuid4().hex[:6], "password": "smoke123456", "invite_code": code})
    assert r.status_code == 200, r.text
    user = r.json()["user"]
    uid = user["id"]
    assert user["quota_credit"] == 12.5, user
    ok(f"邀请码注册成功（用户 {user['username']}，赠送积分 {user['quota_credit']}）")

    # 6) 错误邀请码 / 重复用户名 / 无邀请码
    r = httpx.post(BASE + "/api/auth/register", json={"username": "bad_" + uuid.uuid4().hex[:6], "password": "smoke123456", "invite_code": "WBR-NOPE-NOPE"})
    assert r.status_code == 400, r.text
    ok("无效邀请码被拒绝")
    r = httpx.post(BASE + "/api/auth/register", json={"username": user["username"], "password": "smoke123456", "invite_code": code})
    assert r.status_code == 409, r.text
    ok("重复用户名被拒绝")

    # 7) 用户创建令牌 -> 上游密钥
    r = u.post("/api/tokens", json={"name": "冒烟令牌", "quota_credit": 5, "quota_tokens": 0, "daily_quota": 0})
    assert r.status_code == 200, r.text
    created = r.json()
    tok = created["token"]
    tid = created["item"]["id"]
    mkid = created["item"]["manager_key_id"]
    assert tok.startswith("sk-") and mkid, created
    ok(f"令牌创建成功 {created['item']['masked']} -> WorkBuddyManager 密钥 #{mkid}")

    # 8) /v1/models
    g = httpx.Client(base_url=BASE, timeout=60.0)
    r = g.get("/v1/models", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200, r.text
    assert r.json().get("object") == "list"
    ok(f"/v1/models 返回 {len(r.json().get('data', []))} 个模型")

    # 9) 鉴权失败路径
    r = g.get("/v1/models")
    assert r.status_code == 401 and r.json()["error"]["code"] == "missing_api_key", r.text
    r = g.get("/v1/models", headers={"Authorization": "Bearer sk-invalid"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_api_key", r.text
    ok("缺少/错误 API Key 返回 401")

    # 10) 代理调用（号池无账号时上游返回错误，但转发与日志应正常）
    body = {"model": "smoke-model", "messages": [{"role": "user", "content": "hi"}], "stream": False}
    r = g.post("/v1/chat/completions", headers={"Authorization": f"Bearer {tok}"}, json=body)
    print(f"         chat/completions -> HTTP {r.status_code}: {r.text[:140]!r}")
    time.sleep(0.6)
    logs = u.get("/api/logs?page=1&page_size=5").json()
    assert logs["total"] >= 1 and logs["items"][0]["model"] == "smoke-model", logs
    ok("转发请求已入日志")

    # 11) 白名单模式 + 模型限制
    r = c.put("/api/admin/models", json={"mode": "whitelist", "whitelist": ["smoke-allowed"]})
    assert r.status_code == 200, r.text
    r = g.get("/v1/models", headers={"Authorization": f"Bearer {tok}"})
    assert [m["id"] for m in r.json()["data"]] == ["smoke-allowed"], r.text
    r = g.post("/v1/chat/completions", headers={"Authorization": f"Bearer {tok}"}, json={"model": "not-allowed", "messages": []})
    assert r.status_code == 404 and r.json()["error"]["code"] == "model_not_found", r.text
    ok("白名单模式拦截未开放模型")
    r = c.put("/api/admin/models", json={"mode": "all", "whitelist": []})
    assert r.status_code == 200
    r = u.patch(f"/api/tokens/{tid}", json={"models": ["only-this"]})
    assert r.status_code == 200, r.text
    r = g.post("/v1/chat/completions", headers={"Authorization": f"Bearer {tok}"}, json={"model": "other", "messages": []})
    assert r.status_code == 404 and "无权使用" in r.json()["error"]["message"], r.text
    ok("令牌级模型限制生效")
    r = u.patch(f"/api/tokens/{tid}", json={"models": []})
    assert r.status_code == 200

    # 12) 管理端视图
    ov = c.get("/api/admin/overview").json()
    assert ov["credits"]["quota_total"] >= 12.5 and "quota_total" in ov["credits"], ov
    users = c.get("/api/admin/users").json()["items"]
    me_row = [x for x in users if x["id"] == uid][0]
    assert me_row["remaining_credit"] == 12.5 and me_row["quota_credit"] == 12.5, me_row
    ok(f"管理端积分总览/单用户积分字段正常（总池 {ov['credits']['quota_total']}）")
    ma = c.get("/api/admin/manager-accounts")
    print(f"         manager-accounts: HTTP {ma.status_code} {ma.text[:160]}")
    if ma.status_code == 200:
        ok(f"上游号池读取正常（账号 {ma.json()['count']} 个，总积分 {ma.json()['total_credits']}）")

    # 13) 停用用户 -> 令牌调用被拒 & 登录被拒
    r = c.patch(f"/api/admin/users/{uid}", json={"enabled": False})
    assert r.status_code == 200, r.text
    r = g.get("/v1/models", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "account_disabled", r.text
    r = httpx.post(BASE + "/api/auth/login", json={"username": user["username"], "password": "smoke123456"})
    assert r.status_code == 403, r.text
    ok("停用用户后调用与登录都被拒绝")
    r = c.patch(f"/api/admin/users/{uid}", json={"enabled": True})
    assert r.status_code == 200

    # 14) 删除令牌 -> 上游密钥同步吊销
    r = u.delete(f"/api/tokens/{tid}")
    assert r.status_code == 200, r.text
    keys = c.get("/api/admin/manager-keys")
    if keys.status_code == 200:
        assert all(k["id"] != mkid for k in keys.json()["items"]), keys.text
    ok("删除令牌同步吊销上游密钥")

    # 15) 清理用户 / 邀请码
    assert c.delete(f"/api/admin/users/{uid}").status_code == 200
    assert c.delete(f"/api/admin/invites/{invite_id}").status_code == 200
    ok("清理测试数据完成")

    print("\n全部冒烟测试通过 ✔")
    return 0


if __name__ == "__main__":
    sys.exit(main())
