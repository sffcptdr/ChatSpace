import sys, os, subprocess, json, uuid, base64, ssl, hashlib, datetime
import ipaddress, time, secrets, hmac, socket
from urllib.parse import quote
from collections import deque

def _try_import(m):
    try: __import__(m); return True
    except ImportError: return False

def check_dependencies():
    if getattr(sys, 'frozen', False):
        return
    required = {
        "aiohttp": "aiohttp",
        "pywebview": "webview",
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
                 "Windows 用户如遇 webview 无法导入，可尝试:\n"
                 f"  {sys.executable} -m pip install --force-reinstall pythonnet clr-loader")

    print("依赖安装完成，继续启动程序...")

check_dependencies()

import asyncio, logging, threading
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
AUDIT_FILE = os.path.join(ROOT_DIR, "audit_log.jsonl")

logger = logging.getLogger("srv"); logger.setLevel(logging.INFO)
if not logger.handlers:
    fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(fh)

clients = {}; client_locks = {}; friends = {}; passwords = {}
messages = []; pending_requests = {}; pending_group_invites = {}
pending_kicks = {}; groups = {}; user_groups = {}; group_counter = 0
user_profiles = {}; read_cursors = {}; offline_queue = {}; banned_users = {}
admin_sessions = {}; admin_login_attempts = {}; login_failures = {}
data_lock = threading.RLock()

log_buffer = deque(maxlen=2000); log_seq = 0
audit_buffer = deque(maxlen=5000)

app_host = "0.0.0.0"; app_port = 9999
max_msg_size = 100000; max_msg_count = 500
max_upload_size = 50 * 1024 * 1024
user_quota_bytes = 200 * 1024 * 1024
upload_ttl_seconds = 7 * 24 * 3600
allowed_extensions = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp",
                      ".txt", ".md", ".pdf", ".zip", ".doc", ".docx",
                      ".xls", ".xlsx", ".ppt", ".pptx", ".mp3", ".mp4",
                      ".wav", ".ogg", ".json", ".csv"}
admin_password_hash = None
session_ttl_seconds = 7 * 24 * 3600
admin_session_ttl = 24 * 3600



PBKDF2_ITERATIONS = 200_000
def _b64(b): return base64.b64encode(b).decode()
def _unb64(s): return base64.b64decode(s.encode())

def hash_password(password):
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${_b64(salt)}${_b64(dk)}"

def verify_password(password, stored):
    if not stored: return False
    try:
        if stored.startswith("pbkdf2_sha256$"):
            _, iters, salt_b64, hash_b64 = stored.split("$")
            dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), _unb64(salt_b64), int(iters))
            return hmac.compare_digest(_b64(dk), hash_b64)
        return hmac.compare_digest(hashlib.sha256(password.encode("utf-8")).hexdigest(), stored)
    except Exception:
        return False

def needs_migration(stored):
    return bool(stored) and not stored.startswith("pbkdf2_sha256$")



def atomic_write_text(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: f.write(data)
    os.replace(tmp, path)

def atomic_write_bytes(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f: f.write(data)
    os.replace(tmp, path)


def save_data():
    with data_lock:
        data = {
            "friends": {u: sorted(fs) for u, fs in friends.items() if fs},
            "passwords": dict(passwords),
            "messages": list(messages),
            "groups": {gid: {
                "name": g["name"], "owner": g["owner"], "members": g["members"],
                "add_perm": g.get("add_perm", "all"), "kick_perm": g.get("kick_perm", "admin"),
                "notice": g.get("notice", ""), "pinned": g.get("pinned", []),
                "notice_history": g.get("notice_history", []),
            } for gid, g in groups.items()},
            "group_counter": group_counter,
            "profiles": dict(user_profiles),
            "read_cursors": {u: dict(c) for u, c in read_cursors.items()},
            "offline_queue": {u: list(q) for u, q in offline_queue.items() if q},
            "bans": dict(banned_users),
        }
    try:
        os.makedirs(ROOT_DIR, exist_ok=True)
        atomic_write_text(DATA_FILE, json.dumps(data, ensure_ascii=False, indent=2))
    except Exception as e:
        logger.error(f"保存数据失败: {e}")


def load_data():
    global group_counter
    if not os.path.exists(DATA_FILE): return
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f: data = json.load(f)
    except Exception as e:
        logger.error(f"加载数据失败（可能损坏），已备份: {e}")
        try: os.replace(DATA_FILE, DATA_FILE + f".broken.{int(time.time())}")
        except Exception: pass
        return
    with data_lock:
        for u, fs in data.get("friends", {}).items(): friends.setdefault(u, set()).update(fs)
        passwords.update(data.get("passwords", {}))
        messages[:] = data.get("messages", [])
        for gid, g in data.get("groups", {}).items():
            raw = g["members"]; md = {}
            if isinstance(raw, list):
                for m in raw: md[m] = {"role": "O" if m == g["owner"] else "M", "muted": False}
            elif isinstance(raw, dict):
                for m, v in raw.items():
                    md[m] = v if isinstance(v, dict) else {"role": v, "muted": False}
            for v in md.values():
                if v.get("role") in ("O", "A"): v["muted"] = False
            groups[gid] = {
                "name": g["name"], "owner": g["owner"], "members": md,
                "add_perm": g.get("add_perm", "all"), "kick_perm": g.get("kick_perm", "admin"),
                "notice": g.get("notice", ""), "pinned": g.get("pinned", []),
                "notice_history": g.get("notice_history", []),
            }
            for m in md: user_groups.setdefault(m, set()).add(gid)
        group_counter = data.get("group_counter", 0)
        user_profiles.update(data.get("profiles", {}))
        for u, c in data.get("read_cursors", {}).items(): read_cursors[u] = dict(c)
        for u, q in data.get("offline_queue", {}).items(): offline_queue[u] = list(q)
        banned_users.update(data.get("bans", {}))
    trim_messages()



def detect_lan_ips():
    ips = set()
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None):
            ip = info[4][0]
            if ipaddress.ip_address(ip).version == 4: ips.add(ip)
    except Exception: pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80)); ips.add(s.getsockname()[0]); s.close()
    except Exception: pass
    return sorted(ips)


def ensure_cert():
    if os.path.exists(CERT_FILE) and os.path.exists(KEY_FILE): return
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
    san_entries = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]
    for ip in detect_lan_ips():
        try: san_entries.append(x509.IPAddress(ipaddress.IPv4Address(ip)))
        except Exception: pass
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(datetime.datetime.utcnow() - datetime.timedelta(days=1))
        .not_valid_after(datetime.datetime.utcnow() + datetime.timedelta(days=3650))
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .sign(key, hashes.SHA256()))
    atomic_write_bytes(KEY_FILE, key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption()))
    atomic_write_bytes(CERT_FILE, cert.public_bytes(serialization.Encoding.PEM))
    logger.info(f"证书已生成，SAN 覆盖: localhost, 127.0.0.1, {', '.join(detect_lan_ips())}")


def cert_fingerprint():
    with open(CERT_FILE, "rb") as f: der = ssl.PEM_cert_to_DER_cert(f.read().decode())
    return hashlib.sha256(der).hexdigest()



def ensure_admin_config():
    global admin_password_hash
    cfg = {}
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f: cfg = json.load(f)
        except Exception: cfg = {}
    pending_password = cfg.get("pending_admin_password")
    if pending_password:
        cfg["admin_password"] = pending_password
        cfg.pop("pending_admin_password", None)
        atomic_write_text(CONFIG_FILE, json.dumps(cfg, ensure_ascii=False, indent=2))
    if "admin_password" not in cfg:
        pwd = secrets.token_urlsafe(12)
        cfg["admin_password"] = hash_password(pwd)
        cfg.setdefault("admin_username", "admin")
        atomic_write_text(CONFIG_FILE, json.dumps(cfg, ensure_ascii=False, indent=2))
        logger.warning(f"首次启动生成管理员账号: admin / {pwd}")
        print(f"\n[重要] 首次管理员账号: admin / {pwd}\n", flush=True)
    admin_password_hash = cfg["admin_password"]
    return cfg.get("admin_username", "admin")


def is_valid_admin_token(token):
    if not token: return False
    with data_lock:
        sess = admin_sessions.get(token)
        if not sess: return False
        if sess["expiry"] < time.time():
            admin_sessions.pop(token, None); return False
        return True


def require_admin(handler):
    async def wrapped(request):
        token = request.headers.get("X-Admin-Token") or request.cookies.get("admin_token")
        if not is_valid_admin_token(token):
            return web.json_response({"ok": False, "error": "未登录或会话过期"}, status=401)
        return await handler(request)
    return wrapped


def issue_user_token(username):
    token = secrets.token_urlsafe(32)
    with data_lock:
        admin_sessions[token] = {"type": "user", "user": username,
                                 "expiry": time.time() + session_ttl_seconds}
    return token



def audit(actor, action, target="", detail=""):
    rec = {"ts": time.time(), "actor": actor, "action": action, "target": target, "detail": detail}
    with data_lock: audit_buffer.append(rec)
    try:
        with open(AUDIT_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception: pass
    logger.info(f"[审计] {actor} {action} {target} {detail}")


def push_log(text):
    global log_seq
    logger.info(text)
    with data_lock:
        log_seq += 1
        log_buffer.append((log_seq, time.strftime("%H:%M:%S"), text))
    print(f"[{time.strftime('%H:%M:%S')}] {text}", flush=True)



def trim_messages():
    with data_lock:
        while len(messages) > max_msg_count: messages.pop(0)
        while messages:
            total = sum(len((m.get("text") or "").encode("utf-8")) +
                        len(str((m.get("file") or {}).get("name") or "").encode("utf-8"))
                        for m in messages)
            if total <= max_msg_size: break
            messages.pop(0)


def truncate_text(text):
    b = str(text or "").encode("utf-8")
    if len(b) > max_msg_size: b = b[:max_msg_size]
    return b.decode("utf-8", errors="ignore")


def add_message_record(rec):
    with data_lock: messages.append(rec); trim_messages()
    save_data()


def enrich_file(file_id):
    if not file_id: return None
    path = os.path.join(UPLOAD_DIR, file_id); meta_path = path + ".meta"
    if not os.path.exists(path) or not os.path.exists(meta_path): return None
    try:
        with open(meta_path, "r", encoding="utf-8") as f: meta = json.load(f)
        return {"id": file_id, "name": meta.get("name", "file"),
                "size": meta.get("size", 0), "url": f"/api/download/{file_id}"}
    except Exception: return None


async def send_line(ws, obj):
    try: await ws.send_str(json.dumps(obj, ensure_ascii=False)); return True
    except Exception: return False


async def send_to(name, obj):
    with data_lock:
        ws = clients.get(name); slock = client_locks.get(name)
    if not ws or not slock: return False
    async with slock: return await send_line(ws, obj)


def online_users():
    with data_lock: return sorted(clients.keys())


def friends_of(username):
    with data_lock: return sorted(friends.get(username, set()))


def build_users_msg(): return {"type": "users", "list": online_users()}
def build_friends_msg(u): return {"type": "friends", "list": friends_of(u)}


def build_groups_msg(username):
    with data_lock:
        result = {}
        for gid in sorted(user_groups.get(username, set()), key=lambda x: int(x)):
            g = groups.get(gid)
            if not g: continue
            result[gid] = {
                "id": gid, "name": g["name"], "owner": g["owner"],
                "add_perm": g.get("add_perm", "all"), "kick_perm": g.get("kick_perm", "admin"),
                "notice": g.get("notice", ""), "pinned": g.get("pinned", []),
                "notice_history": g.get("notice_history", [])[-20:],
                "members": {m: dict(info) for m, info in g["members"].items()},
                "pending_kicks": list(pending_kicks.get(gid, {}).keys()),
            }
        return {"type": "groups", "groups": result}


async def broadcast_group(gid, obj):
    with data_lock:
        g = groups.get(gid)
        members = list(g["members"].keys()) if g else []
    for m in members: await send_to(m, obj)


async def update_group_info(gid):
    with data_lock:
        if gid not in groups: return
        members = list(groups[gid]["members"].keys())
    for m in members: await send_to(m, build_groups_msg(m))


def queue_offline(username, payload):
    with data_lock:
        q = offline_queue.setdefault(username, [])
        q.append(payload)
        if len(q) > 200: q[:] = q[-200:]
    save_data()


def active_ban(username):
    with data_lock:
        b = banned_users.get(username)
        if not b: return None
        if b.get("until") and b["until"] < time.time():
            banned_users.pop(username, None); return None
        return dict(b)


async def handle_ws(request):
    global group_counter
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(request)
    addr = request.remote; username = None
    conn_lock = asyncio.Lock()

    async def reply(obj):
        async with conn_lock: return await send_line(ws, obj)
    async def reply_text(text):
        await reply({"type": "sys", "text": text})

    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT: continue
            raw = msg.data.strip()
            if not raw: continue
            try: data = json.loads(raw)
            except json.JSONDecodeError: continue
            if not isinstance(data, dict): continue
            mtype = data.get("type")
            if not mtype: continue

            if username is None:
                if mtype == "join":
                    name = str(data.get("username") or "").strip()
                    pwd = str(data.get("password") or "")
                    if not name or any(c in name for c in "|,:"):
                        await reply_text("用户名非法"); continue
                    if not pwd: await reply_text("密码不能为空"); continue
                    with data_lock:
                        fails = login_failures.get(name, deque(maxlen=10))
                        now = time.time()
                        recent = [t for t in fails if now - t < 300]
                        if len(recent) >= 5:
                            await reply_text("登录失败次数过多，请 5 分钟后重试"); continue
                    b = active_ban(name)
                    if b:
                        reason = b.get("reason") or "违反规定"
                        await reply_text(f"该账号已被封禁: {reason}"); continue
                    with data_lock:
                        stored = passwords.get(name)
                        if stored is not None:
                            if not verify_password(pwd, stored):
                                login_failures.setdefault(name, deque(maxlen=10)).append(time.time())
                                await reply_text("密码错误"); continue
                            if needs_migration(stored):
                                passwords[name] = hash_password(pwd)
                                logger.info(f"已迁移旧密码哈希: {name}")
                        else:
                            passwords[name] = hash_password(pwd)
                        if name in clients:
                            await reply_text("用户名已被占用"); continue
                        clients[name] = ws; client_locks[name] = conn_lock
                        username = name
                        friends.setdefault(name, set()); user_groups.setdefault(name, set())
                        user_profiles.setdefault(name, {"display_name": name, "avatar": ""})
                    save_data()
                    push_log(f"用户登录 {username}@{addr}")
                    await reply_text(f"登录成功，欢迎 {username}！")
                    user_token = issue_user_token(username)
                    await reply({"type": "auth", "token": user_token})
                    await reply(build_users_msg())
                    await reply(build_friends_msg(username))
                    await reply(build_groups_msg(username))
                    await reply({"type": "profile", "profile": user_profiles.get(username, {})})
                    await reply({"type": "cert_fp", "fp": cert_fingerprint()})
                    with data_lock:
                        hist = []; u_groups = user_groups.get(username, set())
                        for item in messages:
                            sc = item.get("scope")
                            if sc == "public": hist.append(item)
                            elif sc == "private":
                                if item.get("from") == username or item.get("target") == username:
                                    hist.append(item)
                            elif sc == "group":
                                if item.get("gid") in u_groups: hist.append(item)
                        cursors = dict(read_cursors.get(username, {}))
                    await reply({"type": "history", "messages": hist[-200:], "cursors": cursors})
                    with data_lock: queue = offline_queue.pop(username, [])
                    if queue:
                        await reply({"type": "offline_replay", "messages": queue})
                        save_data()
                    for u in online_users(): await send_to(u, build_users_msg())
                    for f in friends_of(username):
                        await send_to(f, {"type": "sys", "text": f"好友 {username} 上线了"})
                continue

            if mtype == "ping":
                await reply({"type": "pong"}); continue


            if mtype == "profile_get":
                await reply({"type": "profile", "profile": user_profiles.get(username, {})}); continue
            if mtype == "profile_update":
                with data_lock:
                    prof = user_profiles.setdefault(username, {"display_name": username, "avatar": ""})
                    if "display_name" in data:
                        dn = str(data["display_name"]).strip()[:32]
                        if dn: prof["display_name"] = dn
                    if "avatar" in data: prof["avatar"] = str(data["avatar"])[:1024]
                save_data(); await reply({"type": "profile", "profile": user_profiles[username]}); continue
            if mtype == "password_change":
                old = str(data.get("old") or ""); new = str(data.get("new") or "")
                if len(new) < 6: await reply_text("新密码至少 6 位"); continue
                with data_lock:
                    stored = passwords.get(username, "")
                    if not verify_password(old, stored):
                        await reply_text("原密码错误"); continue
                    passwords[username] = hash_password(new)
                save_data(); audit(username, "password_change"); await reply_text("密码修改成功"); continue

            if mtype == "friend_request":
                target = str(data.get("target") or "").strip()
                if not target or target == username: continue
                with data_lock:
                    if target in friends.get(username, set()):
                        await reply_text(f"{target} 已经是你的好友"); continue
                    if target not in clients: await reply_text(f"用户 {target} 不在线"); continue
                    pending_requests.setdefault(target, set()).add(username)
                await reply_text(f"已向 {target} 发送好友申请")
                await send_to(target, {"type": "friend_request_in", "from": username}); continue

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
                with data_lock: pending_requests.get(username, set()).discard(requester)
                await reply_text(f"已拒绝 {requester} 的好友申请")
                await send_to(requester, {"type": "sys", "text": f"{username} 拒绝了你的好友申请"}); continue


            if mtype == "private_message":
                target = str(data.get("target") or "").strip()
                text = truncate_text(data.get("text") or "")
                file_id = data.get("file_id"); file_info = enrich_file(file_id)
                reply_to = data.get("reply_to")
                if not text and not file_info: continue
                with data_lock:
                    if target not in friends.get(username, set()):
                        await reply_text(f"{target} 不是你的好友"); continue
                ts = time.time(); msg_id = uuid.uuid4().hex
                payload = {"type": "private_message", "id": msg_id, "from": username,
                           "text": text, "ts": ts, "reply_to": reply_to}
                rec = {"id": msg_id, "scope": "private", "from": username, "target": target,
                       "text": text, "ts": ts, "reply_to": reply_to}
                if file_info: payload["file"] = file_info; rec["file"] = file_info
                add_message_record(rec)
                if not await send_to(target, payload): queue_offline(target, payload)
                continue

            if mtype == "message_recall":
                mid = str(data.get("id") or "").strip()
                with data_lock:
                    rec = next((m for m in messages if m.get("id") == mid), None)
                    if not rec: continue
                    if rec.get("from") != username:
                        await reply_text("只能撤回自己的消息"); continue
                    if time.time() - rec.get("ts", 0) > 120:
                        await reply_text("超过 2 分钟，无法撤回"); continue
                    rec["recalled"] = True; rec["text"] = ""; rec.pop("file", None)
                save_data()
                scope = rec.get("scope")
                if scope == "public":
                    for u in online_users():
                        await send_to(u, {"type": "message_recalled", "id": mid, "scope": "public"})
                elif scope == "private":
                    for who in (rec["from"], rec["target"]):
                        if who in clients:
                            await send_to(who, {"type": "message_recalled", "id": mid, "scope": "private"})
                elif scope == "group":
                    await broadcast_group(rec["gid"], {"type": "message_recalled", "id": mid,
                                                       "scope": "group", "gid": rec["gid"]})
                continue

            if mtype == "read_receipt":
                key = str(data.get("session_key") or ""); ts = float(data.get("ts") or 0)
                if key:
                    with data_lock: read_cursors.setdefault(username, {})[key] = ts
                continue

            if mtype == "history_search":
                q = str(data.get("q") or "").lower().strip()
                if not q: continue
                results = []
                with data_lock:
                    u_groups = user_groups.get(username, set())
                    for item in messages:
                        if item.get("recalled"): continue
                        text = (item.get("text") or "").lower()
                        if q not in text: continue
                        sc = item.get("scope")
                        if sc == "public": results.append(item)
                        elif sc == "private":
                            if item.get("from") == username or item.get("target") == username:
                                results.append(item)
                        elif sc == "group":
                            if item.get("gid") in u_groups: results.append(item)
                await reply({"type": "history_search_result", "q": q, "results": results[-100:]})
                continue


            if mtype == "group_create":
                gname = str(data.get("name") or "").strip()
                if not gname: continue
                with data_lock:
                    group_counter += 1; gid = str(group_counter)
                    groups[gid] = {"name": gname, "owner": username,
                        "members": {username: {"role": "O", "muted": False}},
                        "add_perm": "all", "kick_perm": "admin", "notice": "",
                        "pinned": [], "notice_history": []}
                    user_groups.setdefault(username, set()).add(gid)
                save_data(); await reply_text(f"群「{gname}」创建成功")
                await reply(build_groups_msg(username)); continue

            if mtype == "group_invite":
                gid = str(data.get("gid") or "").strip()
                target = str(data.get("target") or "").strip()
                with data_lock:
                    g = groups.get(gid)
                    if not g: continue
                    my_rank = g["members"].get(username, {}).get("role")
                    add_perm = g.get("add_perm", "all")
                    if add_perm == "owner" and my_rank != "O":
                        await reply_text("只有群主可以邀请新人"); continue
                    if add_perm == "admin" and my_rank not in ("O", "A"):
                        await reply_text("只有群主和管理员可以邀请新人"); continue
                    if target not in clients: await reply_text(f"用户 {target} 不在线"); continue
                    if target in g["members"]: await reply_text(f"{target} 已在群中"); continue
                    gname = g["name"]; pending_group_invites.setdefault(target, {})[gid] = username
                await reply_text(f"已向 {target} 发送邀请")
                await send_to(target, {"type": "group_invite_in", "gid": gid,
                                       "inviter": username, "gname": gname})
                continue

            if mtype == "group_accept":
                gid = str(data.get("gid") or "").strip()
                with data_lock:
                    inviter = pending_group_invites.get(username, {}).pop(gid, None)
                    g = groups.get(gid)
                    if not g or inviter is None: continue
                    g["members"][username] = {"role": "M", "muted": False}
                    user_groups.setdefault(username, set()).add(gid)
                    if not pending_group_invites.get(username): pending_group_invites.pop(username, None)
                    gname = g["name"]
                save_data(); await reply_text(f"你已加入群「{gname}」")
                await broadcast_group(gid, {"type": "sys", "text": f"{username} 加入了群"})
                await update_group_info(gid); continue

            if mtype == "group_decline":
                gid = str(data.get("gid") or "").strip()
                with data_lock:
                    inviter = pending_group_invites.get(username, {}).pop(gid, None)
                    if inviter and not pending_group_invites.get(username): pending_group_invites.pop(username, None)
                if inviter: await send_to(inviter, {"type": "sys", "text": f"{username} 拒绝加入群"})
                continue

            if mtype == "group_leave":
                gid = str(data.get("gid") or "").strip()
                with data_lock:
                    g = groups.get(gid)
                    if not g or username not in g["members"]: continue
                    gname = g["name"]; del g["members"][username]
                    user_groups.get(username, set()).discard(gid)
                    dissolved = not g["members"]
                    if dissolved: del groups[gid]
                    elif g["owner"] == username:
                        new_owner = next(iter(g["members"]))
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
                    if target == g["owner"]: await reply_text("无法踢出群主"); continue
                    if target not in g["members"]: continue
                    if my_rank == "A" and g["members"][target]["role"] == "A":
                        await reply_text("管理员无法踢出其他管理员"); continue
                    if my_rank == "O":
                        gname = g["name"]; del g["members"][target]
                        user_groups.get(target, set()).discard(gid)
                        save_data()
                        await send_to(target, {"type": "sys", "text": f"你已被踢出群「{gname}」"})
                        await send_to(target, build_groups_msg(target))
                        await broadcast_group(gid, {"type": "sys", "text": f"{target} 已被 {username} 踢出群"})
                        await update_group_info(gid)
                    elif my_rank == "A" and kick_perm == "admin":
                        pending_kicks.setdefault(gid, {})[target] = username
                        owner = g["owner"]
                        await reply_text("已向群主发送踢出申请，等待群主同意")
                        await send_to(owner, {"type": "sys",
                            "text": f"管理员 {username} 申请踢出成员 {target}，请前往群信息审批"})
                        await update_group_info(gid)
                    else: await reply_text("没有权限踢人")
                continue

            if mtype == "group_kick_approve":
                gid = str(data.get("gid") or "").strip(); target = str(data.get("target") or "").strip()
                with data_lock:
                    g = groups.get(gid)
                    if not g or g["owner"] != username: continue
                    if gid not in pending_kicks or target not in pending_kicks[gid]: continue
                    applicant = pending_kicks[gid].pop(target)
                    if not pending_kicks[gid]: del pending_kicks[gid]
                    gname = g["name"]
                    if target in g["members"]:
                        del g["members"][target]; user_groups.get(target, set()).discard(gid)
                save_data()
                await send_to(target, {"type": "sys", "text": f"你已被踢出群「{gname}」"})
                await send_to(target, build_groups_msg(target))
                await broadcast_group(gid, {"type": "sys",
                    "text": f"{target} 已被群主踢出 (同意管理员 {applicant} 的申请)"})
                await send_to(applicant, {"type": "sys", "text": f"群主已同意您踢出 {target} 的申请"})
                await update_group_info(gid); continue

            if mtype == "group_kick_reject":
                gid = str(data.get("gid") or "").strip(); target = str(data.get("target") or "").strip()
                with data_lock:
                    g = groups.get(gid)
                    if not g or g["owner"] != username: continue
                    if gid not in pending_kicks or target not in pending_kicks[gid]: continue
                    applicant = pending_kicks[gid].pop(target)
                    if not pending_kicks[gid]: del pending_kicks[gid]
                await send_to(applicant, {"type": "sys", "text": f"群主拒绝了您踢出 {target} 的申请"})
                await update_group_info(gid); continue

            if mtype == "group_set_owner":
                gid = str(data.get("gid") or "").strip(); target = str(data.get("target") or "").strip()
                with data_lock:
                    g = groups.get(gid)
                    if not g or g["owner"] != username or target not in g["members"]: continue
                    g["members"][username]["role"] = "A"; g["members"][target]["role"] = "O"
                    g["members"][target]["muted"] = False; g["owner"] = target
                save_data(); await broadcast_group(gid, {"type": "sys", "text": f"{target} 已成为新群主"})
                await update_group_info(gid); continue

            if mtype == "group_set_admin":
                gid = str(data.get("gid") or "").strip(); target = str(data.get("target") or "").strip()
                is_admin = bool(data.get("is_admin"))
                with data_lock:
                    g = groups.get(gid)
                    if not g or g["owner"] != username or target not in g["members"] or target == username:
                        continue
                    g["members"][target]["role"] = "A" if is_admin else "M"
                    if is_admin: g["members"][target]["muted"] = False
                save_data(); await broadcast_group(gid, {"type": "sys", "text": f"{target} 的角色已变更"})
                await update_group_info(gid); continue

            if mtype == "group_set_perm":
                gid = str(data.get("gid") or "").strip()
                add_perm = data.get("add_perm") or "all"; kick_perm = data.get("kick_perm") or "admin"
                with data_lock:
                    g = groups.get(gid)
                    if not g or g["owner"] != username: continue
                    g["add_perm"] = add_perm; g["kick_perm"] = kick_perm
                save_data(); await broadcast_group(gid, {"type": "sys", "text": "群权限已更新"})
                await update_group_info(gid); continue

            if mtype == "group_mute":
                gid = str(data.get("gid") or "").strip(); target = str(data.get("target") or "").strip()
                mute_val = bool(data.get("muted"))
                with data_lock:
                    g = groups.get(gid)
                    if not g: continue
                    my_rank = g["members"].get(username, {}).get("role")
                    if my_rank not in ("O", "A"): await reply_text("没有权限禁言"); continue
                    if target == g["owner"] or target == username:
                        await reply_text("无法禁言该用户"); continue
                    if my_rank == "A" and g["members"].get(target, {}).get("role") == "A":
                        await reply_text("无法禁言管理员"); continue
                    if target in g["members"]: g["members"][target]["muted"] = mute_val
                save_data()
                await broadcast_group(gid, {"type": "sys",
                    "text": f"{target} 已被{'禁言' if mute_val else '解除禁言'}"})
                await update_group_info(gid); continue

            if mtype == "group_notice":
                gid = str(data.get("gid") or "").strip(); text = data.get("text") or ""
                with data_lock:
                    g = groups.get(gid)
                    if not g: continue
                    my_rank = g["members"].get(username, {}).get("role")
                    if my_rank not in ("O", "A"):
                        await reply_text("只有群主或管理员可以修改公告"); continue
                    g.setdefault("notice_history", []).append(
                        {"text": text, "by": username, "ts": time.time()})
                    g["notice"] = text
                save_data(); await broadcast_group(gid, {"type": "sys", "text": "群公告已更新"})
                await update_group_info(gid); continue

            if mtype == "group_pin":
                gid = str(data.get("gid") or "").strip(); mid = str(data.get("id") or "").strip()
                with data_lock:
                    g = groups.get(gid)
                    if not g: continue
                    my_rank = g["members"].get(username, {}).get("role")
                    if my_rank not in ("O", "A"): await reply_text("没有权限置顶"); continue
                    pinned = g.setdefault("pinned", [])
                    if mid in pinned: pinned.remove(mid)
                    else:
                        pinned.append(mid)
                        if len(pinned) > 10: pinned.pop(0)
                save_data(); await update_group_info(gid); continue

            if mtype == "group_message":
                gid = str(data.get("gid") or "").strip()
                text = truncate_text(data.get("text") or "")
                file_id = data.get("file_id"); file_info = enrich_file(file_id)
                reply_to = data.get("reply_to")
                if not text and not file_info: continue
                with data_lock:
                    g = groups.get(gid)
                    if not g or username not in g["members"]: continue
                    my_info = g["members"][username]
                    if my_info.get("muted") and my_info.get("role") == "M":
                        await reply_text("你已被禁言，无法发送消息"); continue
                ts = time.time(); msg_id = uuid.uuid4().hex
                payload = {"type": "group_message", "id": msg_id, "gid": gid,
                           "from": username, "text": text, "ts": ts, "reply_to": reply_to}
                rec = {"id": msg_id, "scope": "group", "gid": gid, "from": username,
                       "text": text, "ts": ts, "reply_to": reply_to}
                if file_info: payload["file"] = file_info; rec["file"] = file_info
                add_message_record(rec)
                await broadcast_group(gid, payload); continue

            if mtype == "public_message":
                text = truncate_text(data.get("text") or "")
                file_id = data.get("file_id"); file_info = enrich_file(file_id)
                reply_to = data.get("reply_to")
                if not text and not file_info: continue
                ts = time.time(); msg_id = uuid.uuid4().hex
                payload = {"type": "public_message", "id": msg_id, "from": username,
                           "text": text, "ts": ts, "reply_to": reply_to}
                rec = {"id": msg_id, "scope": "public", "from": username,
                       "text": text, "ts": ts, "reply_to": reply_to}
                if file_info: payload["file"] = file_info; rec["file"] = file_info
                add_message_record(rec)
                for u in online_users(): await send_to(u, payload)
                continue

    except Exception as e:
        logger.error(f"客户端异常 {addr}: {e}")
    finally:
        if username:
            with data_lock:
                clients.pop(username, None); client_locks.pop(username, None)
            for u in online_users(): await send_to(u, build_users_msg())
            for f in friends_of(username):
                await send_to(f, {"type": "sys", "text": f"好友 {username} 下线了"})
        try: await ws.close()
        except Exception: pass
    return ws


async def api_status(request):
    return web.json_response({"host": app_host, "port": app_port, "online": online_users()})


async def api_logs(request):
    try: since = int(request.query.get("since", 0))
    except Exception: since = 0
    with data_lock:
        lines = [{"seq": s, "time": t, "text": txt} for s, t, txt in log_buffer if s > since]
        return web.json_response({"seq": log_seq, "lines": lines})


async def api_broadcast(request):
    try:
        data = await request.json()
        text = (data.get("text") or "").strip()
        if not text: return web.json_response({"ok": False, "error": "空内容"}, status=400)
        for u in online_users():
            await send_to(u, {"type": "sys", "text": f"[服务端广播] {text}"})
        push_log(f"广播: {text}")
        audit("admin", "broadcast", "", text)
        return web.json_response({"ok": True})
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)


async def api_get_config(request):
    return web.json_response({
        "host": app_host, "port": app_port,
        "max_msg_size": max_msg_size, "max_msg_count": max_msg_count,
        "max_upload_size": max_upload_size, "user_quota_bytes": user_quota_bytes,
        "upload_ttl_seconds": upload_ttl_seconds,
    })


async def api_set_config(request):
    global max_msg_size, max_msg_count, max_upload_size, user_quota_bytes
    try:
        data = await request.json()
        new_host = data.get("host", app_host)
        new_port = int(data.get("port", app_port))
        new_size = max(100, int(data.get("max_msg_size", max_msg_size)))
        new_count = max(1, int(data.get("max_msg_count", max_msg_count)))
        new_upload = max(1024, int(data.get("max_upload_size", max_upload_size)))
        new_quota = max(new_upload, int(data.get("user_quota_bytes", user_quota_bytes)))
        cfg = {}
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f: cfg = json.load(f)
            except Exception: cfg = {}
        cfg.update({"host": new_host, "port": new_port,
                    "max_msg_size": new_size, "max_msg_count": new_count,
                    "max_upload_size": new_upload, "user_quota_bytes": new_quota})
        atomic_write_text(CONFIG_FILE, json.dumps(cfg, ensure_ascii=False, indent=2))
        max_msg_size = new_size; max_msg_count = new_count
        max_upload_size = new_upload; user_quota_bytes = new_quota
        trim_messages(); save_data()
        return web.json_response({
            "ok": True,
            "msg": "保存成功。监听地址/端口需要重启服务端才生效；其他配置已热更新。",
            "restart_required": (new_host != app_host or new_port != app_port)
        })
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)



def user_uploads_bytes(username):
    total = 0
    if not os.path.isdir(UPLOAD_DIR): return 0
    for fn in os.listdir(UPLOAD_DIR):
        if not fn.endswith(".meta"): continue
        try:
            with open(os.path.join(UPLOAD_DIR, fn), "r", encoding="utf-8") as f: meta = json.load(f)
            if meta.get("owner") == username: total += int(meta.get("size", 0))
        except Exception: pass
    return total


async def api_upload(request):
    token = request.headers.get("X-Auth-Token") or request.query.get("token")
    if not token:
        return web.json_response({"ok": False, "error": "未登录"}, status=401)
    with data_lock:
        sess = admin_sessions.get(token)
        if not sess or sess.get("type") != "user" or sess.get("expiry", 0) < time.time():
            return web.json_response({"ok": False, "error": "会话无效"}, status=401)
        username = sess["user"]
    try:
        filename = None; content = None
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
        if len(content) > max_upload_size:
            return web.json_response({"ok": False,
                "error": f"文件过大（上限 {max_upload_size // 1024 // 1024} MB）"}, status=400)
        safe_name = os.path.basename(filename or "unnamed").replace("\x00", "")
        ext = os.path.splitext(safe_name)[1].lower()
        if ext and ext not in allowed_extensions:
            return web.json_response({"ok": False, "error": f"不支持的文件类型: {ext}"}, status=400)
        used = user_uploads_bytes(username)
        if used + len(content) > user_quota_bytes:
            return web.json_response({"ok": False, "error": "超出配额"}, status=400)
        file_id = uuid.uuid4().hex
        os.makedirs(UPLOAD_DIR, exist_ok=True)
        atomic_write_bytes(os.path.join(UPLOAD_DIR, file_id), content)
        meta = {"name": safe_name, "size": len(content), "owner": username, "ts": time.time()}
        atomic_write_text(os.path.join(UPLOAD_DIR, file_id + ".meta"),
                          json.dumps(meta, ensure_ascii=False))
        push_log(f"上传文件 {safe_name} ({len(content)} bytes) by {username}")
        return web.json_response({"ok": True, "file_id": file_id, "name": safe_name,
                                  "size": len(content), "url": f"/api/download/{file_id}"})
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)


async def api_download(request):
    file_id = request.match_info.get("file_id", "")
    if not file_id or not all(c in "0123456789abcdef" for c in file_id):
        return web.Response(status=400, text="Invalid file id")
    path = os.path.join(UPLOAD_DIR, file_id); meta_path = path + ".meta"
    if not os.path.exists(path) or not os.path.exists(meta_path):
        return web.Response(status=404, text="File not found")
    with open(meta_path, "r", encoding="utf-8") as f: meta = json.load(f)
    name = meta.get("name", "file")
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"}
    return web.FileResponse(path, headers=headers)


async def api_admin_login(request):
    ip = request.remote or "?"
    with data_lock:
        attempts = admin_login_attempts.setdefault(ip, deque(maxlen=20))
        recent = [t for t, ok in attempts if time.time() - t < 300 and not ok]
        if len(recent) >= 5:
            return web.json_response({"ok": False, "error": "尝试次数过多，请稍后"}, status=429)
    try:
        data = await request.json()
        u = str(data.get("username") or "").strip()
        p = str(data.get("password") or "")
        expected_user = "admin"
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    expected_user = json.load(f).get("admin_username", "admin")
            except Exception: pass
        if u == expected_user and verify_password(p, admin_password_hash):
            token = secrets.token_urlsafe(32)
            with data_lock:
                admin_sessions[token] = {"type": "admin", "user": u,
                                         "expiry": time.time() + admin_session_ttl}
                admin_login_attempts[ip].append((time.time(), True))
            audit(u, "admin_login", ip)
            return web.json_response({"ok": True, "token": token})
        with data_lock: admin_login_attempts[ip].append((time.time(), False))
        return web.json_response({"ok": False, "error": "用户名或密码错误"}, status=401)
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)


async def api_admin_password(request):
    try:
        data = await request.json()
        current = str(data.get("current_password") or "")
        new_password = str(data.get("new_password") or "")
        confirm = str(data.get("confirm_password") or "")
        if not current:
            return web.json_response({"ok": False, "error": "请输入当前密码"}, status=400)
        if not new_password:
            return web.json_response({"ok": False, "error": "请输入新密码"}, status=400)
        if new_password != confirm:
            return web.json_response({"ok": False, "error": "两次输入的新密码不一致"}, status=400)
        if len(new_password) < 8:
            return web.json_response({"ok": False, "error": "新密码至少需要 8 个字符"}, status=400)
        if not verify_password(current, admin_password_hash):
            return web.json_response({"ok": False, "error": "当前密码错误"}, status=401)
        cfg = {}
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f: cfg = json.load(f)
            except Exception: cfg = {}
        cfg["pending_admin_password"] = hash_password(new_password)
        atomic_write_text(CONFIG_FILE, json.dumps(cfg, ensure_ascii=False, indent=2))
        audit("admin", "admin_password_change_pending", "", "新密码将在下次启动生效")
        return web.json_response({"ok": True, "msg": "管理员密码已保存，下次启动服务端生效"})
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)


async def api_admin_logout(request):
    token = request.headers.get("X-Admin-Token")
    with data_lock: admin_sessions.pop(token, None)
    return web.json_response({"ok": True})


async def api_admin_audit(request):
    try: since = float(request.query.get("since", 0))
    except Exception: since = 0
    action_filter = request.query.get("action")
    with data_lock: lines = [r for r in audit_buffer if r["ts"] > since]
    if action_filter: lines = [r for r in lines if r["action"] == action_filter]
    return web.json_response({"lines": lines[-500:]})


async def api_admin_ban(request):
    try:
        data = await request.json()
        u = str(data.get("username") or "").strip()
        reason = str(data.get("reason") or "违反规定")[:200]
        duration = int(data.get("duration", 0))
        if not u: return web.json_response({"ok": False, "error": "空用户名"}, status=400)
        until = time.time() + duration if duration > 0 else 0
        with data_lock:
            banned_users[u] = {"reason": reason, "until": until, "by": "admin", "ts": time.time()}
            ws = clients.get(u)
        save_data()
        if ws:
            await send_line(ws, {"type": "sys", "text": f"你已被封禁: {reason}"})
            try: await ws.close()
            except Exception: pass
        audit("admin", "ban", u, reason)
        return web.json_response({"ok": True})
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)


async def api_admin_unban(request):
    try:
        data = await request.json()
        u = str(data.get("username") or "").strip()
        with data_lock: banned_users.pop(u, None)
        save_data(); audit("admin", "unban", u)
        return web.json_response({"ok": True})
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)


async def api_admin_kick(request):
    try:
        data = await request.json()
        u = str(data.get("username") or "").strip()
        with data_lock: ws = clients.get(u)
        if not ws: return web.json_response({"ok": False, "error": "用户不在线"}, status=400)
        await send_line(ws, {"type": "sys", "text": "你已被管理员踢下线"})
        try: await ws.close()
        except Exception: pass
        audit("admin", "kick", u)
        return web.json_response({"ok": True})
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)


async def api_admin_bans(request):
    with data_lock: bans = dict(banned_users)
    return web.json_response({"bans": bans})


async def api_admin_clean_messages(request):
    try:
        data = await request.json()
        before = float(data.get("before_ts") or 0)
        scope = data.get("scope")
        with data_lock:
            before_count = len(messages)
            messages[:] = [m for m in messages
                           if not ((before == 0 or m.get("ts", 0) < before) and
                                   (scope is None or m.get("scope") == scope))]
            removed = before_count - len(messages)
        save_data(); audit("admin", "clean_messages", "", f"removed={removed}")
        return web.json_response({"ok": True, "removed": removed})
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)


async def api_admin_online(request):
    return web.json_response({"online": online_users()})


async def api_admin_cert_fp(request):
    return web.json_response({"fp": cert_fingerprint(), "lan_ips": detect_lan_ips()})



def cleanup_uploads():
    if not os.path.isdir(UPLOAD_DIR): return
    now = time.time(); removed = 0
    for fn in os.listdir(UPLOAD_DIR):
        if fn.endswith(".meta"): continue
        path = os.path.join(UPLOAD_DIR, fn); meta_path = path + ".meta"
        if not os.path.exists(meta_path):
            try: os.remove(path); removed += 1
            except Exception: pass
            continue
        try:
            with open(meta_path, "r", encoding="utf-8") as f: meta = json.load(f)
            ts = meta.get("ts", 0)
            if upload_ttl_seconds > 0 and ts and now - ts > upload_ttl_seconds:
                os.remove(path); os.remove(meta_path); removed += 1
        except Exception:
            try: os.remove(path); removed += 1
            except Exception: pass
    if removed: push_log(f"清理孤立/过期上传文件: {removed} 个")


def _cleanup_loop():
    while True:
        try: cleanup_uploads()
        except Exception: pass
        time.sleep(3600)


def main():
    global app_host, app_port, max_msg_size, max_msg_count, max_upload_size, user_quota_bytes
    load_data(); ensure_cert(); ensure_admin_config()

    config = {"host": "0.0.0.0", "port": 9999, "max_msg_size": 100000,
              "max_msg_count": 500, "max_upload_size": max_upload_size,
              "user_quota_bytes": user_quota_bytes}
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f: config.update(json.load(f))
        except Exception as e:
            logger.error(f"配置损坏，使用默认值: {e}")
    app_host = sys.argv[1] if len(sys.argv) > 1 else config.get("host", "0.0.0.0")
    app_port = int(sys.argv[2]) if len(sys.argv) > 2 else int(config.get("port", 9999))
    max_msg_size = max(100, int(config.get("max_msg_size", 100000)))
    max_msg_count = max(1, int(config.get("max_msg_count", 500)))
    max_upload_size = max(1024, int(config.get("max_upload_size", 50 * 1024 * 1024)))
    user_quota_bytes = max(max_upload_size, int(config.get("user_quota_bytes", 200 * 1024 * 1024)))

    threading.Thread(target=_cleanup_loop, daemon=True).start()

    app = web.Application(client_max_size=max_upload_size + 1024 * 1024)
    app.router.add_get("/ws", handle_ws)
    app.router.add_get("/api/status", api_status)
    app.router.add_get("/api/logs", api_logs)
    app.router.add_post("/api/broadcast", require_admin(api_broadcast))
    app.router.add_get("/api/config", require_admin(api_get_config))
    app.router.add_post("/api/config", require_admin(api_set_config))
    app.router.add_post("/api/upload", api_upload)
    app.router.add_get("/api/download/{file_id}", api_download)
    app.router.add_get("/api/cert_fp", api_admin_cert_fp)
    app.router.add_post("/api/admin/login", api_admin_login)
    app.router.add_post("/api/admin/logout", require_admin(api_admin_logout))
    app.router.add_post("/api/admin/password", require_admin(api_admin_password))
    app.router.add_get("/api/admin/audit", require_admin(api_admin_audit))
    app.router.add_get("/api/admin/bans", require_admin(api_admin_bans))
    app.router.add_get("/api/admin/online", require_admin(api_admin_online))
    app.router.add_post("/api/admin/ban", require_admin(api_admin_ban))
    app.router.add_post("/api/admin/unban", require_admin(api_admin_unban))
    app.router.add_post("/api/admin/kick", require_admin(api_admin_kick))
    app.router.add_post("/api/admin/clean_messages", require_admin(api_admin_clean_messages))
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
    proxy_app = web.Application(client_max_size=max_upload_size + 1024 * 1024)
    ALLOWED_METHODS = {"GET", "POST"}
    async def proxy_api(request):
        if request.method not in ALLOWED_METHODS:
            return web.Response(status=405, text="Method Not Allowed")
        forward_keys = {"content-type", "x-admin-token", "x-auth-token", "authorization"}
        headers = {k: v for k, v in request.headers.items() if k.lower() in forward_keys}
        url = f"https://127.0.0.1:{app_port}{request.path_qs}"
        body = await request.read()
        async with ClientSession() as session:
            async with session.request(request.method, url, data=body,
                                       headers=headers, ssl=no_verify_ssl) as resp:
                return web.Response(body=await resp.read(), status=resp.status,
                                    content_type=resp.content_type)
    async def proxy_index(request):
        return web.FileResponse(os.path.join(SERVER_WEB, "index.html"))
    proxy_app.router.add_route("*", "/api/{tail:.*}", proxy_api)
    proxy_app.router.add_get("/", proxy_index)
    proxy_app.router.add_get("/admin/", proxy_index)
    proxy_app.router.add_static("/", SERVER_WEB)

    proxy_ready = threading.Event(); proxy_holder = []
    def run_proxy():
        loop = asyncio.new_event_loop(); asyncio.set_event_loop(loop)
        try:
            runner = web.AppRunner(proxy_app)
            loop.run_until_complete(runner.setup())
            site = web.TCPSite(runner, "127.0.0.1", 0)
            loop.run_until_complete(site.start())
            port = site._server.sockets[0].getsockname()[1]
            proxy_holder.append(port); proxy_ready.set()
            loop.run_forever()
        except Exception as e:
            logger.error(f"代理线程异常: {e}"); proxy_ready.set()
    threading.Thread(target=run_proxy, daemon=True).start()
    proxy_ready.wait(timeout=5)
    if not proxy_holder: sys.exit("本地代理启动失败")
    proxy_port = proxy_holder[0]

    webview.create_window("聊天室服务端", f"http://127.0.0.1:{proxy_port}/",
                          width=960, height=640)
    webview.start()


if __name__ == "__main__":
    main()