#!/usr/bin/env python3

import sys
import os
import subprocess
import json

def check_dependencies():
    if getattr(sys, 'frozen', False): return
    required = {"aiohttp": "aiohttp", "pywebview": "webview"}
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

import asyncio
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

SERVER_WEB = os.path.join(_ROOT, "web")
ROOT_DIR = BASE_DIR
LOG_FILE = os.path.join(ROOT_DIR, "server_log.txt")
DATA_FILE = os.path.join(ROOT_DIR, "server_data.json")
CONFIG_FILE = os.path.join(ROOT_DIR, "server_config.json")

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
pending_kicks = {}
groups = {}
user_groups = {}
group_counter = 0
data_lock = threading.RLock()

log_buffer = deque(maxlen=2000)
log_seq = 0

app_host = "0.0.0.0"
app_port = 9999


def save_data():
    with data_lock:
        data = {
            "friends": {u: sorted(list(fs)) for u, fs in friends.items() if fs},
            "groups": {gid: {
                "name": g["name"], 
                "owner": g["owner"],
                "members": g["members"],
                "add_perm": g.get("add_perm", "all"),
                "kick_perm": g.get("kick_perm", "admin"),
                "notice": g.get("notice", "")
            } for gid, g in groups.items()},
            "group_counter": group_counter,
        }
    try:
        os.makedirs(ROOT_DIR, exist_ok=True)
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"保存数据失败: {e}")


def load_data():
    global group_counter
    if not os.path.exists(DATA_FILE): return
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        with data_lock:
            for u, fs in data.get("friends", {}).items():
                friends.setdefault(u, set()).update(fs)
            for gid, g in data.get("groups", {}).items():
                raw_members = g["members"]
                members_dict = {}
                if isinstance(raw_members, list):
                    for m in raw_members:
                        members_dict[m] = {"role": "O" if m == g["owner"] else "M", "muted": False}
                elif isinstance(raw_members, dict):
                    for m, v in raw_members.items():
                        if isinstance(v, str):
                            members_dict[m] = {"role": v, "muted": False}
                        else:
                            members_dict[m] = v
                for v in members_dict.values():
                    if v.get("role") in ("O", "A"):
                        v["muted"] = False
                
                groups[gid] = {
                    "name": g["name"], 
                    "owner": g["owner"],
                    "members": members_dict,
                    "add_perm": g.get("add_perm", "all"),
                    "kick_perm": g.get("kick_perm", "admin"),
                    "notice": g.get("notice", "")
                }
                for m in members_dict:
                    user_groups.setdefault(m, set()).add(gid)
            group_counter = data.get("group_counter", 0)
    except Exception as e:
        logger.error(f"加载数据失败: {e}")


async def send_line(ws, obj):
    try:
        await ws.send_str(json.dumps(obj, ensure_ascii=False))
        return True
    except Exception:
        return False


async def send_to(name, obj):
    with data_lock:
        ws = clients.get(name)
        slock = client_locks.get(name)
    if not ws or not slock: return False
    async with slock:
        return await send_line(ws, obj)


def online_users():
    with data_lock: return sorted(clients.keys())


def friends_of(username):
    with data_lock: return sorted(friends.get(username, set()))


def push_log(text):
    global log_seq
    logger.info(text)
    with data_lock:
        log_seq += 1
        log_buffer.append((log_seq, time.strftime("%H:%M:%S"), text))
    print(f"[{time.strftime('%H:%M:%S')}] {text}", flush=True)


def build_users_msg():
    return {"type": "users", "list": online_users()}


def build_friends_msg(username):
    return {"type": "friends", "list": friends_of(username)}


def build_groups_msg(username):
    with data_lock:
        result = {}
        for gid in sorted(user_groups.get(username, set()), key=lambda x: int(x)):
            g = groups.get(gid)
            if not g: continue
            result[gid] = {
                "id": gid,
                "name": g["name"],
                "owner": g["owner"],
                "add_perm": g.get("add_perm", "all"),
                "kick_perm": g.get("kick_perm", "admin"),
                "notice": g.get("notice", ""),
                "members": {m: dict(info) for m, info in g["members"].items()},
                "pending_kicks": list(pending_kicks.get(gid, {}).keys()),
            }
        return {"type": "groups", "groups": result}


async def broadcast_group(gid, obj):
    with data_lock:
        g = groups.get(gid)
        members = list(g["members"].keys()) if g else []
    for m in members:
        await send_to(m, obj)


async def update_group_info(gid):
    with data_lock:
        if gid not in groups: return
        members = list(groups[gid]["members"].keys())
    for m in members:
        await send_to(m, build_groups_msg(m))


async def handle_ws(request):
    global group_counter
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(request)
    addr = request.remote
    username = None
    conn_lock = asyncio.Lock()

    async def reply(obj):
        async with conn_lock:
            return await send_line(ws, obj)

    async def reply_text(text):
        await reply({"type": "sys", "text": text})

    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT: continue
            raw = msg.data.strip()
            if not raw: continue

            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(data, dict): continue
            mtype = data.get("type")
            if not mtype: continue

            if username is None:
                if mtype == "join":
                    name = str(data.get("username") or "").strip()
                    if not name or any(c in name for c in "|,:"):
                        await reply_text("用户名非法")
                        continue
                    with data_lock:
                        if name in clients:
                            await reply_text("用户名已被占用")
                            continue
                        clients[name] = ws
                        client_locks[name] = conn_lock
                        username = name
                        friends.setdefault(name, set())
                        user_groups.setdefault(name, set())
                    push_log(f"用户登录 {username}")
                    await reply_text(f"登录成功，欢迎 {username}！")
                    await reply(build_users_msg())
                    await reply(build_friends_msg(username))
                    await reply(build_groups_msg(username))
                    for u in online_users():
                        await send_to(u, build_users_msg())
                    for f in friends_of(username):
                        await send_to(f, {"type": "sys", "text": f"好友 {username} 上线了"})
                continue

            if mtype == "ping":
                await reply({"type": "pong"})
                continue

            if mtype == "friend_request":
                target = str(data.get("target") or "").strip()
                if not target or target == username: continue
                with data_lock:
                    if target in friends.get(username, set()):
                        await reply_text(f"{target} 已经是你的好友")
                        continue
                    if target not in clients:
                        await reply_text(f"用户 {target} 不在线")
                        continue
                    pending_requests.setdefault(target, set()).add(username)
                await reply_text(f"已向 {target} 发送好友申请")
                await send_to(target, {"type": "friend_request_in", "from": username})
                continue

            if mtype == "friend_accept":
                requester = str(data.get("requester") or "").strip()
                with data_lock:
                    ok = requester in pending_requests.get(username, set())
                    if ok:
                        pending_requests[username].discard(requester)
                        friends.setdefault(username, set()).add(requester)
                        friends.setdefault(requester, set()).add(username)
                if ok:
                    save_data()
                    await reply_text(f"已同意 {requester} 的好友申请")
                    await send_to(requester, {"type": "sys", "text": f"{username} 同意了你的好友申请"})
                    await send_to(requester, build_friends_msg(requester))
                    await reply(build_friends_msg(username))
                continue

            if mtype == "friend_decline":
                requester = str(data.get("requester") or "").strip()
                with data_lock:
                    pending_requests.get(username, set()).discard(requester)
                await reply_text(f"已拒绝 {requester} 的好友申请")
                await send_to(requester, {"type": "sys", "text": f"{username} 拒绝了你的好友申请"})
                continue

            if mtype == "private_message":
                target = str(data.get("target") or "").strip()
                text = data.get("text") or ""
                with data_lock:
                    if target not in friends.get(username, set()):
                        await reply_text(f"{target} 不是你的好友")
                        continue
                if not await send_to(target, {"type": "private_message", "from": username, "text": text}):
                    await reply_text(f"发送失败，{target} 不在线")
                continue

            if mtype == "group_create":
                gname = str(data.get("name") or "").strip()
                if not gname: continue
                with data_lock:
                    group_counter += 1
                    gid = str(group_counter)
                    groups[gid] = {
                        "name": gname, "owner": username,
                        "members": {username: {"role": "O", "muted": False}},
                        "add_perm": "all", "kick_perm": "admin", "notice": ""
                    }
                    user_groups.setdefault(username, set()).add(gid)
                save_data()
                await reply_text(f"群「{gname}」创建成功")
                await reply(build_groups_msg(username))
                continue

            if mtype == "group_invite":
                gid = str(data.get("gid") or "").strip()
                target = str(data.get("target") or "").strip()
                with data_lock:
                    g = groups.get(gid)
                    if not g: continue
                    my_rank = g["members"].get(username, {}).get("role")
                    add_perm = g.get("add_perm", "all")
                    if add_perm == "owner" and my_rank != "O":
                        await reply_text("只有群主可以邀请新人")
                        continue
                    if add_perm == "admin" and my_rank not in ("O", "A"):
                        await reply_text("只有群主和管理员可以邀请新人")
                        continue
                    if target not in clients:
                        await reply_text(f"用户 {target} 不在线")
                        continue
                    if target in g["members"]:
                        await reply_text(f"{target} 已在群中")
                        continue
                    gname = g["name"]
                    pending_group_invites.setdefault(target, {})[gid] = username
                await reply_text(f"已向 {target} 发送邀请")
                await send_to(target, {"type": "group_invite_in", "gid": gid, "inviter": username, "gname": gname})
                continue

            if mtype == "group_accept":
                gid = str(data.get("gid") or "").strip()
                with data_lock:
                    inviter = pending_group_invites.get(username, {}).pop(gid, None)
                    g = groups.get(gid)
                    if not g or inviter is None: continue
                    g["members"][username] = {"role": "M", "muted": False}
                    user_groups.setdefault(username, set()).add(gid)
                    if not pending_group_invites.get(username):
                        pending_group_invites.pop(username, None)
                    gname = g["name"]
                save_data()
                await reply_text(f"你已加入群「{gname}」")
                await broadcast_group(gid, {"type": "sys", "text": f"{username} 加入了群"})
                await update_group_info(gid)
                continue

            if mtype == "group_decline":
                gid = str(data.get("gid") or "").strip()
                with data_lock:
                    inviter = pending_group_invites.get(username, {}).pop(gid, None)
                    if inviter and not pending_group_invites.get(username):
                        pending_group_invites.pop(username, None)
                if inviter:
                    await send_to(inviter, {"type": "sys", "text": f"{username} 拒绝加入群"})
                continue

            if mtype == "group_leave":
                gid = str(data.get("gid") or "").strip()
                with data_lock:
                    g = groups.get(gid)
                    if not g or username not in g["members"]: continue
                    gname = g["name"]
                    del g["members"][username]
                    user_groups.get(username, set()).discard(gid)
                    dissolved = not g["members"]
                    if dissolved:
                        del groups[gid]
                    elif g["owner"] == username:
                        new_owner = list(g["members"].keys())[0]
                        g["owner"] = new_owner
                        g["members"][new_owner]["role"] = "O"
                save_data()
                await reply_text(f"已退出群「{gname}」" if not dissolved else "群已解散")
                if not dissolved:
                    await broadcast_group(gid, {"type": "sys", "text": f"{username} 退出了群"})
                    await update_group_info(gid)
                continue

            if mtype == "group_kick":
                gid = str(data.get("gid") or "").strip()
                target = str(data.get("target") or "").strip()
                with data_lock:
                    g = groups.get(gid)
                    if not g: continue
                    my_rank = g["members"].get(username, {}).get("role")
                    kick_perm = g.get("kick_perm", "admin")
                    
                    if target == g["owner"]:
                        await reply_text("无法踢出群主")
                        continue
                    if target not in g["members"]: continue
                    if my_rank == "A" and g["members"][target]["role"] == "A":
                        await reply_text("管理员无法踢出其他管理员")
                        continue

                    if my_rank == "O":
                        gname = g["name"]
                        del g["members"][target]
                        user_groups.get(target, set()).discard(gid)
                        save_data()
                        await send_to(target, {"type": "sys", "text": f"你已被踢出群「{gname}」"})
                        await send_to(target, build_groups_msg(target))
                        await broadcast_group(gid, {"type": "sys", "text": f"{target} 已被 {username} 踢出群"})
                        await update_group_info(gid)
                    elif my_rank == "A" and kick_perm == "admin":
                        if gid not in pending_kicks:
                            pending_kicks[gid] = {}
                        pending_kicks[gid][target] = username
                        owner = g["owner"]
                        await reply_text("已向群主发送踢出申请，等待群主同意")
                        await send_to(owner, {"type": "sys", "text": f"管理员 {username} 申请踢出成员 {target}，请前往群信息审批"})
                        await update_group_info(gid)
                    else:
                        await reply_text("没有权限踢人")
                continue

            if mtype == "group_kick_approve":
                gid = str(data.get("gid") or "").strip()
                target = str(data.get("target") or "").strip()
                with data_lock:
                    g = groups.get(gid)
                    if not g or g["owner"] != username: continue
                    if gid not in pending_kicks or target not in pending_kicks[gid]: continue
                    
                    applicant = pending_kicks[gid].pop(target)
                    if not pending_kicks[gid]:
                        del pending_kicks[gid]
                    
                    gname = g["name"]
                    if target in g["members"]:
                        del g["members"][target]
                        user_groups.get(target, set()).discard(gid)
                save_data()
                await send_to(target, {"type": "sys", "text": f"你已被踢出群「{gname}」"})
                await send_to(target, build_groups_msg(target))
                await broadcast_group(gid, {"type": "sys", "text": f"{target} 已被群主踢出 (同意管理员 {applicant} 的申请)"})
                await send_to(applicant, {"type": "sys", "text": f"群主已同意您踢出 {target} 的申请"})
                await update_group_info(gid)
                continue

            if mtype == "group_kick_reject":
                gid = str(data.get("gid") or "").strip()
                target = str(data.get("target") or "").strip()
                with data_lock:
                    g = groups.get(gid)
                    if not g or g["owner"] != username: continue
                    if gid not in pending_kicks or target not in pending_kicks[gid]: continue
                    
                    applicant = pending_kicks[gid].pop(target)
                    if not pending_kicks[gid]:
                        del pending_kicks[gid]

                await send_to(applicant, {"type": "sys", "text": f"群主拒绝了您踢出 {target} 的申请"})
                await update_group_info(gid)
                continue

            if mtype == "group_set_owner":
                gid = str(data.get("gid") or "").strip()
                target = str(data.get("target") or "").strip()
                with data_lock:
                    g = groups.get(gid)
                    if not g or g["owner"] != username or target not in g["members"]: continue
                    g["members"][username]["role"] = "A"
                    g["members"][target]["role"] = "O"
                    g["members"][target]["muted"] = False
                    g["owner"] = target
                save_data()
                await broadcast_group(gid, {"type": "sys", "text": f"{target} 已成为新群主"})
                await update_group_info(gid)
                continue

            if mtype == "group_set_admin":
                gid = str(data.get("gid") or "").strip()
                target = str(data.get("target") or "").strip()
                is_admin = bool(data.get("is_admin"))
                with data_lock:
                    g = groups.get(gid)
                    if not g or g["owner"] != username or target not in g["members"] or target == username: continue
                    g["members"][target]["role"] = "A" if is_admin else "M"
                    if is_admin:
                        g["members"][target]["muted"] = False
                save_data()
                await broadcast_group(gid, {"type": "sys", "text": f"{target} 的角色已变更"})
                await update_group_info(gid)
                continue

            if mtype == "group_set_perm":
                gid = str(data.get("gid") or "").strip()
                add_perm = data.get("add_perm") or "all"
                kick_perm = data.get("kick_perm") or "admin"
                with data_lock:
                    g = groups.get(gid)
                    if not g or g["owner"] != username: continue
                    g["add_perm"] = add_perm
                    g["kick_perm"] = kick_perm
                save_data()
                await broadcast_group(gid, {"type": "sys", "text": "群权限已更新"})
                await update_group_info(gid)
                continue

            if mtype == "group_mute":
                gid = str(data.get("gid") or "").strip()
                target = str(data.get("target") or "").strip()
                mute_val = bool(data.get("muted"))
                with data_lock:
                    g = groups.get(gid)
                    if not g: continue
                    my_rank = g["members"].get(username, {}).get("role")
                    if my_rank not in ("O", "A"):
                        await reply_text("没有权限禁言")
                        continue
                    if target == g["owner"] or target == username:
                        await reply_text("无法禁言该用户")
                        continue
                    if my_rank == "A" and g["members"].get(target, {}).get("role") == "A":
                        await reply_text("无法禁言管理员")
                        continue
                    
                    if target in g["members"]:
                        g["members"][target]["muted"] = mute_val
                save_data()
                await broadcast_group(gid, {"type": "sys", "text": f"{target} 已被{'禁言' if mute_val else '解除禁言'}"})
                await update_group_info(gid)
                continue

            if mtype == "group_notice":
                gid = str(data.get("gid") or "").strip()
                text = data.get("text") or ""
                with data_lock:
                    g = groups.get(gid)
                    if not g: continue
                    my_rank = g["members"].get(username, {}).get("role")
                    if my_rank not in ("O", "A"):
                        await reply_text("只有群主或管理员可以修改公告")
                        continue
                    g["notice"] = text
                save_data()
                await broadcast_group(gid, {"type": "sys", "text": "群公告已更新"})
                await update_group_info(gid)
                continue

            if mtype == "group_message":
                gid = str(data.get("gid") or "").strip()
                text = data.get("text") or ""
                with data_lock:
                    g = groups.get(gid)
                    if not g or username not in g["members"]: continue
                    my_info = g["members"][username]
                    if my_info.get("muted") and my_info.get("role") == "M":
                        await reply_text("你已被禁言，无法发送消息")
                        continue
                await broadcast_group(gid, {"type": "group_message", "gid": gid, "from": username, "text": text})
                continue

            if mtype == "public_message":
                text = data.get("text") or ""
                if text:
                    for u in online_users():
                        await send_to(u, {"type": "public_message", "from": username, "text": text})
                continue

    except Exception as e:
        logger.error(f"客户端异常 {addr}: {e}")
    finally:
        if username:
            with data_lock:
                clients.pop(username, None)
                client_locks.pop(username, None)
            for u in online_users():
                await send_to(u, build_users_msg())
            for f in friends_of(username):
                await send_to(f, {"type": "sys", "text": f"好友 {username} 下线了"})
        try:
            await ws.close()
        except Exception:
            pass
    return ws


async def api_status(request):
    return web.json_response({"host": app_host, "port": app_port, "online": online_users()})


async def api_logs(request):
    try:
        since = int(request.query.get("since", 0))
    except Exception:
        since = 0
    with data_lock:
        lines = [{"seq": s, "time": t, "text": txt} for s, t, txt in log_buffer if s > since]
        return web.json_response({"seq": log_seq, "lines": lines})


async def api_broadcast(request):
    try:
        data = await request.json()
        text = (data.get("text") or "").strip()
        if not text:
            return web.json_response({"ok": False})
        for u in online_users():
            await send_to(u, {"type": "sys", "text": f"[服务端广播] {text}"})
        push_log(f"广播: {text}")
        return web.json_response({"ok": True})
    except Exception:
        return web.json_response({"ok": False}, status=400)


async def api_get_config(request):
    return web.json_response({"host": app_host, "port": app_port})


async def api_set_config(request):
    try:
        data = await request.json()
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump({"host": data.get("host"), "port": int(data.get("port"))}, f)
        return web.json_response({"ok": True, "msg": "保存成功，请重启服务端生效"})
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)


def main():
    global app_host, app_port
    load_data()
    
    config = {"host": "0.0.0.0", "port": 9999}
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r") as f:
                config.update(json.load(f))
        except Exception:
            pass

    app_host = sys.argv[1] if len(sys.argv) > 1 else config.get("host", "0.0.0.0")
    app_port = int(sys.argv[2]) if len(sys.argv) > 2 else config.get("port", 9999)

    app = web.Application()
    app.router.add_get("/ws", handle_ws)
    app.router.add_get("/api/status", api_status)
    app.router.add_get("/api/logs", api_logs)
    app.router.add_post("/api/broadcast", api_broadcast)
    app.router.add_get("/api/config", api_get_config)
    app.router.add_post("/api/config", api_set_config)
    app.router.add_get("/admin", lambda r: web.HTTPFound("/admin/"))
    
    async def admin_index(request):
        return web.FileResponse(os.path.join(SERVER_WEB, "index.html"))
    app.router.add_get("/admin/", admin_index)
    app.router.add_static("/admin/", SERVER_WEB)

    def run_srv():
        web.run_app(app, host=app_host, port=app_port, print=None)

    threading.Thread(target=run_srv, daemon=True).start()
    time.sleep(0.8)

    browse_host = "127.0.0.1" if app_host in ("0.0.0.0", "") else app_host
    webview.create_window("聊天室服务端", f"http://{browse_host}:{app_port}/admin/", width=900, height=600)
    webview.start()


if __name__ == "__main__":
    main()