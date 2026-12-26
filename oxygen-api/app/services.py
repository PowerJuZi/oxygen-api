"""业务服务：令牌 ↔ 上游网关密钥映射、用量同步、模型配置等。"""
from __future__ import annotations

import asyncio
import json
import secrets
import time
from typing import Any

from . import config, db
from .manager_client import ManagerError, ManagerNotFound, manager

TOKEN_PREFIX = "sk-"
DEFAULT_TOKEN_MODELS: list[str] = []

# ---------------------------------------------------------------- 时间


def now_ts() -> int:
    return int(time.time())


def day_start(ts: int | None = None) -> int:
    lt = time.localtime(ts if ts is not None else time.time())
    return int(time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1)))


# ---------------------------------------------------------------- 令牌基础


def new_station_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(36)


def manager_key_name(token_id: int, username: str, name: str) -> str:
    """上游密钥名：oxygen#<令牌id>-<用户名>-<令牌名>，保留中文，空白/控制字符折成 '-'。"""
    import re as _re

    def clean(v: str, fallback: str) -> str:
        s = _re.sub(r"[\x00-\x1f\x7f]+", "", v or "")
        s = _re.sub(r"[\s/\\#]+", "-", s).strip("-")
        return s or fallback

    clean_user = clean(username, "user")
    clean_name = clean(name, "token")
    tid = f"{int(token_id)}"
    # 名称总长受上游限制（64），优先保留前缀与令牌 id，截断令牌名部分
    head = f"oxygen#{tid}-{clean_user}-"
    room = max(1, 64 - len(head))
    return (head + clean_name[:room])[:64]


def parse_models(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(x) for x in raw if str(x)]
    try:
        data = json.loads(raw or "[]")
        return [str(x) for x in data if str(x)] if isinstance(data, list) else []
    except (TypeError, ValueError):
        return []


def _clean_models_list(models: Any) -> list[str]:
    if models is None:
        return []
    out: list[str] = []
    for m in models:
        s = str(m).strip()
        if s and s not in out:
            out.append(s[:128])
    return out[:200]


# ---------------------------------------------------------------- 模型配置


def models_config() -> dict:
    mode = db.get_setting("models_mode", "all") or "all"
    if mode not in ("all", "whitelist"):
        mode = "all"
    whitelist = parse_models(db.get_json("models_whitelist", []))
    cache = db.get_json("models_cache", [])
    if not isinstance(cache, list):
        cache = []
    return {"mode": mode, "whitelist": whitelist, "cache": cache}


def allowed_model_ids() -> list[str]:
    cfg = models_config()
    if cfg["mode"] == "whitelist":
        return list(dict.fromkeys(cfg["whitelist"]))
    return list(dict.fromkeys(str(m.get("id")) for m in cfg["cache"] if isinstance(m, dict) and m.get("id")))


def model_public_catalog() -> list[dict]:
    """给前端的可用模型清单（带 owned_by / created / 是否来自白名单）。"""
    cfg = models_config()
    cache_by_id = {str(m.get("id")): m for m in cfg["cache"] if isinstance(m, dict) and m.get("id")}
    if cfg["mode"] == "whitelist":
        ids = list(dict.fromkeys(cfg["whitelist"]))
    else:
        ids = list(dict.fromkeys(cache_by_id.keys()))
    out: list[dict] = []
    for mid in ids:
        m = cache_by_id.get(mid) or {}
        out.append({
            "id": mid,
            "owned_by": "oxygen",
            "created": int(m.get("created") or 0),
            "whitelisted": cfg["mode"] == "whitelist",
        })
    return out


def model_allowed(model: str) -> bool:
    cfg = models_config()
    if cfg["mode"] == "whitelist":
        return model in cfg["whitelist"]
    return True


def models_cache_at() -> int:
    try:
        return int(db.get_setting("models_cache_at", "0") or 0)
    except ValueError:
        return 0


async def fetch_manager_models() -> tuple[list[dict], str]:
    """从 Oxygen 号池拉模型：优先网关 /v1/models（用现有令牌对应的上游密钥），
    失败时退回面板的模型中心。"""
    rows = db.query(
        "SELECT * FROM tokens WHERE manager_key_plain IS NOT NULL AND manager_key_plain != '' "
        "ORDER BY enabled DESC, id ASC LIMIT 5"
    )
    last: ManagerError | None = None
    for row in rows:
        try:
            items = await manager.gateway_models(row["manager_key_plain"])
        except ManagerError as exc:
            last = exc
            continue
        if items:
            return items, "gateway"
        last = ManagerError("Oxygen 号池返回了空模型列表（可能尚未添加可用账号 / 上游）")
    try:
        items = await manager.model_catalog()
        if items:
            return items, "catalog"
    except ManagerError as exc:
        last = exc
    raise last or ManagerError("Oxygen 号池中暂无可用模型：请先在面板添加账号并确认上游在线")


# ---------------------------------------------------------------- 进程内同步状态

_sync_locks: dict[int, asyncio.Lock] = {}
_last_sync: dict[int, float] = {}
_fail_until: dict[int, float] = {}


def _sync_lock(token_id: int) -> asyncio.Lock:
    lock = _sync_locks.get(token_id)
    if lock is None:
        lock = asyncio.Lock()
        _sync_locks[token_id] = lock
    return lock


# ---------------------------------------------------------------- 上游密钥映射


async def provision_manager_key(token_id: int) -> dict:
    """在中转站令牌尚无上游密钥时，到 Oxygen 号池新建一把并回填映射。"""
    token = db.query_one("SELECT * FROM tokens WHERE id = ?", (token_id,))
    if not token:
        raise ManagerError("令牌不存在")
    user = db.query_one("SELECT * FROM users WHERE id = ?", (token["user_id"],))
    username = user["username"] if user else "unknown"
    payload = {
        "name": manager_key_name(int(token["id"]), username, token["name"]),
        "expires_at": token["expires_at"],
        "max_ips": 0,
        "ip_allowlist": [],
        "models": [],
        "quota": int(token["quota_tokens"] or 0),
        "quota_credit": float(token["quota_credit"] or 0),
        "daily_quota": int(token["daily_quota"] or 0),
    }
    created = await manager.create_key(payload)
    key_id = created.get("id") if isinstance(created, dict) else None
    plain = created.get("key") if isinstance(created, dict) else None
    if not key_id or not plain:
        raise ManagerError("Oxygen 号池返回的密钥数据不完整")
    db.execute(
        "UPDATE tokens SET manager_key_id = ?, manager_key_plain = ? WHERE id = ?",
        (int(key_id), str(plain), token_id),
    )
    return db.query_one("SELECT * FROM tokens WHERE id = ?", (token_id,)) or token


async def ensure_manager_key(token: dict) -> dict:
    """保证令牌可用：缺少上游密钥明文时先 reveal，再不行就重建。"""
    if token.get("manager_key_id") and token.get("manager_key_plain"):
        return token
    tid = int(token["id"])
    if token.get("manager_key_id"):
        try:
            found = await manager.reveal_key(int(token["manager_key_id"]))
            key = found.get("key") if isinstance(found, dict) else None
            if key:
                db.execute("UPDATE tokens SET manager_key_plain = ? WHERE id = ?", (str(key), tid))
                return db.query_one("SELECT * FROM tokens WHERE id = ?", (tid,)) or token
        except ManagerNotFound:
            pass
        except ManagerError:
            return token
    try:
        return await provision_manager_key(tid)
    except ManagerError:
        return token


async def push_manager_key(token_id: int) -> tuple[bool, str]:
    """把令牌的额度 / 状态 / 名称同步到 Oxygen 号池密钥。返回 (是否成功, 提示)。"""
    token = db.query_one("SELECT * FROM tokens WHERE id = ?", (token_id,))
    if not token:
        return False, "令牌不存在"
    user = db.query_one("SELECT * FROM users WHERE id = ?", (token["user_id"],))
    username = user["username"] if user else "unknown"
    if not token.get("manager_key_id"):
        try:
            await provision_manager_key(token_id)
            return True, ""
        except ManagerError as exc:
            return False, str(exc)
    patch = {
        "name": manager_key_name(int(token["id"]), username, token["name"]),
        "enabled": bool(token["enabled"]),
        "expires_at": token["expires_at"],
        "quota": int(token["quota_tokens"] or 0),
        "quota_credit": float(token["quota_credit"] or 0),
        "daily_quota": int(token["daily_quota"] or 0),
    }
    try:
        await manager.patch_key(int(token["manager_key_id"]), patch)
        return True, ""
    except ManagerNotFound:
        try:
            await provision_manager_key(token_id)
            return True, ""
        except ManagerError as exc:
            return False, str(exc)
    except ManagerError as exc:
        return False, str(exc)


async def revoke_manager_key(token_row: dict) -> None:
    key_id = token_row.get("manager_key_id")
    if not key_id:
        return
    try:
        await manager.delete_key(int(key_id))
    except ManagerError:
        pass


async def sync_token_usage(token_id: int, force: bool = False) -> dict | None:
    """从 Oxygen 号池同步一把令牌对应上游密钥的累计用量。"""
    token = db.query_one("SELECT * FROM tokens WHERE id = ?", (token_id,))
    if not token:
        return None
    if not token.get("manager_key_id"):
        return token
    now = time.time()
    if not force:
        if now < _fail_until.get(token_id, 0):
            return token
        if (now - _last_sync.get(token_id, 0)) < 2.0:
            return token
    async with _sync_lock(token_id):
        token = db.query_one("SELECT * FROM tokens WHERE id = ?", (token_id,))
        if not token:
            return None
        if not token.get("manager_key_id"):
            return token
        try:
            usage = await manager.key_usage(int(token["manager_key_id"]))
        except ManagerNotFound:
            try:
                await provision_manager_key(token_id)
                _last_sync[token_id] = time.time()
            except ManagerError:
                _fail_until[token_id] = time.time() + 10.0
            return db.query_one("SELECT * FROM tokens WHERE id = ?", (token_id,))
        except ManagerError:
            _fail_until[token_id] = time.time() + 10.0
            return token
        fields: list[str] = []
        vals: list[Any] = []
        if "used_credit" in usage:
            fields.append("used_credit = ?")
            vals.append(round(float(usage.get("used_credit") or 0), 6))
        if "used_tokens" in usage:
            fields.append("used_tokens = ?")
            vals.append(int(usage.get("used_tokens") or 0))
        if "daily_used_tokens" in usage:
            fields.append("daily_used_tokens = ?")
            vals.append(int(usage.get("daily_used_tokens") or 0))
        if "daily_used_day" in usage:
            fields.append("daily_day = ?")
            vals.append(str(usage.get("daily_used_day") or ""))
        if fields:
            vals.append(token_id)
            db.execute(f"UPDATE tokens SET {', '.join(fields)} WHERE id = ?", tuple(vals))
        _last_sync[token_id] = time.time()
        _fail_until.pop(token_id, None)
        return db.query_one("SELECT * FROM tokens WHERE id = ?", (token_id,))


# ---------------------------------------------------------------- 序列化 / 聚合


def token_public(row: dict, today_tokens: int | None = None) -> dict:
    tok = str(row.get("token") or "")
    return {
        "id": int(row["id"]),
        "user_id": int(row["user_id"]),
        "name": row["name"],
        "prefix": row["prefix"],
        "masked": (str(row["prefix"]) + "••••" + tok[-4:]) if tok else "",
        "enabled": bool(row["enabled"]),
        "expires_at": row["expires_at"],
        "quota_credit": float(row["quota_credit"] or 0),
        "quota_tokens": int(row["quota_tokens"] or 0),
        "daily_quota": int(row["daily_quota"] or 0),
        "used_credit": round(float(row["used_credit"] or 0), 6),
        "used_tokens": int(row["used_tokens"] or 0),
        "today_tokens": int(today_tokens or 0),
        "models": parse_models(row["models"]),
        "manager_key_id": row.get("manager_key_id"),
        "request_count": int(row["request_count"] or 0),
        "last_used_at": row["last_used_at"],
        "created_at": int(row["created_at"]),
    }


def today_tokens_of_token(token_id: int) -> int:
    return int(db.scalar(
        "SELECT COALESCE(SUM(total_tokens), 0) FROM usage_logs WHERE token_id = ? AND ts >= ?",
        (token_id, day_start()), 0,
    ) or 0)


def user_aggregate(user_id: int) -> dict:
    ts = day_start()
    tokens = db.query("SELECT * FROM tokens WHERE user_id = ?", (user_id,))
    used_credit = round(sum(float(t["used_credit"] or 0) for t in tokens), 6)
    used_tokens = sum(int(t["used_tokens"] or 0) for t in tokens)
    today = db.query_one(
        "SELECT COALESCE(SUM(total_tokens), 0) AS t, COALESCE(SUM(credit), 0) AS c, COUNT(*) AS n "
        "FROM usage_logs WHERE user_id = ? AND ts >= ?",
        (user_id, ts),
    ) or {}
    return {
        "used_credit": used_credit,
        "used_tokens": used_tokens,
        "today_tokens": int(today.get("t") or 0),
        "today_credit": round(float(today.get("c") or 0), 6),
        "today_requests": int(today.get("n") or 0),
        "token_count": len(tokens),
        "active_token_count": sum(1 for t in tokens if t["enabled"]),
    }


def profile(user: dict) -> dict:
    agg = user_aggregate(int(user["id"]))
    return {
        "id": int(user["id"]),
        "username": user["username"],
        "role": user["role"],
        "enabled": bool(user["enabled"]),
        "quota_credit": float(user["quota_credit"] or 0),
        "quota_tokens": int(user["quota_tokens"] or 0),
        "daily_quota": int(user["daily_quota"] or 0),
        "used_credit": agg["used_credit"],
        "used_tokens": agg["used_tokens"],
        "today_tokens": agg["today_tokens"],
        "today_credit": agg["today_credit"],
        "today_requests": agg["today_requests"],
        "token_count": agg["token_count"],
        "active_token_count": agg["active_token_count"],
        "invite_code": user.get("invite_code") or "",
        "note": user.get("note") or "",
        "created_at": int(user["created_at"]),
        "last_login_at": user.get("last_login_at"),
    }


def validate_token_fields(data: dict, *, partial: bool = False) -> dict:
    """校验并归一化令牌的额度/名称/模型字段；抛 ValueError 带中文提示。"""
    out: dict[str, Any] = {}

    def _num(v: Any, label: str, *, integer: bool, minimum: float = 0.0) -> Any:
        try:
            n = float(v) if not integer else int(v)
        except (TypeError, ValueError):
            raise ValueError(f"{label}格式不正确") from None
        if n < minimum:
            raise ValueError(f"{label}不能小于 {minimum:g}")
        if not integer and n > 1e12:
            raise ValueError(f"{label}超出范围")
        if integer and n > 10 ** 15:
            raise ValueError(f"{label}超出范围")
        return n

    if "name" in data and data["name"] is not None:
        name = str(data["name"]).strip()
        if not (1 <= len(name) <= 32):
            raise ValueError("令牌名称需为 1–32 个字符")
        if any(ord(ch) < 32 for ch in name):
            raise ValueError("令牌名称包含非法字符")
        out["name"] = name
    if "quota_credit" in data and data["quota_credit"] is not None:
        out["quota_credit"] = round(float(_num(data["quota_credit"], "积分额度", integer=False)), 6)
    if "quota_tokens" in data and data["quota_tokens"] is not None:
        out["quota_tokens"] = int(_num(data["quota_tokens"], "Token 额度", integer=True))
    if "daily_quota" in data and data["daily_quota"] is not None:
        out["daily_quota"] = int(_num(data["daily_quota"], "每日 Token 上限", integer=True))
    if "enabled" in data and data["enabled"] is not None:
        out["enabled"] = 1 if bool(data["enabled"]) else 0
    if "expires_at" in data:
        v = data["expires_at"]
        if v is None or v == "" or (isinstance(v, (int, float)) and v <= 0):
            out["expires_at"] = None
        else:
            try:
                ts = int(v)
            except (TypeError, ValueError):
                raise ValueError("过期时间格式不正确") from None
            if not partial and ts <= now_ts():
                raise ValueError("过期时间必须晚于当前时间")
            out["expires_at"] = ts
    if "models" in data and data["models"] is not None:
        if not isinstance(data["models"], list):
            raise ValueError("模型限制格式不正确")
        out["models"] = _clean_models_list(data["models"])
    return out


def apply_token_patch(token_row: dict, fields: dict) -> dict:
    """写库（fields 需已通过 validate_token_fields）。返回最新行。"""
    if not fields:
        return token_row
    sets: list[str] = []
    vals: list[Any] = []
    for k, v in fields.items():
        if k == "models":
            sets.append("models = ?")
            vals.append(json.dumps(v, ensure_ascii=False))
        else:
            sets.append(f"{k} = ?")
            vals.append(v)
    vals.append(int(token_row["id"]))
    db.execute(f"UPDATE tokens SET {', '.join(sets)} WHERE id = ?", tuple(vals))
    return db.query_one("SELECT * FROM tokens WHERE id = ?", (token_row["id"],)) or token_row
