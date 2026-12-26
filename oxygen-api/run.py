#!/usr/bin/env python3
"""启动 WorkBuddy Relay（读取 relay/.env，环境变量优先）。"""
from __future__ import annotations

import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

import uvicorn  # noqa: E402

from app import config  # noqa: E402


def main() -> None:
    print("=" * 62)
    print(f"  {config.SITE_NAME} v{config.VERSION}  ·  API 中转站")
    print(f"  本机访问 : http://{config.HOST}:{config.PORT}")
    print(f"  数据目录 : {config.DATA_DIR}")
    print(f"  上游服务 : {config.DEFAULT_MANAGER_URL}")
    print("=" * 62)
    uvicorn.run(
        "app.main:app",
        host=config.HOST,
        port=config.PORT,
        log_level="info",
        access_log=False,
    )


if __name__ == "__main__":
    main()
