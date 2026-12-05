@echo off
chcp 65001 >nul
cd /d "%~dp0"
python server\server.py
echo.
echo 服务端已退出
pause