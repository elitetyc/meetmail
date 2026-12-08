@echo off
rem 易会邮 meetmail 一键启动（Windows）
rem 首次运行会自动创建虚拟环境并安装依赖
cd /d %~dp0

if not exist venv (
  echo [1/2] 首次运行：创建虚拟环境并安装依赖...
  python -m venv venv
  venv\Scripts\pip install -q -r requirements.txt
)
echo [2/2] 启动易会邮...
echo.
echo   ^>^>  浏览器打开: http://127.0.0.1:8800
echo.
venv\Scripts\uvicorn app.main:app --host 127.0.0.1 --port 8800
pause
