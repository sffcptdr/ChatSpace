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

import socket
import threading
import time
import queue
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext, simpledialog

if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

sock = None
PREBUF = b""
recv_queue = queue.Queue()
send_lock = threading.Lock()


def send_raw(line):
    if not sock:
        return False
    try:
        with send_lock:
            sock.sendall((line + "\n").encode("utf-8"))
        return True
    except Exception:
        return False


class LoginWindow:
    def __init__(self):
        self.result = None
        self.root = tk.Tk()
        self.root.title("登录 - 聊天室")
        self.root.geometry("340x280")
        self.root.resizable(False, False)

        frm = tk.Frame(self.root, padx=24, pady=20)
        frm.pack(fill=tk.BOTH, expand=True)
        tk.Label(frm, text="用户名:").grid(row=0, column=0, sticky="w", pady=6)
        self.username_entry = tk.Entry(frm, width=22)
        self.username_entry.grid(row=0, column=1, pady=6)
        self.username_entry.focus()
        tk.Label(frm, text="服务器:").grid(row=1, column=0, sticky="w", pady=6)
        self.host_entry = tk.Entry(frm, width=22)
        self.host_entry.insert(0, "127.0.0.1")
        self.host_entry.grid(row=1, column=1, pady=6)
        tk.Label(frm, text="端口:").grid(row=2, column=0, sticky="w", pady=6)
        self.port_entry = tk.Entry(frm, width=22)
        self.port_entry.insert(0, "9999")
        self.port_entry.grid(row=2, column=1, pady=6)
        tk.Button(frm, text="登  录", width=22,
                  command=self.login).grid(row=3, column=0, columnspan=2, pady=16)
        self.root.bind("<Return>", lambda e: self.login())
        self.root.mainloop()

    def login(self):
        username = self.username_entry.get().strip()
        host = self.host_entry.get().strip()
        try:
            port = int(self.port_entry.get().strip())
        except ValueError:
            messagebox.showerror("错误", "端口必须是数字")
            return
        if not username or any(c in username for c in "|,:"):
            messagebox.showerror("错误", "用户名不能为空，且不能包含 | , :")
            return

        global sock, PREBUF
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(5)
            sock.connect((host, port))
            sock.sendall((f"JOIN|{username}\n").encode("utf-8"))

            buf = b""
            while b"\n" not in buf:
                chunk = sock.recv(4096)
                if not chunk:
                    raise ConnectionError("服务端关闭了连接")
                buf += chunk
            first_raw, rest = buf.split(b"\n", 1)
            first = first_raw.decode("utf-8", errors="ignore").strip()
        except Exception as e:
            messagebox.showerror("连接失败", str(e))
            try:
                sock.close()
            except Exception:
                pass
            sock = None
            return

        if not first.startswith("SYS|登录成功"):
            reason = first[4:] if first.startswith("SYS|") else (first or "未知错误")
            messagebox.showerror("登录失败", reason)
            try:
                sock.close()
            except Exception:
                pass
            sock = None
            return

        sock.settimeout(None)
        PREBUF = rest
        self.result = (username, host, port)
        self.root.destroy()


class ChatWindow:
    def __init__(self, username, host, port):
        self.username = username
        self.host = host
        self.port = port
        self.session = ("public",)
        self.buffers = {}
        self.friends_set = set()
        self.groups_info = {}
        self.online_set = set()
        self._refreshing = False
        self.pending_friends = set()
        self.pending_groups = {}

        self.root = tk.Tk()
        self.root.title(f"聊天室 - {username} @ {host}:{port}")
        self.root.geometry("900x620")

        top = tk.Frame(self.root)
        top.pack(fill=tk.X, padx=8, pady=6)
        tk.Label(top, text=f"用户: {username}",
                 font=("TkDefaultFont", 10)).pack(side=tk.LEFT)
        ttk.Button(top, text="添加好友",
                   command=self.add_friend).pack(side=tk.RIGHT, padx=3)
        ttk.Button(top, text="创建群聊",
                   command=self.create_group).pack(side=tk.RIGHT, padx=3)
        self.invite_btn = ttk.Button(top, text="邀请入群",
                                     command=self.invite_to_group,
                                     state=tk.DISABLED)
        self.invite_btn.pack(side=tk.RIGHT, padx=3)
        self.leave_btn = ttk.Button(top, text="退出群聊",
                                    command=self.leave_group,
                                    state=tk.DISABLED)
        self.leave_btn.pack(side=tk.RIGHT, padx=3)

        paned = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 6))

        left = tk.Frame(paned, width=230)
        paned.add(left, weight=0)
        self.tree = ttk.Treeview(left, show="tree", selectmode="browse")
        self.tree.pack(fill=tk.BOTH, expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.on_tree_select)

        right = tk.Frame(paned)
        paned.add(right, weight=1)

        self.session_label = tk.Label(right, text="会话: 公共大厅",
                                      anchor="w", font=("TkDefaultFont", 10),
                                      fg="#003399")
        self.session_label.pack(fill=tk.X)

        self.chat_area = scrolledtext.ScrolledText(
            right, state=tk.DISABLED, wrap=tk.WORD,
            font=("TkDefaultFont", 10))
        self.chat_area.pack(fill=tk.BOTH, expand=True, pady=(2, 4))
        self.chat_area.tag_config("system", foreground="#888888")
        self.chat_area.tag_config("public", foreground="#000000")
        self.chat_area.tag_config("self", foreground="#007700")
        self.chat_area.tag_config("private_in", foreground="#cc0000")
        self.chat_area.tag_config("private_out", foreground="#0000cc")
        self.chat_area.tag_config("group", foreground="#663300")
        self.chat_area.tag_config("group_self", foreground="#006633")

        bottom = tk.Frame(right)
        bottom.pack(fill=tk.X)
        self.msg_entry = tk.Entry(bottom, font=("TkDefaultFont", 10))
        self.msg_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4)
        self.msg_entry.bind("<Return>", lambda e: self.send_message())
        ttk.Button(bottom, text="发送",
                   command=self.send_message).pack(side=tk.RIGHT, padx=(6, 0))

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.msg_entry.focus()

        threading.Thread(target=self.recv_loop, daemon=True).start()
        threading.Thread(target=self.ping_loop, daemon=True).start()

        self._refreshing = True
        try:
            self._build_tree()
        finally:
            self._refreshing = False
        self._set_session(("public",))

        self.root.after(80, self.process_queue)

    def _build_tree(self):
        expanded = {}
        for iid in ("public", "requests", "friends", "groups"):
            try:
                expanded[iid] = self.tree.item(iid, "open")
            except Exception:
                expanded[iid] = True
        self.tree.delete(*self.tree.get_children())
        self.tree.insert("", "end", iid="root", text="会话", open=True)
        self.tree.insert("root", "end", iid="public",
                         text="公共大厅", open=True)
        req_count = len(self.pending_friends) + len(self.pending_groups)
        self.tree.insert("root", "end", iid="requests",
                         text=f"待处理请求 ({req_count})",
                         open=expanded.get("requests", True))
        for req_f in sorted(self.pending_friends):
            self.tree.insert("requests", "end", iid=f"req_f:{req_f}",
                             text=f"[好友] {req_f}")
        for gid, (_, gname) in self.pending_groups.items():
            self.tree.insert(
                "requests", "end", iid=f"req_g:{gid}",
                text=f"[群邀请] {gname}")
        self.tree.insert("root", "end", iid="friends",
                         text=f"好友 ({len(self.friends_set)})",
                         open=expanded.get("friends", True))
        self.tree.insert("root", "end", iid="groups",
                         text=f"群聊 ({len(self.groups_info)})",
                         open=expanded.get("groups", True))
        for f in sorted(self.friends_set):
            mark = "[在线]" if f in self.online_set else "[离线]"
            self.tree.insert("friends", "end",
                             iid=f"friend:{f}", text=f"{mark} {f}")
        for gid in sorted(self.groups_info.keys(), key=lambda x: int(x)):
            info = self.groups_info[gid]
            self.tree.insert("groups", "end", iid=f"group:{gid}",
                             text=f"群: {info['name']} ({len(info['members'])})")
        iid = self._session_to_iid(self.session)
        if iid and self.tree.exists(iid):
            self.tree.selection_set(iid)
            self.tree.see(iid)

    def _session_to_iid(self, session):
        if session[0] == "public":
            return "public"
        if session[0] == "friend":
            iid = f"friend:{session[1]}"
            return iid if self.tree.exists(iid) else None
        if session[0] == "group":
            iid = f"group:{session[1]}"
            return iid if self.tree.exists(iid) else None
        return None

    def _refresh_tree(self):
        self._refreshing = True
        try:
            self._build_tree()
        finally:
            self._refreshing = False

    def on_tree_select(self, _e):
        if self._refreshing:
            return
        sel = self.tree.selection()
        if not sel:
            return
        iid = sel[0]
        if iid == "public":
            self._set_session(("public",))
        elif iid.startswith("friend:"):
            self._set_session(("friend", iid[len("friend:"):]))
        elif iid.startswith("group:"):
            self._set_session(("group", iid[len("group:"):]))
        elif iid.startswith("req_f:"):
            req_name = iid[len("req_f:"):]
            ans = messagebox.askyesno(
                "好友申请",
                f"{req_name} 请求加你为好友，是否同意？",
                parent=self.root)
            send_raw(f"FACC|{req_name}" if ans else f"FDEC|{req_name}")
            self.pending_friends.discard(req_name)
            self._refresh_tree()
            self._set_session(("public",))
        elif iid.startswith("req_g:"):
            gid = iid[len("req_g:"):]
            inviter, gname = self.pending_groups.get(gid, ("", ""))
            ans = messagebox.askyesno(
                "入群邀请",
                f"{inviter} 邀请你加入群「{gname}」，是否同意？",
                parent=self.root)
            send_raw(f"GACC|{gid}" if ans else f"GDEC|{gid}")
            self.pending_groups.pop(gid, None)
            self._refresh_tree()
            self._set_session(("public",))

    def _update_header(self):
        s = self.session
        if s[0] == "public":
            title = "会话: 公共大厅"
            self.invite_btn.config(state=tk.DISABLED)
            self.leave_btn.config(state=tk.DISABLED)
        elif s[0] == "friend":
            online = "在线" if s[1] in self.online_set else "离线"
            title = f"会话: 与 {s[1]} 私聊 ({online})"
            self.invite_btn.config(state=tk.DISABLED)
            self.leave_btn.config(state=tk.DISABLED)
        else:
            gid = s[1]
            info = self.groups_info.get(gid)
            gname = info["name"] if info else f"#{gid}"
            title = f"会话: 群 {gname} (ID={gid})"
            self.invite_btn.config(state=tk.NORMAL)
            self.leave_btn.config(state=tk.NORMAL)
        self.session_label.config(text=title)

    def _set_session(self, session=None, rerender=True):
        if session is not None:
            self.session = session
        self._update_header()
        if rerender:
            self._render_chat()

    def _append_to_session(self, session, text, tag):
        line = f"[{time.strftime('%H:%M:%S')}] {text}"
        buf = self.buffers.setdefault(session, [])
        buf.append((line, tag))
        if len(buf) > 1000:
            del buf[:300]
        if self.session == session:
            self.chat_area.config(state=tk.NORMAL)
            self.chat_area.insert(tk.END, line + "\n", tag)
            self.chat_area.see(tk.END)
            self.chat_area.config(state=tk.DISABLED)

    def _render_chat(self):
        self.chat_area.config(state=tk.NORMAL)
        self.chat_area.delete("1.0", tk.END)
        for line, tag in self.buffers.get(self.session, []):
            self.chat_area.insert(tk.END, line + "\n", tag)
        self.chat_area.see(tk.END)
        self.chat_area.config(state=tk.DISABLED)

    def send_message(self):
        text = self.msg_entry.get().strip()
        if not text:
            return
        if self.session[0] == "public":
            send_raw(f"MSG|{text}")
        elif self.session[0] == "friend":
            target = self.session[1]
            send_raw(f"PRIV|{target}|{text}")
            self._append_to_session(self.session,
                                    f"我 -> {target}: {text}", "private_out")
        elif self.session[0] == "group":
            gid = self.session[1]
            send_raw(f"GMSG|{gid}|{text}")
        self.msg_entry.delete(0, tk.END)

    def add_friend(self):
        name = simpledialog.askstring("添加好友", "输入对方用户名:",
                                      parent=self.root)
        if name:
            send_raw(f"FREQ|{name.strip()}")

    def create_group(self):
        name = simpledialog.askstring("创建群聊", "输入群名称:",
                                      parent=self.root)
        if name:
            send_raw(f"GCREATE|{name.strip()}")

    def invite_to_group(self):
        if self.session[0] != "group":
            return
        gid = self.session[1]
        name = simpledialog.askstring("邀请入群", "输入要邀请的用户名:",
                                      parent=self.root)
        if name:
            send_raw(f"GINVITE|{gid}|{name.strip()}")

    def leave_group(self):
        if self.session[0] != "group":
            return
        gid = self.session[1]
        info = self.groups_info.get(gid, {})
        gname = info.get("name", gid)
        if messagebox.askyesno("确认", f"确定退出群「{gname}」？",
                               parent=self.root):
            send_raw(f"GLEAVE|{gid}")
            self._set_session(("public",))

    def ping_loop(self):
        while True:
            time.sleep(5)
            send_raw("PING")

    def recv_loop(self):
        global sock
        buf = PREBUF

        while b"\n" in buf:
            raw, buf = buf.split(b"\n", 1)
            line = raw.decode("utf-8", errors="ignore").strip()
            if line and line != "PONG":
                recv_queue.put(("LINE", line))

        try:
            while True:
                data = sock.recv(4096)
                if not data:
                    recv_queue.put(("SYS", "服务端断开连接"))
                    break
                buf += data
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    line = raw.decode("utf-8", errors="ignore").strip()
                    if not line or line == "PONG":
                        continue
                    recv_queue.put(("LINE", line))
        except Exception as e:
            recv_queue.put(("SYS", f"网络异常: {e}"))

    def process_queue(self):
        try:
            while True:
                kind, line = recv_queue.get_nowait()
                if kind == "SYS":
                    self._append_to_session(("public",),
                                            f"[系统] {line}", "system")
                else:
                    try:
                        self.handle_line(line)
                    except Exception as e:
                        self._append_to_session(("public",),
                                                f"[系统] 处理消息出错: {e}",
                                                "system")
        except queue.Empty:
            pass
        self.root.after(80, self.process_queue)

    def handle_line(self, line):
        if line.startswith("MSG|"):
            p = line.split("|", 2)
            if len(p) == 3:
                sender, text = p[1], p[2]
                if sender == self.username:
                    self._append_to_session(("public",), f"我: {text}", "self")
                else:
                    self._append_to_session(("public",),
                                            f"{sender}: {text}", "public")

        elif line.startswith("PRIV|"):
            p = line.split("|", 2)
            if len(p) == 3:
                sender, text = p[1], p[2]
                self._append_to_session(("friend", sender),
                                        f"[私聊] {sender}: {text}",
                                        "private_in")

        elif line.startswith("GMSG|"):
            p = line.split("|", 3)
            if len(p) == 4:
                gid, sender, text = p[1], p[2], p[3]
                gname = self.groups_info.get(gid, {}).get("name", gid)
                if sender == self.username:
                    self._append_to_session(("group", gid),
                                            f"[{gname}] 我: {text}",
                                            "group_self")
                else:
                    self._append_to_session(("group", gid),
                                            f"[{gname}] {sender}: {text}",
                                            "group")

        elif line.startswith("SYS|"):
            self._append_to_session(("public",),
                                    f"[系统] {line[4:]}", "system")

        elif line.startswith("USERS|"):
            new_online = set(u for u in line[6:].split(",") if u)
            if new_online != self.online_set:
                self.online_set = new_online
                self._refresh_tree()
                self._update_header()

        elif line.startswith("FRIENDS|"):
            self.friends_set = set(u for u in line[8:].split(",") if u)
            self._refresh_tree()

        elif line.startswith("GROUPS|"):
            raw = line[7:]
            new_groups = {}
            if raw:
                for part in raw.split("|"):
                    pieces = part.split(":")
                    if len(pieces) >= 4:
                        gid = pieces[0]
                        gname = pieces[1]
                        owner = pieces[2]
                        members = [m for m in pieces[3].split(",") if m]
                        new_groups[gid] = {"name": gname, "owner": owner,
                                           "members": members}
            self.groups_info = new_groups
            if (self.session[0] == "group"
                    and self.session[1] not in self.groups_info):
                self.session = ("public",)
                self._refresh_tree()
                self._update_header()
                self._render_chat()
            else:
                self._refresh_tree()
                self._update_header()

        elif line.startswith("FREQ_IN|"):
            requester = line[len("FREQ_IN|"):]
            self.pending_friends.add(requester)
            self.root.after(0, self._refresh_tree)

        elif line.startswith("GINVITE_IN|"):
            p = line.split("|", 3)
            if len(p) == 4:
                gid, inviter, gname = p[1], p[2], p[3]
                self.pending_groups[gid] = (inviter, gname)
                self.root.after(0, self._refresh_tree)

    def on_close(self):
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    login = LoginWindow()
    if login.result:
        ChatWindow(*login.result).run()
    else:
        sys.exit(0)


if __name__ == "__main__":
    main()