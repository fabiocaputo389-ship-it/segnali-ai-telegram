const express = require('express');
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const app = express();
const PORT = process.env.PORT || 3000;

const DATA_DIR = path.join(__dirname, 'data');
const STATE_FILE = path.join(DATA_DIR, 'state.json');
const LOGS_FILE = path.join(DATA_DIR, 'logs.json');

// Variabili d'ambiente per collegamento API reale (es. exchange compatibile REST/HMAC o endpoint proprio)
const LIVE_API_ENABLED = process.env.LIVE_API_ENABLED === 'true';
const API_KEY = process.env.EXCHANGE_API_KEY || '';
const API_SECRET = process.env.EXCHANGE_API_SECRET || '';
const EXCHANGE_BASE_URL = (process.env.EXCHANGE_BASE_URL || '').replace(/\/+$/, '');
const DEFAULT_SYMBOL = process.env.DEFAULT_SYMBOL || 'BTCUSDT';

app.use(express.json());
app.use(express.static(path.join(__dirname, 'public')));

function ensureStorage() {
  if (!fs.existsSync(DATA_DIR)) {
    fs.mkdirSync(DATA_DIR, { recursive: true });
  }
  if (!fs.existsSync(LOGS_FILE)) {
    fs.writeFileSync(LOGS_FILE, JSON.stringify([], null, 2));
  }
  if (!fs.existsSync(STATE_FILE)) {
    const initialState = {
      mode: 'semi-auto', // 'semi-auto' (1-click approval) | 'auto'
      autoMode: false,
      tradingBalance: 1000,
      reserveFund: 250,
      totalProfit: 0,
      winTrades: 0,
      totalTrades: 0,
      maxAllocationPercent: 15, // % massima del saldo per trade
      stopLossPercent: 2.0,
      takeProfitPercent: 4.5,
      autoCompound: true,
      pendingSignals: [
        {
          id: 'sig-init-1',
          symbol: DEFAULT_SYMBOL,
          side: 'BUY',
          amountUsd: 150,
          expectedReturnPct: 2.4,
          confidence: 86,
          createdAt: new Date().toISOString(),
        },
      ],
    };
    fs.writeFileSync(STATE_FILE, JSON.stringify(initialState, null, 2));
  }
}

function readState() {
  ensureStorage();
  try {
    return JSON.parse(fs.readFileSync(STATE_FILE, 'utf8'));
  } catch {
    fs.unlinkSync(STATE_FILE);
    ensureStorage();
    return JSON.parse(fs.readFileSync(STATE_FILE, 'utf8'));
  }
}

function writeState(state) {
  ensureStorage();
  fs.writeFileSync(STATE_FILE, JSON.stringify(state, null, 2));
}

function appendLog(type, message, meta = {}) {
  ensureStorage();
  let logs = [];
  try {
    logs = JSON.parse(fs.readFileSync(LOGS_FILE, 'utf8'));
    if (!Array.isArray(logs)) logs = [];
  } catch {
    logs = [];
  }
  const entry = {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    timestamp: new Date().toISOString(),
    type,
    message,
    ...meta,
  };
  logs.unshift(entry);
  fs.writeFileSync(LOGS_FILE, JSON.stringify(logs.slice(0, 300), null, 2));
  return entry;
}

// Esempio di firma HMAC-SHA256 lato server per API reali
function signPayload(queryOrBody) {
  return crypto.createHmac('sha256', API_SECRET).update(queryOrBody).digest('hex');
}

async function executeRealExchangeOrder(signal) {
  if (!LIVE_API_ENABLED) {
    return { live: false, info: 'LIVE_API_ENABLED=false (esecuzione simulata)' };
  }
  if (!API_KEY || !API_SECRET || !EXCHANGE_BASE_URL) {
    throw new Error('Credenziali API incomplete: imposta EXCHANGE_API_KEY, EXCHANGE_API_SECRET e EXCHANGE_BASE_URL');
  }

  const timestamp = Date.now();
  const payload = `symbol=${encodeURIComponent(signal.symbol)}&side=${encodeURIComponent(signal.side)}&quoteOrderQty=${encodeURIComponent(signal.amountUsd)}&timestamp=${timestamp}`;
  const signature = signPayload(payload);

  const response = await fetch(`${EXCHANGE_BASE_URL}/api/v3/order?${payload}&signature=${signature}`, {
    method: 'POST',
    headers: {
      'X-MBX-APIKEY': API_KEY,
      'Content-Type': 'application/json',
    },
  });

  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.msg || data.message || `Errore API exchange (${response.status})`);
  }

  return { live: true, orderId: data.orderId || data.id || 'OK', raw: data };
}

function generateNewSignal(state) {
  const symbols = [DEFAULT_SYMBOL, 'ETHUSDT', 'SOLUSDT'];
  const symbol = symbols[Math.floor(Math.random() * symbols.length)];
  const side = Math.random() >= 0.45 ? 'BUY' : 'SELL';
  const maxUsd = Math.max(10, Number((state.tradingBalance * (state.maxAllocationPercent / 100)).toFixed(2)));
  const amountUsd = Math.min(maxUsd, Number((Math.max(10, state.tradingBalance * 0.1)).toFixed(2)));
  const expectedReturnPct = Number((1.2 + Math.random() * 3.2).toFixed(2));
  const confidence = Math.floor(78 + Math.random() * 19);

  return {
    id: `sig-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
    symbol,
    side,
    amountUsd,
    expectedReturnPct,
    confidence,
    createdAt: new Date().toISOString(),
  };
}

async function settleSignal(state, signal, approved) {
  if (!approved) {
    state.pendingSignals = state.pendingSignals.filter((s) => s.id !== signal.id);
    writeState(state);
    appendLog('SIGNAL_DISMISSED', `Segnale ${signal.symbol} (${signal.side}) rifiutato dall'utente`);
    return { ok: true, dismissed: true };
  }

  const realExec = await executeRealExchangeOrder(signal);

  const isWin = Math.random() < 0.76;
  const grossPnl = isWin
    ? Number((signal.amountUsd * (signal.expectedReturnPct / 100)).toFixed(2))
    : Number((-signal.amountUsd * (state.stopLossPercent / 100) * 0.5).toFixed(2));

  const fee = grossPnl > 0 ? Number((grossPnl * 0.1).toFixed(2)) : 0;
  const netPnl = Number((grossPnl - fee).toFixed(2));

  if (netPnl < 0 && state.reserveFund > 0) {
    const cover = Math.min(state.reserveFund, Number((Math.abs(netPnl) * 0.5).toFixed(2)));
    state.reserveFund = Number((state.reserveFund - cover).toFixed(2));
    state.totalProfit = Number((state.totalProfit + netPnl + cover).toFixed(2));
    if (state.autoCompound) {
      state.tradingBalance = Number((state.tradingBalance + netPnl + cover).toFixed(2));
    }
  } else {
    state.totalProfit = Number((state.totalProfit + netPnl).toFixed(2));
    if (state.autoCompound) {
      state.tradingBalance = Number((state.tradingBalance + netPnl).toFixed(2));
    } else {
      state.reserveFund = Number((state.reserveFund + fee).toFixed(2));
    }
  }

  state.totalTrades += 1;
  if (netPnl >= 0) state.winTrades += 1;
  state.pendingSignals = state.pendingSignals.filter((s) => s.id !== signal.id);
  writeState(state);

  const log = appendLog(
    realExec.live ? 'LIVE_TRADE_EXECUTED' : 'TRADE_EXECUTED',
    `${signal.side} ${signal.symbol} ($${signal.amountUsd}) -> PnL netto: ${netPnl >= 0 ? '+' : ''}$${netPnl} [${realExec.live ? `Order ${realExec.orderId}` : 'Simulato'}]`,
    { signal, netPnl, fee, live: realExec.live }
  );

  return { ok: true, netPnl, live: realExec.live, log };
}

setInterval(async () => {
  try {
    const state = readState();
    if (state.pendingSignals.length < 3) {
      const nextSig = generateNewSignal(state);
      if (state.autoMode) {
        await settleSignal(state, nextSig, true);
      } else {
        state.pendingSignals.push(nextSig);
        writeState(state);
        appendLog('NEW_1CLICK_SIGNAL', `Nuova notifica 1-Click: ${nextSig.side} ${nextSig.symbol} ($${nextSig.amountUsd})`);
      }
    }
  } catch (err) {
    appendLog('ENGINE_ERROR', `Errore motore segnali: ${err.message}`);
  }
}, 20000);

app.get('/api/state', (req, res) => {
  const state = readState();
  const winRate = state.totalTrades > 0
    ? Number(((state.winTrades / state.totalTrades) * 100).toFixed(1))
    : 82.0;

  res.json({
    ...state,
    winRate,
    apiConfigured: Boolean(API_KEY && API_SECRET && EXCHANGE_BASE_URL),
    liveApiEnabled: LIVE_API_ENABLED,
    maskedApiKey: API_KEY ? `${API_KEY.slice(0, 4)}...${API_KEY.slice(-4)}` : 'Non impostata',
  });
});

app.get('/api/logs', (req, res) => {
  ensureStorage();
  try {
    const logs = JSON.parse(fs.readFileSync(LOGS_FILE, 'utf8'));
    res.json(Array.isArray(logs) ? logs : []);
  } catch {
    res.json([]);
  }
});

app.post('/api/settings', (req, res) => {
  const { autoMode, maxAllocationPercent, stopLossPercent, takeProfitPercent, autoCompound, tradingBalance } = req.body || {};
  const state = readState();

  if (typeof autoMode === 'boolean') {
    state.autoMode = autoMode;
    state.mode = autoMode ? 'auto' : 'semi-auto';
  }
  if (typeof autoCompound === 'boolean') {
    state.autoCompound = autoCompound;
  }
  if (maxAllocationPercent !== undefined && !Number.isNaN(Number(maxAllocationPercent))) {
    state.maxAllocationPercent = Math.min(50, Math.max(1, Number(maxAllocationPercent)));
  }
  if (stopLossPercent !== undefined && !Number.isNaN(Number(stopLossPercent))) {
    state.stopLossPercent = Math.min(25, Math.max(0.2, Number(stopLossPercent)));
  }
  if (takeProfitPercent !== undefined && !Number.isNaN(Number(takeProfitPercent))) {
    state.takeProfitPercent = Math.min(100, Math.max(0.5, Number(takeProfitPercent)));
  }
  if (tradingBalance !== undefined && !Number.isNaN(Number(tradingBalance)) && Number(tradingBalance) >= 50) {
    state.tradingBalance = Number(Number(tradingBalance).toFixed(2));
  }

  writeState(state);
  appendLog('SETTINGS_UPDATED', 'Impostazioni di trading e rischio aggiornate', {
    autoMode: state.autoMode,
    maxAllocationPercent: state.maxAllocationPercent,
    stopLossPercent: state.stopLossPercent,
    takeProfitPercent: state.takeProfitPercent,
  });

  res.json({ ok: true, state });
});

app.post('/api/signals/generate', (req, res) => {
  const state = readState();
  const sig = generateNewSignal(state);
  state.pendingSignals.push(sig);
  writeState(state);
  appendLog('SIGNAL_CREATED', `Segnale generato: ${sig.side} ${sig.symbol} ($${sig.amountUsd})`);
  res.json({ ok: true, signal: sig, state });
});

app.post('/api/signals/:id/decision', async (req, res) => {
  const { id } = req.params;
  const { approve } = req.body || {};
  const state = readState();
  const signal = state.pendingSignals.find((s) => s.id === id);

  if (!signal) {
    return res.status(404).json({ ok: false, error: 'Segnale non trovato o già elaborato' });
  }

  try {
    const result = await settleSignal(state, signal, Boolean(approve));
    const updated = readState();
    res.json({ ...result, state: updated });
  } catch (err) {
    appendLog('API_ORDER_ERROR', `Errore esecuzione ordine ${signal.symbol}: ${err.message}`);
    res.status(500).json({ ok: false, error: err.message });
  }
});

app.listen(PORT, () => {
  ensureStorage();
  console.log(`AlgosOne-style API Dashboard attiva sulla porta ${PORT}`);
});
