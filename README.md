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

*   **Public Lobby:** Chat with everyone online in real-time.
*   **Private Messaging:** Send direct messages exclusively to friends on your list.
*   **Friend System:** Add friends with a request/accept workflow, featuring a non-intrusive pending request list.
*   **Group Chats:** Create group rooms, invite members, and manage group invitations with ease.
*   **Data Persistence:** All user relations, friend lists, and group data are saved locally (`server_data.json`) and restored automatically.
*   **Server Dashboard:** A dedicated GUI for the server host to monitor online users in real-time and send system-wide broadcasts.
*   **Cross-Platform:** Fully compatible with Windows, macOS, and Linux (requires Python 3 and Tkinter).
*   **Auto-Packaging:** Includes a one-click `.bat` script for compiling the client and server into standalone executables using PyInstaller.

## Tech Stack

*   **Language:** Python 3
*   **GUI Framework:** Tkinter
*   **Network Protocol:** TCP Sockets
*   **Data Storage:** JSON

## Quick Start

### 1. Run from Source

**Start the Server:**
```bash
python server/server.py
```

**Start the Client:**
```bash
python client/client.py
```

### 2. Build Standalone Executables (Windows)

To package the application into standalone `.exe` files (no Python environment required for users), simply run the provided batch script:

```bash
build.bat
```
This will generate `ChatServer.exe` and `ChatClient.exe` in the root directory.
