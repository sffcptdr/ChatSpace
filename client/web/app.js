"use strict";

let ws = null, username = "", loggedIn = false, pingTimer = null, reconnectTimer = null;
let reconnectAttempts = 0;
let lastPwd = "";
let serverHost = "127.0.0.1", serverPort = "9999";
let authToken = "";
let session = { type: "public" };
const buffers = {};
let friendsSet = new Set(), groupsInfo = {}, onlineSet = new Set();
const pendingFriends = new Set(), pendingGroups = {};
let profile = { display_name: "", avatar: "" };
let cursors = {};
const unread = {};
const msgById = {};

const $ = (id) => document.getElementById(id);

function el(tag, opts = {}) {
    const e = document.createElement(tag);
    if (opts.cls) e.className = opts.cls;
    if (opts.text) e.textContent = opts.text;
    if (opts.title) e.title = opts.title;
    if (opts.onclick) e.addEventListener("click", opts.onclick);
    return e;
}

let dialogResolve = null;
function initDialog() {
    $("dialog-btn-ok").onclick = () => {
        $("custom-dialog").classList.add("hidden");
        if (dialogResolve) {
            const value = $("dialog-input").classList.contains("hidden") ? true : $("dialog-input").value;
            dialogResolve(value); dialogResolve = null;
        }
    };
    $("dialog-btn-cancel").onclick = () => {
        $("custom-dialog").classList.add("hidden");
        if (dialogResolve) {
            const value = $("dialog-input").classList.contains("hidden") ? false : null;
            dialogResolve(value); dialogResolve = null;
        }
    };
}
initDialog();
function showAlert(message, title = "提示") {
    return new Promise((resolve) => {
        dialogResolve = resolve;
        $("dialog-title").textContent = title;
        $("dialog-message").textContent = message;
        $("dialog-input").classList.add("hidden");
        $("dialog-btn-cancel").style.display = "none";
        $("dialog-btn-ok").textContent = "确定";
        $("custom-dialog").classList.remove("hidden");
    });
}
function showConfirm(message, title = "确认") {
    return new Promise((resolve) => {
        dialogResolve = resolve;
        $("dialog-title").textContent = title;
        $("dialog-message").textContent = message;
        $("dialog-input").classList.add("hidden");
        $("dialog-btn-cancel").style.display = "inline-block";
        $("dialog-btn-ok").textContent = "确定";
        $("custom-dialog").classList.remove("hidden");
    });
}
function showPrompt(message, defaultValue = "", title = "输入") {
    return new Promise((resolve) => {
        dialogResolve = resolve;
        $("dialog-title").textContent = title;
        $("dialog-message").textContent = message;
        $("dialog-input").classList.remove("hidden");
        $("dialog-input").value = defaultValue;
        $("dialog-btn-cancel").style.display = "inline-block";
        $("dialog-btn-ok").textContent = "确定";
        $("custom-dialog").classList.remove("hidden");
        $("dialog-input").focus();
    });
}

function timeStr(ts) {
    const d = ts ? new Date(ts * 1000) : new Date();
    const p = (n) => String(n).padStart(2, "0");
    return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}
function sessionKey(s) {
    if (s.type === "public") return "public";
    if (s.type === "friend") return "friend:" + s.name;
    return "group:" + s.id;
}
function formatSize(bytes) {
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
    return (bytes / 1024 / 1024).toFixed(1) + " MB";
}
function isLocalProxy() {
    return location.protocol === "http:" &&
        (location.hostname === "127.0.0.1" || location.hostname === "localhost");
}
function wsUrl(h, p) {
    if (isLocalProxy()) {
        return `ws://${location.host}/ws?host=${encodeURIComponent(h)}&port=${encodeURIComponent(p)}`;
    }
    const proto = location.protocol === "https:" ? "wss" : "ws";
    return `${proto}://${h}:${p}/ws`;
}
function uploadUrl() {
    if (isLocalProxy())
        return `/api/upload?host=${encodeURIComponent(serverHost)}&port=${encodeURIComponent(serverPort)}`;
    return `https://${serverHost}:${serverPort}/api/upload`;
}
function downloadUrl(fileId) {
    if (isLocalProxy())
        return `/api/download/${fileId}?host=${encodeURIComponent(serverHost)}&port=${encodeURIComponent(serverPort)}`;
    return `https://${serverHost}:${serverPort}/api/download/${fileId}`;
}
function send(obj) {
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(obj));
}

function notify(title, body) {
    if (!("Notification" in window)) return;
    if (Notification.permission === "granted") {
        new Notification(title, { body });
    } else if (Notification.permission !== "denied") {
        Notification.requestPermission();
    }
}

function bumpUnread(key) {
    unread[key] = (unread[key] || 0) + 1;
    updateTitle();
    renderTree();
}
function clearUnread(key) {
    if (unread[key]) { unread[key] = 0; updateTitle(); renderTree(); }
}
function updateTitle() {
    const total = Object.values(unread).reduce((a, b) => a + b, 0);
    document.title = total > 0 ? `(${total}) 聊天室` : "聊天室";
}

$("login-form").addEventListener("submit", (e) => {
    e.preventDefault();
    $("login-error").textContent = "";
    const u = $("username").value.trim();
    const pwd = $("password").value;
    const h = $("host").value.trim();
    const p = $("port").value.trim();
    if (!u || /[|,:]/.test(u)) { $("login-error").textContent = "用户名非法"; return; }
    if (!pwd) { $("login-error").textContent = "密码不能为空"; return; }
    username = u; lastPwd = pwd;
    serverHost = h; serverPort = String(p);
    reconnectAttempts = 0;
    connect();
});

function connect() {
    if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
    const url = wsUrl(serverHost, serverPort);
    try { ws = new WebSocket(url); }
    catch (err) { $("login-error").textContent = "连接失败"; scheduleReconnect(); return; }

    ws.onopen = () => {
        reconnectAttempts = 0;
        send({ type: "join", username: username, password: lastPwd });
    };
    ws.onmessage = (ev) => onMessage(ev.data);
    ws.onclose = () => {
        stopPing();
        if (loggedIn) {
            appendToSession({ type: "public" }, "[系统] 连接已断开，重连中...", "system");
            scheduleReconnect();
        }
    };
    ws.onerror = () => { };
}
function scheduleReconnect() {
    if (reconnectTimer) return;
    const delay = Math.min(15000, 800 * Math.pow(2, Math.min(reconnectAttempts, 5)));
    reconnectAttempts++;
    reconnectTimer = setTimeout(() => { reconnectTimer = null; connect(); }, delay);
}

function onMessage(raw) {
    let msg; try { msg = JSON.parse(raw); } catch (e) { return; }
    if (!msg || typeof msg !== "object" || !msg.type) return;
    if (msg.type === "pong") return;

    if (!loggedIn) {
        if (msg.type === "sys" && String(msg.text || "").startsWith("登录成功")) {
            loggedIn = true;
            $("login-view").classList.add("hidden");
            $("chat-view").classList.remove("hidden");
            $("me-label").textContent = "用户: " + username;
            setSession({ type: "public" });
            startPing();
            if ("Notification" in window && Notification.permission === "default") {
                Notification.requestPermission();
            }
            return;
        }
        if (msg.type === "sys") {
            $("login-error").textContent = msg.text || "登录失败";
            try { ws.close(); } catch (e) { }
        }
        return;
    }
    try { handleMessage(msg); } catch (e) { console.error(e); }
}

function startPing() {
    if (!pingTimer) pingTimer = setInterval(() => send({ type: "ping" }), 5000);
}
function stopPing() {
    if (pingTimer) { clearInterval(pingTimer); pingTimer = null; }
}

function appendToSession(s, text, tag, file = null, ts = null, id = null, replyTo = null) {
    const key = sessionKey(s);
    const line = `[${timeStr(ts)}] ${text}`;
    const buf = buffers[key] || (buffers[key] = []);
    const item = { line, tag, file, id, replyTo, ts };
    buf.push(item);
    if (buf.length > 1000) buf.splice(0, 300);
    if (id) msgById[id] = item;
    if (sessionKey(session) === key) appendMessage(item);
    if (sessionKey(session) !== key && tag !== "self" && tag !== "group_self" &&
        tag !== "private_out" && tag !== "system") {
        bumpUnread(key);
        notify("聊天室", text.length > 60 ? text.slice(0, 60) + "..." : text);
    }
}

function appendMessage(item) {
    const box = $("messages");
    const div = el("div", { cls: "msg tag-" + item.tag });

    const text = item.line;
    const mentionRe = new RegExp(`@${username.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b`, "g");
    let lastIdx = 0, m;
    while ((m = mentionRe.exec(text)) !== null) {
        if (m.index > lastIdx) div.appendChild(document.createTextNode(text.slice(lastIdx, m.index)));
        div.appendChild(el("span", { cls: "mention", text: m[0] }));
        lastIdx = m.index + m[0].length;
    }
    if (lastIdx < text.length) div.appendChild(document.createTextNode(text.slice(lastIdx)));

    if (item.replyTo && msgById[item.replyTo]) {
        const q = el("div", { cls: "quote", text: "引用 " + msgById[item.replyTo].line });
        div.insertBefore(q, div.firstChild);
    }

    if (item.file) {
        const f = item.file;
        if (f.name && /\.(png|jpe?g|gif|webp|bmp)$/i.test(f.name)) {
            const img = el("img", { cls: "img-preview" });
            img.src = downloadUrl(f.id);
            img.onclick = () => window.open(downloadUrl(f.id), "_blank");
            img.onerror = () => { img.style.display = "none"; };
            div.appendChild(img);
        }
        const span = el("span", {
            cls: "file-attachment",
            text: `附件 ${f.name} (${formatSize(f.size || 0)})`
        });
        span.onclick = () => downloadFile(f.id, f.name);
        div.appendChild(span);
    }

    if (item.id && (item.tag === "self" || item.tag === "private_out" || item.tag === "group_self")) {
        const btn = el("button", {
            cls: "msg-action", text: "撤回",
            onclick: () => send({ type: "message_recall", id: item.id })
        });
        div.appendChild(btn);
    }
    if (item.id) {
        const rbtn = el("button", {
            cls: "msg-action", text: "引用",
            onclick: () => {
                $("reply-target-text").textContent = "回复: " + item.line;
                $("reply-target").dataset.id = item.id;
                $("reply-target").classList.remove("hidden");
            }
        });
        div.appendChild(rbtn);
    }

    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
}

async function downloadFile(fileId, filename) {
    try {
        const resp = await fetch(downloadUrl(fileId), {
            headers: authToken ? { "X-Auth-Token": authToken } : {}
        });
        if (!resp.ok) throw new Error("下载失败");
        const blob = await resp.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url; a.download = filename || "file";
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) { await showAlert("下载失败: " + e.message); }
}

function renderChat() {
    $("messages").innerHTML = "";
    for (const item of buffers[sessionKey(session)] || []) appendMessage(item);
}

function setSession(s) {
    session = s;
    clearUnread(sessionKey(s));
    const last = (buffers[sessionKey(s)] || []).slice(-1)[0];
    if (last && last.ts) send({ type: "read_receipt", session_key: sessionKey(s), ts: last.ts });
    updateHeader(); renderChat(); renderTree();
}

function updateHeader() {
    const label = $("session-label");
    const invite = $("btn-invite"), manage = $("btn-group-manage"), leave = $("btn-leave");
    const noticeBar = $("group-notice-bar"), noticeText = $("group-notice-text");
    const inputField = $("msg-input");
    const sendBtn = $("send-form").querySelector("button[type='submit']");

    if (session.type === "public") {
        label.textContent = "会话: 公共大厅";
        invite.disabled = manage.disabled = leave.disabled = true;
        noticeBar.classList.add("hidden");
        inputField.disabled = sendBtn.disabled = false;
        inputField.placeholder = "输入消息，回车发送";
    } else if (session.type === "friend") {
        label.textContent = `会话: 与 ${session.name} 私聊`;
        invite.disabled = manage.disabled = leave.disabled = true;
        noticeBar.classList.add("hidden");
        inputField.disabled = sendBtn.disabled = false;
        inputField.placeholder = "输入消息，回车发送";
    } else {
        const g = groupsInfo[session.id];
        if (!g) {
            label.textContent = `会话: 群 ${session.id}`;
            invite.disabled = manage.disabled = leave.disabled = true;
            noticeBar.classList.add("hidden");
            return;
        }
        const myInfo = g.members[username] || { role: "M", muted: false };
        const roleStr = myInfo.role === "O" ? "群主" : (myInfo.role === "A" ? "管理员" : "成员");
        label.textContent = `会话: 群 ${g.name} - ${roleStr}`;
        invite.disabled = !(myInfo.role === "O" ||
            (myInfo.role === "A" && g.add_perm !== "owner") || g.add_perm === "all");
        manage.disabled = false; leave.disabled = false;
        if (g.notice) { noticeText.textContent = g.notice; noticeBar.classList.remove("hidden"); }
        else noticeBar.classList.add("hidden");
        if (myInfo.muted && myInfo.role === "M") {
            inputField.disabled = sendBtn.disabled = true;
            inputField.placeholder = "你已被禁言";
        } else {
            inputField.disabled = sendBtn.disabled = false;
            inputField.placeholder = "输入消息，回车发送";
        }
    }
}

function renderTree() {
    const tree = $("tree"); tree.innerHTML = "";
    const curKey = sessionKey(session);
    const header = (text) => el("div", { cls: "tree-header", text });
    const item = (text, key, onClick, extra) => {
        const d = el("div", {
            cls: "tree-item" + (key === curKey ? " active" : "") + (extra ? " " + extra : ""),
            text
        });
        d.addEventListener("click", onClick);
        const u = unread[key];
        if (u) d.appendChild(el("span", { cls: "badge", text: String(u) }));
        return d;
    };

    tree.appendChild(header("会话"));
    tree.appendChild(item("公共大厅", "public", () => setSession({ type: "public" })));

    const reqCount = pendingFriends.size + Object.keys(pendingGroups).length;
    tree.appendChild(header(`待处理请求 (${reqCount})`));
    for (const f of Array.from(pendingFriends).sort())
        tree.appendChild(item("[好友] " + f, "", () => handleFriendRequest(f), "req"));
    for (const gid of Object.keys(pendingGroups))
        tree.appendChild(item("[群邀请] " + pendingGroups[gid].gname, "",
            () => handleGroupInvite(gid), "req"));

    tree.appendChild(header(`好友 (${friendsSet.size})`));
    for (const f of Array.from(friendsSet).sort()) {
        const mark = onlineSet.has(f) ? "[在线]" : "[离线]";
        tree.appendChild(item(`${mark} ${f}`, "friend:" + f,
            () => setSession({ type: "friend", name: f })));
    }

    tree.appendChild(header(`群聊 (${Object.keys(groupsInfo).length})`));
    for (const gid of Object.keys(groupsInfo).sort((a, b) => parseInt(a) - parseInt(b))) {
        const g = groupsInfo[gid];
        tree.appendChild(item(`群: ${g.name}`, "group:" + gid,
            () => setSession({ type: "group", id: gid })));
    }
}

async function handleFriendRequest(name) {
    const ans = await showConfirm(`${name} 请求加你为好友，是否同意？`);
    send(ans ? { type: "friend_accept", requester: name } : { type: "friend_decline", requester: name });
    pendingFriends.delete(name); renderTree(); setSession({ type: "public" });
}
async function handleGroupInvite(gid) {
    const g = pendingGroups[gid] || { inviter: "", gname: "" };
    const ans = await showConfirm(`${g.inviter} 邀请你加入群「${g.gname}」，是否同意？`);
    send(ans ? { type: "group_accept", gid } : { type: "group_decline", gid });
    delete pendingGroups[gid]; renderTree(); setSession({ type: "public" });
}

$("send-form").addEventListener("submit", (e) => { e.preventDefault(); sendMessage(); });
function sendMessage() {
    const input = $("msg-input");
    const text = input.value.trim();
    if (!text) return;
    const replyEl = $("reply-target");
    const replyTo = replyEl.classList.contains("hidden") ? null : replyEl.dataset.id;
    if (session.type === "public") send({ type: "public_message", text, reply_to: replyTo });
    else if (session.type === "friend") {
        send({ type: "private_message", target: session.name, text, reply_to: replyTo });
        appendToSession(session, `我 -> ${session.name}: ${text}`, "private_out", null, null, null, replyTo);
    } else if (session.type === "group") {
        send({ type: "group_message", gid: session.id, text, reply_to: replyTo });
    }
    input.value = "";
    replyEl.classList.add("hidden");
    delete replyEl.dataset.id;
}

$("reply-cancel").addEventListener("click", () => {
    $("reply-target").classList.add("hidden");
    delete $("reply-target").dataset.id;
});

$("btn-file").addEventListener("click", () => $("file-input").click());
$("file-input").addEventListener("change", () => {
    const input = $("file-input");
    const file = input.files && input.files[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file, file.name);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", uploadUrl());
    if (authToken) xhr.setRequestHeader("X-Auth-Token", authToken);
    xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) {
            const pct = Math.round(e.loaded / e.total * 100);
            $("upload-progress").textContent = `上传中 ${pct}%`;
            $("upload-progress").classList.remove("hidden");
        }
    };
    xhr.onload = () => {
        $("upload-progress").classList.add("hidden");
        if (xhr.status < 200 || xhr.status >= 300) {
            showAlert("上传失败: " + xhr.responseText.slice(0, 200)); return;
        }
        try {
            const data = JSON.parse(xhr.responseText);
            if (!data.ok) { showAlert(data.error || "上传失败"); return; }
            const fileObj = { id: data.file_id, name: data.name, size: data.size };
            if (session.type === "public")
                send({ type: "public_message", text: "", file_id: data.file_id });
            else if (session.type === "friend") {
                send({
                    type: "private_message", target: session.name, text: "",
                    file_id: data.file_id
                });
                appendToSession(session, `我 -> ${session.name}: `, "private_out", fileObj);
            } else if (session.type === "group")
                send({ type: "group_message", gid: session.id, text: "", file_id: data.file_id });
        } catch (e) { showAlert("解析响应失败: " + e.message); }
    };
    xhr.onerror = () => { $("upload-progress").classList.add("hidden"); showAlert("上传出错"); };
    xhr.send(fd);
    input.value = "";
});

$("btn-add-friend").addEventListener("click", async () => {
    const n = await showPrompt("用户名:", "", "添加好友");
    if (n) send({ type: "friend_request", target: n.trim() });
});
$("btn-create-group").addEventListener("click", async () => {
    const n = await showPrompt("群名称:", "", "创建群聊");
    if (n) send({ type: "group_create", name: n.trim() });
});
$("btn-invite").addEventListener("click", async () => {
    const n = await showPrompt("要邀请的用户名:", "", "邀请入群");
    if (n) send({ type: "group_invite", gid: session.id, target: n.trim() });
});
$("btn-leave").addEventListener("click", async () => {
    if (await showConfirm("确定退出群聊？")) {
        send({ type: "group_leave", gid: session.id });
        setSession({ type: "public" });
    }
});

$("btn-group-manage").addEventListener("click", () => {
    if (session.type !== "group") return;
    const g = groupsInfo[session.id]; if (!g) return;
    const myRole = (g.members[username] && g.members[username].role) || "M";
    $("input-notice").value = g.notice || "";
    if (myRole === "O") {
        $("perm-settings-area").classList.remove("hidden");
        $("perm-add").value = g.add_perm || "all";
        $("perm-kick").value = g.kick_perm || "admin";
    } else $("perm-settings-area").classList.add("hidden");
    if (myRole === "O" || myRole === "A") {
        $("input-notice").disabled = false;
        $("btn-save-notice").style.display = "inline-block";
    } else {
        $("input-notice").disabled = true;
        $("btn-save-notice").style.display = "none";
    }
    renderMemberList(g);
    $("group-modal").classList.remove("hidden");
});
$("btn-close-group-modal").addEventListener("click", () => $("group-modal").classList.add("hidden"));
$("btn-save-perm").addEventListener("click", () => {
    send({
        type: "group_set_perm", gid: session.id,
        add_perm: $("perm-add").value, kick_perm: $("perm-kick").value
    });
    $("group-modal").classList.add("hidden");
});
$("btn-save-notice").addEventListener("click", () => {
    const text = $("input-notice").value.trim();
    send({ type: "group_notice", gid: session.id, text });
    $("group-modal").classList.add("hidden");
});

function renderMemberList(g) {
    const pkArea = $("pending-kicks-area"); pkArea.innerHTML = "";
    if (g.owner === username && g.pending_kicks && g.pending_kicks.length > 0) {
        pkArea.classList.remove("hidden");
        pkArea.appendChild(el("div", { cls: "pk-title", text: "待审批的踢人申请:" }));
        for (const target of g.pending_kicks) {
            const row = el("div", { cls: "pk-row" });
            row.appendChild(el("span", { text: `管理员请求踢出成员: ${target}` }));
            const btns = el("div");
            btns.appendChild(el("button", {
                cls: "pk-ok", text: "同意",
                onclick: () => {
                    send({ type: "group_kick_approve", gid: session.id, target });
                    $("group-modal").classList.add("hidden");
                }
            }));
            btns.appendChild(el("button", {
                cls: "pk-no", text: "拒绝",
                onclick: () => {
                    send({ type: "group_kick_reject", gid: session.id, target });
                    $("group-modal").classList.add("hidden");
                }
            }));
            row.appendChild(btns); pkArea.appendChild(row);
        }
    } else pkArea.classList.add("hidden");

    const list = $("member-list"); list.innerHTML = "";
    const myRole = (g.members[username] && g.members[username].role) || "M";
    for (const [m, info] of Object.entries(g.members)) {
        const row = el("div", { cls: "member-row" });
        const roleName = info.role === "O" ? "群主" : (info.role === "A" ? "管理员" : "成员");
        const mutedText = info.muted ? " [已禁言]" : "";
        const nameSpan = el("span", { text: `${m} (${roleName})${mutedText}` });
        if (m === username) nameSpan.style.fontWeight = "bold";
        if (info.muted) nameSpan.style.color = "#888";
        row.appendChild(nameSpan);
        const btns = el("div");

        if (m !== username && !friendsSet.has(m)) {
            btns.appendChild(el("button", {
                cls: "m-btn", text: "加好友",
                onclick: async () => {
                    send({ type: "friend_request", target: m });
                    await showAlert("已发送好友申请");
                }
            }));
        }
        if (m !== username && info.role !== "O") {
            const canKick = myRole === "O" ||
                (myRole === "A" && g.kick_perm === "admin" && info.role !== "A");
            if (canKick) {
                btns.appendChild(el("button", {
                    cls: "m-btn red",
                    text: myRole === "O" ? "踢出" : "申请踢出",
                    onclick: async () => {
                        if (await showConfirm(`确定${myRole === "O" ? "踢出" : "申请踢出"} ${m} 吗？`)) {
                            send({ type: "group_kick", gid: session.id, target: m });
                            if (myRole !== "O") $("group-modal").classList.add("hidden");
                        }
                    }
                }));
            }
            const canMute = myRole === "O" || (myRole === "A" && info.role !== "A");
            if (canMute) {
                btns.appendChild(el("button", {
                    cls: "m-btn yellow",
                    text: info.muted ? "解禁" : "禁言",
                    onclick: () => {
                        send({ type: "group_mute", gid: session.id, target: m, muted: !info.muted });
                        $("group-modal").classList.add("hidden");
                    }
                }));
            }
            if (myRole === "O") {
                btns.appendChild(el("button", {
                    cls: "m-btn blue",
                    text: info.role === "A" ? "取消管理" : "设管理",
                    onclick: () => {
                        send({
                            type: "group_set_admin", gid: session.id, target: m,
                            is_admin: info.role !== "A"
                        });
                        $("group-modal").classList.add("hidden");
                    }
                }));
                btns.appendChild(el("button", {
                    cls: "m-btn gold", text: "转让群主",
                    onclick: async () => {
                        if (await showConfirm(`确定将群主转让给 ${m} 吗？`)) {
                            send({ type: "group_set_owner", gid: session.id, target: m });
                            $("group-modal").classList.add("hidden");
                        }
                    }
                }));
            }
        }
        row.appendChild(btns); list.appendChild(row);
    }
}

function handleHistoryItem(m) {
    const ts = m.ts || null;
    if (m.scope === "public") {
        const isMe = m.from === username;
        appendToSession({ type: "public" },
            `${isMe ? "我" : m.from}: ${m.recalled ? "[消息已撤回]" : (m.text || "")}`,
            isMe ? "self" : "public", m.file || null, ts, m.id, m.reply_to);
    } else if (m.scope === "private") {
        if (m.from === username) {
            appendToSession({ type: "friend", name: m.target },
                `我 -> ${m.target}: ${m.recalled ? "[消息已撤回]" : (m.text || "")}`,
                "private_out", m.file || null, ts, m.id, m.reply_to);
        } else {
            appendToSession({ type: "friend", name: m.from },
                `[私聊] ${m.from}: ${m.recalled ? "[消息已撤回]" : (m.text || "")}`,
                "private_in", m.file || null, ts, m.id, m.reply_to);
        }
    } else if (m.scope === "group") {
        const isMe = m.from === username;
        const gname = (groupsInfo[m.gid] && groupsInfo[m.gid].name) || m.gid;
        appendToSession({ type: "group", id: m.gid },
            `[${gname}] ${isMe ? "我" : m.from}: ${m.recalled ? "[消息已撤回]" : (m.text || "")}`,
            isMe ? "group_self" : "group", m.file || null, ts, m.id, m.reply_to);
    }
}

function handleMessage(m) {
    switch (m.type) {
        case "auth":
            authToken = m.token || "";
            break;

        case "history":
            cursors = m.cursors || {};
            for (const item of (m.messages || [])) handleHistoryItem(item);
            renderTree(); renderChat(); break;

        case "offline_replay":
            for (const p of (m.messages || [])) {
                if (p.type === "private_message") {
                    appendToSession({ type: "friend", name: p.from },
                        `[离线] ${p.from}: ${p.text || ""}`,
                        "private_in", p.file || null, p.ts, p.id, p.reply_to);
                }
            }
            renderChat(); break;

        case "cert_fp":
            break;

        case "sys":
            appendToSession({ type: "public" }, "[系统] " + (m.text || ""), "system"); break;

        case "users":
            onlineSet = new Set(m.list || []); renderTree(); updateHeader(); break;

        case "friends":
            friendsSet = new Set(m.list || []); renderTree(); break;

        case "groups": {
            const newGroups = {}; const gs = m.groups || {};
            for (const gid of Object.keys(gs)) {
                const g = gs[gid]; const mems = {};
                for (const [mn, info] of Object.entries(g.members || {})) {
                    mems[mn] = { role: info.role || "M", muted: !!info.muted };
                }
                newGroups[gid] = {
                    name: g.name, owner: g.owner,
                    add_perm: g.add_perm || "all", kick_perm: g.kick_perm || "admin",
                    notice: g.notice || "",
                    pinned: Array.isArray(g.pinned) ? g.pinned : [],
                    notice_history: Array.isArray(g.notice_history) ? g.notice_history : [],
                    members: mems,
                    pending_kicks: Array.isArray(g.pending_kicks) ? g.pending_kicks : []
                };
            }
            groupsInfo = newGroups;
            if (session.type === "group" && !groupsInfo[session.id]) setSession({ type: "public" });
            else { renderTree(); updateHeader(); }
            break;
        }

        case "friend_request_in":
            pendingFriends.add(m.from); renderTree(); break;

        case "group_invite_in":
            pendingGroups[m.gid] = { inviter: m.inviter, gname: m.gname }; renderTree(); break;

        case "public_message": {
            const isMe = m.from === username;
            appendToSession({ type: "public" },
                `${isMe ? "我" : m.from}: ${m.text || ""}`,
                isMe ? "self" : "public", m.file || null, m.ts || null, m.id, m.reply_to);
            break;
        }
        case "private_message":
            appendToSession({ type: "friend", name: m.from },
                `[私聊] ${m.from}: ${m.text || ""}`,
                "private_in", m.file || null, m.ts || null, m.id, m.reply_to);
            break;

        case "group_message": {
            const isMe = m.from === username;
            const gname = (groupsInfo[m.gid] && groupsInfo[m.gid].name) || m.gid;
            appendToSession({ type: "group", id: m.gid },
                `[${gname}] ${isMe ? "我" : m.from}: ${m.text || ""}`,
                isMe ? "group_self" : "group", m.file || null, m.ts || null, m.id, m.reply_to);
            break;
        }
        case "message_recalled": {
            for (const key of Object.keys(buffers)) {
                for (const item of buffers[key]) {
                    if (item.id === m.id) {
                        item.line = item.line.replace(/:.*/, ": [消息已撤回]");
                        item.file = null;
                    }
                }
            }
            const key = sessionKey(session);
            if (m.scope === "public" && session.type === "public") renderChat();
            else if (m.scope === "group" && session.type === "group" && session.id === m.gid) renderChat();
            else if (m.scope === "private" && session.type === "friend") renderChat();
            break;
        }
        case "history_search_result":
            renderSearchResults(m.q, m.results || []); break;
        case "profile":
            profile = m.profile || {};
            if (profile.display_name) $("me-label").textContent = "用户: " + profile.display_name;
            break;
    }
}

function renderSearchResults(q, results) {
    const box = $("search-results");
    box.innerHTML = "";
    box.appendChild(el("div", { cls: "search-title", text: `搜索 "${q}" 结果 (${results.length})` }));
    for (const item of results) {
        const line = `[${timeStr(item.ts)}] ${item.from}: ${item.text || ""}`;
        const d = el("div", { cls: "search-item", text: line });
        d.addEventListener("click", () => {
            $("search-panel").classList.add("hidden");
        });
        box.appendChild(d);
    }
    $("search-panel").classList.remove("hidden");
}

$("btn-search").addEventListener("click", () => {
    $("search-panel").classList.toggle("hidden");
    if (!$("search-panel").classList.contains("hidden")) $("search-input").focus();
});
$("btn-do-search").addEventListener("click", () => {
    const q = $("search-input").value.trim();
    if (!q) return;
    send({ type: "history_search", q });
});
$("btn-close-search").addEventListener("click", () => $("search-panel").classList.add("hidden"));