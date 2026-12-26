"""OpenAI 兼容中转网关：令牌鉴权 → 额度校验 → 模型白名单 → 转发 Oxygen 号池 → 用量入账。"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .. import config, db, security, services
from ..manager_client import ManagerClient
from ..services import day_start

log = logging.getLogger("relay.gateway")

router = APIRouter(prefix="/v1", tags=["gateway"])

_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "host", "content-length",
}
_STRIP_REQ = _HOP | {"authorization", "x-api-key", "accept-encoding", "cookie"}
_STRIP_RESP = _HOP | {"set-cookie", "content-length"}
_PATH_RE = re.compile(r"^[A-Za-z0-9_\-./]+$")
_MAX_CAPTURE = 512 * 1024

_http_client: httpx.AsyncClient | None = None
_pending: set[asyncio.Task] = set()


def get_http_client() -> httpx.AsyncClient:
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=8.0, read=900.0, write=120.0, pool=20.0),
            limits=httpx.Limits(max_connections=200, max_keepalive_connections=50),
            follow_redirects=False,
        )
    return _http_client


async def close_http_client() -> None:
    global _http_client
    if _http_client is not None and not _http_client.is_closed:
        try:
            await _http_client.aclose()
        except Exception:  # noqa: BLE001
            pass
    _http_client = None


def error_response(status: int, message: str, err_type: str = "invalid_request_error",
                   code: str | None = None, headers: dict | None = None) -> JSONResponse:
    return JSONResponse(
        {"error": {"message": message, "type": err_type, "code": code or err_type}},
        status_code=status,
        headers=headers,
    )


def _raw_token(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (request.headers.get("x-api-key") or "").strip()


def _fmt_num(v: float) -> str:
    if not v:
        return "0"
    s = f"{float(v):.6f}".rstrip("0").rstrip(".")
    return s or "0"


# ---------------------------------------------------------------- 鉴权与额度


def _quota_error(token: dict, user: dict) -> JSONResponse | None:
    name = token.get("name") or "令牌"
    today_ts = day_start()

    tc = float(token["quota_credit"] or 0)
    if tc > 0:
        used = float(token["used_credit"] or 0)
        if used >= tc - 1e-9:
            return error_response(429, f"令牌「{name}」积分额度已用尽（已用 {_fmt_num(used)} / 上限 {_fmt_num(tc)}）",
                                  "insufficient_quota", "insufficient_quota")
    tt = int(token["quota_tokens"] or 0)
    if tt > 0:
        used_t = int(token["used_tokens"] or 0)
        if used_t >= tt:
            return error_response(429, f"令牌「{name}」Token 额度已用尽（已用 {used_t} / 上限 {tt}）",
                                  "insufficient_quota", "insufficient_quota")
    td = int(token["daily_quota"] or 0)
    if td > 0:
        today_t = int(db.scalar(
            "SELECT COALESCE(SUM(total_tokens), 0) FROM usage_logs WHERE token_id = ? AND ts >= ?",
            (int(token["id"]), today_ts), 0) or 0)
        if today_t >= td:
            return error_response(429, f"令牌「{name}」今日 Token 额度已用尽（今日已用 {today_t} / 上限 {td}）",
                                  "insufficient_quota", "insufficient_quota")

    uc = float(user["quota_credit"] or 0)
    if uc > 0:
        used = float(db.scalar(
            "SELECT COALESCE(SUM(used_credit), 0) FROM tokens WHERE user_id = ?",
            (int(user["id"]),), 0) or 0)
        if used >= uc - 1e-9:
            return error_response(429, f"账户积分额度已用尽（已用 {_fmt_num(used)} / 上限 {_fmt_num(uc)}），请联系管理员",
                                  "insufficient_quota", "insufficient_quota")
    ut = int(user["quota_tokens"] or 0)
    if ut > 0:
        used_t = int(db.scalar(
            "SELECT COALESCE(SUM(used_tokens), 0) FROM tokens WHERE user_id = ?",
            (int(user["id"]),), 0) or 0)
        if used_t >= ut:
            return error_response(429, f"账户 Token 额度已用尽（已用 {used_t} / 上限 {ut}），请联系管理员",
                                  "insufficient_quota", "insufficient_quota")
    ud = int(user["daily_quota"] or 0)
    if ud > 0:
        today_u = int(db.scalar(
            "SELECT COALESCE(SUM(total_tokens), 0) FROM usage_logs WHERE user_id = ? AND ts >= ?",
            (int(user["id"]), today_ts), 0) or 0)
        if today_u >= ud:
            return error_response(429, f"账户今日 Token 额度已用尽（今日已用 {today_u} / 上限 {ud}），请联系管理员",
                                  "insufficient_quota", "insufficient_quota")
    return None


def _log_rejected(token: dict, request: Request, model: str, path: str, method: str,
                  status: int, message: str) -> None:
    try:
        now = db.now_ts()
        db.execute(
            "INSERT INTO usage_logs(ts, user_id, token_id, model, endpoint, method, status, ip, error, request_id) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (now, int(token["user_id"]), int(token["id"]), (model or "")[:128], ("/v1/" + path)[:160],
             method, status, security.client_ip(request)[:64], message[:300], uuid.uuid4().hex[:16]),
        )
        db.execute("UPDATE tokens SET request_count = request_count + 1, last_used_at = ? WHERE id = ?",
                   (now, int(token["id"])))
    except Exception:  # noqa: BLE001
        pass


async def _authorize(request: Request, *, enforce_quota: bool = True):
    """返回 (token, user, error_response)。"""
    raw = _raw_token(request)
    if not raw:
        return None, None, error_response(
            401, "缺少 API Key，请在 Authorization 头中提供 Bearer 令牌",
            "authentication_error", "missing_api_key", {"WWW-Authenticate": "Bearer"})
    token = db.query_one("SELECT * FROM tokens WHERE token = ?", (raw,))
    if not token:
        return None, None, error_response(401, "API Key 无效", "authentication_error",
                                          "invalid_api_key", {"WWW-Authenticate": "Bearer"})
    user = db.query_one("SELECT * FROM users WHERE id = ?", (int(token["user_id"]),))
    if not user:
        return None, None, error_response(401, "API Key 所属用户不存在", "authentication_error", "invalid_api_key")
    if not user["enabled"]:
        return None, None, error_response(403, "账号已被停用，请联系管理员", "permission_error", "account_disabled")
    if not token["enabled"]:
        return None, None, error_response(403, f"令牌「{token['name']}」已被停用", "permission_error", "token_disabled")
    if token["expires_at"] and int(token["expires_at"]) <= db.now_ts():
        return None, None, error_response(401, f"令牌「{token['name']}」已过期", "authentication_error", "token_expired")

    fresh = await services.sync_token_usage(int(token["id"]), force=False)
    if fresh:
        token = fresh
    if enforce_quota:
        err = _quota_error(token, user)
        if err is not None:
            return token, user, err
    return token, user, None


# ---------------------------------------------------------------- 响应解析


def _append_tail(buf: bytearray, chunk: bytes) -> None:
    buf.extend(chunk)
    if len(buf) > _MAX_CAPTURE:
        del buf[: len(buf) - _MAX_CAPTURE]


def _parse_usage(body: bytes) -> tuple[int, int, int, str]:
    """从响应体提取 (prompt_tokens, completion_tokens, total_tokens, model)。"""
    if not body or b"usage" not in body:
        return 0, 0, 0, ""
    text = body.decode("utf-8", "ignore")
    s = text.strip()
    if s.startswith("{") and s.endswith("}"):
        try:
            obj = json.loads(s)
        except Exception:  # noqa: BLE001
            obj = None
        if isinstance(obj, dict):
            u = obj.get("usage")
            if isinstance(u, dict):
                p = int(u.get("prompt_tokens") or u.get("input_tokens") or 0)
                c = int(u.get("completion_tokens") or u.get("output_tokens") or 0)
                t = int(u.get("total_tokens") or (p + c))
                return p, c, t, str(obj.get("model") or "")
            return 0, 0, 0, str(obj.get("model") or "")

    best: tuple[int, int, int, str] | None = None
    for line in s.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]" or '"usage"' not in payload:
            continue
        try:
            obj = json.loads(payload)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(obj, dict) and isinstance(obj.get("usage"), dict):
            u = obj["usage"]
            p = int(u.get("prompt_tokens") or u.get("input_tokens") or 0)
            c = int(u.get("completion_tokens") or u.get("output_tokens") or 0)
            t = int(u.get("total_tokens") or (p + c))
            best = (p, c, t, str(obj.get("model") or ""))
    return best or (0, 0, 0, "")


def _extract_error(body: bytes) -> str:
    if not body:
        return ""
    text = body.decode("utf-8", "ignore").strip()
    try:
        obj = json.loads(text)
    except Exception:  # noqa: BLE001
        obj = None
    if isinstance(obj, dict):
        err = obj.get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])[:300]
        if isinstance(err, str):
            return err[:300]
        for k in ("detail", "message"):
            if obj.get(k):
                return str(obj[k])[:300]
    return " ".join(text.split())[:300]


def _friendly_upstream(exc: Exception) -> str:
    if isinstance(exc, httpx.ConnectError):
        return "无法连接上游服务"
    if isinstance(exc, httpx.TimeoutException):
        return "上游请求超时"
    return "上游连接异常"


# ---------------------------------------------------------------- 日志入账


async def _finalize(ctx: dict, status: int, body: bytes, first_ms: int | None) -> None:
    try:
        delta_credit = 0.0
        delta_tokens = 0
        if not ctx.get("skip_sync"):
            try:
                after = await services.sync_token_usage(ctx["token_id"], force=True)
                if after:
                    delta_credit = max(0.0, round(float(after["used_credit"] or 0) - ctx["before_credit"], 6))
                    delta_tokens = max(0, int(after["used_tokens"] or 0) - ctx["before_tokens"])
            except Exception:  # noqa: BLE001
                log.exception("sync usage failed for token #%s", ctx.get("token_id"))
        p, c, t, rmodel = _parse_usage(body)
        model = rmodel or ctx.get("model") or ""
        if t <= 0 and delta_tokens > 0:
            t = delta_tokens
        error = _extract_error(body) if status >= 400 else ""
        if status >= 400 and not error:
            error = str(ctx.get("error_hint") or "")
        now = db.now_ts()
        latency = int((time.time() - ctx["t0"]) * 1000)
        db.execute(
            "UPDATE tokens SET request_count = request_count + 1, last_used_at = ? WHERE id = ?",
            (now, ctx["token_id"]),
        )
        db.execute(
            "INSERT INTO usage_logs(ts, user_id, token_id, model, endpoint, method, prompt_tokens, completion_tokens, "
            "total_tokens, credit, status, latency_ms, first_token_ms, stream, ip, error, request_id) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                now, ctx["user_id"], ctx["token_id"], model[:160], ctx["endpoint"][:160], ctx["method"],
                p, c, t, delta_credit, int(status), latency, first_ms,
                1 if ctx.get("stream") else 0, ctx["ip"][:64], error[:300], ctx.get("request_id") or "",
            ),
        )
    except Exception:  # noqa: BLE001
        log.exception("finalize logging failed")


def _spawn_finalize(ctx: dict, status: int, body: bytes, first_ms: int | None) -> None:
    task = asyncio.create_task(_finalize(ctx, status, body, first_ms))
    _pending.add(task)
    task.add_done_callback(_pending.discard)


# ---------------------------------------------------------------- /v1/models


def _model_items(token: dict) -> list[dict]:
    cfg = services.models_config()
    cache = cfg["cache"]
    cache_by_id = {str(m.get("id")): m for m in cache if isinstance(m, dict) and m.get("id")}
    if cfg["mode"] == "whitelist":
        ids = list(dict.fromkeys(cfg["whitelist"]))
    else:
        ids = list(dict.fromkeys(cache_by_id.keys()))
    tok_models = services.parse_models(token["models"])
    if tok_models:
        ids = [m for m in ids if m in tok_models] if ids else list(tok_models)
    out: list[dict] = []
    for mid in ids:
        m = cache_by_id.get(mid) or {}
        entry: dict = {
            "id": mid,
            "object": "model",
            "created": int(m.get("created") or 0),
            "owned_by": "oxygen",
        }
        # 把上游模型能力原样带给客户端：缺 supports_images / modalities 时，
        # Cherry Studio 等客户端会把模型当纯文本，直接禁用图片上传或拒绝发图。
        for k in ManagerClient._CAP_KEYS:
            if m.get(k) is not None:
                entry[k] = m[k]
        if "modalities" not in entry and "supports_images" in entry:
            inputs = ["text"] + (["image"] if entry.get("supports_images") is True else [])
            entry["modalities"] = {"input": inputs}
        out.append(entry)
    return out


@router.get("/models")
async def list_models(request: Request):
    token, user, err = await _authorize(request, enforce_quota=False)
    if err is not None:
        return err
    return {"object": "list", "data": _model_items(token)}


# ---------------------------------------------------------------- 通用转发


def _valid_path(path: str) -> bool:
    if not path or not _PATH_RE.match(path):
        return False
    if path.startswith("/") or "//" in path:
        return False
    if any(seg in (".", "..") for seg in path.split("/")):
        return False
    return True


def _filter_response_headers(headers: httpx.Headers) -> dict:
    return {k: v for k, v in headers.items() if k.lower() not in _STRIP_RESP}


@router.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def proxy(path: str, request: Request):
    method = request.method.upper()
    if not _valid_path(path):
        return error_response(400, "非法请求路径", "invalid_request_error", "invalid_path")

    wants_body = method in ("POST", "PUT", "PATCH", "DELETE")
    raw_body = await request.body() if wants_body else b""

    body_json: dict | None = None
    if raw_body:
        ctype = (request.headers.get("content-type") or "").lower()
        if "json" in ctype or raw_body[:1] in (b"{", b"["):
            try:
                parsed = json.loads(raw_body.decode("utf-8"))
                if isinstance(parsed, dict):
                    body_json = parsed
            except Exception:  # noqa: BLE001
                body_json = None
    model = ""
    if body_json and isinstance(body_json.get("model"), str):
        model = body_json["model"].strip()

    token, user, err = await _authorize(request, enforce_quota=(method != "GET"))
    if err is not None:
        if token:
            # 额度/停用类拒绝也记一笔，方便用户和管理员在日志里看到原因
            try:
                _log_rejected(token, request, model, path, method, err.status_code, "请求被拒绝：额度或令牌状态受限")
            except Exception:  # noqa: BLE001
                pass
        return err

    if model:
        if not services.model_allowed(model):
            msg = f"中转站未开放模型：{model}"
            _log_rejected(token, request, model, path, method, 404, msg)
            return error_response(404, msg, "invalid_request_error", "model_not_found")
        tok_models = services.parse_models(token["models"])
        if tok_models and model not in tok_models:
            msg = f"当前令牌无权使用模型：{model}"
            _log_rejected(token, request, model, path, method, 404, msg)
            return error_response(404, msg, "invalid_request_error", "model_not_found")

    token = await services.ensure_manager_key(token)
    manager_key = token.get("manager_key_plain") or ""
    if not manager_key:
        msg = "上游服务暂时不可用，请联系管理员处理"
        _log_rejected(token, request, model, path, method, 503, msg)
        return error_response(503, msg, "api_error", "upstream_key_unavailable")

    base = (db.get_setting("manager_base_url", config.DEFAULT_MANAGER_URL) or config.DEFAULT_MANAGER_URL).rstrip("/")
    qs = request.url.query
    url = f"{base}/v1/{path}" + (f"?{qs}" if qs else "")

    headers: dict[str, str] = {}
    for k, v in request.headers.items():
        if k.lower() in _STRIP_REQ:
            continue
        headers[k] = v
    headers["Authorization"] = f"Bearer {manager_key}"
    headers["Accept-Encoding"] = "identity"

    ctx = {
        "token_id": int(token["id"]),
        "user_id": int(token["user_id"]),
        "model": model,
        "endpoint": "/v1/" + path,
        "method": method,
        "ip": security.client_ip(request),
        "t0": time.time(),
        "before_credit": float(token["used_credit"] or 0),
        "before_tokens": int(token["used_tokens"] or 0),
        "stream_requested": bool(body_json.get("stream")) if body_json else False,
        "stream": False,
        "skip_sync": False,
        "request_id": uuid.uuid4().hex[:16],
    }

    client = get_http_client()
    req = client.build_request(method, url, headers=headers, content=raw_body if wants_body else None)
    try:
        upstream = await client.send(req, stream=True)
    except httpx.HTTPError as exc:
        msg = _friendly_upstream(exc)
        log.warning("upstream unavailable: %s (%s %s)", exc.__class__.__name__, method, url)
        ctx["skip_sync"] = True
        ctx["error_hint"] = f"上游服务暂时不可用：{msg}"
        await _finalize(ctx, 502, b"", None)
        return error_response(502, f"上游服务暂时不可用：{msg}", "api_error", "upstream_unavailable")

    status = upstream.status_code
    resp_headers = _filter_response_headers(upstream.headers)
    ctx["request_id"] = upstream.headers.get("x-request-id") or ctx["request_id"]
    ctype = (upstream.headers.get("content-type") or "").lower()
    is_stream = bool(ctx["stream_requested"]) or ("text/event-stream" in ctype)

    if is_stream:
        ctx["stream"] = True

        async def body_iter():
            acc = bytearray()
            first_ms: int | None = None
            try:
                async for chunk in upstream.aiter_raw():
                    if not chunk:
                        continue
                    if first_ms is None:
                        first_ms = int((time.time() - ctx["t0"]) * 1000)
                    _append_tail(acc, chunk)
                    yield chunk
            except Exception as exc:  # noqa: BLE001
                log.warning("stream relay interrupted: %s", exc)
            finally:
                try:
                    await upstream.aclose()
                except Exception:  # noqa: BLE001
                    pass
                _spawn_finalize(ctx, status, bytes(acc), first_ms)

        return StreamingResponse(body_iter(), status_code=status, headers=resp_headers)

    try:
        content = await upstream.aread()
    except httpx.HTTPError as exc:
        msg = _friendly_upstream(exc)
        try:
            await upstream.aclose()
        except Exception:  # noqa: BLE001
            pass
        ctx["skip_sync"] = True
        ctx["error_hint"] = "上游服务响应异常"
        await _finalize(ctx, 502, b"", None)
        return error_response(502, "上游服务响应异常，请稍后重试", "api_error", "upstream_error")
    try:
        await upstream.aclose()
    except Exception:  # noqa: BLE001
        pass
    tail = bytes(content[-_MAX_CAPTURE:]) if len(content) > _MAX_CAPTURE else content
    await _finalize(ctx, status, tail, None)
    return Response(content=content, status_code=status, headers=resp_headers)
