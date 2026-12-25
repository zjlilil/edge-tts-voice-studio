#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-8000}"

PY=""
if [ -x ".venv/bin/python" ] && .venv/bin/python -c "import sys" >/dev/null 2>&1; then
  PY=".venv/bin/python"
elif command -v python3 >/dev/null 2>&1 && python3 -c "import sys" >/dev/null 2>&1; then
  PY="python3"
elif command -v python >/dev/null 2>&1 && python -c "import sys" >/dev/null 2>&1; then
  PY="python"
else
  echo "[ERROR] Python 3.10+ not found. Please install Python first."
  exit 1
fi

if ! "$PY" -c "import fastapi, uvicorn, dashscope, edge_tts, dotenv, requests" >/dev/null 2>&1; then
  echo "[1/2] Installing dependencies into .venv ..."
  if [ ! -x ".venv/bin/python" ]; then
    "$PY" -m venv .venv
  fi
  PY=".venv/bin/python"
  "$PY" -m pip install -r requirements.txt
fi

echo "[2/2] Starting Bailian Voice Studio ..."
echo "Open in browser: http://127.0.0.1:${PORT}"
exec "$PY" -m uvicorn app:app --host 127.0.0.1 --port "$PORT"
