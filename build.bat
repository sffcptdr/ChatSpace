@echo off
chcp 65001 >nul 2>&1
cd /d "%~dp0"

echo 正在清理旧文件...
if exist "build" rmdir /s /q "build" >nul 2>&1
if exist "dist" rmdir /s /q "dist" >nul 2>&1
if exist "ChatServer.exe" del /q "ChatServer.exe" >nul 2>&1
if exist "ChatClient.exe" del /q "ChatClient.exe" >nul 2>&1
if exist "ChatServer.spec" del /q "ChatServer.spec" >nul 2>&1
if exist "ChatClient.spec" del /q "ChatClient.spec" >nul 2>&1

where pyinstaller >nul 2>&1
if %errorlevel% neq 0 (
    echo 正在安装 PyInstaller...
    pip install pyinstaller >nul 2>&1
)

echo 正在打包服务端 ChatServer.exe...
cd server
pyinstaller -F -w --noconfirm --name ChatServer --add-data "web;web" server.py
move /Y dist\ChatServer.exe ..\ChatServer.exe >nul 2>&1
cd ..

echo 正在打包客户端 ChatClient.exe...
cd client
pyinstaller -F -w --noconfirm --name ChatClient --add-data "web;web" client.py
move /Y dist\ChatClient.exe ..\ChatClient.exe >nul 2>&1
cd ..

echo 正在清理临时文件...
if exist "server\build" rmdir /s /q "server\build" >nul 2>&1
if exist "server\dist" rmdir /s /q "server\dist" >nul 2>&1
if exist "server\ChatServer.spec" del /q "server\ChatServer.spec" >nul 2>&1
if exist "server\__pycache__" rmdir /s /q "server\__pycache__" >nul 2>&1

if exist "client\build" rmdir /s /q "client\build" >nul 2>&1
if exist "client\dist" rmdir /s /q "client\dist" >nul 2>&1
if exist "client\ChatClient.spec" del /q "client\ChatClient.spec" >nul 2>&1
if exist "client\__pycache__" rmdir /s /q "client\__pycache__" >nul 2>&1

echo 打包完成！生成了 ChatServer.exe 和 ChatClient.exe
pause
exit