import sys, os, subprocess, json, ssl, asyncio, threading
import hashlib, socket

def _try_import(m):
    try: __import__(m); return True
    except ImportError: return False

def check_dependencies():
    if getattr(sys, 'frozen', False):
        return
    required = {
        "pywebview": "webview",
        "aiohttp": "aiohttp",
        "cryptography": "cryptography",
    }

    def get_missing():
        return [p for p, m in required.items() if not _try_import(m)]

    missing = get_missing()
    if not missing:
        return

    print(f"检测到缺失依赖: {', '.join(missing)}，正在自动安装...")

    try:
        subprocess.run([sys.executable, "-m", "pip", "--version"],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        sys.exit("未检测到 pip，请先安装 pip 后重试。")

    install_cmd = [sys.executable, "-m", "pip", "install", "--upgrade", *missing]
    mirrors = [
        None,
        "https://pypi.tuna.tsinghua.edu.cn/simple",
        "https://mirrors.aliyun.com/pypi/simple/",
    ]

    last_err = None
    for mirror in mirrors:
        cmd = list(install_cmd)
        if mirror:
            cmd += ["-i", mirror]
        print(f"尝试安装（源: {mirror or '默认'}）...")
        try:
            subprocess.check_call(cmd)
            last_err = None
            break
        except subprocess.CalledProcessError as e:
            last_err = e
            print("该源安装失败，尝试下一个...")
        except Exception as e:
            last_err = e
            print(f"安装异常: {e}")

    if last_err is not None:
        sys.exit(f"自动安装失败: {last_err}\n"
                 f"请手动执行: {sys.executable} -m pip install {' '.join(missing)}")

    still_missing = get_missing()
    if still_missing:
        sys.exit(f"依赖安装完成但无法导入: {', '.join(still_missing)}\n"
                 f"请手动执行: {sys.executable} -m pip install {' '.join(still_missing)}\n"
                 f"Windows 用户如遇 webview 无法导入，可尝试:\n"
                 f"  {sys.executable} -m pip install --force-reinstall pythonnet clr-loader")

    print("依赖安装完成，继续启动程序...")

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
FP_CACHE_FILE = os.path.join(BASE_DIR, "known_fingerprints.json")

def load_fp_cache():
    try:
        with open(FP_CACHE_FILE, "r", encoding="utf-8") as f: return json.load(f)
    except Exception: return {}

def save_fp_cache(cache):
    try:
        tmp = FP_CACHE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f: json.dump(cache, f)
        os.replace(tmp, FP_CACHE_FILE)
    except Exception: pass

def fetch_cert_fp(host, port, timeout=8):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, int(port)), timeout=timeout) as sock:
        with ctx.wrap_socket(sock, server_hostname=host) as tls:
            der = tls.getpeercert(binary_form=True)
            return hashlib.sha256(der).hexdigest()


def make_proxy_app():
    app = web.Application(client_max_size=100 * 1024 * 1024)
    ssl_ctx = ssl.create_default_context()
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode = ssl.CERT_NONE

    async def proxy_ws(request):
        host = request.query.get("host", ""); port = request.query.get("port", "")
        ws_client = web.WebSocketResponse(heartbeat=30)
        await ws_client.prepare(request)
        session = ClientSession(); ws_up = None
        try:
            try:
                key = f"{host}:{port}"
                expected = load_fp_cache().get(key)
                if not expected:
                    expected = await asyncio.get_event_loop().run_in_executor(
                        None, fetch_cert_fp, host, int(port))
                    cache = load_fp_cache(); cache[key] = expected
                    save_fp_cache(cache)
            except Exception as e:
                await ws_client.send_str(json.dumps(
                    {"type": "sys", "text": f"证书校验失败: {e}"}, ensure_ascii=False))
                await ws_client.close(); await session.close(); return ws_client
            ws_up = await session.ws_connect(f"wss://{host}:{port}/ws",
                                             ssl=ssl_ctx, heartbeat=30)
        except Exception as e:
            await ws_client.send_str(json.dumps(
                {"type": "sys", "text": f"连接失败: {e}"}, ensure_ascii=False))
            await ws_client.close(); await session.close(); return ws_client

        async def up_to_down():
            async for msg in ws_up:
                if msg.type == WSMsgType.TEXT:
                    try: await ws_client.send_str(msg.data)
                    except Exception: break
                elif msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.ERROR): break
        async def down_to_up():
            async for msg in ws_client:
                if msg.type == WSMsgType.TEXT:
                    try: await ws_up.send_str(msg.data)
                    except Exception: break
                elif msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.ERROR): break

        t1 = asyncio.create_task(up_to_down()); t2 = asyncio.create_task(down_to_up())
        try: await asyncio.wait([t1, t2], return_when=asyncio.FIRST_COMPLETED)
        finally:
            t1.cancel(); t2.cancel()
            for t in (t1, t2):
                try: await t
                except Exception: pass
            try: await ws_up.close()
            except Exception: pass
            try: await ws_client.close()
            except Exception: pass
            await session.close()
        return ws_client

    async def proxy_upload(request):
        host = request.query.get("host", ""); port = request.query.get("port", "")
        body = await request.read()
        headers = {}
        for k in ("Content-Type", "X-Auth-Token"):
            v = request.headers.get(k)
            if v: headers[k] = v
        async with ClientSession() as session:
            async with session.post(f"https://{host}:{port}/api/upload",
                                    data=body, headers=headers, ssl=ssl_ctx) as resp:
                return web.Response(body=await resp.read(), status=resp.status,
                                    content_type=resp.content_type)

    async def proxy_download(request):
        host = request.query.get("host", ""); port = request.query.get("port", "")
        file_id = request.match_info.get("file_id", "")
        headers = {}
        v = request.headers.get("X-Auth-Token")
        if v: headers["X-Auth-Token"] = v
        async with ClientSession() as session:
            async with session.get(f"https://{host}:{port}/api/download/{file_id}",
                                   headers=headers, ssl=ssl_ctx) as resp:
                if resp.status != 200:
                    return web.Response(status=resp.status, text="Not Found")
                data = await resp.read()
                out_h = {}
                if "Content-Disposition" in resp.headers:
                    out_h["Content-Disposition"] = resp.headers["Content-Disposition"]
                return web.Response(body=data,
                    content_type=resp.headers.get("Content-Type", "application/octet-stream"),
                    headers=out_h)

    async def client_index(request):
        return web.FileResponse(os.path.join(CLIENT_WEB, "index.html"))

    app.router.add_route("*", "/ws", proxy_ws)
    app.router.add_route("*", "/api/upload", proxy_upload)
    app.router.add_route("*", "/api/download/{file_id}", proxy_download)
    app.router.add_get("/", client_index)
    app.router.add_static("/", CLIENT_WEB)
    return app


def main():
    index = os.path.join(CLIENT_WEB, "index.html")
    if not os.path.isfile(index): sys.exit(f"找不到 {index}")
    proxy_app = make_proxy_app()
    ready = threading.Event(); holder = []
    def run_proxy():
        loop = asyncio.new_event_loop(); asyncio.set_event_loop(loop)
        try:
            runner = web.AppRunner(proxy_app)
            loop.run_until_complete(runner.setup())
            site = web.TCPSite(runner, "127.0.0.1", 0)
            loop.run_until_complete(site.start())
            port = site._server.sockets[0].getsockname()[1]
            holder.append(port); ready.set()
            loop.run_forever()
        except Exception as e:
            print(f"代理线程异常: {e}")
            ready.set()
        finally:
            try: loop.run_until_complete(runner.cleanup())
            except Exception: pass
    threading.Thread(target=run_proxy, daemon=True).start()
    ready.wait(timeout=5)
    if not holder: sys.exit("代理启动失败")
    local_port = holder[0]

    webview.create_window("聊天室客户端", f"http://127.0.0.1:{local_port}/index.html",
                          width=1000, height=680, resizable=True)
    webview.start()


if __name__ == "__main__":
    main()