#!/usr/bin/env bash
# 易会邮 meetmail 一键启动（Mac / Linux）
# 首次运行会自动创建虚拟环境并安装依赖
set -e
cd "$(dirname "$0")"

if [ ! -d venv ]; then
  echo "[1/2] 首次运行：创建虚拟环境并安装依赖..."
  python3 -m venv venv
  ./venv/bin/pip install -q -r requirements.txt
fi
echo "[2/2] 启动易会邮..."
echo ""
echo "  ➜  浏览器打开: http://127.0.0.1:8800"
echo ""
exec ./venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8800
