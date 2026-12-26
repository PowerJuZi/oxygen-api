"""Oxygen Api 配置加载（环境变量 + relay/.env）。"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
MANAGER_DIR = BASE_DIR.parent  # 与 Oxygen 号池 共用同一目录树：relay 在其内部


def _load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        k = k.strip()
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        if k and k not in os.environ:
            os.environ[k] = v


_load_env_file(BASE_DIR / ".env")

HOST = (os.environ.get("RELAY_HOST", "127.0.0.1").strip() or "127.0.0.1")
PORT = int(os.environ.get("RELAY_PORT", "8020") or 8020)

_data_env = os.environ.get("RELAY_DATA_DIR", "").strip()
if _data_env:
    _p = Path(_data_env).expanduser()
    DATA_DIR = _p if _p.is_absolute() else (BASE_DIR / _p).resolve()
else:
    DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "oxygen.db"
SECRET_FILE = DATA_DIR / "secret.key"
INITIAL_PASSWORD_FILE = DATA_DIR / "initial-admin-password.txt"
STATIC_DIR = BASE_DIR / "static"

SESSION_COOKIE = "oxy_session"
SESSION_DAYS = max(1, int(os.environ.get("RELAY_SESSION_DAYS", "7") or 7))

TRUST_PROXY = (os.environ.get("RELAY_TRUST_PROXY", "0").strip().lower() in ("1", "true", "yes", "on"))
_SECURE = os.environ.get("RELAY_SECURE_COOKIE", "auto").strip().lower()

DEFAULT_MANAGER_URL = (
    os.environ.get("RELAY_MANAGER_URL", "http://127.0.0.1:7864").strip().rstrip("/")
    or "http://127.0.0.1:7864"
)
MANAGER_ADMIN_USER = (os.environ.get("RELAY_MANAGER_ADMIN_USER", "admin").strip() or "admin")
MANAGER_ADMIN_PASSWORD = os.environ.get("RELAY_MANAGER_ADMIN_PASSWORD", "")

ADMIN_USERNAME = (os.environ.get("RELAY_ADMIN_USERNAME", "admin").strip().lower() or "admin")
ADMIN_PASSWORD = os.environ.get("RELAY_ADMIN_PASSWORD", "")

PUBLIC_BASE_URL = os.environ.get("RELAY_PUBLIC_BASE_URL", "").strip().rstrip("/")
SITE_NAME = "Oxygen Api"
VERSION = "2.0.0"


def secure_cookie_setting() -> str:
    """'auto' | '1' | '0'"""
    if _SECURE in ("1", "true", "yes", "on"):
        return "1"
    if _SECURE in ("0", "false", "no", "off"):
        return "0"
    return "auto"
