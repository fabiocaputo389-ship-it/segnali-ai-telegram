
async function api(url, options = {}) {
    const response = await fetch(url, {
        credentials: "same-origin",
        ...options
    });
    const data = await response.json();
    if (response.status === 401) {
        location.reload();
        throw new Error("Sessione scaduta");
    }
    if (!response.ok) {
        throw new Error(data.error || "Errore API");
    }
    return data;
}

function money(value) {
    if (value === null || value === undefined) return "--";
    return Number(value).toLocaleString("it-IT", {
        maximumFractionDigits: 2
    });
}

async function loadStatus() {
    try {
        const data = await api("/api/status");
        document.getElementById("connection").textContent =
            data.api_configured ? "BINGX: API CONFIGURATE" : "BINGX: API ASSENTI";
        renderAgents(data.humanoid);
    } catch (e) {
        console.error(e);
    }
}

async function scanMarkets() {
    const body = document.getElementById("scannerRows");
    body.innerHTML = "<tr><td colspan='7'>Scansione in corso...</td></tr>";

    try {
        const data = await api("/api/scan?limit=30");
        document.getElementById("marketCount").textContent = data.count;

        body.innerHTML = "";
        for (const item of data.results) {
            const row = document.createElement("tr");
            const values = [
                item.symbol || "--",
                money(item.price),
                item.direction || "--",
                item.rsi ?? "--",
                item.volume_ratio ?? "--",
                item.score ?? "--",
                item.decision || item.error || "--"
            ];
            values.forEach((value, index) => {
                const cell = document.createElement("td");
                cell.textContent = value;
                if (index === 6 && value === "LONG") cell.className = "positive";
                if (index === 6 && value === "SHORT") cell.className = "negative";
                row.appendChild(cell);
            });
            body.appendChild(row);
        }
        if (!data.results.length) {
            body.innerHTML = "<tr><td colspan='7'>Nessun risultato.</td></tr>";
        }
        loadLogs();
    } catch (e) {
        body.innerHTML = `<tr><td colspan="7">${e.message}</td></tr>`;
    }
}

async function loadAccount() {
    const box = document.getElementById("accountInfo");
    try {
        const data = await api("/api/account");
        const total = data.usdt.total;
        document.getElementById("equity").textContent = money(total);
        document.getElementById("positions").textContent = data.positions.length;

        box.innerHTML = "";
        data.positions.forEach(position => {
            const div = document.createElement("div");
            div.className = "position";
            div.textContent =
                `${position.symbol} · ${position.side} · ` +
                `${position.contracts} contratti · PnL ${money(position.unrealizedPnl)}`;
            box.appendChild(div);
        });
        if (!data.positions.length) box.textContent = "Nessuna posizione aperta.";
    } catch (e) {
        box.textContent = e.message;
    }
}

function renderAgents(data) {
    const box = document.getElementById("agents");
    if (!data || !data.agents) return;
    box.innerHTML = "";
    Object.entries(data.agents).forEach(([name, agent]) => {
        const div = document.createElement("div");
        div.className = "agent";
        const title = document.createElement("strong");
        title.textContent = name;
        const state = document.createElement("span");
        state.textContent = agent.status;
        const detail = document.createElement("small");
        detail.textContent = agent.last_event;
        div.append(title, state, detail);
        box.appendChild(div);
    });
}

async function controlHumanoid(action) {
    try {
        const data = await api("/api/humanoid/control", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({action})
        });
        renderAgents(data);
    } catch (e) {
        alert(e.message);
    }
}

async function loadLogs() {
    try {
        const data = await api("/api/logs");
        const box = document.getElementById("logs");
        box.innerHTML = "";
        data.events.forEach(event => {
            const div = document.createElement("div");
            div.className = "log-entry";
            div.textContent =
                `${event.time} · ${event.category} · ${event.message}`;
            box.appendChild(div);
        });
        if (!data.events.length) box.textContent = "Nessun evento.";
    } catch (e) {
        console.error(e);
    }
}

async function logout() {
    await api("/api/logout", {method: "POST"});
    location.reload();
}

loadStatus();
loadLogs();
