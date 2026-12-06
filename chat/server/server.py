#!/usr/bin/env python3

import sys
import subprocess
import os


def check_dependencies():
    try:
        import tkinter
    except ImportError:
        if sys.platform.startswith("linux"):
            subprocess.check_call(
                ["sudo", "apt-get", "install", "-y", "python3-tk"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL)
            os.execv(sys.executable, [sys.executable] + sys.argv)
        else:
            sys.exit("tkinter is unavailable on this platform")

    try:
        import pip
    except ImportError:
        subprocess.check_call(
            [sys.executable, "-m", "ensurepip", "--default-pip"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)

    required_packages = []
    for pkg in required_packages:
        try:
            __import__(pkg)
        except ImportError:
            subprocess.check_call(
                [sys.executable, "-m", "pip", "install", pkg],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL)


check_dependencies()

import json
import logging
import socket
import threading
import time
import queue
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox

if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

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
gui_queue = queue.Queue()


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
                groups[gid] = {
                    "name": g["name"],
                    "owner": g["owner"],
                    "members": set(g["members"]),
                }
                for m in g["members"]:
                    user_groups.setdefault(m, set()).add(gid)
            group_counter = data.get("group_counter", 0)
        logger.info("已加载持久化数据")
    except Exception as e:
        logger.error(f"加载数据失败: {e}")


def send_line(sock, line):
    try:
        sock.sendall((line + "\n").encode("utf-8"))
        return True
    except Exception as e:
        logger.warning(f"sendall 失败: {e}")
        return False


def send_to(name, line):
    with data_lock:
        sock = clients.get(name)
        slock = client_locks.get(name)
    if not sock or not slock:
        return False
    with slock:
        return send_line(sock, line)


def online_users():
    with data_lock:
        return sorted(clients.keys())


def friends_of(username):
    with data_lock:
        return sorted(friends.get(username, set()))


def push_log(text):
    logger.info(text)
    gui_queue.put(("LOG", text))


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
                    f"{gid}:{g['name']}:{g['owner']}:{','.join(sorted(g['members']))}"
                )
        return "GROUPS|" + "|".join(parts)


def handle_client(conn, addr):
    global group_counter
    username = None
    buf = b""
    conn_lock = threading.Lock()

    def reply(line):
        with conn_lock:
            send_line(conn, line)

    try:
        while True:
            data = conn.recv(4096)
            if not data:
                break
            buf += data
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                msg = raw.decode("utf-8", errors="ignore").strip()
                if not msg:
                    continue

                if username is None:
                    if msg.startswith("JOIN|"):
                        name = msg[5:].strip()
                        if not name or any(c in name for c in "|,:"):
                            reply("SYS|用户名非法（不能包含 | , :）")
                            continue
                        with data_lock:
                            if name in clients:
                                reply("SYS|用户名已被占用")
                                continue
                            clients[name] = conn
                            client_locks[name] = conn_lock
                            username = name
                            friends.setdefault(name, set())
                            user_groups.setdefault(name, set())
                        push_log(f"用户登录 {username} from {addr}")
                        reply(f"SYS|登录成功，欢迎 {username}！")
                        reply(build_users_line())
                        reply(build_friends_line(username))
                        reply(build_groups_line(username))
                        online_line = build_users_line()
                        for u in online_users():
                            send_to(u, online_line)
                        for f in friends_of(username):
                            send_to(f, f"SYS|好友 {username} 上线了")
                    continue

                if msg == "PING":
                    reply("PONG")
                    continue

                if msg.startswith("FREQ|"):
                    target = msg[5:].strip()
                    if not target or target == username:
                        reply("SYS|无效的好友请求")
                        continue
                    with data_lock:
                        if target in friends.get(username, set()):
                            reply(f"SYS|{target} 已经是你的好友")
                            continue
                        if target not in clients:
                            reply(f"SYS|用户 {target} 不在线")
                            continue
                        pending_requests.setdefault(target, set()).add(username)
                    reply(f"SYS|已向 {target} 发送好友申请")
                    send_to(target, f"FREQ_IN|{username}")
                    push_log(f"好友申请 {username} -> {target}")
                    continue

                if msg.startswith("FACC|"):
                    requester = msg[5:].strip()
                    with data_lock:
                        if requester not in pending_requests.get(username, set()):
                            reply("SYS|没有该好友申请")
                            continue
                        pending_requests[username].discard(requester)
                        friends.setdefault(username, set()).add(requester)
                        friends.setdefault(requester, set()).add(username)
                    save_data()
                    reply(f"SYS|已同意 {requester} 的好友申请")
                    send_to(requester, f"SYS|{username} 同意了你的好友申请")
                    send_to(requester, build_friends_line(requester))
                    reply(build_friends_line(username))
                    push_log(f"成为好友 {username} <-> {requester}")
                    continue

                if msg.startswith("FDEC|"):
                    requester = msg[5:].strip()
                    with data_lock:
                        pending_requests.get(username, set()).discard(requester)
                    reply(f"SYS|已拒绝 {requester} 的好友申请")
                    send_to(requester, f"SYS|{username} 拒绝了你的好友申请")
                    continue

                if msg.startswith("PRIV|"):
                    parts = msg.split("|", 2)
                    if len(parts) != 3:
                        continue
                    target, text = parts[1].strip(), parts[2]
                    if not text:
                        continue
                    with data_lock:
                        is_friend = target in friends.get(username, set())
                    if not is_friend:
                        reply(f"SYS|{target} 不是你的好友，请先添加好友")
                        continue
                    if not send_to(target, f"PRIV|{username}|{text}"):
                        reply(f"SYS|发送失败，{target} 不在线")
                    continue

                if msg.startswith("GCREATE|"):
                    gname = msg[8:].strip()
                    if not gname or any(c in gname for c in "|,:"):
                        reply("SYS|群名称非法（不能包含 | , :）")
                        continue
                    with data_lock:
                        group_counter += 1
                        gid = str(group_counter)
                        groups[gid] = {"name": gname, "owner": username,
                                       "members": {username}}
                        user_groups.setdefault(username, set()).add(gid)
                    save_data()
                    reply(f"SYS|群「{gname}」创建成功 (ID={gid})")
                    reply(build_groups_line(username))
                    push_log(f"{username} 创建群 {gname}({gid})")
                    continue

                if msg.startswith("GINVITE|"):
                    parts = msg.split("|", 2)
                    if len(parts) != 3:
                        continue
                    gid, target = parts[1].strip(), parts[2].strip()
                    with data_lock:
                        g = groups.get(gid)
                        if not g or username not in g["members"]:
                            reply("SYS|你不能邀请，或群不存在")
                            continue
                        if target not in clients:
                            reply(f"SYS|用户 {target} 不在线")
                            continue
                        if target in g["members"]:
                            reply(f"SYS|{target} 已在群中")
                            continue
                        gname = g["name"]
                        pending_group_invites.setdefault(target, {})[gid] = username
                    reply(f"SYS|已向 {target} 发送加入群「{gname}」的邀请，等待对方确认")
                    send_to(target, f"GINVITE_IN|{gid}|{username}|{gname}")
                    push_log(f"{username} 邀请 {target} 加入群 {gid}（待确认）")
                    continue

                if msg.startswith("GACC|"):
                    gid = msg[5:].strip()
                    with data_lock:
                        inviter = pending_group_invites.get(username, {}).pop(gid, None)
                        if inviter is None:
                            reply("SYS|没有该入群邀请")
                            continue
                        g = groups.get(gid)
                        if not g:
                            reply("SYS|该群已不存在")
                            continue
                        gname = g["name"]
                        if username in g["members"]:
                            reply(f"SYS|你已在群「{gname}」中")
                            continue
                        g["members"].add(username)
                        user_groups.setdefault(username, set()).add(gid)
                        members_snapshot = list(g["members"])
                        if not pending_group_invites.get(username):
                            pending_group_invites.pop(username, None)
                    save_data()
                    reply(f"SYS|你已加入群「{gname}」")
                    reply(build_groups_line(username))
                    send_to(inviter, f"SYS|{username} 同意加入群「{gname}」")
                    send_to(inviter, build_groups_line(inviter))
                    for m in members_snapshot:
                        if m != username:
                            send_to(m, f"SYS|{username} 加入了群「{gname}」")
                            send_to(m, build_groups_line(m))
                    push_log(f"{username} 同意加入群 {gid}")
                    continue

                if msg.startswith("GDEC|"):
                    gid = msg[5:].strip()
                    with data_lock:
                        inviter = pending_group_invites.get(username, {}).pop(gid, None)
                        if inviter is None:
                            continue
                        gname = groups.get(gid, {}).get("name", f"#{gid}")
                        if not pending_group_invites.get(username):
                            pending_group_invites.pop(username, None)
                    reply(f"SYS|你已拒绝加入群「{gname}」")
                    send_to(inviter, f"SYS|{username} 拒绝加入群「{gname}」")
                    push_log(f"{username} 拒绝加入群 {gid}")
                    continue

                if msg.startswith("GLEAVE|"):
                    gid = msg[7:].strip()
                    with data_lock:
                        g = groups.get(gid)
                        if not g or username not in g["members"]:
                            reply("SYS|你不在该群中")
                            continue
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
                    save_data()
                    if dissolved:
                        reply(f"SYS|群「{gname}」已解散")
                    else:
                        reply(f"SYS|已退出群「{gname}」")
                    reply(build_groups_line(username))
                    for m in remaining:
                        send_to(m, f"SYS|{username} 退出了群「{gname}」")
                        send_to(m, build_groups_line(m))
                    push_log(f"{username} 退出群 {gid}")
                    continue

                if msg.startswith("GMSG|"):
                    parts = msg.split("|", 2)
                    if len(parts) != 3:
                        continue
                    gid, text = parts[1].strip(), parts[2]
                    if not text:
                        continue
                    with data_lock:
                        g = groups.get(gid)
                        if not g or username not in g["members"]:
                            reply("SYS|你不在该群中")
                            continue
                        members = list(g["members"])
                    for m in members:
                        send_to(m, f"GMSG|{gid}|{username}|{text}")
                    push_log(f"群消息 {username}: {text}")
                    continue

                if msg.startswith("MSG|"):
                    text = msg[4:]
                    if text:
                        for u in online_users():
                            send_to(u, f"MSG|{username}|{text}")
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
                send_to(u, online_line)
            for f in friends_of(username):
                send_to(f, f"SYS|好友 {username} 下线了")
        try:
            conn.close()
        except Exception:
            pass


class ServerGUI:
    def __init__(self):
        self._last_users = []
        self.srv_socket = None

        self.root = tk.Tk()
        self.root.title("聊天室服务端")
        self.root.geometry("900x600")

        top = tk.Frame(self.root)
        top.pack(fill=tk.X, padx=8, pady=6)
        tk.Label(top, text="监听地址:").pack(side=tk.LEFT)
        self.host_entry = tk.Entry(top, width=14)
        self.host_entry.insert(0, "127.0.0.1")
        self.host_entry.pack(side=tk.LEFT, padx=(2, 8))
        tk.Label(top, text="端口:").pack(side=tk.LEFT)
        self.port_entry = tk.Entry(top, width=8)
        self.port_entry.insert(0, "9999")
        self.port_entry.pack(side=tk.LEFT, padx=(2, 8))
        self.start_btn = ttk.Button(top, text="启动服务", command=self.start_server)
        self.start_btn.pack(side=tk.LEFT, padx=4)
        self.status_label = tk.Label(top, text="状态: 未启动", fg="#aa0000")
        self.status_label.pack(side=tk.LEFT, padx=12)

        paned = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 6))

        left = tk.Frame(paned, width=200)
        paned.add(left, weight=0)
        tk.Label(left, text="在线用户", font=("", 10, "bold")).pack(anchor="w")
        self.user_list = tk.Listbox(left)
        self.user_list.pack(fill=tk.BOTH, expand=True)

        right = tk.Frame(paned)
        paned.add(right, weight=1)
        tk.Label(right, text="服务端日志", font=("", 10, "bold")).pack(anchor="w")
        self.log_area = scrolledtext.ScrolledText(
            right, state=tk.DISABLED, wrap=tk.WORD, font=("Consolas", 9))
        self.log_area.pack(fill=tk.BOTH, expand=True)

        bottom = tk.Frame(self.root)
        bottom.pack(fill=tk.X, padx=8, pady=(0, 8))
        tk.Label(bottom, text="系统广播:").pack(side=tk.LEFT)
        self.bcast_entry = tk.Entry(bottom, font=("", 11))
        self.bcast_entry.pack(side=tk.LEFT, fill=tk.X, expand=True,
                              padx=(6, 6), ipady=3)
        self.bcast_entry.bind("<Return>", lambda e: self.send_broadcast())
        ttk.Button(bottom, text="发送", command=self.send_broadcast).pack(side=tk.RIGHT)

        self.root.after(150, self.poll)

    def log(self, text):
        self.log_area.config(state=tk.NORMAL)
        self.log_area.insert(tk.END, f"[{time.strftime('%H:%M:%S')}] {text}\n")
        self.log_area.see(tk.END)
        self.log_area.config(state=tk.DISABLED)

    def start_server(self):
        host = self.host_entry.get().strip() or "127.0.0.1"
        try:
            port = int(self.port_entry.get().strip())
        except ValueError:
            messagebox.showerror("错误", "端口必须是数字")
            return
        self.host_entry.config(state=tk.DISABLED)
        self.port_entry.config(state=tk.DISABLED)
        self.start_btn.config(state=tk.DISABLED)
        threading.Thread(target=self._server_main,
                         args=(host, port), daemon=True).start()

    def _server_main(self, host, port):
        try:
            self.srv_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.srv_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.srv_socket.bind((host, port))
            self.srv_socket.listen(50)
            gui_queue.put(("LOG", f"服务端已启动，监听 {host}:{port}"))
            gui_queue.put(("STATUS", ("运行中", "#00aa00")))
            while True:
                conn, addr = self.srv_socket.accept()
                gui_queue.put(("LOG", f"[新连接] {addr}"))
                threading.Thread(target=handle_client,
                                 args=(conn, addr), daemon=True).start()
        except Exception as e:
            gui_queue.put(("LOG", f"服务端异常: {e}"))
            gui_queue.put(("STATUS", ("已停止", "#aa0000")))

    def send_broadcast(self):
        text = self.bcast_entry.get().strip()
        if not text:
            return
        for u in online_users():
            send_to(u, f"SYS|[服务端广播] {text}")
        self.log(f"广播: {text}")
        self.bcast_entry.delete(0, tk.END)

    def poll(self):
        try:
            while True:
                kind, data = gui_queue.get_nowait()
                if kind == "LOG":
                    self.log(data)
                elif kind == "STATUS":
                    text, color = data
                    self.status_label.config(text=f"状态: {text}", fg=color)
        except queue.Empty:
            pass

        users = online_users()
        if users != self._last_users:
            self._last_users = users
            self.user_list.delete(0, tk.END)
            for u in users:
                self.user_list.insert(tk.END, u)

        self.root.after(150, self.poll)

    def run(self):
        self.root.mainloop()


def main():
    load_data()
    ServerGUI().run()


if __name__ == "__main__":
    main()