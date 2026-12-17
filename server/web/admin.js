"use strict";

let lastSeq = 0;

async function pollStatus() {
    try {
        const r = await fetch("/api/status");
        const d = await r.json();
        document.getElementById("addr").textContent = `监听 ${d.host}:${d.port}`;
        document.getElementById("count").textContent = d.online.length;
        const ul = document.getElementById("users");
        ul.innerHTML = "";
        for (const u of d.online) {
            const li = document.createElement("li");
            li.textContent = u;
            ul.appendChild(li);
        }
    } catch (e) {
        document.getElementById("status").textContent = "状态: 连接失败";
        document.getElementById("status").className = "bad";
    }
}

async function pollLogs() {
    try {
        const r = await fetch("/api/logs?since=" + lastSeq);
        const d = await r.json();
        const box = document.getElementById("logs");
        let added = false;
        for (const line of d.lines) {
            const div = document.createElement("div");
            div.className = "log-line";
            div.textContent = `[${line.time}] ${line.text}`;
            box.appendChild(div);
            added = true;
        }
        if (added) box.scrollTop = box.scrollHeight;
        lastSeq = d.seq;
        while (box.children.length > 2000) box.removeChild(box.firstChild);
    } catch (e) { }
}

async function broadcast() {
    const input = document.getElementById("bcast");
    const text = input.value.trim();
    if (!text) return;
    try {
        await fetch("/api/broadcast", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text }),
        });
        input.value = "";
    } catch (e) {
        alert("广播失败: " + e.message);
    }
}

document.getElementById("send").addEventListener("click", broadcast);
document.getElementById("bcast").addEventListener("keydown", (e) => {
    if (e.key === "Enter") broadcast();
});

const modal = document.getElementById("config-modal");
document.getElementById("btn-config").addEventListener("click", async () => {
    try {
        const r = await fetch("/api/config");
        const d = await r.json();
        document.getElementById("cfg-host").value = d.host;
        document.getElementById("cfg-port").value = d.port;
        document.getElementById("cfg-max-size").value = d.max_msg_size;
        document.getElementById("cfg-max-count").value = d.max_msg_count;
        modal.classList.remove("hidden");
    } catch (e) {
        alert("获取配置失败");
    }
});

document.getElementById("btn-close-config").addEventListener("click", () => {
    modal.classList.add("hidden");
});

document.getElementById("btn-save-config").addEventListener("click", async () => {
    const host = document.getElementById("cfg-host").value.trim();
    const port = document.getElementById("cfg-port").value.trim();
    const maxSize = document.getElementById("cfg-max-size").value.trim();
    const maxCount = document.getElementById("cfg-max-count").value.trim();
    if (!host || !port || !maxSize || !maxCount) return alert("不能为空");
    try {
        const r = await fetch("/api/config", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                host,
                port: parseInt(port, 10),
                max_msg_size: parseInt(maxSize, 10),
                max_msg_count: parseInt(maxCount, 10)
            })
        });
        const d = await r.json();
        if (d.ok) {
            alert(d.msg);
            modal.classList.add("hidden");
        } else {
            alert("保存失败: " + d.error);
        }
    } catch (e) {
        alert("保存失败: " + e.message);
    }
});

pollStatus();
pollLogs();
setInterval(pollStatus, 1000);
setInterval(pollLogs, 800);