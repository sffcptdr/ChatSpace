"use strict";

let lastSeq = 0;
let adminToken = localStorage.getItem("admin_token") || "";
let auditSince = 0;
let lastStatusOk = true;
const $ = (id) => document.getElementById(id);

function show(id) { $(id).classList.remove("hidden"); }
function hide(id) { $(id).classList.add("hidden"); }
function showView(id) {
    ["login-view", "main-view"].forEach(v => {
        $(v).classList.toggle("hidden-view", v !== id);
    });
}

async function api(path, opts = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    if (adminToken) headers["X-Admin-Token"] = adminToken;
    const resp = await fetch(path, Object.assign({}, opts, { headers }));
    if (resp.status === 401) {
        adminToken = "";
        localStorage.removeItem("admin_token");
        showView("login-view");
        throw new Error("未登录或会话过期");
    }
    const ct = resp.headers.get("content-type") || "";
    let body;
    if (ct.includes("application/json")) body = await resp.json();
    else body = await resp.text();
    if (!resp.ok) {
        const err = (body && body.error) || `HTTP ${resp.status}`;
        throw new Error(err);
    }
    return body;
}

function setStatus(text, ok) {
    $("status").textContent = text;
    $("status").className = ok ? "ok" : "bad";
}

$("admin-login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("admin-login-error").textContent = "";
    try {
        const r = await api("/api/admin/login", {
            method: "POST",
            body: JSON.stringify({
                username: $("admin-user").value.trim(),
                password: $("admin-pass").value
            }),
            headers: {}
        });
        if (r.ok) {
            adminToken = r.token;
            localStorage.setItem("admin_token", adminToken);
            showView("main-view");
            startPolling();
        } else {
            $("admin-login-error").textContent = r.error || "登录失败";
        }
    } catch (err) {
        $("admin-login-error").textContent = err.message || "登录失败";
    }
});

async function pollStatus() {
    try {
        const r = await fetch("/api/status");
        if (!r.ok) throw new Error("status " + r.status);
        const d = await r.json();
        $("addr").textContent = `监听 ${d.host}:${d.port}`;
        $("count").textContent = d.online.length;
        const ul = $("users"); ul.innerHTML = "";
        for (const u of d.online) {
            const li = document.createElement("li");
            li.textContent = u;
            li.title = "点击踢下线";
            li.style.cursor = "pointer";
            li.addEventListener("click", async () => {
                if (!confirm(`确定踢 ${u} 下线？`)) return;
                try {
                    await api("/api/admin/kick", { method: "POST", body: JSON.stringify({ username: u }) });
                } catch (e) { alert("踢下线失败: " + e.message); }
            });
            ul.appendChild(li);
        }
        if (!lastStatusOk) { setStatus("状态: 运行中", true); lastStatusOk = true; }
    } catch (e) {
        lastStatusOk = false;
        setStatus("状态: 连接失败", false);
    }
}

async function pollLogs() {
    try {
        const r = await fetch(`/api/logs?since=${lastSeq}`);
        if (!r.ok) throw new Error("logs " + r.status);
        const d = await r.json();
        const box = $("logs");
        const filter = $("log-filter").value.trim().toLowerCase();
        for (const line of d.lines) {
            if (filter && !line.text.toLowerCase().includes(filter)) continue;
            const div = document.createElement("div");
            div.className = "log-line";
            div.textContent = `[${line.time}] ${line.text}`;
            box.appendChild(div);
        }
        box.scrollTop = box.scrollHeight;
        lastSeq = d.seq;
        while (box.children.length > 2000) box.removeChild(box.firstChild);
    } catch (e) { }
}

async function broadcast() {
    const input = $("bcast");
    const text = input.value.trim();
    if (!text) return;
    try {
        await api("/api/broadcast", { method: "POST", body: JSON.stringify({ text }) });
        input.value = "";
        setStatus("状态: 运行中", true);
    } catch (e) { alert("广播失败: " + e.message); }
}
$("send").addEventListener("click", broadcast);
$("bcast").addEventListener("keydown", (e) => { if (e.key === "Enter") broadcast(); });

$("btn-config").addEventListener("click", async () => {
    try {
        const d = await api("/api/config");
        $("cfg-host").value = d.host;
        $("cfg-port").value = d.port;
        $("cfg-max-size").value = d.max_msg_size;
        $("cfg-max-count").value = d.max_msg_count;
        $("cfg-max-upload").value = d.max_upload_size;
        $("cfg-quota").value = d.user_quota_bytes;
        $("cfg-status").textContent = "";
        show("config-modal");
    } catch (e) { alert("获取配置失败: " + e.message); }
});
$("btn-close-config").addEventListener("click", () => hide("config-modal"));

$("btn-save-config").addEventListener("click", async () => {
    const payload = {
        host: $("cfg-host").value.trim(),
        port: parseInt($("cfg-port").value, 10),
        max_msg_size: parseInt($("cfg-max-size").value, 10),
        max_msg_count: parseInt($("cfg-max-count").value, 10),
        max_upload_size: parseInt($("cfg-max-upload").value, 10),
        user_quota_bytes: parseInt($("cfg-quota").value, 10)
    };
    const numericFields = ["port", "max_msg_size", "max_msg_count", "max_upload_size", "user_quota_bytes"];
    if (!payload.host) {
        $("cfg-status").textContent = "监听 IP不能为空";
        return;
    }
    const invalidField = numericFields.find(field => !Number.isFinite(payload[field]));
    if (invalidField) {
        $("cfg-status").textContent = `参数不合法: ${invalidField}`;
        return;
    }
    const currentPassword = $("admin-current-password").value;
    const newPassword = $("admin-new-password").value;
    const confirmPassword = $("admin-confirm-password").value;
    $("admin-password-status").textContent = "";
    if ((currentPassword || newPassword || confirmPassword) &&
        (!currentPassword || !newPassword || !confirmPassword)) {
        $("admin-password-status").textContent = "请填写全部密码字段";
        return;
    }
    try {
        const d = await api("/api/config", { method: "POST", body: JSON.stringify(payload) });
        $("cfg-status").textContent = d.msg || "保存成功";
        if (d.restart_required) {
            $("cfg-status").textContent += " 需要重启服务端使监听地址/端口生效";
        }
    } catch (e) { $("cfg-status").textContent = "保存失败: " + e.message; return; }
    if (currentPassword && newPassword && confirmPassword) {
        try {
            const passwordResult = await api("/api/admin/password", {
                method: "POST",
                body: JSON.stringify({
                    current_password: currentPassword,
                    new_password: newPassword,
                    confirm_password: confirmPassword
                })
            });
            $("admin-password-status").textContent = passwordResult.msg || "管理员密码保存成功";
            $("admin-current-password").value = "";
            $("admin-new-password").value = "";
            $("admin-confirm-password").value = "";
        } catch (e) { $("admin-password-status").textContent = e.message; }
    }
});

$("btn-bans").addEventListener("click", async () => {
    try {
        const d = await api("/api/admin/bans");
        renderBans(d.bans || {});
        show("bans-modal");
    } catch (e) { alert("获取封禁列表失败: " + e.message); }
});
$("btn-close-bans").addEventListener("click", () => hide("bans-modal"));

function renderBans(bans) {
    const box = $("ban-list"); box.innerHTML = "";
    const entries = Object.entries(bans);
    if (!entries.length) { box.textContent = "暂无封禁用户"; return; }
    for (const [u, info] of entries) {
        const row = document.createElement("div");
        row.className = "ban-row";
        const untilTxt = info.until ? new Date(info.until * 1000).toLocaleString() : "永久";
        const infoSpan = document.createElement("span");
        infoSpan.textContent = `${u} — 原因: ${info.reason || "-"} — 至: ${untilTxt}`;
        row.appendChild(infoSpan);
        const btn = document.createElement("button");
        btn.textContent = "解封"; btn.className = "btn";
        btn.onclick = async () => {
            try {
                await api("/api/admin/unban", { method: "POST", body: JSON.stringify({ username: u }) });
                const d = await api("/api/admin/bans");
                renderBans(d.bans || {});
            } catch (e) { alert("解封失败: " + e.message); }
        };
        row.appendChild(btn); box.appendChild(row);
    }
}

$("btn-do-ban").addEventListener("click", async () => {
    const payload = {
        username: $("ban-user").value.trim(),
        reason: $("ban-reason").value.trim() || "违反规定",
        duration: parseInt($("ban-duration").value, 10) || 0
    };
    if (!payload.username) return alert("请输入用户名");
    try {
        await api("/api/admin/ban", { method: "POST", body: JSON.stringify(payload) });
        const d = await api("/api/admin/bans");
        renderBans(d.bans || {});
        $("ban-user").value = ""; $("ban-reason").value = "";
    } catch (e) { alert("封禁失败: " + e.message); }
});

$("btn-audit").addEventListener("click", async () => {
    auditSince = 0;
    await loadAudit();
    show("audit-modal");
});
$("btn-close-audit").addEventListener("click", () => hide("audit-modal"));
$("audit-filter").addEventListener("input", () => loadAudit());

async function loadAudit() {
    const filter = $("audit-filter").value.trim();
    try {
        const d = await api(`/api/admin/audit?since=${auditSince}` +
            (filter ? `&action=${encodeURIComponent(filter)}` : ""));
        const box = $("audit-lines"); box.innerHTML = "";
        for (const line of d.lines) {
            const div = document.createElement("div");
            div.className = "audit-line";
            const ts = new Date(line.ts * 1000).toLocaleString();
            div.textContent = `[${ts}] ${line.actor} ${line.action} ${line.target} ${line.detail}`;
            box.appendChild(div);
        }
    } catch (e) { alert("获取审计日志失败: " + e.message); }
}

$("btn-clean").addEventListener("click", () => show("clean-modal"));
$("btn-close-clean").addEventListener("click", () => hide("clean-modal"));
$("btn-do-clean").addEventListener("click", async () => {
    const payload = {
        before_ts: parseFloat($("clean-before").value) || 0,
        scope: $("clean-scope").value || null
    };
    if (!confirm("确定清理？此操作不可恢复。")) return;
    try {
        const d = await api("/api/admin/clean_messages", { method: "POST", body: JSON.stringify(payload) });
        alert(`已清理 ${d.removed || 0} 条消息`);
        hide("clean-modal");
    } catch (e) { alert("清理失败: " + e.message); }
});

$("btn-export-logs").addEventListener("click", () => {
    const box = $("logs");
    let text = "";
    for (const div of box.children) text += div.textContent + "\n";
    const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = `server-logs-${Date.now()}.txt`;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
});

$("btn-logout").addEventListener("click", async () => {
    try { await api("/api/admin/logout", { method: "POST", body: "{}" }); } catch (e) { }
    adminToken = "";
    localStorage.removeItem("admin_token");
    showView("login-view");
});

let pollTimers = [];
function startPolling() {
    pollTimers.forEach(t => clearInterval(t));
    pollStatus(); pollLogs();
    pollTimers.push(setInterval(pollStatus, 1000));
    pollTimers.push(setInterval(pollLogs, 800));
}
if (adminToken) {
    showView("main-view");
    startPolling();
} else {
    showView("login-view");
}