@echo off
chcp 65001 >nul 2>&1

if exist "build" rmdir /s /q "build" >nul 2>&1
if exist "dist" rmdir /s /q "dist" >nul 2>&1
if exist "ChatClient.spec" del /q "ChatClient.spec" >nul 2>&1
if exist "ChatServer.spec" del /q "ChatServer.spec" >nul 2>&1
if exist "ChatClient.exe" del /q "ChatClient.exe" >nul 2>&1
if exist "ChatServer.exe" del /q "ChatServer.exe" >nul 2>&1
if exist "client\__pycache__" rmdir /s /q "client\__pycache__" >nul 2>&1
if exist "server\__pycache__" rmdir /s /q "server\__pycache__" >nul 2>&1

where pyinstaller >nul 2>&1
if %errorlevel% neq 0 (
    pip install pyinstaller >nul 2>&1
)

pyinstaller -F -w --noconfirm --name ChatServer --distpath . --workpath ./build --specpath . server\server.py
pyinstaller -F -w --noconfirm --name ChatClient --distpath . --workpath ./build --specpath . client\client.py

if exist "build" rmdir /s /q "build" >nul 2>&1
if exist "client\__pycache__" rmdir /s /q "client\__pycache__" >nul 2>&1
if exist "server\__pycache__" rmdir /s /q "server\__pycache__" >nul 2>&1

exit