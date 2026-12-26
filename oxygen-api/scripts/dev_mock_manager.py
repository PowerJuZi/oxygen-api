#!/usr/bin/env python3
"""开发用：模拟 WorkBuddyManager 的最小上游（验证中转站流式转发 / 用量解析 / 积分增量）。

不影响真实服务；默认监听 127.0.0.1:17864。
    ../.runtime/python/python.exe scripts/dev_mock_manager.py
"""
from __future__ import annotations

import asyncio
import json
import time

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

PORT = 17864
ADMIN_USER = "admin"
ADMIN_PASS = "mockpass"

STATE = {
    "next_id": 1,
    "keys": {},      # id -> {id, key, name, used_credit, used_tokens, enabled, ...}
    "by_key": {},    # key -> id
}

app = FastAPI()


def _key_by_token(request: Request):
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    kid = STATE["by_key"].get(token)
    return STATE["keys"].get(kid)


@app.get("/api/healthz")
async def healthz():
    return {"ok": True, "service": "mock-workbuddy-manager"}


@app.post("/api/login")
async def login(request: Request):
    body = await request.json()
    if body.get("username") == ADMIN_USER and body.get("password") == ADMIN_PASS:
        resp = JSONResponse({"ok": True, "username": ADMIN_USER, "role": "admin"})
        resp.set_cookie("wb_session", "mock-session")
        return resp
    return JSONResponse({"detail": "用户名或密码错误"}, status_code=401)


@app.get("/api/keys")
async def list_keys(request: Request):
    return [{k: v for k, v in row.items() if k != "key"} for row in STATE["keys"].values()]


@app.post("/api/keys")
async def create_key(request: Request):
    body = await request.json()
    kid = STATE["next_id"]
    STATE["next_id"] += 1
    token = "wbk_mock_" + ("%04d" % kid) + "_" + "x" * 30
    row = {
        "id": kid, "name": body.get("name") or f"key-{kid}", "key": token,
        "enabled": True, "quota": int(body.get("quota") or 0),
        "quota_credit": float(body.get("quota_credit") or 0),
        "daily_quota": int(body.get("daily_quota") or 0),
        "expires_at": body.get("expires_at"),
        "used_credit": 0.0, "used_tokens": 0, "daily_used_tokens": 0,
        "daily_used_day": time.strftime("%Y-%m-%d"), "created_at": int(time.time()),
    }
    STATE["keys"][kid] = row
    STATE["by_key"][token] = kid
    return row


@app.patch("/api/keys/{kid}")
async def patch_key(kid: int, request: Request):
    body = await request.json()
    row = STATE["keys"].get(kid)
    if not row:
        return JSONResponse({"detail": "密钥不存在"}, status_code=404)
    for k in ("name", "enabled", "quota", "quota_credit", "daily_quota", "expires_at"):
        if k in body:
            row[k] = body[k]
    return row


@app.delete("/api/keys/{kid}")
async def delete_key(kid: int):
    row = STATE["keys"].pop(kid, None)
    if not row:
        return JSONResponse({"detail": "密钥不存在"}, status_code=404)
    STATE["by_key"].pop(row["key"], None)
    return {"ok": True}


@app.post("/api/keys/{kid}/reset-usage")
async def reset_usage(kid: int):
    row = STATE["keys"].get(kid)
    if not row:
        return JSONResponse({"detail": "密钥不存在"}, status_code=404)
    row["used_credit"] = 0.0
    row["used_tokens"] = 0
    row["daily_used_tokens"] = 0
    return {"ok": True}


@app.get("/api/keys/{kid}/usage")
async def key_usage(kid: int):
    row = STATE["keys"].get(kid)
    if not row:
        return JSONResponse({"detail": "密钥不存在"}, status_code=404)
    out = {k: v for k, v in row.items() if k != "key"}
    out.update({
        "remaining_credit": max(0.0, row["quota_credit"] - row["used_credit"]) if row["quota_credit"] > 0 else None,
        "remaining_tokens": max(0, row["quota"] - row["used_tokens"]) if row["quota"] > 0 else None,
        "daily_remaining_tokens": None,
    })
    return out


@app.get("/api/accounts")
async def accounts():
    return {"total": 0, "accounts": [], "pool_synced": 0, "pool_available": True}


@app.get("/v1/models")
async def models(request: Request):
    key = _key_by_token(request)
    if not key:
        return JSONResponse({"error": {"message": "invalid api key", "type": "authentication_error"}}, status_code=401)
    return {"object": "list", "data": [
        {"id": "mock-model", "object": "model", "created": 1700000000, "owned_by": "mock"},
        {"id": "mock-reasoner", "object": "model", "created": 1700000000, "owned_by": "mock"},
    ]}


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    key = _key_by_token(request)
    if not key:
        return JSONResponse({"error": {"message": "invalid key", "type": "authentication_error"}}, status_code=401)
    body = await request.json()
    if body.get("stream"):
        async def gen():
            frames = [
                {"id": "chatcmpl-mock", "object": "chat.completion.chunk", "created": 1700000000, "model": body.get("model", "mock-model"),
                 "choices": [{"index": 0, "delta": {"role": "assistant", "content": "你好"}, "finish_reason": None}]},
                {"id": "chatcmpl-mock", "object": "chat.completion.chunk", "created": 1700000000, "model": body.get("model", "mock-model"),
                 "choices": [{"index": 0, "delta": {"content": "，世界"}, "finish_reason": None}]},
                {"id": "chatcmpl-mock", "object": "chat.completion.chunk", "created": 1700000000, "model": body.get("model", "mock-model"),
                 "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                 "usage": {"prompt_tokens": 11, "completion_tokens": 5, "total_tokens": 16}},
            ]
            for f in frames:
                yield "data: " + json.dumps(f, ensure_ascii=False) + "\n\n"
                await asyncio.sleep(0.05)
            yield "data: [DONE]\n\n"
        key["used_credit"] = round(key["used_credit"] + 0.25, 6)
        key["used_tokens"] += 16
        return StreamingResponse(gen(), media_type="text/event-stream")

    key["used_credit"] = round(key["used_credit"] + 0.5, 6)
    key["used_tokens"] += 23
    return {
        "id": "chatcmpl-mock", "object": "chat.completion", "created": 1700000000, "model": body.get("model", "mock-model"),
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "你好，世界"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
    }


@app.post("/v1/chat/fail")
async def chat_fail(request: Request):
    return JSONResponse({"error": {"message": "mock upstream error", "type": "api_error"}}, status_code=429)


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
