#!/usr/bin/env python3

import sys
import os
import subprocess

# ========== 依赖自动检查与安装 ==========
def check_dependencies():
    # 如果是打包后的 exe，直接跳过检查
    if getattr(sys, 'frozen', False):
        return

    required = ["aiohttp", "webview"]
    missing = []
    for pkg in required:
        try:
            __import__(pkg)
        except ImportError:
            missing.append(pkg)

    if missing:
        print(f"检测到缺失依赖: {', '.join(missing)}，正在自动安装...")
        try:
            # 静默安装缺失的包
            subprocess.check_call(
                [sys.executable, "-m", "pip", "install", *missing],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
            print("依赖安装完成，正在重新启动程序...")
            # 安装完成后重启当前脚本以加载新模块
            os.execv(sys.executable, [sys.executable] + sys.argv)
        except Exception as e:
            sys.exit(f"自动安装依赖失败，请手动执行: pip install {' '.join(missing)}\n错误信息: {e}")

check_dependencies()
# =======================================

import asyncio
import json
import logging
import threading
import time
from collections import deque
from aiohttp import web, WSMsgType
import webview

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
    _ROOT = getattr(sys, "_MEIPASS", BASE_DIR)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    _ROOT = BASE_DIR

# 指向 server/web
SERVER_WEB = os.path.join(_ROOT, "web")
LOG_FILE = os.path.join(BASE_DIR, "server_log.txt")
DATA_FILE = os.path.join(BASE_DIR, "server_data.json")

logger = logging.getLogger("srv")
logger.setLevel(logging.INFO)
if not logger.handlers:
    fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(fh)

clients = {}
client_locks = {}
friends = {}
pending_requests = {}
pending_group_invites = {}
groups = {}
user_groups = {}
group_counter = 0
data_lock = threading.RLock()

log_buffer = deque(maxlen=2000)
log_seq = 0

app_host = "127.0.0.1"
app_port = 9999

# ---------- 持久化 ----------
def save_data():
    with data_lock:
        data = {
            "friends": {u: sorted(list(fs)) for u, fs in friends.items() if fs},
            "groups": {gid: {"name": g["name"], "owner": g["owner"],
                             "members": sorted(list(g["members"]))}
                       for gid, g in groups.items()},
            "group_counter": group_counter,
        }
    try:
        os.makedirs(BASE_DIR, exist_ok=True)
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"保存数据失败: {e}")

def load_data():
    global group_counter
    if not os.path.exists(DATA_FILE):
        return
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        with data_lock:
            for u, fs in data.get("friends", {}).items():
                friends.setdefault(u, set()).update(fs)
            for u, fs in list(friends.items()):
                for v in list(fs):
                    friends.setdefault(v, set()).add(u)
            for gid, g in data.get("groups", {}).items():
                groups[gid] = {"name": g["name"], "owner": g["owner"],
                               "members": set(g["members"])}
                for m in g["members"]:
                    user_groups.setdefault(m, set()).add(gid)
            group_counter = data.get("group_counter", 0)
        logger.info("已加载持久化数据")
    except Exception as e:
        logger.error(f"加载数据失败: {e}")

# ---------- 基础工具 ----------
async def send_line(ws, line):
    try:
        await ws.send_str(line)
        return True
    except Exception as e:
        logger.warning(f"send_str 失败: {e}")
        return False

async def send_to(name, line):
    with data_lock:
        ws = clients.get(name)
        slock = client_locks.get(name)
    if not ws or not slock:
        return False
    async with slock:
        return await send_line(ws, line)

def online_users():
    with data_lock:
        return sorted(clients.keys())

def friends_of(username):
    with data_lock:
        return sorted(friends.get(username, set()))

def push_log(text):
    global log_seq
    logger.info(text)
    with data_lock:
        log_seq += 1
        log_buffer.append((log_seq, time.strftime("%H:%M:%S"), text))
    print(f"[{time.strftime('%H:%M:%S')}] {text}", flush=True)

def build_users_line():
    return "USERS|" + ",".join(online_users())

def build_friends_line(username):
    return "FRIENDS|" + ",".join(friends_of(username))

def build_groups_line(username):
    with data_lock:
        parts = []
        for gid in sorted(user_groups.get(username, set()), key=lambda x: int(x)):
            g = groups.get(gid)
            if g:
                parts.append(
                    f"{gid}:{g['name']}:{g['owner']}:{','.join(sorted(g['members']))}")
        return "GROUPS|" + "|".join(parts)

# ---------- 聊天 WebSocket ----------
async def handle_ws(request):
    global group_counter
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(request)
    addr = request.remote
    username = None
    conn_lock = asyncio.Lock()

    async def reply(line):
        async with conn_lock:
            await send_line(ws, line)

    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            line = msg.data.strip()
            if not line:
                continue

            if username is None:
                if line.startswith("JOIN|"):
                    name = line[5:].strip()
                    if not name or any(c in name for c in "|,:"):
                        await reply("SYS|用户名非法（不能包含 | , :）")
                        continue
                    with data_lock:
                        taken = name in clients
                        if not taken:
                            clients[name] = ws
                            client_locks[name] = conn_lock
                            username = name
                            friends.setdefault(name, set())
                            user_groups.setdefault(name, set())
                    if taken:
                        await reply("SYS|用户名已被占用")
                        continue
                    push_log(f"用户登录 {username} from {addr}")
                    await reply(f"SYS|登录成功，欢迎 {username}！")
                    await reply(build_users_line())
                    await reply(build_friends_line(username))
                    await reply(build_groups_line(username))
                    online_line = build_users_line()
                    for u in online_users():
                        await send_to(u, online_line)
                    for f in friends_of(username):
                        await send_to(f, f"SYS|好友 {username} 上线了")
                continue

            if line == "PING":
                await reply("PONG")
                continue

            if line.startswith("FREQ|"):
                target = line[5:].strip()
                if not target or target == username:
                    await reply("SYS|无效的好友请求")
                    continue
                with data_lock:
                    already = target in friends.get(username, set())
                    online = target in clients
                    if not already and online:
                        pending_requests.setdefault(target, set()).add(username)
                if already:
                    await reply(f"SYS|{target} 已经是你的好友")
                    continue
                if not online:
                    await reply(f"SYS|用户 {target} 不在线")
                    continue
                await reply(f"SYS|已向 {target} 发送好友申请")
                await send_to(target, f"FREQ_IN|{username}")
                push_log(f"好友申请 {username} -> {target}")
                continue

            if line.startswith("FACC|"):
                requester = line[5:].strip()
                with data_lock:
                    ok = requester in pending_requests.get(username, set())
                    if ok:
                        pending_requests[username].discard(requester)
                        friends.setdefault(username, set()).add(requester)
                        friends.setdefault(requester, set()).add(username)
                if not ok:
                    await reply("SYS|没有该好友申请")
                    continue
                save_data()
                await reply(f"SYS|已同意 {requester} 的好友申请")
                await send_to(requester, f"SYS|{username} 同意了你的好友申请")
                await send_to(requester, build_friends_line(requester))
                await reply(build_friends_line(username))
                push_log(f"成为好友 {username} <-> {requester}")
                continue

            if line.startswith("FDEC|"):
                requester = line[5:].strip()
                with data_lock:
                    pending_requests.get(username, set()).discard(requester)
                await reply(f"SYS|已拒绝 {requester} 的好友申请")
                await send_to(requester, f"SYS|{username} 拒绝了你的好友申请")
                continue

            if line.startswith("PRIV|"):
                parts = line.split("|", 2)
                if len(parts) != 3:
                    continue
                target, text = parts[1].strip(), parts[2]
                if not text:
                    continue
                with data_lock:
                    is_friend = target in friends.get(username, set())
                if not is_friend:
                    await reply(f"SYS|{target} 不是你的好友，请先添加好友")
                    continue
                if not await send_to(target, f"PRIV|{username}|{text}"):
                    await reply(f"SYS|发送失败，{target} 不在线")
                continue

            if line.startswith("GCREATE|"):
                gname = line[8:].strip()
                if not gname or any(c in gname for c in "|,:"):
                    await reply("SYS|群名称非法（不能包含 | , :）")
                    continue
                with data_lock:
                    group_counter += 1
                    gid = str(group_counter)
                    groups[gid] = {"name": gname, "owner": username,
                                   "members": {username}}
                    user_groups.setdefault(username, set()).add(gid)
                save_data()
                await reply(f"SYS|群「{gname}」创建成功 (ID={gid})")
                await reply(build_groups_line(username))
                push_log(f"{username} 创建群 {gname}({gid})")
                continue

            if line.startswith("GINVITE|"):
                parts = line.split("|", 2)
                if len(parts) != 3:
                    continue
                gid, target = parts[1].strip(), parts[2].strip()
                with data_lock:
                    g = groups.get(gid)
                    if not g or username not in g["members"]:
                        err = "你不能邀请，或群不存在"
                    elif target not in clients:
                        err = f"用户 {target} 不在线"
                    elif target in g["members"]:
                        err = f"{target} 已在群中"
                    else:
                        err = None
                        gname = g["name"]
                        pending_group_invites.setdefault(target, {})[gid] = username
                if err:
                    await reply("SYS|" + err)
                    continue
                await reply(f"SYS|已向 {target} 发送加入群「{gname}」的邀请，等待对方确认")
                await send_to(target, f"GINVITE_IN|{gid}|{username}|{gname}")
                push_log(f"{username} 邀请 {target} 加入群 {gid}（待确认）")
                continue

            if line.startswith("GACC|"):
                gid = line[5:].strip()
                with data_lock:
                    inviter = pending_group_invites.get(username, {}).pop(gid, None)
                    g = groups.get(gid)
                    if inviter is None:
                        err = "没有该入群邀请"
                    elif not g:
                        err = "该群已不存在"
                    elif username in g["members"]:
                        err = f"你已在群「{g['name']}」中"
                    else:
                        err = None
                        gname = g["name"]
                        g["members"].add(username)
                        user_groups.setdefault(username, set()).add(gid)
                        members_snapshot = list(g["members"])
                        if not pending_group_invites.get(username):
                            pending_group_invites.pop(username, None)
                if err:
                    await reply("SYS|" + err)
                    continue
                save_data()
                await reply(f"SYS|你已加入群「{gname}」")
                await reply(build_groups_line(username))
                await send_to(inviter, f"SYS|{username} 同意加入群「{gname}」")
                await send_to(inviter, build_groups_line(inviter))
                for m in members_snapshot:
                    if m != username:
                        await send_to(m, f"SYS|{username} 加入了群「{gname}」")
                        await send_to(m, build_groups_line(m))
                push_log(f"{username} 同意加入群 {gid}")
                continue

            if line.startswith("GDEC|"):
                gid = line[5:].strip()
                with data_lock:
                    inviter = pending_group_invites.get(username, {}).pop(gid, None)
                    gname = groups.get(gid, {}).get("name", f"#{gid}") if inviter else None
                    if inviter and not pending_group_invites.get(username):
                        pending_group_invites.pop(username, None)
                if gname is None:
                    continue
                await reply(f"SYS|你已拒绝加入群「{gname}」")
                await send_to(inviter, f"SYS|{username} 拒绝加入群「{gname}」")
                push_log(f"{username} 拒绝加入群 {gid}")
                continue

            if line.startswith("GLEAVE|"):
                gid = line[7:].strip()
                with data_lock:
                    g = groups.get(gid)
                    if not g or username not in g["members"]:
                        err = "你不在该群中"
                    else:
                        err = None
                        gname = g["name"]
                        g["members"].discard(username)
                        user_groups.get(username, set()).discard(gid)
                        remaining = list(g["members"])
                        dissolved = not g["members"]
                        if dissolved:
                            del groups[gid]
                            for _t, _d in list(pending_group_invites.items()):
                                _d.pop(gid, None)
                                if not _d:
                                    pending_group_invites.pop(_t, None)
                        elif g["owner"] == username:
                            g["owner"] = sorted(g["members"])[0]
                if err:
                    await reply("SYS|" + err)
                    continue
                save_data()
                await reply(f"SYS|群「{gname}」已解散" if dissolved
                            else f"SYS|已退出群「{gname}」")
                await reply(build_groups_line(username))
                for m in remaining:
                    await send_to(m, f"SYS|{username} 退出了群「{gname}」")
                    await send_to(m, build_groups_line(m))
                push_log(f"{username} 退出群 {gid}")
                continue

            if line.startswith("GMSG|"):
                parts = line.split("|", 2)
                if len(parts) != 3:
                    continue
                gid, text = parts[1].strip(), parts[2]
                if not text:
                    continue
                with data_lock:
                    g = groups.get(gid)
                    members = list(g["members"]) if g and username in g["members"] else None
                if members is None:
                    await reply("SYS|你不在该群中")
                    continue
                for m in members:
                    await send_to(m, f"GMSG|{gid}|{username}|{text}")
                push_log(f"群消息 {username}: {text}")
                continue

            if line.startswith("MSG|"):
                text = line[4:]
                if text:
                    for u in online_users():
                        await send_to(u, f"MSG|{username}|{text}")
                    push_log(f"公共 {username}: {text}")
                continue

    except Exception as e:
        logger.error(f"客户端异常 {addr}: {e}")
    finally:
        if username:
            with data_lock:
                clients.pop(username, None)
                client_locks.pop(username, None)
            push_log(f"用户断开 {username}")
            online_line = build_users_line()
            for u in online_users():
                await send_to(u, online_line)
            for f in friends_of(username):
                await send_to(f, f"SYS|好友 {username} 下线了")
        try:
            await ws.close()
        except Exception:
            pass
    return ws

# ---------- 管理接口 ----------
async def api_status(request):
    return web.json_response({
        "host": app_host, "port": app_port, "online": online_users(),
    })

async def api_logs(request):
    try:
        since = int(request.query.get("since", 0))
    except ValueError:
        since = 0
    with data_lock:
        lines = [{"seq": s, "time": t, "text": txt}
                 for s, t, txt in log_buffer if s > since]
        return web.json_response({"seq": log_seq, "lines": lines})

async def api_broadcast(request):
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "bad json"}, status=400)
    text = (data.get("text") or "").strip()
    if not text:
        return web.json_response({"ok": False, "error": "empty"}, status=400)
    for u in online_users():
        await send_to(u, f"SYS|[服务端广播] {text}")
    push_log(f"广播: {text}")
    return web.json_response({"ok": True})

# ---------- 启动 ----------
def main():
    global app_host, app_port
    load_data()
    app_host = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
    app_port = int(sys.argv[2]) if len(sys.argv) > 2 else 9999

    if not os.path.isfile(os.path.join(SERVER_WEB, "index.html")):
        sys.exit(f"缺少 {SERVER_WEB}/index.html")

    app = web.Application()
    app.router.add_get("/ws", handle_ws)
    app.router.add_get("/api/status", api_status)
    app.router.add_get("/api/logs", api_logs)
    app.router.add_post("/api/broadcast", api_broadcast)
    app.router.add_get("/admin", lambda r: web.HTTPFound("/admin/"))
    app.router.add_static("/admin/", SERVER_WEB)

    def run_srv():
        web.run_app(app, host=app_host, port=app_port, print=None)

    threading.Thread(target=run_srv, daemon=True).start()
    time.sleep(0.8)

    webview.create_window(
        "聊天室服务端", f"http://127.0.0.1:{app_port}/admin/",
        width=900, height=600, resizable=True)
    webview.start()

if __name__ == "__main__":
    main()