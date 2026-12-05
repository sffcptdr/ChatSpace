@echo off
chcp 65001 >nul
cd /d "%~dp0"
python client\client.py
echo.
echo 客户端已退出
pause