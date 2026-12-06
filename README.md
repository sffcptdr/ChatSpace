***

# ChatSpace - LAN Instant Messaging System

**ChatSpace** is a lightweight, easy-to-deploy instant messaging application designed for Local Area Networks (LAN). Built entirely in Python using Socket and Tkinter, it requires no external internet connection and works completely within your local network. 

The system includes a dedicated server GUI for monitoring users and broadcasts, while the client provides a smooth desktop experience. All friend lists and group configurations are automatically saved to a local JSON file, ensuring data persistence across server restarts.

## Features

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
