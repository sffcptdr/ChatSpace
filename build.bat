@echo off
chcp 65001 >nul 2>&1

echo 正在清理旧文件...
if exist "build" rmdir /s /q "build" >nul 2>&1
if exist "dist" rmdir /s /q "dist" >nul 2>&1
if exist "ChatServer.exe" del /q "ChatServer.exe" >nul 2>&1
if exist "ChatClient.exe" del /q "ChatClient.exe" >nul 2>&1
if exist "ChatServer.spec" del /q "ChatServer.spec" >nul 2>&1
if exist "ChatClient.spec" del /q "ChatClient.spec" >nul 2>&1
if exist "server\__pycache__" rmdir /s /q "server\__pycache__" >nul 2>&1
if exist "client\__pycache__" rmdir /s /q "client\__pycache__" >nul 2>&1

where pyinstaller >nul 2>&1
if %errorlevel% neq 0 (
    echo 正在安装 PyInstaller...
    pip install pyinstaller >nul 2>&1
)

echo 正在打包服务端 ChatServer.exe...
pyinstaller -F --noconfirm --name ChatServer --add-data "server/web;web" --distpath . --workpath ./build/server --specpath ./build server\server.py

echo 正在打包客户端 ChatClient.exe...
pyinstaller -F --noconfirm --name ChatClient --add-data "client/web;web" --distpath . --workpath ./build/client --specpath ./build client\client.py

if exist "build" rmdir /s /q "build" >nul 2>&1
if exist "server\__pycache__" rmdir /s /q "server\__pycache__" >nul 2>&1
if exist "client\__pycache__" rmdir /s /q "client\__pycache__" >nul 2>&1

echo 打包完成！生成了 ChatServer.exe 和 ChatClient.exe
pause
exit