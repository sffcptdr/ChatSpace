"use strict";

let ws = null;
let username = "";
let loggedIn = false;
let pingTimer = null;

let session = { type: "public" };
const buffers = {};
let friendsSet = new Set();
let groupsInfo = {};
let onlineSet = new Set();
const pendingFriends = new Set();
const pendingGroups = {};

const $ = (id) => document.getElementById(id);

/* ---------- 工具 ---------- */

function splitN(s, sep, n) {
    const out = [];
    let idx = 0;
    for (let i = 0; i < n - 1; i++) {
        const j = s.indexOf(sep, idx);
        if (j === -1) break;
        out.push(s.slice(idx, j));
        idx = j + 1;
    }
    out.push(s.slice(idx));
    return out;
}

function timeStr() {
    const d = new Date();
    const p = (n) => String(n).padStart(2, "0");
    return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

function sessionKey(s) {
    if (s.type === "public") return "public";
    if (s.type === "friend") return "friend:" + s.name;
    return "group:" + s.id;
}

function send(line) {
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(line);
}

/* ---------- 登录 ---------- */

const isFile = location.protocol === "file:";
$("host").value = isFile ? "127.0.0.1" : (location.hostname || "127.0.0.1");
$("port").value = isFile ? "9999" : (location.port || "9999");

$("login-form").addEventListener("submit", (e) => {
    e.preventDefault();
    $("login-error").textContent = "";
    const u = $("username").value.trim();
    const h = $("host").value.trim();
    const p = $("port").value.trim();
    if (!u || /[|,:]/.test(u)) {
        $("login-error").textContent = "用户名不能为空，且不能包含 | , :";
        return;
    }
    if (!/^\d+$/.test(p)) {
        $("login-error").textContent = "端口必须是数字";
        return;
    }
    connect(u, h, parseInt(p, 10));
});

function connect(u, h, p) {
    username = u;
    loggedIn = false;
    const proto = "ws"; // 客户端统一走本地明文 ws
    const url = `${proto}://${h}:${p}/ws`;
    try {
        ws = new WebSocket(url);
    } catch (err) {
        $("login-error").textContent = "连接失败: " + err.message;
        return;
    }
    ws.onopen = () => ws.send("JOIN|" + u);
    ws.onmessage = (ev) => onMessage(ev.data);
    ws.onerror = () => { if (!loggedIn) $("login-error").textContent = "无法连接服务器"; };
    ws.onclose = () => {
        stopPing();
        if (loggedIn) {
            appendToSession({ type: "public" }, "[系统] 连接已断开", "system");
        } else {
            $("login-error").textContent = "连接失败或被服务端关闭";
        }
    };
}

function onMessage(data) {
    const line = String(data).trim();
    if (!line || line === "PONG") return;

    if (!loggedIn) {
        if (line.startsWith("SYS|登录成功")) {
            loggedIn = true;
            $("login-view").classList.add("hidden");
            $("chat-view").classList.remove("hidden");
            $("me-label").textContent = "用户: " + username;
            setSession({ type: "public" });
            startPing();
            return;
        }
        const reason = line.startsWith("SYS|") ? line.slice(4) : (line || "未知错误");
        $("login-error").textContent = reason;
        try { ws.close(); } catch (e) { }
        return;
    }

    try {
        handleLine(line);
    } catch (e) {
        appendToSession({ type: "public" }, "[系统] 处理消息出错: " + e.message, "system");
    }
}

function startPing() {
    if (pingTimer) return;
    pingTimer = setInterval(() => {
        if (ws && ws.readyState === WebSocket.OPEN) ws.send("PING");
    }, 5000);
}
function stopPing() {
    if (pingTimer) { clearInterval(pingTimer); pingTimer = null; }
}

/* ---------- 会话与消息缓冲 ---------- */

function appendToSession(s, text, tag) {
    const key = sessionKey(s);
    const line = `[${timeStr()}] ${text}`;
    const buf = buffers[key] || (buffers[key] = []);
    buf.push({ line, tag });
    if (buf.length > 1000) buf.splice(0, 300);
    if (sessionKey(session) === key) appendMessage(line, tag);
}

function appendMessage(line, tag) {
    const box = $("messages");
    const div = document.createElement("div");
    div.className = "msg tag-" + tag;
    div.textContent = line;
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
}

function renderChat() {
    const box = $("messages");
    box.innerHTML = "";
    for (const { line, tag } of buffers[sessionKey(session)] || []) {
        appendMessage(line, tag);
    }
}

function setSession(s) {
    session = s;
    updateHeader();
    renderChat();
    renderTree();
}

function updateHeader() {
    const label = $("session-label");
    const invite = $("btn-invite");
    const leave = $("btn-leave");
    if (session.type === "public") {
        label.textContent = "会话: 公共大厅";
        invite.disabled = true; leave.disabled = true;
    } else if (session.type === "friend") {
        const online = onlineSet.has(session.name) ? "在线" : "离线";
        label.textContent = `会话: 与 ${session.name} 私聊 (${online})`;
        invite.disabled = true; leave.disabled = true;
    } else {
        const g = groupsInfo[session.id];
        const gname = g ? g.name : "#" + session.id;
        label.textContent = `会话: 群 ${gname} (ID=${session.id})`;
        invite.disabled = false; leave.disabled = false;
    }
}

/* ---------- 会话树 ---------- */

function renderTree() {
    const tree = $("tree");
    tree.innerHTML = "";
    const curKey = sessionKey(session);

    const header = (text) => {
        const d = document.createElement("div");
        d.className = "tree-header";
        d.textContent = text;
        return d;
    };
    const item = (text, key, onClick, extra) => {
        const d = document.createElement("div");
        d.className = "tree-item"
            + (key && key === curKey ? " active" : "")
            + (extra ? " " + extra : "");
        d.textContent = text;
        d.addEventListener("click", onClick);
        return d;
    };

    tree.appendChild(header("会话"));
    tree.appendChild(item("公共大厅", "public", () => setSession({ type: "public" })));

    const reqCount = pendingFriends.size + Object.keys(pendingGroups).length;
    tree.appendChild(header(`待处理请求 (${reqCount})`));
    for (const f of Array.from(pendingFriends).sort()) {
        tree.appendChild(item("[好友] " + f, "", () => handleFriendRequest(f), "req"));
    }
    for (const gid of Object.keys(pendingGroups)) {
        tree.appendChild(item("[群邀请] " + pendingGroups[gid].gname, "",
            () => handleGroupInvite(gid), "req"));
    }

    tree.appendChild(header(`好友 (${friendsSet.size})`));
    for (const f of Array.from(friendsSet).sort()) {
        const mark = onlineSet.has(f) ? "[在线]" : "[离线]";
        tree.appendChild(item(`${mark} ${f}`, "friend:" + f,
            () => setSession({ type: "friend", name: f })));
    }

    tree.appendChild(header(`群聊 (${Object.keys(groupsInfo).length})`));
    const gids = Object.keys(groupsInfo).sort((a, b) => parseInt(a) - parseInt(b));
    for (const gid of gids) {
        const g = groupsInfo[gid];
        tree.appendChild(item(`群: ${g.name} (${g.members.length})`, "group:" + gid,
            () => setSession({ type: "group", id: gid })));
    }
}

function handleFriendRequest(name) {
    const ans = confirm(`${name} 请求加你为好友，是否同意？`);
    send(ans ? "FACC|" + name : "FDEC|" + name);
    pendingFriends.delete(name);
    renderTree();
    setSession({ type: "public" });
}

function handleGroupInvite(gid) {
    const g = pendingGroups[gid] || { inviter: "", gname: "" };
    const ans = confirm(`${g.inviter} 邀请你加入群「${g.gname}」，是否同意？`);
    send(ans ? "GACC|" + gid : "GDEC|" + gid);
    delete pendingGroups[gid];
    renderTree();
    setSession({ type: "public" });
}

/* ---------- 发送消息 ---------- */

$("send-form").addEventListener("submit", (e) => {
    e.preventDefault();
    sendMessage();
});

function sendMessage() {
    const input = $("msg-input");
    const text = input.value.trim();
    if (!text) return;
    if (session.type === "public") {
        send("MSG|" + text);
    } else if (session.type === "friend") {
        const target = session.name;
        send(`PRIV|${target}|${text}`);
        appendToSession(session, `我 -> ${target}: ${text}`, "private_out");
    } else if (session.type === "group") {
        send(`GMSG|${session.id}|${text}`);
    }
    input.value = "";
}

/* ---------- 顶部按钮 ---------- */

$("btn-add-friend").addEventListener("click", () => {
    const name = prompt("输入对方用户名:");
    if (name && name.trim()) send("FREQ|" + name.trim());
});

$("btn-create-group").addEventListener("click", () => {
    const name = prompt("输入群名称:");
    if (name && name.trim()) send("GCREATE|" + name.trim());
});

$("btn-invite").addEventListener("click", () => {
    if (session.type !== "group") return;
    const name = prompt("输入要邀请的用户名:");
    if (name && name.trim()) send(`GINVITE|${session.id}|${name.trim()}`);
});

$("btn-leave").addEventListener("click", () => {
    if (session.type !== "group") return;
    const g = groupsInfo[session.id] || {};
    const gname = g.name || session.id;
    if (confirm(`确定退出群「${gname}」？`)) {
        send("GLEAVE|" + session.id);
        setSession({ type: "public" });
    }
});

/* ---------- 协议处理 ---------- */

function handleLine(line) {
    if (line.startsWith("MSG|")) {
        const p = splitN(line, "|", 3);
        if (p.length === 3) {
            const sender = p[1], text = p[2];
            if (sender === username) appendToSession({ type: "public" }, `我: ${text}`, "self");
            else appendToSession({ type: "public" }, `${sender}: ${text}`, "public");
        }

    } else if (line.startsWith("PRIV|")) {
        const p = splitN(line, "|", 3);
        if (p.length === 3) {
            appendToSession({ type: "friend", name: p[1] },
                `[私聊] ${p[1]}: ${p[2]}`, "private_in");
        }

    } else if (line.startsWith("GMSG|")) {
        const p = splitN(line, "|", 4);
        if (p.length === 4) {
            const gid = p[1], sender = p[2], text = p[3];
            const gname = (groupsInfo[gid] && groupsInfo[gid].name) || gid;
            if (sender === username) {
                appendToSession({ type: "group", id: gid }, `[${gname}] 我: ${text}`, "group_self");
            } else {
                appendToSession({ type: "group", id: gid }, `[${gname}] ${sender}: ${text}`, "group");
            }
        }

    } else if (line.startsWith("SYS|")) {
        appendToSession({ type: "public" }, "[系统] " + line.slice(4), "system");

    } else if (line.startsWith("USERS|")) {
        const newOnline = new Set(line.slice(6).split(",").filter(Boolean));
        onlineSet = newOnline;
        renderTree();
        updateHeader();

    } else if (line.startsWith("FRIENDS|")) {
        friendsSet = new Set(line.slice(8).split(",").filter(Boolean));
        renderTree();

    } else if (line.startsWith("GROUPS|")) {
        const raw = line.slice(7);
        const newGroups = {};
        if (raw) {
            for (const part of raw.split("|")) {
                const pieces = splitN(part, ":", 4);
                if (pieces.length >= 4) {
                    newGroups[pieces[0]] = {
                        name: pieces[1],
                        owner: pieces[2],
                        members: pieces[3].split(",").filter(Boolean),
                    };
                }
            }
        }
        groupsInfo = newGroups;
        if (session.type === "group" && !groupsInfo[session.id]) {
            setSession({ type: "public" });
        } else {
            renderTree();
            updateHeader();
        }

    } else if (line.startsWith("FREQ_IN|")) {
        pendingFriends.add(line.slice(8));
        renderTree();

    } else if (line.startsWith("GINVITE_IN|")) {
        const p = splitN(line, "|", 4);
        if (p.length === 4) {
            pendingGroups[p[1]] = { inviter: p[2], gname: p[3] };
            renderTree();
        }
    }
}