#!/usr/bin/env python3

import sys
import os
import subprocess
import json
import uuid
import base64
import ssl
import hashlib
import datetime
import ipaddress
import time
from urllib.parse import quote

def check_dependencies():
    if getattr(sys, 'frozen', False): return
    required = {
        "aiohttp": "aiohttp",
        "pywebview": "webview",
        "cryptography": "cryptography",
    }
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
from collections import deque
from aiohttp import web, WSMsgType, ClientSession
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
CERT_FILE = os.path.join(ROOT_DIR, "server_cert.pem")
KEY_FILE = os.path.join(ROOT_DIR, "server_key.pem")
UPLOAD_DIR = os.path.join(ROOT_DIR, "uploads")

logger = logging.getLogger("srv")
logger.setLevel(logging.INFO)
if not logger.handlers:
    fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(fh)

clients = {}
client_locks = {}
friends = {}
passwords = {}
messages = []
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
max_msg_size = 100000
max_msg_count = 500


def ensure_cert():
    if os.path.exists(CERT_FILE) and os.path.exists(KEY_FILE):
        return
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, "CN"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "ChatSpace"),
        x509.NameAttribute(NameOID.COMMON_NAME, "ChatSpace Server"),
    ])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.datetime.utcnow() - datetime.timedelta(days=1))
        .not_valid_after(datetime.datetime.utcnow() + datetime.timedelta(days=3650))
        .add_extension(
            x509.SubjectAlternativeName([
                x509.DNSName("localhost"),
                x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
                x509.IPAddress(ipaddress.IPv4Address("0.0.0.0")),
            ]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    with open(KEY_FILE, "wb") as f:
        f.write(key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        ))
    with open(CERT_FILE, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))


def trim_messages():
    with data_lock:
        while len(messages) > max_msg_count:
            messages.pop(0)
        while messages:
            total = 0
            for m in messages:
                total += len((m.get("text") or "").encode("utf-8"))
                f = m.get("file")
                if isinstance(f, dict):
                    total += len(str(f.get("name") or "").encode("utf-8"))
            if total <= max_msg_size:
                break
            messages.pop(0)


def add_message_record(record):
    with data_lock:
        messages.append(record)
        trim_messages()
    save_data()


def truncate_text(text):
    b = str(text or "").encode("utf-8")
    if len(b) > max_msg_size:
        b = b[:max_msg_size]
        return b.decode("utf-8", errors="ignore")
    return str(text or "")


def save_data():
    with data_lock:
        data = {
            "friends": {u: sorted(list(fs)) for u, fs in friends.items() if fs},
            "passwords": dict(passwords),
            "messages": list(messages),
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
            passwords.update(data.get("passwords", {}))
            messages[:] = data.get("messages", [])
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
        trim_messages()
    except Exception as e:
        logger.error(f"加载数据失败: {e}")


def enrich_file(file_id):
    if not file_id:
        return None
    file_path = os.path.join(UPLOAD_DIR, file_id)
    meta_path = file_path + ".meta"
    if not os.path.exists(file_path) or not os.path.exists(meta_path):
        return None
    try:
        with open(meta_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
        return {
            "id": file_id,
            "name": meta.get("name", "file"),
            "size": meta.get("size", 0),
            "url": f"/api/download/{file_id}"
        }
    except Exception:
        return None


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
                    pwd = str(data.get("password") or "")
                    if not name or any(c in name for c in "|,:"):
                        await reply_text("用户名非法")
                        continue
                    if not pwd:
                        await reply_text("密码不能为空")
                        continue
                    pwd_hash = hashlib.sha256(pwd.encode("utf-8")).hexdigest()
                    with data_lock:
                        if name in passwords:
                            if passwords[name] != pwd_hash:
                                await reply_text("密码错误")
                                continue
                        else:
                            passwords[name] = pwd_hash
                        if name in clients:
                            await reply_text("用户名已被占用")
                            continue
                        clients[name] = ws
                        client_locks[name] = conn_lock
                        username = name
                        friends.setdefault(name, set())
                        user_groups.setdefault(name, set())
                    save_data()
                    push_log(f"用户登录 {username}")
                    await reply_text(f"登录成功，欢迎 {username}！")
                    await reply(build_users_msg())
                    await reply(build_friends_msg(username))
                    await reply(build_groups_msg(username))
                    with data_lock:
                        hist = []
                        u_groups = user_groups.get(username, set())
                        for item in messages:
                            scope = item.get("scope")
                            if scope == "public":
                                hist.append(item)
                            elif scope == "private":
                                if item.get("from") == username or item.get("target") == username:
                                    hist.append(item)
                            elif scope == "group":
                                if item.get("gid") in u_groups:
                                    hist.append(item)
                    await reply({"type": "history", "messages": hist})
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
                text = truncate_text(data.get("text") or "")
                file_id = data.get("file_id")
                file_info = enrich_file(file_id)
                if not text and not file_info:
                    continue
                with data_lock:
                    if target not in friends.get(username, set()):
                        await reply_text(f"{target} 不是你的好友")
                        continue
                ts = time.time()
                payload = {"type": "private_message", "from": username, "text": text, "ts": ts}
                rec = {"scope": "private", "from": username, "target": target, "text": text, "ts": ts}
                if file_info:
                    payload["file"] = file_info
                    rec["file"] = file_info
                add_message_record(rec)
                if not await send_to(target, payload):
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
                        g["members"][new_owner]["muted"] = False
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
                text = truncate_text(data.get("text") or "")
                file_id = data.get("file_id")
                file_info = enrich_file(file_id)
                if not text and not file_info:
                    continue
                with data_lock:
                    g = groups.get(gid)
                    if not g or username not in g["members"]: continue
                    my_info = g["members"][username]
                    if my_info.get("muted") and my_info.get("role") == "M":
                        await reply_text("你已被禁言，无法发送消息")
                        continue
                ts = time.time()
                payload = {"type": "group_message", "gid": gid, "from": username, "text": text, "ts": ts}
                rec = {"scope": "group", "gid": gid, "from": username, "text": text, "ts": ts}
                if file_info:
                    payload["file"] = file_info
                    rec["file"] = file_info
                add_message_record(rec)
                await broadcast_group(gid, payload)
                continue

            if mtype == "public_message":
                text = truncate_text(data.get("text") or "")
                file_id = data.get("file_id")
                file_info = enrich_file(file_id)
                if not text and not file_info:
                    continue
                ts = time.time()
                payload = {"type": "public_message", "from": username, "text": text, "ts": ts}
                rec = {"scope": "public", "from": username, "text": text, "ts": ts}
                if file_info:
                    payload["file"] = file_info
                    rec["file"] = file_info
                add_message_record(rec)
                for u in online_users():
                    await send_to(u, payload)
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
    return web.json_response({
        "host": app_host,
        "port": app_port,
        "max_msg_size": max_msg_size,
        "max_msg_count": max_msg_count,
    })


async def api_set_config(request):
    global max_msg_size, max_msg_count
    try:
        data = await request.json()
        new_host = data.get("host", app_host)
        new_port = int(data.get("port", app_port))
        new_size = max(100, int(data.get("max_msg_size", max_msg_size)))
        new_count = max(1, int(data.get("max_msg_count", max_msg_count)))
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump({
                "host": new_host,
                "port": new_port,
                "max_msg_size": new_size,
                "max_msg_count": new_count
            }, f, ensure_ascii=False, indent=2)
        max_msg_size = new_size
        max_msg_count = new_count
        trim_messages()
        save_data()
        return web.json_response({"ok": True, "msg": "保存成功，请重启服务端生效"})
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)


async def api_upload(request):
    try:
        filename = None
        content = None
        if request.content_type and request.content_type.startswith("multipart/"):
            reader = await request.multipart()
            async for part in reader:
                if part.name == "file":
                    filename = part.filename or "unnamed"
                    content = await part.read()
                    break
        else:
            data = await request.json()
            filename = os.path.basename(str(data.get("filename") or "unnamed"))
            content = base64.b64decode(data.get("data") or "")
        if not content:
            return web.json_response({"ok": False, "error": "空文件"}, status=400)
        if len(content) > 100 * 1024 * 1024:
            return web.json_response({"ok": False, "error": "文件过大"}, status=400)
        file_id = uuid.uuid4().hex
        safe_name = os.path.basename(filename or "unnamed").replace("\x00", "")
        os.makedirs(UPLOAD_DIR, exist_ok=True)
        with open(os.path.join(UPLOAD_DIR, file_id), "wb") as f:
            f.write(content)
        meta = {"name": safe_name, "size": len(content)}
        with open(os.path.join(UPLOAD_DIR, file_id + ".meta"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False)
        push_log(f"上传文件 {safe_name} ({len(content)} bytes)")
        return web.json_response({
            "ok": True,
            "file_id": file_id,
            "name": safe_name,
            "size": len(content),
            "url": f"/api/download/{file_id}"
        })
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)


async def api_download(request):
    file_id = request.match_info.get("file_id", "")
    if not file_id or not all(c in "0123456789abcdef" for c in file_id):
        return web.Response(status=400, text="Invalid file id")
    path = os.path.join(UPLOAD_DIR, file_id)
    meta_path = path + ".meta"
    if not os.path.exists(path) or not os.path.exists(meta_path):
        return web.Response(status=404, text="File not found")
    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)
    name = meta.get("name", "file")
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"
    }
    return web.FileResponse(path, headers=headers)


def main():
    global app_host, app_port, max_msg_size, max_msg_count
    load_data()
    ensure_cert()
    
    config = {
        "host": "0.0.0.0",
        "port": 9999,
        "max_msg_size": 100000,
        "max_msg_count": 500
    }
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                config.update(json.load(f))
        except Exception:
            pass

    app_host = sys.argv[1] if len(sys.argv) > 1 else config.get("host", "0.0.0.0")
    app_port = int(sys.argv[2]) if len(sys.argv) > 2 else config.get("port", 9999)
    max_msg_size = max(100, int(config.get("max_msg_size", 100000)))
    max_msg_count = max(1, int(config.get("max_msg_count", 500)))

    app = web.Application(client_max_size=100 * 1024 * 1024)
    app.router.add_get("/ws", handle_ws)
    app.router.add_get("/api/status", api_status)
    app.router.add_get("/api/logs", api_logs)
    app.router.add_post("/api/broadcast", api_broadcast)
    app.router.add_get("/api/config", api_get_config)
    app.router.add_post("/api/config", api_set_config)
    app.router.add_post("/api/upload", api_upload)
    app.router.add_get("/api/download/{file_id}", api_download)
    app.router.add_get("/admin", lambda r: web.HTTPFound("/admin/"))
    
    async def admin_index(request):
        return web.FileResponse(os.path.join(SERVER_WEB, "index.html"))
    app.router.add_get("/admin/", admin_index)
    app.router.add_static("/admin/", SERVER_WEB)

    ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ssl_ctx.load_cert_chain(certfile=CERT_FILE, keyfile=KEY_FILE)

    def run_srv():
        web.run_app(app, host=app_host, port=app_port, print=None, ssl_context=ssl_ctx)

    threading.Thread(target=run_srv, daemon=True).start()
    time.sleep(0.8)

    no_verify_ssl = ssl.create_default_context()
    no_verify_ssl.check_hostname = False
    no_verify_ssl.verify_mode = ssl.CERT_NONE

    proxy_app = web.Application(client_max_size=100 * 1024 * 1024)

    async def proxy_api(request):
        path_qs = request.path_qs
        url = f"https://127.0.0.1:{app_port}{path_qs}"
        body = await request.read()
        headers = {k: v for k, v in request.headers.items() if k.lower() not in ("host", "content-length")}
        async with ClientSession() as session:
            async with session.request(request.method, url, data=body, headers=headers, ssl=no_verify_ssl) as resp:
                resp_body = await resp.read()
                return web.Response(body=resp_body, status=resp.status, content_type=resp.content_type)

    async def proxy_index(request):
        return web.FileResponse(os.path.join(SERVER_WEB, "index.html"))

    proxy_app.router.add_route("*", "/api/{tail:.*}", proxy_api)
    proxy_app.router.add_get("/", proxy_index)
    proxy_app.router.add_get("/admin/", proxy_index)
    proxy_app.router.add_static("/", SERVER_WEB)

    proxy_ready = threading.Event()
    proxy_holder = []

    def run_proxy():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        runner = web.AppRunner(proxy_app)
        loop.run_until_complete(runner.setup())
        site = web.TCPSite(runner, "127.0.0.1", 0)
        loop.run_until_complete(site.start())
        port = site._server.sockets[0].getsockname()[1]
        proxy_holder.append(port)
        proxy_ready.set()
        loop.run_forever()

    threading.Thread(target=run_proxy, daemon=True).start()
    proxy_ready.wait()
    proxy_port = proxy_holder[0]

    webview.create_window("聊天室服务端", f"http://127.0.0.1:{proxy_port}/", width=900, height=600)
    webview.start()


if __name__ == "__main__":
    main()