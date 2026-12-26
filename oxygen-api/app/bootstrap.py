"""启动引导：建库、初始化管理员、自动探测 Oxygen 号池连接。"""
from __future__ import annotations

import logging
import secrets
from pathlib import Path

from . import config, db, security, services
from .manager_client import manager

log = logging.getLogger("relay.bootstrap")


def init() -> None:
    db.init_schema()
    security.ensure_secret()
    _ensure_admin()


def _ensure_admin() -> None:
    count = int(db.scalar("SELECT COUNT(*) FROM users", (), 0) or 0)
    if count > 0:
        return
    username = config.ADMIN_USERNAME
    password = config.ADMIN_PASSWORD
    generated = False
    if not password:
        password = secrets.token_urlsafe(12)
        generated = True
    try:
        db.execute(
            "INSERT INTO users(username, pwd_hash, role, enabled, quota_credit, quota_tokens, daily_quota, sv, note, created_at) "
            "VALUES (?, ?, 'admin', 1, 0, 0, 0, 1, ?, ?)",
            (username, security.hash_password(password), "初始管理员", db.now_ts()),
        )
    except Exception:  # noqa: BLE001
        return
    if generated:
        try:
            config.INITIAL_PASSWORD_FILE.write_text(password + "\n", encoding="utf-8")
        except OSError:
            pass
        log.warning("Oxygen Api 已创建初始管理员 %s，初始密码已写入 %s", username, config.INITIAL_PASSWORD_FILE)
        print(f"[oxygen-api] 初始管理员账号: {username}")
        print(f"[oxygen-api] 初始管理员密码: {password}")
        print(f"[oxygen-api] （已保存到 {config.INITIAL_PASSWORD_FILE}，登录后请尽快修改）")


def _read_manager_env_password() -> str:
    env_file = config.MANAGER_DIR / ".env"
    if not env_file.is_file():
        return ""
    try:
        for line in env_file.read_text(encoding="utf-8-sig", errors="ignore").splitlines():
            s = line.strip()
            if s.startswith("WB_ADMIN_PASSWORD="):
                v = s.split("=", 1)[1].strip().strip('"').strip("'")
                return v
    except OSError:
        return ""
    return ""


def _read_initial_password_file() -> str:
    path = config.MANAGER_DIR / "data" / "initial-admin-password.txt"
    try:
        if path.is_file():
            v = path.read_text(encoding="utf-8-sig", errors="ignore").strip().splitlines()[0].strip()
            if 4 <= len(v) <= 128:
                return v
    except (OSError, IndexError):
        pass
    return ""


def manager_password_candidates() -> list[tuple[str, str]]:
    """本机可自动探测到的 Oxygen 号池管理员密码候选。"""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(src: str, pwd: str) -> None:
        if pwd and pwd not in seen:
            seen.add(pwd)
            out.append((src, pwd))

    if config.MANAGER_ADMIN_PASSWORD:
        add("环境变量 RELAY_MANAGER_ADMIN_PASSWORD", config.MANAGER_ADMIN_PASSWORD)
    add("同目录 .env", _read_manager_env_password())
    add("同目录 data/initial-admin-password.txt", _read_initial_password_file())
    return out


async def auto_connect_manager(force: bool = False) -> dict:
    """尝试用本机可发现的凭据登录 Oxygen 号池。

    已配置密码时默认跳过（除非 force）。最多尝试 3 个候选，避免触发上游登录限流。
    """
    base, username, saved = manager.cfg()
    if saved and not force:
        return {"ok": True, "skipped": True, "message": "已配置 Oxygen 号池连接凭据"}

    from .manager_client import ManagerClient

    candidates = manager_password_candidates()
    if not candidates:
        return {"ok": False, "message": "未发现可自动使用的管理员密码，请在「号池管理 → 连接设置」中手动填写"}

    last_msg = "自动检测未成功"
    for src, pwd in candidates[:3]:
        res = await ManagerClient.login(base, username, pwd)
        if res.get("ok"):
            db.set_setting("manager_admin_password", pwd)
            manager.reset_session()
            message = f"已连接上游服务（凭据来源：{src}）"
            log.info(message)
            return {"ok": True, "message": message, "source": src}
        last_msg = res.get("message") or last_msg
    return {"ok": False, "message": f"自动检测未成功：{last_msg}"}
