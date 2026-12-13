const express = require('express');
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const app = express();
const PORT = process.env.PORT || 3000;

const DATA_DIR = path.join(__dirname, 'data');
const STATE_FILE = path.join(DATA_DIR, 'state.json');
const LOGS_FILE = path.join(DATA_DIR, 'logs.json');

const LIVE_API_ENABLED = process.env.LIVE_API_ENABLED === 'true';
const API_KEY = process.env.EXCHANGE_API_KEY || '';
const API_SECRET = process.env.EXCHANGE_API_SECRET || '';
const EXCHANGE_BASE_URL = (process.env.EXCHANGE_BASE_URL || '').replace(/\/+$/, '');
const DEFAULT_SYMBOL = process.env.DEFAULT_SYMBOL || 'BTCUSDT';

const TIERS = {
  1: { name: 'Tier 1', minPoints: 0, annualTarget: '15–25%', profitFeePct: 25, lossCompPct: 0, maxAllocCap: 10 },
  2: { name: 'Tier 2', minPoints: 1500, annualTarget: '20–30%', profitFeePct: 23, lossCompPct: 1, maxAllocCap: 12 },
  3: { name: 'Tier 3', minPoints: 5000, annualTarget: '25–35%', profitFeePct: 22, lossCompPct: 2, maxAllocCap: 15 },
  4: { name: 'Tier 4', minPoints: 12000, annualTarget: '30–45%', profitFeePct: 21, lossCompPct: 3.5, maxAllocCap: 18 },
  5: { name: 'Tier 5', minPoints: 25000, annualTarget: '40–55%', profitFeePct: 20, lossCompPct: 5, maxAllocCap: 20 },
};

const MARKETS = [
  { symbol: 'BTCUSDT', sector: 'Crypto' },
  { symbol: 'ETHUSDT', sector: 'Crypto' },
  { symbol: 'SOLUSDT', sector: 'Crypto' },
  { symbol: 'FLUOUSD', sector: 'FLUO / Crypto' },
  { symbol: 'EURUSD', sector: 'Forex' },
  { symbol: 'XAUUSD', sector: 'Commodities' },
  { symbol: 'SPX500', sector: 'Indices' },
];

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
      autoMode: false,
      tradingBalance: 1000,
      reserveFund: 250,
      totalProfit: 0,
      winTrades: 0,
      totalTrades: 0,
      tradingPoints: 1800,
      tradingBankCredits: 3,
      maxAllocationPercent: 10,
      stopLossPercent: 2.0,
      takeProfitPercent: 4.5,
      autoCompound: true,
      pendingSignals: [
        {
          id: `sig-init-${Date.now()}`,
          symbol: DEFAULT_SYMBOL,
          sector: 'Crypto',
          side: 'BUY',
          amountUsd: 100,
          expectedReturnPct: 2.4,
          confidence: 86,
          expiresAt: Date.now() + 120000,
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

function computeTier(points) {
  const p = Number(points || 0);
  if (p >= TIERS[5].minPoints) return { level: 5, ...TIERS[5] };
  if (p >= TIERS[4].minPoints) return { level: 4, ...TIERS[4] };
  if (p >= TIERS[3].minPoints) return { level: 3, ...TIERS[3] };
  if (p >= TIERS[2].minPoints) return { level: 2, ...TIERS[2] };
  return { level: 1, ...TIERS[1] };
}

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

function generateNewSignal(state, forcedMarket = null) {
  const tier = computeTier(state.tradingPoints);
  const market = forcedMarket || MARKETS[Math.floor(Math.random() * MARKETS.length)];
  const side = Math.random() >= 0.45 ? 'BUY' : 'SELL';
  const effectiveAllocCap = Math.min(state.maxAllocationPercent || 10, tier.maxAllocCap);
  const maxUsd = Math.max(10, Number((state.tradingBalance * (effectiveAllocCap / 100)).toFixed(2)));
  const amountUsd = Math.min(maxUsd, Number((Math.max(10, state.tradingBalance * 0.08)).toFixed(2)));
  const expectedReturnPct = Number((1.4 + Math.random() * 3.1).toFixed(2));
  const confidence = Math.floor(79 + Math.random() * 18);

  return {
    id: `sig-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
    symbol: market.symbol,
    sector: market.sector,
    side,
    amountUsd,
    expectedReturnPct,
    confidence,
    expiresAt: Date.now() + 120000,
    createdAt: new Date().toISOString(),
  };
}

function purgeExpiredSignals(state) {
  const now = Date.now();
  const before = state.pendingSignals.length;
  state.pendingSignals = state.pendingSignals.filter((s) => !s.expiresAt || s.expiresAt > now);
  const expiredCount = before - state.pendingSignals.length;
  if (expiredCount > 0) {
    appendLog('SIGNAL_EXPIRED', `${expiredCount} notifica 1-Click scaduta e rimossa`);
  }
  return expiredCount;
}

async function settleTrade(state, signal, sourceTag = '1CLICK') {
  const tier = computeTier(state.tradingPoints);
  const realExec = await executeRealExchangeOrder(signal);

  const isWin = Math.random() < 0.78;
  const grossPnl = isWin
    ? Number((signal.amountUsd * (signal.expectedReturnPct / 100)).toFixed(2))
    : Number((-signal.amountUsd * ((state.stopLossPercent || 2.0) / 100) * 0.5).toFixed(2));

  // AlgosOne 2026: commissione solo sui trade profittevoli; metà va al Reserve Fund, metà alle operazioni
  const fee = grossPnl > 0 ? Number((grossPnl * (tier.profitFeePct / 100)).toFixed(2)) : 0;
  const reserveAddition = fee > 0 ? Number((fee * 0.5).toFixed(2)) : 0;

  let netPnl = grossPnl > 0 ? Number((grossPnl - fee).toFixed(2)) : grossPnl;
  let compensationUsed = 0;

  // Compensazione parziale sulle perdite dal Reserve Fund in base al Tier
  if (netPnl < 0 && tier.lossCompPct > 0 && state.reserveFund > 0) {
    const desiredComp = Number((Math.abs(grossPnl) * (tier.lossCompPct / 100)).toFixed(2));
    compensationUsed = Math.min(state.reserveFund, desiredComp);
    state.reserveFund = Number((state.reserveFund - compensationUsed).toFixed(2));
    netPnl = Number((netPnl + compensationUsed).toFixed(2));
  }

  state.totalProfit = Number((state.totalProfit + netPnl).toFixed(2));
  if (state.autoCompound) {
    state.tradingBalance = Number((state.tradingBalance + netPnl).toFixed(2));
    if (reserveAddition > 0) {
      state.reserveFund = Number((state.reserveFund + reserveAddition).toFixed(2));
    }
  } else if (reserveAddition > 0) {
    state.reserveFund = Number((state.reserveFund + reserveAddition).toFixed(2));
  }

  // Accredito Trading Points e crediti Trading-Bank
  const earnedPoints = Math.max(25, Math.round(signal.amountUsd * 1.2 + (isWin ? 80 : 15)));
  state.tradingPoints = Number(state.tradingPoints || 0) + earnedPoints;
  if (isWin && state.totalTrades % 3 === 0) {
    state.tradingBankCredits = Number(state.tradingBankCredits || 0) + 1;
  }

  state.totalTrades += 1;
  if (netPnl >= 0) state.winTrades += 1;
  state.pendingSignals = state.pendingSignals.filter((s) => s.id !== signal.id);
  writeState(state);

  const newTier = computeTier(state.tradingPoints);
  const log = appendLog(
    realExec.live ? `LIVE_${sourceTag}` : `TRADE_${sourceTag}`,
    `${signal.side} ${signal.symbol} [${signal.sector}] ($${signal.amountUsd}) -> Netto ${netPnl >= 0 ? '+' : ''}$${netPnl} (Fee $${fee}, Comp. $${compensationUsed}, +${earnedPoints} pts) [${realExec.live ? `Order ${realExec.orderId}` : 'Simulato'}]`,
    { signal, netPnl, fee, compensationUsed, earnedPoints, tier: newTier.level, live: realExec.live }
  );

  return { ok: true, netPnl, fee, compensationUsed, earnedPoints, live: realExec.live, log };
}

setInterval(async () => {
  try {
    const state = readState();
    purgeExpiredSignals(state);
    if (state.autoMode) {
      const autoSig = generateNewSignal(state);
      await settleTrade(state, autoSig, 'AUTO');
    } else if (state.pendingSignals.length < 3) {
      const nextSig = generateNewSignal(state);
      state.pendingSignals.push(nextSig);
      writeState(state);
      appendLog('NEW_1CLICK_SIGNAL', `Nuova notifica 1-Click: ${nextSig.side} ${nextSig.symbol} ($${nextSig.amountUsd})`);
    } else {
      writeState(state);
    }
  } catch (err) {
    appendLog('ENGINE_ERROR', `Errore ciclo motore AI: ${err.message}`);
  }
}, 20000);

app.get('/api/state', (req, res) => {
  const state = readState();
  purgeExpiredSignals(state);
  writeState(state);

  const tier = computeTier(state.tradingPoints);
  const winRate = state.totalTrades > 0
    ? Number(((state.winTrades / state.totalTrades) * 100).toFixed(1))
    : 82.0;

  res.json({
    ...state,
    tier,
    tiersCatalog: TIERS,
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
  const tier = computeTier(state.tradingPoints);

  if (typeof autoMode === 'boolean') {
    state.autoMode = autoMode;
  }
  if (typeof autoCompound === 'boolean') {
    state.autoCompound = autoCompound;
  }
  if (maxAllocationPercent !== undefined && !Number.isNaN(Number(maxAllocationPercent))) {
    state.maxAllocationPercent = Math.min(tier.maxAllocCap, Math.max(1, Number(maxAllocationPercent)));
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
  appendLog('SETTINGS_UPDATED', 'Parametri AlgosOne 2026 aggiornati', {
    autoMode: state.autoMode,
    maxAllocationPercent: state.maxAllocationPercent,
    stopLossPercent: state.stopLossPercent,
    takeProfitPercent: state.takeProfitPercent,
    autoCompound: state.autoCompound,
  });

  res.json({ ok: true, state });
});

app.post('/api/signals/generate', (req, res) => {
  const state = readState();
  const sig = generateNewSignal(state);
  state.pendingSignals.push(sig);
  writeState(state);
  appendLog('SIGNAL_CREATED', `Nuovo segnale generato: ${sig.side} ${sig.symbol} ($${sig.amountUsd})`);
  res.json({ ok: true, signal: sig, state });
});

app.post('/api/signals/:id/decision', async (req, res) => {
  const { id } = req.params;
  const { approve } = req.body || {};
  const state = readState();
  purgeExpiredSignals(state);
  const signal = state.pendingSignals.find((s) => s.id === id);

  if (!signal) {
    writeState(state);
    return res.status(404).json({ ok: false, error: 'Segnale non trovato o scaduto' });
  }

  if (!approve) {
    state.pendingSignals = state.pendingSignals.filter((s) => s.id !== id);
    writeState(state);
    appendLog('SIGNAL_DISMISSED', `Segnale 1-Click ${signal.symbol} (${signal.side}) rifiutato`);
    return res.json({ ok: true, dismissed: true, state: readState() });
  }

  try {
    const result = await settleTrade(state, signal, '1CLICK');
    res.json({ ...result, state: readState() });
  } catch (err) {
    appendLog('API_ORDER_ERROR', `Errore ordine 1-Click ${signal.symbol}: ${err.message}`);
    res.status(500).json({ ok: false, error: err.message });
  }
});

app.post('/api/trading-bank/execute', async (req, res) => {
  const state = readState();
  if ((state.tradingBankCredits || 0) <= 0) {
    return res.status(400).json({ ok: false, error: 'Nessun credito Trading-Bank disponibile' });
  }

  state.tradingBankCredits -= 1;
  const sig = generateNewSignal(state);
  sig.amountUsd = Number((sig.amountUsd * 1.25).toFixed(2));

  try {
    const result = await settleTrade(state, sig, 'TRADING_BANK');
    res.json({ ...result, state: readState() });
  } catch (err) {
    appendLog('TRADING_BANK_ERROR', `Errore Trading-Bank: ${err.message}`);
    res.status(500).json({ ok: false, error: err.message });
  }
});

app.post('/api/trade/fluo', async (req, res) => {
  const state = readState();
  const tier = computeTier(state.tradingPoints);
  const effectiveAllocCap = Math.min(state.maxAllocationPercent || 10, tier.maxAllocCap);
  const maxAllowedUsd = Math.max(15, Number((state.tradingBalance * (effectiveAllocCap / 100)).toFixed(2)));
  const requestedAmount = req.body && Number(req.body.amountUsd);

  const tradeUsd =
    Number.isFinite(requestedAmount) && requestedAmount >= 15
      ? Math.min(requestedAmount, maxAllowedUsd)
      : Math.min(maxAllowedUsd, Math.max(15, Number((state.tradingBalance * 0.08).toFixed(2))));

  const signal = {
    id: `fluo-${Date.now()}`,
    symbol: 'FLUOUSD',
    sector: 'FLUO / Crypto',
    side: 'BUY',
    amountUsd: tradeUsd,
    expectedReturnPct: state.takeProfitPercent || 4.5,
    confidence: 89,
    expiresAt: Date.now() + 120000,
    createdAt: new Date().toISOString(),
  };

  try {
    const result = await settleTrade(state, signal, 'FLUO_TRADE');
    res.json({ ...result, tradeUsd, state: readState() });
  } catch (err) {
    appendLog('FLUO_TRADE_ERROR', `Errore trade FLUO investimento: ${err.message}`);
    res.status(500).json({ ok: false, error: err.message });
  }
});

app.listen(PORT, () => {
  ensureStorage();
  console.log(`AlgosOne 2026 + FLUO Dashboard attiva sulla porta ${PORT}`);
});
