"""Oxygen 号池HTTP 客户端。

中转站通过它的管理端 API（/api/login、/api/keys…）为每个用户令牌签发/同步/吊销
上游网关密钥，并把 /v1 请求转发到它的 OpenAI 兼容网关。
"""
from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

from . import config, db


class ManagerError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.message = message
        self.status = status


class ManagerNotFound(ManagerError):
    pass


def _friendly(exc: Exception) -> str:
    if isinstance(exc, httpx.ConnectError):
        return "无法连接（服务未启动或地址错误）"
    if isinstance(exc, httpx.TimeoutException):
        return "请求超时"
    if isinstance(exc, httpx.HTTPError):
        return f"网络错误：{exc.__class__.__name__}"
    return str(exc)


def _detail_of(resp: httpx.Response) -> str:
    try:
        data = resp.json()
        if isinstance(data, dict):
            d = data.get("detail") or data.get("message") or data.get("error")
            if isinstance(d, dict):
                d = d.get("message")
            if d:
                return str(d)
    except Exception:  # noqa: BLE001
        pass
    return (resp.text or "").strip()[:300] or f"HTTP {resp.status_code}"


class ManagerClient:
    """进程内单例：维护一条到 Oxygen 号池的管理会话（cookie）。"""

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None
        self._lock = asyncio.Lock()
        self._base = ""
        self._username = ""
        self._password = ""
        self._logged_in = False

    # ------------------------------------------------------------ 配置读取

    @staticmethod
    def cfg() -> tuple[str, str, str]:
        base = (db.get_setting("manager_base_url", config.DEFAULT_MANAGER_URL) or config.DEFAULT_MANAGER_URL).rstrip("/")
        user = db.get_setting("manager_admin_username", config.MANAGER_ADMIN_USER) or "admin"
        pwd = db.get_setting("manager_admin_password", "")
        return base, user, pwd

    def reset_session(self) -> None:
        self._logged_in = False
        self._base = ""
        self._username = ""
        self._password = ""
        if self._client is not None:
            try:
                self._client.cookies.clear()
            except Exception:  # noqa: BLE001
                pass

    async def close(self) -> None:
        if self._client is not None:
            try:
                await self._client.aclose()
            except Exception:  # noqa: BLE001
                pass
            self._client = None
        self._logged_in = False

    # ------------------------------------------------------------ 基础请求

    async def _get_client(self, base: str, timeout: float | None = None) -> httpx.AsyncClient:
        if self._client is None or self._base != base:
            if self._client is not None:
                try:
                    await self._client.aclose()
                except Exception:  # noqa: BLE001
                    pass
                self._client = None
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(timeout or 20.0, connect=4.0),
                follow_redirects=False,
            )
            self._base = base
            self._logged_in = False
        return self._client

    async def health(self, timeout: float = 2.0) -> dict:
        base, _, _ = self.cfg()
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=min(2.0, timeout))) as c:
                r = await c.get(base + "/api/healthz")
            ok = False
            if r.status_code == 200:
                try:
                    ok = bool(r.json().get("ok"))
                except Exception:  # noqa: BLE001
                    ok = False
            return {"ok": ok, "message": "运行正常" if ok else f"HTTP {r.status_code}"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "message": _friendly(exc)}

    @staticmethod
    async def login(base: str, username: str, password: str) -> dict:
        """独立的一次性登录校验（临时 client，不依赖保存的会话）。"""
        base = (base or "").rstrip("/")
        if not base:
            return {"ok": False, "message": "未填写 Oxygen 号池地址"}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(8.0, connect=4.0), follow_redirects=False) as c:
                r = await c.post(base + "/api/login", json={"username": username, "password": password})
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "message": f"无法连接 Oxygen 号池（{base}）：{_friendly(exc)}"}
        if r.status_code == 200:
            try:
                data = r.json()
            except Exception:  # noqa: BLE001
                data = {}
            if data.get("ok"):
                return {"ok": True, "message": "登录成功", "role": data.get("role")}
            return {"ok": False, "message": "登录响应异常"}
        if r.status_code == 401:
            return {"ok": False, "message": "Oxygen 号池管理员用户名或密码错误"}
        if r.status_code == 429:
            return {"ok": False, "message": "Oxygen 号池登录尝试过于频繁已被暂时限流，请稍后再试"}
        return {"ok": False, "message": f"登录失败（HTTP {r.status_code}）：{_detail_of(r)}"}

    async def _ensure_login(self) -> httpx.AsyncClient:
        base, username, password = self.cfg()
        async with self._lock:
            client = await self._get_client(base)
            if self._logged_in and self._base == base and self._username == username and self._password == password:
                return client
            if not password:
                raise ManagerError("尚未配置 Oxygen 号池管理员密码，请先到「号池管理 → 连接设置」中完成连接")
            try:
                r = await client.post(base + "/api/login", json={"username": username, "password": password})
            except Exception as exc:  # noqa: BLE001
                raise ManagerError(f"无法连接 Oxygen 号池（{base}）：{_friendly(exc)}") from exc
            if r.status_code == 401:
                raise ManagerError("Oxygen 号池管理员登录失败：用户名或密码错误", 401)
            if r.status_code == 429:
                raise ManagerError("Oxygen 号池登录被限流（失败次数过多），请稍后再试", 429)
            if r.status_code != 200:
                raise ManagerError(f"Oxygen 号池登录失败（HTTP {r.status_code}）：{_detail_of(r)}", r.status_code)
            self._logged_in = True
            self._base = base
            self._username = username
            self._password = password
            return client

    async def _request(self, method: str, path: str, *, json: Any = None, params: Any = None,
                       timeout: float | None = None) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(2):
            client = await self._ensure_login()
            base, _, _ = self.cfg()
            try:
                r = await client.request(
                    method, base + path, json=json, params=params,
                    timeout=httpx.Timeout(timeout) if timeout else None,
                )
            except Exception as exc:  # noqa: BLE001
                self._logged_in = False
                raise ManagerError(f"无法连接 Oxygen 号池（{base}）：{_friendly(exc)}") from exc
            if r.status_code == 401 and attempt == 0:
                # 会话过期（如上游重启 / cookie 到期）：重新登录再试一次
                self._logged_in = False
                continue
            return r
        raise ManagerError("Oxygen 号池鉴权失败", 401) from last_exc

    @staticmethod
    def _json_or_raise(r: httpx.Response, action: str) -> Any:
        if r.status_code >= 400:
            detail = _detail_of(r)
            if r.status_code == 404:
                raise ManagerNotFound(f"{action}失败：{detail}", 404)
            raise ManagerError(f"{action}失败（HTTP {r.status_code}）：{detail}", r.status_code)
        try:
            return r.json()
        except Exception as exc:  # noqa: BLE001
            raise ManagerError(f"{action}失败：响应不是合法 JSON") from exc

    # ------------------------------------------------------------ 密钥管理

    async def create_key(self, payload: dict) -> dict:
        r = await self._request("POST", "/api/keys", json=payload)
        data = self._json_or_raise(r, "创建 Oxygen 号池密钥")
        if not isinstance(data, dict):
            raise ManagerError("创建 Oxygen 号池密钥失败：响应格式异常")
        return data

    async def patch_key(self, key_id: int, patch: dict) -> dict:
        r = await self._request("PATCH", f"/api/keys/{int(key_id)}", json=patch)
        return self._json_or_raise(r, "更新 Oxygen 号池密钥")

    async def delete_key(self, key_id: int) -> bool:
        r = await self._request("DELETE", f"/api/keys/{int(key_id)}")
        if r.status_code == 404:
            return False
        self._json_or_raise(r, "删除 Oxygen 号池密钥")
        return True

    async def reveal_key(self, key_id: int) -> dict:
        r = await self._request("POST", f"/api/keys/{int(key_id)}/reveal")
        return self._json_or_raise(r, "取回 Oxygen 号池密钥")

    async def key_usage(self, key_id: int) -> dict:
        r = await self._request("GET", f"/api/keys/{int(key_id)}/usage", timeout=8.0)
        data = self._json_or_raise(r, "查询 Oxygen 号池密钥用量")
        if not isinstance(data, dict):
            raise ManagerError("查询 Oxygen 号池密钥用量失败：响应格式异常")
        return data

    async def list_keys(self) -> list:
        r = await self._request("GET", "/api/keys")
        data = self._json_or_raise(r, "读取 Oxygen 号池密钥列表")
        return data if isinstance(data, list) else []

    async def list_accounts(self) -> dict:
        """读取号池账号列表（含每个账号的积分余额 credits）。"""
        r = await self._request("GET", "/api/accounts", timeout=15.0)
        data = self._json_or_raise(r, "读取 Oxygen 号池账号列表")
        return data if isinstance(data, dict) else {}

    # ------------------------------------------------------------ 模型

    # 客户端（Cherry Studio / Chatbox / Cline 等）靠这些能力字段判断模型能不能收图、
    # 上下文多长、是否支持推理；之前只留 id/owned_by/created，等于告诉客户端「纯文本」。
    _CAP_KEYS = (
        "name", "context_length", "max_output_tokens", "supports_images", "modalities",
        "supports_reasoning", "supported_reasoning_levels", "reasoning_supported_efforts",
        "supports_tool_call", "is_default",
    )

    @classmethod
    def _cap_fields(cls, m: dict) -> dict:
        out: dict = {}
        for k in cls._CAP_KEYS:
            v = m.get(k)
            if v is not None and not isinstance(v, (dict, list, str, int, float, bool)):
                continue
            if v is not None:
                out[k] = v
        return out

    async def gateway_models(self, gateway_key: str) -> list[dict]:
        """通过网关 /v1/models 拉取模型清单（用一把真实网关密钥鉴权）。"""
        base, _, _ = self.cfg()
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=4.0)) as c:
                r = await c.get(base + "/v1/models", headers={"Authorization": f"Bearer {gateway_key}"})
        except Exception as exc:  # noqa: BLE001
            raise ManagerError(f"无法连接 Oxygen 号池网关（{base}）：{_friendly(exc)}") from exc
        if r.status_code >= 400:
            raise ManagerError(f"读取模型列表失败（HTTP {r.status_code}）：{_detail_of(r)}", r.status_code)
        try:
            data = r.json()
        except Exception as exc:  # noqa: BLE001
            raise ManagerError("读取模型列表失败：响应不是合法 JSON") from exc
        items = data.get("data") if isinstance(data, dict) else None
        out: list[dict] = []
        if isinstance(items, list):
            for m in items:
                if isinstance(m, dict) and m.get("id"):
                    out.append({
                        "id": str(m["id"]),
                        "owned_by": str(m.get("owned_by") or "workbuddy"),
                        "created": int(m.get("created") or 0) if str(m.get("created") or "0").isdigit() else 0,
                        **self._cap_fields(m),
                    })
        return out

    async def model_catalog(self) -> list[dict]:
        """兜底：从面板模型中心（/api/model-catalog）取列表。"""
        r = await self._request("GET", "/api/model-catalog?realm=cn", timeout=30.0)
        data = self._json_or_raise(r, "读取模型中心")
        models = data.get("models") if isinstance(data, dict) else None
        out: list[dict] = []
        if isinstance(models, list):
            for m in models:
                if not isinstance(m, dict):
                    continue
                mid = m.get("id") or m.get("model") or m.get("name")
                if not mid:
                    continue
                out.append({
                    "id": str(mid),
                    "owned_by": "workbuddy",
                    "created": int(m.get("created") or 0) if str(m.get("created") or "0").isdigit() else 0,
                    **self._cap_fields(m),
                })
        return out


    # ------------------------------------------------------------ 号池管理（管理端通用代理）

    async def admin_call(self, method: str, path: str, *, json: Any = None, params: Any = None,
                         timeout: float | None = 20.0) -> Any:
        """调用号池引擎管理端任意 /api 路径，返回 JSON；HTTP 错误转 ManagerError。"""
        r = await self._request(method, path, json=json, params=params, timeout=timeout)
        if r.status_code >= 400:
            detail = _detail_of(r)
            if r.status_code == 404:
                raise ManagerNotFound(detail, 404)
            raise ManagerError(detail, r.status_code)
        if not (r.content or b"").strip():
            return {}
        try:
            return r.json()
        except Exception as exc:  # noqa: BLE001
            raise ManagerError("号池引擎响应不是合法 JSON") from exc

    async def upstream_status(self) -> dict:
        data = await self.admin_call("GET", "/api/upstream/status", timeout=10.0)
        return data if isinstance(data, dict) else {}

    async def delete_account(self, filename: str) -> dict:
        from urllib.parse import quote
        data = await self.admin_call("DELETE", "/api/accounts/" + quote(filename, safe=""))
        return data if isinstance(data, dict) else {"success": True}

    async def start_account_login(self, payload: dict) -> dict:
        data = await self.admin_call("POST", "/api/auth/start", json=payload, timeout=40.0)
        return data if isinstance(data, dict) else {}

    async def poll_account_login(self, state: str, realm: str = "cn", region: str = "") -> dict:
        params: dict[str, Any] = {"state": state, "realm": realm}
        if region:
            params["region"] = region
        data = await self.admin_call("GET", "/api/auth/poll", params=params, timeout=45.0)
        return data if isinstance(data, dict) else {}

    async def list_proxy_routes(self) -> dict:
        data = await self.admin_call("GET", "/api/proxy-routes")
        return data if isinstance(data, dict) else {}

    async def create_proxy_route(self, payload: dict) -> dict:
        data = await self.admin_call("POST", "/api/proxy-routes", json=payload)
        return data if isinstance(data, dict) else {}

    async def update_proxy_route(self, name: str, payload: dict) -> dict:
        from urllib.parse import quote
        data = await self.admin_call("PUT", "/api/proxy-routes/" + quote(name, safe=""), json=payload)
        return data if isinstance(data, dict) else {}

    async def delete_proxy_route(self, name: str) -> dict:
        from urllib.parse import quote
        data = await self.admin_call("DELETE", "/api/proxy-routes/" + quote(name, safe=""))
        return data if isinstance(data, dict) else {"ok": True}

    async def get_sandbox(self) -> dict:
        data = await self.admin_call("GET", "/api/sandbox")
        return data if isinstance(data, dict) else {}

    async def set_sandbox(self, enabled: bool) -> dict:
        data = await self.admin_call("PUT", "/api/sandbox", json={"enabled": bool(enabled)})
        return data if isinstance(data, dict) else {}

    async def sync_sandbox(self) -> dict:
        data = await self.admin_call("POST", "/api/sandbox/sync")
        return data if isinstance(data, dict) else {}

    async def set_cold_days(self, days: int) -> dict:
        """设置冷号轮休天数（0 = 关闭；1-30 = 当班一天后连休 N 天）。

        号池引擎会写入上游配置并重启上游调度，等待其验证生效后才返回（可能耗时数秒）。
        """
        data = await self.admin_call("PUT", "/api/pool/cold", json={"cold_days": int(days)}, timeout=90.0)
        return data if isinstance(data, dict) else {}


    async def refresh_credits(self, force: bool = True, file: str | None = None) -> dict:
        """向号池引擎查询账号实时积分余额（force=True 强制绕过缓存直查上游）。"""
        params: dict[str, Any] = {"force": "true" if force else "false"}
        if file:
            params["file"] = file
        data = await self.admin_call("POST", "/api/accounts/refresh-credits", params=params, timeout=80.0)
        return data if isinstance(data, dict) else {}


    async def daily_plan(self) -> dict:
        data = await self.admin_call("GET", "/api/accounts/daily-plan")
        return data if isinstance(data, dict) else {}

    async def save_daily_plan(self, payload: dict) -> dict:
        data = await self.admin_call("PUT", "/api/accounts/daily-plan", json=payload)
        return data if isinstance(data, dict) else {}

    async def run_daily_checkin(self) -> dict:
        """立即对号池全部账号执行一次签到（号池引擎会按账号间隔放慢，耗时较长）。"""
        data = await self.admin_call("POST", "/api/accounts/daily-plan/run", json={"task": "checkin"}, timeout=900.0)
        return data if isinstance(data, dict) else {}

    async def task_scheduler(self) -> dict:
        data = await self.admin_call("GET", "/api/accounts/task-scheduler")
        return data if isinstance(data, dict) else {}

    async def checkin_account(self, filename: str) -> dict:
        from urllib.parse import quote
        data = await self.admin_call("POST", "/api/accounts/" + quote(filename, safe="") + "/checkin", timeout=180.0)
        return data if isinstance(data, dict) else {}

    async def checkin_logs(self, limit: int = 12) -> dict:
        data = await self.admin_call("GET", "/api/checkin-logs", params={"limit": int(limit)}, timeout=30.0)
        return data if isinstance(data, dict) else {}


manager = ManagerClient()
