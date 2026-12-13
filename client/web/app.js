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

let dialogResolve = null;

function initDialog() {
    $("dialog-btn-ok").onclick = () => {
        $("custom-dialog").classList.add("hidden");
        if (dialogResolve) {
            const value = $("dialog-input").classList.contains("hidden")
                ? true
                : $("dialog-input").value;
            dialogResolve(value);
            dialogResolve = null;
        }
    };
    $("dialog-btn-cancel").onclick = () => {
        $("custom-dialog").classList.add("hidden");
        if (dialogResolve) {
            const value = $("dialog-input").classList.contains("hidden")
                ? false
                : null;
            dialogResolve(value);
            dialogResolve = null;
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

function escapeRegExp(s) {
    return String(s).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function send(obj) {
    if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify(obj));
    }
}

const isFile = location.protocol === "file:";
$("host").value = isFile ? "127.0.0.1" : (location.hostname || "127.0.0.1");
$("port").value = isFile ? "9999" : (location.port || "9999");

$("login-form").addEventListener("submit", (e) => {
    e.preventDefault();
    $("login-error").textContent = "";
    const u = $("username").value.trim();
    const h = $("host").value.trim();
    const p = $("port").value.trim();
    if (!u || /[|,:]/.test(u)) { $("login-error").textContent = "用户名非法"; return; }
    connect(u, h, parseInt(p, 10));
});

function connect(u, h, p) {
    username = u;
    loggedIn = false;
    const proto = "ws";
    const url = `${proto}://${h}:${p}/ws`;
    try { ws = new WebSocket(url); }
    catch (err) { $("login-error").textContent = "连接失败"; return; }

    ws.onopen = () => send({ type: "join", username: u });
    ws.onmessage = (ev) => onMessage(ev.data);
    ws.onclose = () => {
        stopPing();
        if (loggedIn) appendToSession({ type: "public" }, "[系统] 连接已断开", "system");
    };
}

function onMessage(raw) {
    let msg;
    try { msg = JSON.parse(raw); } catch (e) { return; }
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
            return;
        }
        $("login-error").textContent = msg.text || "登录失败";
        try { ws.close(); } catch (e) { }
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

    let safeText = line.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    const regex = new RegExp(`@(${escapeRegExp(username)})\\b`, "g");
    safeText = safeText.replace(regex, `<span class="mention">@$1</span>`);

    div.innerHTML = safeText;
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
}

function renderChat() {
    $("messages").innerHTML = "";
    for (const { line, tag } of buffers[sessionKey(session)] || []) appendMessage(line, tag);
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
    const manage = $("btn-group-manage");
    const leave = $("btn-leave");
    const noticeBar = $("group-notice-bar");
    const noticeText = $("group-notice-text");
    const inputField = $("msg-input");
    const sendBtn = $("send-form").querySelector("button");

    if (session.type === "public") {
        label.textContent = "会话: 公共大厅";
        invite.disabled = true; manage.disabled = true; leave.disabled = true;
        noticeBar.classList.add("hidden");
        inputField.disabled = false; sendBtn.disabled = false;
        inputField.placeholder = "输入消息，回车发送";
    } else if (session.type === "friend") {
        label.textContent = `会话: 与 ${session.name} 私聊`;
        invite.disabled = true; manage.disabled = true; leave.disabled = true;
        noticeBar.classList.add("hidden");
        inputField.disabled = false; sendBtn.disabled = false;
        inputField.placeholder = "输入消息，回车发送";
    } else {
        const g = groupsInfo[session.id];
        if (!g) {
            label.textContent = `会话: 群 ${session.id}`;
            invite.disabled = true; manage.disabled = true; leave.disabled = true;
            noticeBar.classList.add("hidden");
            inputField.disabled = false; sendBtn.disabled = false;
            inputField.placeholder = "群信息加载中...";
            return;
        }
        const myInfo = g.members[username] || { role: "M", muted: false };
        const roleStr = myInfo.role === "O" ? "群主" : (myInfo.role === "A" ? "管理员" : "成员");

        label.textContent = `会话: 群 ${g.name} (ID=${session.id}) - 身份: ${roleStr}`;

        invite.disabled = !(myInfo.role === "O" || (myInfo.role === "A" && g.add_perm !== "owner") || g.add_perm === "all");
        manage.disabled = false;
        leave.disabled = false;

        if (g.notice) {
            noticeText.textContent = g.notice;
            noticeBar.classList.remove("hidden");
        } else {
            noticeBar.classList.add("hidden");
        }

        if (myInfo.muted && myInfo.role === "M") {
            inputField.disabled = true; sendBtn.disabled = true;
            inputField.placeholder = "你已被禁言";
        } else {
            inputField.disabled = false; sendBtn.disabled = false;
            inputField.placeholder = "输入消息，回车发送";
        }
    }
}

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
        d.className = "tree-item" + (key === curKey ? " active" : "") + (extra ? " " + extra : "");
        d.textContent = text;
        d.addEventListener("click", onClick);
        return d;
    };

    tree.appendChild(header("会话"));
    tree.appendChild(item("公共大厅", "public", () => setSession({ type: "public" })));

    const reqCount = pendingFriends.size + Object.keys(pendingGroups).length;
    tree.appendChild(header(`待处理请求 (${reqCount})`));
    for (const f of Array.from(pendingFriends).sort())
        tree.appendChild(item("[好友] " + f, "", () => handleFriendRequest(f), "req"));
    for (const gid of Object.keys(pendingGroups))
        tree.appendChild(item("[群邀请] " + pendingGroups[gid].gname, "", () => handleGroupInvite(gid), "req"));

    tree.appendChild(header(`好友 (${friendsSet.size})`));
    for (const f of Array.from(friendsSet).sort()) {
        const mark = onlineSet.has(f) ? "[在线]" : "[离线]";
        tree.appendChild(item(`${mark} ${f}`, "friend:" + f, () => setSession({ type: "friend", name: f })));
    }

    tree.appendChild(header(`群聊 (${Object.keys(groupsInfo).length})`));
    const gids = Object.keys(groupsInfo).sort((a, b) => parseInt(a) - parseInt(b));
    for (const gid of gids) {
        const g = groupsInfo[gid];
        const myRole = (g.members[username] && g.members[username].role) || "M";
        tree.appendChild(item(`群: ${g.name}`, "group:" + gid, () => setSession({ type: "group", id: gid })));
    }
}

async function handleFriendRequest(name) {
    const ans = await showConfirm(`${name} 请求加你为好友，是否同意？`);
    send(ans ? { type: "friend_accept", requester: name }
             : { type: "friend_decline", requester: name });
    pendingFriends.delete(name);
    renderTree();
    setSession({ type: "public" });
}

async function handleGroupInvite(gid) {
    const g = pendingGroups[gid] || { inviter: "", gname: "" };
    const ans = await showConfirm(`${g.inviter} 邀请你加入群「${g.gname}」，是否同意？`);
    send(ans ? { type: "group_accept", gid }
             : { type: "group_decline", gid });
    delete pendingGroups[gid];
    renderTree();
    setSession({ type: "public" });
}

$("send-form").addEventListener("submit", (e) => { e.preventDefault(); sendMessage(); });

function sendMessage() {
    const input = $("msg-input");
    const text = input.value.trim();
    if (!text) return;
    if (session.type === "public") {
        send({ type: "public_message", text });
    } else if (session.type === "friend") {
        send({ type: "private_message", target: session.name, text });
        appendToSession(session, `我 -> ${session.name}: ${text}`, "private_out");
    } else if (session.type === "group") {
        send({ type: "group_message", gid: session.id, text });
    }
    input.value = "";
}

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
    const g = groupsInfo[session.id];
    if (!g) return;
    const myRole = (g.members[username] && g.members[username].role) || "M";

    $("input-notice").value = g.notice || "";

    if (myRole === "O") {
        $("perm-settings-area").classList.remove("hidden");
        $("perm-add").value = g.add_perm || "all";
        $("perm-kick").value = g.kick_perm || "admin";
    } else {
        $("perm-settings-area").classList.add("hidden");
    }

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
        type: "group_set_perm",
        gid: session.id,
        add_perm: $("perm-add").value,
        kick_perm: $("perm-kick").value
    });
    $("group-modal").classList.add("hidden");
});

$("btn-save-notice").addEventListener("click", () => {
    const text = $("input-notice").value.trim();
    send({ type: "group_notice", gid: session.id, text });
    $("group-modal").classList.add("hidden");
});

function renderMemberList(g) {
    const pkArea = $("pending-kicks-area");
    pkArea.innerHTML = "";

    if (g.owner === username && g.pending_kicks && g.pending_kicks.length > 0) {
        pkArea.classList.remove("hidden");
        const title = document.createElement("div");
        title.textContent = "待审批的踢人申请:";
        title.style.fontWeight = "bold";
        title.style.color = "#d9534f";
        title.style.marginTop = "10px";
        title.style.marginBottom = "5px";
        pkArea.appendChild(title);

        for (const target of g.pending_kicks) {
            const row = document.createElement("div");
            row.style.display = "flex";
            row.style.justifyContent = "space-between";
            row.style.alignItems = "center";
            row.style.padding = "8px";
            row.style.background = "#fdf2f2";
            row.style.marginBottom = "5px";
            row.style.borderRadius = "4px";

            const info = document.createElement("span");
            info.innerHTML = `管理员请求踢出成员: <b>${target}</b>`;
            row.appendChild(info);

            const btns = document.createElement("div");

            const okBtn = document.createElement("button");
            okBtn.textContent = "同意";
            okBtn.style.cssText = "background:#d9534f;color:#fff;border:none;padding:4px 10px;border-radius:4px;cursor:pointer;margin-right:5px;";
            okBtn.onclick = () => {
                send({ type: "group_kick_approve", gid: session.id, target });
                $("group-modal").classList.add("hidden");
            };

            const noBtn = document.createElement("button");
            noBtn.textContent = "拒绝";
            noBtn.style.cssText = "background:#ccc;border:none;padding:4px 10px;border-radius:4px;cursor:pointer;";
            noBtn.onclick = () => {
                send({ type: "group_kick_reject", gid: session.id, target });
                $("group-modal").classList.add("hidden");
            };

            btns.appendChild(okBtn);
            btns.appendChild(noBtn);
            row.appendChild(btns);
            pkArea.appendChild(row);
        }
    } else {
        pkArea.classList.add("hidden");
    }

    const list = $("member-list");
    list.innerHTML = "";
    const myRole = (g.members[username] && g.members[username].role) || "M";

    for (const [m, info] of Object.entries(g.members)) {
        const row = document.createElement("div");
        row.style.display = "flex";
        row.style.justifyContent = "space-between";
        row.style.alignItems = "center";
        row.style.padding = "5px 0";
        row.style.borderBottom = "1px solid #f0f0f0";

        const roleName = info.role === "O" ? "群主" : (info.role === "A" ? "管理员" : "成员");
        const mutedText = info.muted ? " [已禁言]" : "";

        const infoSpan = document.createElement("span");
        infoSpan.textContent = `${m} (${roleName})${mutedText}`;
        if (m === username) infoSpan.style.fontWeight = "bold";
        if (info.muted) infoSpan.style.color = "#888";
        row.appendChild(infoSpan);

        const btns = document.createElement("div");

        if (m !== username && !friendsSet.has(m)) {
            const addBtn = document.createElement("button");
            addBtn.textContent = "加好友";
            addBtn.style.cssText = "margin-left:5px;background:#e0f0e0;border:none;padding:2px 6px;border-radius:4px;cursor:pointer;";
            addBtn.onclick = async () => {
                send({ type: "friend_request", target: m });
                await showAlert("已发送好友申请");
            };
            btns.appendChild(addBtn);
        }

        if (m !== username && info.role !== "O") {
            const canKick = myRole === "O" || (myRole === "A" && g.kick_perm === "admin" && info.role !== "A");
            if (canKick) {
                const kickBtn = document.createElement("button");
                kickBtn.textContent = myRole === "O" ? "踢出" : "申请踢出";
                kickBtn.style.cssText = "margin-left:5px;background:#ffcccc;border:none;padding:2px 6px;border-radius:4px;cursor:pointer;";
                kickBtn.onclick = async () => {
                    if (await showConfirm(`确定${myRole === "O" ? "踢出" : "申请踢出"} ${m} 吗？`)) {
                        send({ type: "group_kick", gid: session.id, target: m });
                        if (myRole !== "O") $("group-modal").classList.add("hidden");
                    }
                };
                btns.appendChild(kickBtn);
            }

            const canMute = myRole === "O" || (myRole === "A" && info.role !== "A");
            if (canMute) {
                const muteBtn = document.createElement("button");
                muteBtn.textContent = info.muted ? "解禁" : "禁言";
                muteBtn.style.cssText = "margin-left:5px;background:#ffeeba;border:none;padding:2px 6px;border-radius:4px;cursor:pointer;";
                muteBtn.onclick = () => {
                    send({ type: "group_mute", gid: session.id, target: m, muted: !info.muted });
                    $("group-modal").classList.add("hidden");
                };
                btns.appendChild(muteBtn);
            }

            if (myRole === "O") {
                const adminBtn = document.createElement("button");
                adminBtn.textContent = info.role === "A" ? "取消管理" : "设管理";
                adminBtn.style.cssText = "margin-left:5px;background:#e0eaff;border:none;padding:2px 6px;border-radius:4px;cursor:pointer;";
                adminBtn.onclick = () => {
                    send({ type: "group_set_admin", gid: session.id, target: m, is_admin: info.role !== "A" });
                    $("group-modal").classList.add("hidden");
                };
                btns.appendChild(adminBtn);

                const ownerBtn = document.createElement("button");
                ownerBtn.textContent = "转让群主";
                ownerBtn.style.cssText = "margin-left:5px;background:#ffc107;border:none;padding:2px 6px;border-radius:4px;cursor:pointer;";
                ownerBtn.onclick = async () => {
                    if (await showConfirm(`确定将群主转让给 ${m} 吗？`)) {
                        send({ type: "group_set_owner", gid: session.id, target: m });
                        $("group-modal").classList.add("hidden");
                    }
                };
                btns.appendChild(ownerBtn);
            }
        }
        row.appendChild(btns);
        list.appendChild(row);
    }
}

function handleMessage(m) {
    switch (m.type) {
        case "sys":
            appendToSession({ type: "public" }, "[系统] " + (m.text || ""), "system");
            break;

        case "users":
            onlineSet = new Set(m.list || []);
            renderTree();
            updateHeader();
            break;

        case "friends":
            friendsSet = new Set(m.list || []);
            renderTree();
            break;

        case "groups": {
            const newGroups = {};
            const gs = m.groups || {};
            for (const gid of Object.keys(gs)) {
                const g = gs[gid];
                const mems = {};
                for (const [mn, info] of Object.entries(g.members || {})) {
                    mems[mn] = { role: info.role || "M", muted: !!info.muted };
                }
                newGroups[gid] = {
                    name: g.name,
                    owner: g.owner,
                    add_perm: g.add_perm || "all",
                    kick_perm: g.kick_perm || "admin",
                    notice: g.notice || "",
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
            pendingFriends.add(m.from);
            renderTree();
            break;

        case "group_invite_in":
            pendingGroups[m.gid] = { inviter: m.inviter, gname: m.gname };
            renderTree();
            break;

        case "public_message": {
            const isMe = m.from === username;
            appendToSession({ type: "public" },
                `${isMe ? "我" : m.from}: ${m.text}`,
                isMe ? "self" : "public");
            break;
        }

        case "private_message":
            appendToSession({ type: "friend", name: m.from },
                `[私聊] ${m.from}: ${m.text}`, "private_in");
            break;

        case "group_message": {
            const isMe = m.from === username;
            const gname = (groupsInfo[m.gid] && groupsInfo[m.gid].name) || m.gid;
            appendToSession({ type: "group", id: m.gid },
                `[${gname}] ${isMe ? "我" : m.from}: ${m.text}`,
                isMe ? "group_self" : "group");
            break;
        }
    }
}