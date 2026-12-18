DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="it">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Scanner Trading VIP Fabio — Dashboard</title>
  <script src="https://telegram.org/js/telegram-web-app.js"></script>
  <style>
    :root {
      --bg: #0b0f17;
      --panel: #131a26;
      --border: #243044;
      --text: #e6edf7;
      --muted: #8fa1b8;
      --green: #16a34a;
      --green-soft: rgba(22, 163, 74, 0.16);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: Inter, system-ui, -apple-system, sans-serif;
      background: var(--bg);
      color: var(--text);
      padding: 16px;
    }
    .wrap { max-width: 1200px; margin: 0 auto; }
    .top {
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
      gap: 12px; margin-bottom: 18px;
    }
    h1 { margin: 0; font-size: 1.3rem; }
    .sub { color: var(--muted); font-size: 0.85rem; }
    .badge {
      padding: 6px 12px; border-radius: 999px; font-weight: 700; font-size: 0.8rem;
      border: 1px solid var(--border);
    }
    .live { background: var(--green-soft); color: #4ade80; border-color: rgba(74, 222, 128, 0.35); }
    .sim { background: rgba(217, 119, 6, 0.18); color: #fbbf24; }
    .grid {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 10px; margin-bottom: 18px;
    }
    .card {
      background: var(--panel); border: 1px solid var(--border);
      border-radius: 12px; padding: 12px;
    }
    .label { color: var(--muted); font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.04em; }
    .val { font-size: 1.2rem; font-weight: 700; margin-top: 4px; }
    .pos { color: #4ade80; }
    .neg { color: #f87171; }
    .panel {
      background: var(--panel); border: 1px solid var(--border);
      border-radius: 12px; padding: 14px; margin-bottom: 14px;
    }
    .panel h2 { margin: 0 0 10px; font-size: 1rem; }
    table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
    th, td { padding: 8px 6px; border-bottom: 1px solid var(--border); text-align: left; }
    th { color: var(--muted); font-weight: 600; font-size: 0.75rem; }
    .bar-wrap {
      width: 90px; height: 8px; background: #1e293b; border-radius: 999px; overflow: hidden;
    }
    .bar-fill { height: 100%; background: linear-gradient(90deg, #2563eb, #16a34a); }
    .kv {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: 8px; font-size: 0.82rem;
    }
    .kv div { background: #0e1420; padding: 8px; border-radius: 8px; border: 1px solid #1d2738; }
    code { color: #93c5fd; }
    .table-scroll { overflow-x: auto; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>Scanner Trading VIP Fabio</h1>
        <div class="sub" id="meta">Caricamento stato...</div>
      </div>
      <div class="badge sim" id="modeBadge">STATO</div>
    </div>

    <div class="grid">
      <div class="card"><div class="label">Saldo BingX</div><div class="val" id="balance">-</div></div>
      <div class="card"><div class="label">Segnali Attivi</div><div class="val" id="activeCount">0</div></div>
      <div class="card"><div class="label">Win Rate Oggi</div><div class="val" id="winrate">0.0%</div></div>
      <div class="card"><div class="label">ROE Oggi</div><div class="val" id="roe">0.00%</div></div>
      <div class="card"><div class="label">TP1 / TP2 / TP3</div><div class="val" id="tps">0 / 0 / 0</div></div>
      <div class="card"><div class="label">SL Colpiti</div><div class="val" id="sls">0</div></div>
    </div>

    <div class="panel">
      <h2>Segnali Attivi &amp; Avanzamento Target</h2>
      <div class="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Asset</th>
              <th>Lato</th>
              <th>Conf.</th>
              <th>Entry</th>
              <th>TP1/TP2/TP3</th>
              <th>SL</th>
              <th>ROE</th>
              <th>Avanzamento</th>
              <th>Stato</th>
            </tr>
          </thead>
          <tbody id="signalsBody">
            <tr><td colspan="9" class="sub">Nessun segnale attivo</td></tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="panel">
      <h2>Configurazione Render (Segreti Mascherati)</h2>
      <div class="kv" id="envGrid"></div>
    </div>
  </div>

  <script>
    if (window.Telegram && window.Telegram.WebApp) {
      const tg = window.Telegram.WebApp;
      tg.ready();
      tg.expand();
    }

    function fmt(n) {
      if (n === null || n === undefined || Number.isNaN(Number(n))) return "-";
      const v = Number(n);
      if (v >= 1000) return v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      if (v >= 1) return v.toFixed(4);
      return v.toFixed(6);
    }

    async function refreshState() {
      try {
        const res = await fetch("/api/state", { cache: "no-store" });
        const d = await res.json();

        const badge = document.getElementById("modeBadge");
        if (d.config.bingx.live_trading) {
          badge.textContent = "LIVE TRADING ATTIVO";
          badge.className = "badge live";
        } else {
          badge.textContent = "SOLO SEGNALI";
          badge.className = "badge sim";
        }

        document.getElementById("meta").textContent =
          `Servizio: ${d.config.render.service} · TF: ${d.config.trading.timeframe} · Agg.: ${new Date().toLocaleTimeString()}`;

        document.getElementById("balance").textContent = `${Number(d.balance_usdt || 0).toFixed(2)} USDT`;
        document.getElementById("activeCount").textContent = d.active_signals.length;

        const st = d.daily_stats;
        const closed = (st.wins || 0) + (st.losses || 0);
        const wr = closed > 0 ? ((st.wins / closed) * 100).toFixed(1) : "0.0";
        document.getElementById("winrate").textContent = `${wr}%`;

        const roeEl = document.getElementById("roe");
        const roe = Number(st.total_roe_pct || 0);
        roeEl.textContent = `${roe >= 0 ? "+" : ""}${roe.toFixed(2)}%`;
        roeEl.className = `val ${roe >= 0 ? "pos" : "neg"}`;

        document.getElementById("tps").textContent = `${st.tp1_hits} / ${st.tp2_hits} / ${st.tp3_hits}`;
        document.getElementById("sls").textContent = st.sl_hits;

        const tbody = document.getElementById("signalsBody");
        if (!d.active_signals.length) {
          tbody.innerHTML = '<tr><td colspan="9" class="sub">Nessun segnale attivo</td></tr>';
        } else {
          tbody.innerHTML = d.active_signals.map(s => {
            const roeClass = s.roe_pct >= 0 ? "pos" : "neg";
            const pct = Math.max(0, Math.min(100, s.progress_pct || 0));
            return `
              <tr>
                <td><strong>${s.symbol}</strong></td>
                <td>${s.direction}</td>
                <td>${s.confidence}%</td>
                <td><code>${fmt(s.price)}</code></td>
                <td><code>${fmt(s.tp1)} / ${fmt(s.tp2)} / ${fmt(s.tp3)}</code></td>
                <td><code>${fmt(s.sl)}</code></td>
                <td class="${roeClass}">${s.roe_pct >= 0 ? "+" : ""}${s.roe_pct.toFixed(2)}%</td>
                <td>
                  <div class="bar-wrap"><div class="bar-fill" style="width:${pct}%"></div></div>
                  <span class="sub">${pct.toFixed(1)}%</span>
                </td>
                <td>${s.status || "IN CORSO"}</td>
              </tr>
            `;
          }).join("");
        }

        const envGrid = document.getElementById("envGrid");
        const items = [
          ["API Key", d.config.bingx.api_key],
          ["Secret Key", d.config.bingx.secret_key],
          ["Telegram Token", d.config.telegram.token],
          ["Signal Chat ID", d.config.telegram.signal_chat_id],
          ["Rischio / Leva", `${d.config.trading.risk_per_trade_pct}% / ${d.config.trading.default_leverage}x`],
          ["Max Trade Aperti", d.config.trading.max_open_trades],
          ["Report UTC", d.config.report.utc],
          ["Chiavi Extra Render", d.config.extra_env_keys.length],
        ];
        envGrid.innerHTML = items.map(([k, v]) => `<div><div class="label">${k}</div><code>${v}</code></div>`).join("");
      } catch (e) {
        document.getElementById("meta").textContent = "Errore aggiornamento /api/state";
      }
    }

    refreshState();
    setInterval(refreshState, 10000);
  </script>
</body>
</html>
"""
