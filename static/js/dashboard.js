
let priceChart = null;
let marketCache = [];

const $ = id => document.getElementById(id);

function number(value) {
    if (value === null || value === undefined) {
        return "--";
    }

    const n = Number(value);

    return Number.isFinite(n)
        ? n.toLocaleString("en-US", {
            maximumFractionDigits: 8
        })
        : "--";
}

async function api(url, options = {}) {
    const response = await fetch(url, options);
    const data = await response.json();

    if (!response.ok) {
        throw new Error(data.error || "API error");
    }

    return data;
}

function updateClock() {
    $("clock").textContent =
        new Date().toLocaleTimeString("it-IT", {
            timeZone: "UTC"
        }) + " UTC";
}

async function loadStatus() {
    try {
        const s = await api("/api/status");

        $("connection").textContent =
            "BINGX PUBLIC DATA";

        $("engine").textContent =
            s.last_error ? "WARNING" : "ONLINE";

    } catch (error) {
        $("connection").textContent = "OFFLINE";
        $("engine").textContent = "ERROR";
    }
}

async function loadMarkets() {
    try {
        const data = await api("/api/markets");

        marketCache = data.symbols || [];

        $("marketCount").textContent =
            number(data.count);

        renderMarkets();

    } catch (error) {
        $("marketRows").innerHTML =
            `<tr><td colspan="5">${error.message}</td></tr>`;
    }
}

async function loadTickers() {
    try {
        const data = await api("/api/tickers");

        const map = new Map(
            (data.tickers || []).map(x => [
                x.market + "|" + x.symbol,
                x
            ])
        );

        document.querySelectorAll(
            "#marketRows tr[data-key]"
        ).forEach(row => {

            const item = map.get(row.dataset.key);

            if (!item) return;

            row.children[2].textContent =
                number(item.price);

            row.children[3].textContent =
                number(item.change) + "%";

            row.children[3].className =
                Number(item.change) >= 0
                    ? "positive"
                    : "negative";

            row.children[4].textContent =
                number(item.volume);
        });

    } catch (error) {
        console.warn(error);
    }
}

function renderMarkets() {
    const filter = (
        $("filter").value || ""
    ).toUpperCase();

    const filtered = marketCache
        .filter(x =>
            (x.symbol || "").includes(filter)
        )
        .slice(0, 250);

    $("marketRows").innerHTML =
        filtered.map(item => `
            <tr
                data-key="${item.market}|${item.symbol}"
                onclick="selectMarket(
                    '${item.symbol}',
                    '${item.market}'
                )"
            >
                <td>${item.symbol}</td>
                <td>${item.market}</td>
                <td>--</td>
                <td>--</td>
                <td>--</td>
            </tr>
        `).join("");

    loadTickers();
}

function filterMarkets() {
    renderMarkets();
}

function selectMarket(symbol, market) {
    $("symbol").value = symbol;
    $("oSymbol").value = symbol;
    $("market").value = market;
    $("oMarket").value = market;

    analyze();
}

function drawChart(candles) {
    const labels = candles.map(c =>
        new Date(c.time).toLocaleTimeString(
            "it-IT",
            {
                hour: "2-digit",
                minute: "2-digit"
            }
        )
    );

    const prices = candles.map(c => c.close);

    if (priceChart) {
        priceChart.destroy();
    }

    priceChart = new Chart(
        $("chart"),
        {
            type: "line",

            data: {
                labels,

                datasets: [{
                    label: "Market Price",
                    data: prices,
                    borderColor: "#42e2a0",
                    backgroundColor: "rgba(66,226,160,.08)",
                    fill: true,
                    tension: 0.2,
                    pointRadius: 0,
                    borderWidth: 2
                }]
            },

            options: {
                responsive: true,

                plugins: {
                    legend: {
                        display: false
                    }
                },

                scales: {
                    x: {
                        ticks: {
                            color: "#8293a8",
                            maxTicksLimit: 8
                        },

                        grid: {
                            color: "rgba(120,145,170,.08)"
                        }
                    },

                    y: {
                        ticks: {
                            color: "#8293a8"
                        },

                        grid: {
                            color: "rgba(120,145,170,.08)"
                        }
                    }
                }
            }
        }
    );
}

async function analyze() {
    const symbol = $("symbol").value
        .trim()
        .toUpperCase();

    const market = $("market").value;
    const interval = $("interval").value;

    $("chartTitle").textContent =
        symbol + " · " + interval;

    try {
        const data = await api(
            `/api/analyze?symbol=${encodeURIComponent(symbol)}` +
            `&market=${market}&interval=${interval}`
        );

        $("score").textContent =
            data.score + " / 100";

        $("scoreBar").style.width =
            data.score + "%";

        $("signal").textContent =
            "Signal: " + data.signal;

        $("signalSide").textContent =
            data.signal;

        $("scoreCircle").textContent =
            data.score;

        $("price").textContent =
            number(data.price);

        $("rsi").textContent =
            "RSI: " + number(data.indicators.rsi);

        $("trend").textContent =
            data.signal;

        const indicators = [
            ["EMA 9", data.indicators.ema9],
            ["EMA 21", data.indicators.ema21],
            ["EMA 50", data.indicators.ema50],
            ["EMA 200", data.indicators.ema200]
        ];

        $("indicators").innerHTML =
            indicators.map(([name, value]) => `
                <div>
                    <small>${name}</small>
                    <b>${number(value)}</b>
                </div>
            `).join("");

        $("oSymbol").value = symbol;
        $("oPrice").value = data.price;

        drawChart(data.candles);

    } catch (error) {
        $("signal").textContent = error.message;
        $("signalSide").textContent = "ERROR";
    }
}

async function setMode(mode) {
    try {
        await api("/api/mode", {
            method: "POST",

            headers: {
                "Content-Type": "application/json"
            },

            body: JSON.stringify({
                mode: mode
            })
        });

        $("manualBtn").classList.toggle(
            "active",
            mode === "MANUAL"
        );

        $("autoBtn").classList.toggle(
            "active",
            mode === "AUTO"
        );

        $("modeInfo").textContent =
            mode === "AUTO"
                ? "AUTO selezionato · review only"
                : "Manual review · nessun ordine live";

    } catch (error) {
        alert(error.message);
    }
}

async function createTicket() {
    const body = {
        symbol: $("oSymbol").value.toUpperCase(),
        market: $("oMarket").value,
        side: $("oSide").value,
        quantity: $("oQty").value,
        referencePrice: $("oPrice").value,
        stopLoss: $("oSL").value || null,
        takeProfit: $("oTP").value || null
    };

    try {
        const data = await api(
            "/api/order",
            {
                method: "POST",

                headers: {
                    "Content-Type": "application/json"
                },

                body: JSON.stringify(body)
            }
        );

        $("ticketResult").textContent =
            JSON.stringify(data.ticket) +
            " · " + data.message;

        loadEvents();

    } catch (error) {
        $("ticketResult").textContent =
            error.message;
    }
}

async function loadEvents() {
    try {
        const data = await api("/api/events");

        $("events").innerHTML =
            data.events.map(event => `
                <div>
                    ${event.timestamp}
                    · ${event.event}
                    · ${event.symbol}
                    · ${event.status}
                </div>
            `).join("") || "No events";

    } catch (error) {
        $("events").textContent = error.message;
    }
}


// INITIALIZATION

updateClock();

setInterval(updateClock, 1000);

loadStatus();
loadMarkets();
loadEvents();
analyze();

setInterval(loadStatus, 15000);
setInterval(loadTickers, 20000);
setInterval(analyze, 60000);
setInterval(loadEvents, 30000);
