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

pollStatus();
pollLogs();
setInterval(pollStatus, 1000);
setInterval(pollLogs, 800);