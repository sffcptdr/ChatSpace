# ChatSpace

ChatSpace 是一款基于 Python 编写的轻量级局域网即时通讯应用。
ChatSpace is a lightweight LAN instant messaging application built with Python.

与传统基于浏览器的聊天室不同，ChatSpace 引入了 pywebview 作为内置浏览器内核（底层基于 Windows 的 Edge WebView2 或 Linux/macOS 的 WebKit/Chromium）。
Unlike traditional browser-based chat rooms, ChatSpace utilizes pywebview as a built-in browser engine (underlying using Windows Edge WebView2 or Linux/macOS WebKit/Chromium).

这意味着无论是服务端还是客户端，都不需要用户手动打开外部浏览器，而是直接以独立的桌面窗口运行，提供类似于原生应用的体验。
This means that neither the server nor the client requires users to manually open an external browser. Instead, they run directly as independent desktop windows, providing a native-like experience.

整个项目由两个相互独立的程序组成：服务端（ChatServer）和客户端（ChatClient）。
The project consists of two independent programs: the Server (ChatServer) and the Client (ChatClient).

服务端不仅负责处理底层的 HTTPS/WSS 加密通信和业务逻辑，还会提供一个可视化的管理控制台窗口；客户端则是一个纯粹的桌面聊天窗口。
The server not only handles the underlying HTTPS/WSS encrypted communication and business logic but also provides a visual admin console window. The client is a pure desktop chat window.

## 核心特性
## Key Features

1. 独立桌面窗口：基于 pywebview 渲染，无需依赖外部 Chrome、Edge 或 Firefox 浏览器，双击即可运行。
1. Independent Desktop Windows: Rendered via pywebview, with no dependency on external Chrome, Edge, or Firefox browsers. Just double-click to run.

2. 全链路 HTTPS/WSS 加密：服务端首次启动自动生成自签名 TLS 证书（`server_cert.pem` / `server_key.pem`），管理台、WebSocket 通信及文件传输接口全部采用 HTTPS/WSS 协议。
2. Full HTTPS/WSS Encryption: The server automatically generates self-signed TLS certificates (`server_cert.pem` / `server_key.pem`) on first launch. Admin console, WebSocket communication, and file transfer APIs all use HTTPS/WSS.

3. 账号密码认证：登录需输入用户名与密码；首次登录自动绑定密码，密码使用 PBKDF2 哈希后持久化保存，后续登录严格校验。
3. Username & Password Authentication: Login requires a username and password. The password is bound on first login, stored as a PBKDF2 hash, and strictly verified on subsequent logins.

4. 实时通信与文件传输：支持公共大厅群发消息、好友点对点私聊、群组聊天；支持发送和下载文件附件，客户端通过浏览器下载流程将文件保存到本地。
4. Real-time Communication & File Transfer: Supports public lobby broadcasts, one-on-one private chats, and group chats. Supports sending and downloading file attachments through the browser download flow.

5. 完善的好友与群组系统：支持好友申请/同意/拒绝；支持创建群聊、邀请入群、退出群聊（群主退出自动转让、全员退出自动解散）；支持群公告、邀请/踢人权限、禁言/解禁、设管理员、转让群主以及管理员踢人申请审批。
5. Complete Friend & Group System: Supports friend requests/accept/decline; creating groups, inviting members, leaving groups (automatic ownership transfer / auto-dissolution); supports group notices, invite/kick permissions, mute/unmute, set admin, transfer ownership, and admin kick-request approval.

6. 聊天消息持久化与容量限制：公共大厅、私聊、群聊历史消息由服务端持久化保存，登录后自动同步；支持在服务端设置中配置最大消息大小与最多消息数，达到上限时自动覆盖最旧的消息。
6. Message Persistence & Capacity Limits: Public, private, and group message histories are persisted by the server and synced upon login. Maximum message size and maximum message count can be configured in server settings; oldest messages are overwritten when limits are reached.

7. 服务端管理台：内置实时在线用户列表、滚动系统日志、全服系统广播，以及网络监听地址、端口、最大消息大小、最多消息数的可视化配置。
7. Server Admin Console: Includes a real-time online user list, scrolling system logs, system-wide broadcasts, and visual configuration for listen host, port, max message size, and max message count.

8. 依赖自动安装：直接运行 Python 源码时，程序会检测 `aiohttp`、`pywebview`、`cryptography`；缺失时尝试通过 pip 安装，并在失败时提示手动安装或回退镜像源。
8. Auto-Install Dependencies: When running from source, the program checks `aiohttp`, `pywebview`, and `cryptography`; missing packages are installed via pip with mirror fallbacks and manual-install guidance on failure.

9. 用户资料与修改密码：支持设置头像、个人资料、用户改密以及密码修改确认。
9. Profiles and Password Changes: Supports avatars, profile settings, user password changes, and password-change confirmation.

10. 离线消息与已读状态：支持离线消息暂存、上线补发、已读游标和未读数量提示。
10. Offline Messages and Read Status: Supports queued offline messages, delivery after reconnect, read cursors, and unread counts.

11. 消息增强：支持消息撤回、引用回复、历史消息搜索、图片预览和附件下载。
11. Enhanced Messages: Supports recall, reply quoting, history search, image previews, and attachment downloads.

12. 文件管理与配额：支持文件大小上限、用户存储配额、文件过期时间和孤立文件清理。
12. File Management and Quotas: Supports file size limits, per-user storage quotas, upload expiration, and orphan cleanup.

13. 管理员控制台增强：支持管理员登录、封禁与解封、踢下线、审计日志筛选、消息清理、广播和可视化配置。
13. Enhanced Admin Console: Supports administrator login, bans/unbans, kicking users offline, audit log filtering, message cleanup, broadcasts, and visual configuration.

14. 管理员密码管理：支持在管理台修改管理员密码；密码只保存 PBKDF2 哈希，待生效密码会在下次服务端启动后生效。
14. Administrator Password Management: Supports changing the administrator password from the admin console. Passwords are stored as PBKDF2 hashes, and a pending password takes effect after restarting the server.

15. 统一界面与启动选择：客户端和管理台采用统一的现代化样式；Windows 启动脚本可选择、保存并复用 Python 命令。
15. Unified UI and Startup Selection: The client and admin console use a consistent modern style; Windows launch scripts can select, save, and reuse Python commands.

## 目录结构
## Project Structure

```
ChatSpace/
├── README.md
├── .gitignore
├── requirements.txt
├── LICENSE
├── server/
│   ├── server.py
│   ├── server_log.txt
│   ├── server_data.json
│   ├── server_config.json
│   ├── server_cert.pem
│   ├── server_key.pem
│   ├── audit_log.jsonl
│   ├── uploads/
│   └── web/
│       ├── index.html
│       ├── admin.js
│       └── admin.css
└── client/
    ├── client.py
    └── web/
        ├── index.html
        ├── app.js
        └── style.css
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

5. 在登录界面输入用户名和密码。服务器地址保持默认的 127.0.0.1，端口保持 9999，点击登录即可进入公共大厅。
5. Enter your username and password in the login form. Keep the default server address 127.0.0.1 and port 9999, then click login to enter the public lobby.

6. 如果你想在多台电脑上测试，请允许服务端监听所有网卡（例如在启动命令后加上 `0.0.0.0 9999`），以允许局域网内的其他设备连接。然后在客户端登录界面的“服务器”一栏填入服务端电脑的局域网 IP 地址即可。
6. If you want to test across multiple computers, allow the server to listen on all interfaces (e.g., add `0.0.0.0 9999` to the launch command) to allow other devices on the LAN to connect. Then, in the client login form, enter the LAN IP address of the server computer.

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

无论你是源码运行还是编译运行，数据均保存在 `server.py`（或 `ChatServer.exe`）所在目录下：
Whether you run from source or compiled versions, all data is stored in the same directory as `server.py` (or `ChatServer.exe`):

- `server_data.json`：好友关系、密码哈希、群组信息、历史聊天消息
  `server_data.json`: friends, password hashes, groups, and message history
- `server_config.json`：监听 IP、端口、最大消息大小、最多消息数
  `server_config.json`: listen IP, port, max message size, and max message count
- `server_log.txt`：服务端运行日志
  `server_log.txt`: server runtime logs
- `server_cert.pem` / `server_key.pem`：自动生成的 HTTPS 证书与私钥
  `server_cert.pem` / `server_key.pem`: auto-generated HTTPS certificate and private key
- `uploads/`：聊天发送的文件及元数据
  `uploads/`: transferred files and metadata

如果你想清空所有数据（例如恢复出厂状态），停止服务端后手动删除上述文件及 `uploads/` 目录即可。清理后重新启动服务端会自动重新生成证书并恢复初始状态。
If you want to clear all data (e.g., reset to factory state), stop the server and manually delete the aforementioned files and the `uploads/` directory. Restarting the server after cleaning will regenerate certificates and restore the initial state.

## 许可证
## License

本项目采用 GNU 通用公共许可证第 3 版（GPL-3.0-or-later）开源。
This project is licensed under the GNU General Public License v3.0 (GPL-3.0-or-later).

你可以自由使用、修改和分发本软件，但分发修改后的版本时必须同样以 GPL 协议开源，并保留版权与许可证声明。
You may freely use, modify, and distribute this software, provided that any distributed modified versions are also licensed under the GPL and retain the copyright and license notices.

完整许可证文本请查看项目根目录下的 `LICENSE` 文件。
See the `LICENSE` file in the project root for the full license text.

## 常见问题
## FAQ

客户端提示“连接失败或被服务端关闭”：请检查服务端窗口是否已经正常弹出，且服务端所在电脑的防火墙没有拦截 9999 端口的 TCP 连接。
Client shows "Connection failed or closed by server": Please check if the server window has popped up correctly, and ensure that the firewall on the server's computer is not blocking TCP connections on port 9999.

编译时提示找不到 web 资源：请确保在执行 PyInstaller 命令前，当前目录已正确切换到 server 或 client 文件夹内，保证 web 目录就在当前路径下。Windows 使用分号分隔，macOS/Linux 使用冒号分隔。
Compilation fails with missing web assets: Please ensure you have correctly switched to the server or client folder before running the PyInstaller command, ensuring the web directory is in the current path. Use a semicolon as the separator on Windows, and a colon on macOS/Linux.