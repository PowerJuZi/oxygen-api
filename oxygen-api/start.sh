#!/usr/bin/env bash
# WorkBuddy Relay 启动脚本（Linux / 腾讯云）
set -e
cd "$(dirname "$0")"

if [ -x ".venv/bin/python" ]; then
  PY=".venv/bin/python"
elif [ -x "../.runtime/python/python.exe" ]; then
  PY="../.runtime/python/python.exe"
else
  PY="python3"
fi

exec "$PY" run.py
