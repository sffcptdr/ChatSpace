# ChatSpace

ChatSpace 是一款基于 Python 编写的轻量级局域网即时通讯应用。
ChatSpace is a lightweight LAN instant messaging application built with Python.

与传统基于浏览器的聊天室不同，ChatSpace 引入了 pywebview 作为内置浏览器内核（底层基于 Windows 的 Edge WebView2 或 Linux/macOS 的 WebKit/Chromium）。
Unlike traditional browser-based chat rooms, ChatSpace utilizes pywebview as a built-in browser engine (underlying using Windows Edge WebView2 or Linux/macOS WebKit/Chromium).

这意味着无论是服务端还是客户端，都不需要用户手动打开外部浏览器，而是直接以独立的桌面窗口运行，提供类似于原生应用的体验。
This means that neither the server nor the client requires users to manually open an external browser. Instead, they run directly as independent desktop windows, providing a native-like experience.

整个项目由两个相互独立的程序组成：服务端（ChatServer）和客户端（ChatClient）。
The project consists of two independent programs: the Server (ChatServer) and the Client (ChatClient).

服务端不仅负责处理底层的 WebSocket 通信和业务逻辑，还会提供一个可视化的管理控制台窗口；客户端则是一个纯粹的桌面聊天窗口。
The server not only handles the underlying WebSocket communication and business logic but also provides a visual admin console window. The client is a pure desktop chat window.

## 核心特性
## Key Features

1. 独立桌面窗口：基于 pywebview 渲染，无需依赖外部 Chrome、Edge 或 Firefox 浏览器，双击即可运行。
1. Independent Desktop Windows: Rendered via pywebview, with no dependency on external Chrome, Edge, or Firefox browsers. Just double-click to run.

2. 实时通信机制：支持公共大厅群发消息，以及好友之间的点对点私聊。底层采用 WebSocket 协议保证消息实时到达。
2. Real-time Communication: Supports public lobby broadcasts and one-on-one private chats between friends. Uses the WebSocket protocol to ensure real-time message delivery.

3. 完善的好友系统：支持发送好友申请，接收方可以选择同意或拒绝。好友列表关系会持久化保存，服务端重启后不会丢失。
3. Complete Friend System: Supports sending friend requests, which recipients can accept or decline. Friend lists are persisted and will not be lost after server restarts.

4. 群组聊天功能：支持创建群聊、邀请在线好友入群、主动退出群聊。如果群主退出，系统会自动将群主转让给群内其他成员；如果所有人退出，群组会自动解散。
4. Group Chat: Supports creating groups, inviting online friends, and leaving groups. If the group owner leaves, ownership is automatically transferred to another member. If all members leave, the group is dissolved automatically.

5. 服务端管理台：服务端的窗口中内置了实时在线用户列表、滚动的系统日志（谁登录了、谁发送了什么消息），并提供了向全服发送系统广播的功能。
5. Server Admin Console: The server window includes a real-time online user list, scrolling system logs (who logged in, who sent what message), and a feature to broadcast system-wide messages.

6. 依赖自动安装：如果你直接运行 Python 源码，程序在启动时会自动检测系统中是否安装了 aiohttp 和 pywebview。如果缺失，会自动通过 pip 静默安装并重启程序，完全不需要手动配置环境。
6. Auto-Install Dependencies: If you run the Python source directly, the program will automatically check if aiohttp and pywebview are installed. If missing, it will silently install them via pip and restart the program. No manual environment setup is required.

## 目录结构
## Project Structure

```
ChatSpace/
├── server/
│   ├── server.py         # 服务端核心代码（WebSocket服务 + 管理台）
│   ├── server_log.txt    # 运行时生成：记录服务端操作日志
│   └── web/              # 服务端管理台的前端代码
│       ├── index.html
│       ├── admin.js
│       └── admin.css
├── client/
│   ├── client.py         # 客户端入口代码（加载 pywebview 窗口）
│   └── web/              # 客户端聊天界面的前端代码
│       ├── index.html
│       ├── app.js
│       └── style.css
├── server_data.json      # 运行时生成：保存好友和群组数据
└── requirements.txt      # Python 依赖清单
```

## 快速开始（源码运行）
## Quick Start (From Source)

1. 请确保您的电脑上安装了 Python 3.8 或更高版本。
1. Ensure you have Python 3.8 or higher installed.

2. 打开终端或命令提示符（Windows 的 CMD/PowerShell，macOS/Linux 的 Terminal），进入项目根目录。
2. Open a terminal or command prompt (CMD/PowerShell on Windows, Terminal on macOS/Linux) and navigate to the project root directory.

3. 执行命令 `python server/server.py`（macOS/Linux 用户若默认是 Python 3 请使用 `python3 server/server.py`）。稍等片刻，服务端的管理窗口会自动弹出。
3. Run `python server/server.py` (macOS/Linux users use `python3 server/server.py` if Python 3 is the default). The server admin window will pop up shortly.

4. 在另一个终端窗口执行命令 `python client/client.py`（或 `python3 client/client.py`）。客户端登录窗口会弹出。
4. In another terminal window, run `python client/client.py` (or `python3 client/client.py`). The client login window will appear.

5. 在登录界面输入你的用户名。服务器地址保持默认的 127.0.0.1，端口保持 9999，点击登录即可进入公共大厅。
5. Enter your username in the login form. Keep the default server address 127.0.0.1 and port 9999, then click login to enter the public lobby.

6. 如果你想在多台电脑上测试，请允许服务端监听所有网卡（例如在启动命令后加上 0.0.0.0 9999），以允许局域网内的其他设备连接。然后在客户端登录界面的“服务器”一栏填入服务端电脑的局域网 IP 地址即可。
6. If you want to test across multiple computers, allow the server to listen on all interfaces (e.g., add 0.0.0.0 9999 to the launch command) to allow other devices on the LAN to connect. Then, in the client login form, enter the LAN IP address of the server computer.

## 编译为可执行文件
## Compiling to Executables

如果你想把软件发给没有安装 Python 环境的电脑，可以使用 PyInstaller 手动编译成独立的程序。
If you want to share the application with computers that don't have Python installed, you can manually compile the code into standalone programs using PyInstaller.

首先在终端中执行 `pip install pyinstaller` 安装打包工具。
First, run `pip install pyinstaller` in the terminal to install the packaging tool.

Windows 编译指南：
Windows Compilation Guide:

1. 进入 server 目录：`cd server`
1. Enter the server directory: `cd server`

2. 执行打包命令（注意分号）：`pyinstaller -F -w --name ChatServer --add-data "web;web" server.py`
2. Run the packaging command (note the semicolon): `pyinstaller -F -w --name ChatServer --add-data "web;web" server.py`

3. 将生成的 exe 移回根目录：`move /Y dist\ChatServer.exe ..\ChatServer.exe`
3. Move the generated exe back to the root directory: `move /Y dist\ChatServer.exe ..\ChatServer.exe`

4. 对 client 目录重复上述操作：`cd .. && cd client && pyinstaller -F -w --name ChatClient --add-data "web;web" client.py && move /Y dist\ChatClient.exe ..\ChatClient.exe`
4. Repeat the above steps for the client directory: `cd .. && cd client && pyinstaller -F -w --name ChatClient --add-data "web;web" client.py && move /Y dist\ChatClient.exe ..\ChatClient.exe`

macOS 或 Linux 编译指南：
macOS or Linux Compilation Guide:

1. 进入 server 目录：`cd server`
1. Enter the server directory: `cd server`

2. 执行打包命令（注意冒号）：`pyinstaller -F -w --name ChatServer --add-data "web:web" server.py`
2. Run the packaging command (note the colon): `pyinstaller -F -w --name ChatServer --add-data "web:web" server.py`

3. 将生成的可执行文件移回根目录：`mv dist/ChatServer ../`
3. Move the generated executable back to the root directory: `mv dist/ChatServer ../`

4. 对 client 目录重复上述操作：`cd .. && cd client && pyinstaller -F -w --name ChatClient --add-data "web:web" client.py && mv dist/ChatClient ../`
4. Repeat the above steps for the client directory: `cd .. && cd client && pyinstaller -F -w --name ChatClient --add-data "web:web" client.py && mv dist/ChatClient ../`

编译完成后，根目录会生成 ChatServer 和 ChatClient。你可以将这两个文件单独提取出来发给别人，双击即可直接运行。
After compiling, ChatServer and ChatClient will be generated in the root directory. You can extract these two files and share them. They can be run by double-clicking.

## 数据存储与重置
## Data Storage and Reset

无论你是源码运行还是编译运行，好友列表和群组信息都会持久化保存在根目录的 `server_data.json` 文件中；服务端的运行日志会保存在 `server_log.txt` 中（如果源码运行则在 `server` 目录下，如果是编译运行则在 exe 同目录下）。
Whether you run from source or compiled versions, the friend list and group information are persistently saved in the `server_data.json` file in the root directory. The server runtime logs are saved in `server_log.txt` (in the `server` directory if running from source, or in the same directory as the exe if compiled).

如果你想清空所有数据（例如恢复出厂状态），只需手动删除上述两个文件（`server_data.json` 和 `server_log.txt`）即可。清理后重新启动服务端会恢复初始状态。
If you want to clear all data (e.g., reset to factory state), simply manually delete the aforementioned two files (`server_data.json` and `server_log.txt`). Restarting the server after cleaning will restore the initial state.

## 常见问题
## FAQ

客户端提示“连接失败或被服务端关闭”：请检查服务端窗口是否已经正常弹出，且服务端所在电脑的防火墙没有拦截 9999 端口的 TCP 连接。
Client shows "Connection failed or closed by server": Please check if the server window has popped up correctly, and ensure that the firewall on the server's computer is not blocking TCP connections on port 9999.

编译时提示找不到 web 资源：请确保在执行 PyInstaller 命令前，当前目录已正确切换到 server 或 client 文件夹内，保证 web 目录就在当前路径下。Windows 使用分号分隔，macOS/Linux 使用冒号分隔。
Compilation fails with missing web assets: Please ensure you have correctly switched to the server or client folder before running the PyInstaller command, ensuring the web directory is in the current path. Use a semicolon as the separator on Windows, and a colon on macOS/Linux.