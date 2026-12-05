@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo This will delete:
echo   server\server_data.json
echo   server\server_log.txt
choice /C YN /M "Continue"
if errorlevel 2 goto :cancelled

set "FAILED=0"
if exist "server\server_data.json" (
    del /q "server\server_data.json"
    if exist "server\server_data.json" set "FAILED=1"
)
if exist "server\server_log.txt" (
    del /q "server\server_log.txt"
    if exist "server\server_log.txt" set "FAILED=1"
)

if "%FAILED%"=="1" (
    echo Failed to delete one or more files.
    pause
    exit /b 1
)
echo Reset complete.
pause
exit /b 0

:cancelled
echo Cancelled.
exit /b 0