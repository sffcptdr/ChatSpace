#!/usr/bin/env python3

import sys
import os
import subprocess
import json
import ssl
import asyncio
import threading
import urllib.request
import urllib.parse

def check_dependencies():
    if getattr(sys, 'frozen', False): return
    required = {"pywebview": "webview", "aiohttp": "aiohttp"}
    missing = []
    for pkg, mod in required.items():
        try:
            __import__(mod)
        except ImportError:
            missing.append(pkg)
            
    if missing:
        print(f"检测到缺失依赖: {', '.join(missing)}，正在自动安装...")
        try:
            subprocess.check_call([sys.executable, "-m", "pip", "install", "--only-binary", ":all:", *missing])
            print("\n依赖安装完成！请手动重新运行程序。")
            input("按回车键退出...")
            sys.exit(0)
        except Exception as e:
            sys.exit(f"自动安装失败: {e}")

check_dependencies()

from aiohttp import web, ClientSession, WSMsgType
import webview

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
    _ROOT = getattr(sys, "_MEIPASS", BASE_DIR)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    _ROOT = BASE_DIR

CLIENT_WEB = os.path.join(_ROOT, "web")


def make_proxy_app():
    no_verify_ssl = ssl.create_default_context()
    no_verify_ssl.check_hostname = False
    no_verify_ssl.verify_mode = ssl.CERT_NONE

    app = web.Application(client_max_size=100 * 1024 * 1024)

    async def proxy_ws(request):
        host = request.query.get("host", "")
        port = request.query.get("port", "")
        ws_client = web.WebSocketResponse(heartbeat=30)
        await ws_client.prepare(request)
        session = ClientSession()
        try:
            ws_up = await session.ws_connect(f"wss://{host}:{port}/ws", ssl=no_verify_ssl, heartbeat=30)
        except Exception as e:
            await ws_client.send_str(json.dumps({"type": "sys", "text": f"连接失败: {e}"}, ensure_ascii=False))
            await ws_client.close()
            await session.close()
            return ws_client

        async def up_to_down():
            async for msg in ws_up:
                if msg.type == WSMsgType.TEXT:
                    await ws_client.send_str(msg.data)
                elif msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.ERROR):
                    break

        async def down_to_up():
            async for msg in ws_client:
                if msg.type == WSMsgType.TEXT:
                    await ws_up.send_str(msg.data)
                elif msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.ERROR):
                    break

        t1 = asyncio.create_task(up_to_down())
        t2 = asyncio.create_task(down_to_up())
        await asyncio.wait([t1, t2], return_when=asyncio.FIRST_COMPLETED)
        t1.cancel()
        t2.cancel()
        try:
            await ws_up.close()
        except Exception:
            pass
        try:
            await ws_client.close()
        except Exception:
            pass
        await session.close()
        return ws_client

    async def proxy_upload(request):
        host = request.query.get("host", "")
        port = request.query.get("port", "")
        body = await request.read()
        headers = {}
        ct = request.headers.get("Content-Type")
        if ct:
            headers["Content-Type"] = ct
        async with ClientSession() as session:
            async with session.post(f"https://{host}:{port}/api/upload", data=body, headers=headers, ssl=no_verify_ssl) as resp:
                resp_body = await resp.read()
                return web.Response(
                    body=resp_body,
                    status=resp.status,
                    content_type=resp.content_type,
                )

    async def proxy_download(request):
        host = request.query.get("host", "")
        port = request.query.get("port", "")
        file_id = request.match_info.get("file_id", "")
        async with ClientSession() as session:
            async with session.get(f"https://{host}:{port}/api/download/{file_id}", ssl=no_verify_ssl) as resp:
                if resp.status != 200:
                    return web.Response(status=resp.status, text="Not Found")
                data = await resp.read()
                headers = {}
                if "Content-Disposition" in resp.headers:
                    headers["Content-Disposition"] = resp.headers["Content-Disposition"]
                return web.Response(
                    body=data,
                    content_type=resp.headers.get("Content-Type", "application/octet-stream"),
                    headers=headers,
                )

    async def client_index(request):
        return web.FileResponse(os.path.join(CLIENT_WEB, "index.html"))

    app.router.add_route("*", "/ws", proxy_ws)
    app.router.add_route("*", "/api/upload", proxy_upload)
    app.router.add_route("*", "/api/download/{file_id}", proxy_download)
    app.router.add_get("/", client_index)
    app.router.add_static("/", CLIENT_WEB)
    return app


class Api:
    def save_file(self, host, port, file_id, filename):
        try:
            if not host or not port or not file_id:
                return {"ok": False, "error": "参数错误"}
            if not all(c in "0123456789abcdef" for c in str(file_id)):
                return {"ok": False, "error": "文件 ID 非法"}

            windows = webview.windows
            if not windows:
                return {"ok": False, "error": "窗口不可用"}
            window = windows[0]

            save_path = window.create_file_dialog(
                webview.SAVE_DIALOG,
                save_filename=str(filename or "file")
            )
            if isinstance(save_path, (list, tuple)):
                save_path = save_path[0] if save_path else None
            if not save_path:
                return {"ok": False, "canceled": True}

            url = f"https://{host}:{port}/api/download/{file_id}"
            ctx = ssl._create_unverified_context()
            with urllib.request.urlopen(url, context=ctx, timeout=60) as resp:
                with open(save_path, "wb") as f:
                    while True:
                        chunk = resp.read(1024 * 64)
                        if not chunk:
                            break
                        f.write(chunk)
            return {"ok": True, "path": save_path}
        except Exception as e:
            return {"ok": False, "error": str(e)}


def main():
    index = os.path.join(CLIENT_WEB, "index.html")
    if not os.path.isfile(index):
        sys.exit(f"找不到 {index}")

    proxy_app = make_proxy_app()
    ready = threading.Event()
    holder = []

    def run_proxy():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        runner = web.AppRunner(proxy_app)
        loop.run_until_complete(runner.setup())
        site = web.TCPSite(runner, "127.0.0.1", 0)
        loop.run_until_complete(site.start())
        port = site._server.sockets[0].getsockname()[1]
        holder.append(port)
        ready.set()
        loop.run_forever()

    threading.Thread(target=run_proxy, daemon=True).start()
    ready.wait()
    local_port = holder[0]

    api = Api()
    webview.create_window(
        "聊天室客户端",
        f"http://127.0.0.1:{local_port}/index.html",
        width=900,
        height=620,
        resizable=True,
        js_api=api
    )
    webview.start()


if __name__ == "__main__":
    main()