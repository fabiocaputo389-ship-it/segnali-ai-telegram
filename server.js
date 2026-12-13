const express = require('express');
const fs = require('fs');
const path = require('path');

const app = express();
const PORT = process.env.PORT || 3000;

const DATA_DIR = path.join(__dirname, 'data');
const STATE_FILE = path.join(DATA_DIR, 'state.json');
const LOGS_FILE = path.join(DATA_DIR, 'logs.json');

const OWNER_WALLET_ADDRESS = process.env.OWNER_WALLET_ADDRESS || 'AEfzvm...7dtw';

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
      walletAddress: OWNER_WALLET_ADDRESS,
      aiActive: true,
      selectedPlan: 'balanced',
      tier: 1,
      tradingBalance: 250,
      pendingFluo: 0,
      totalClaimedFluo: 0,
      tapCount: 0,
      multiplier: 1.0,
      ownerFeePercent: 10,
      solPriceUsd: 57.03,
      fluoPriceUsd: 0.00001,
      autoCompound: true,
      lastTradeAt: null,
      tradesExecuted: 0,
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
  fs.writeFileSync(LOGS_FILE, JSON.stringify(logs.slice(0, 200), null, 2));
  return entry;
}

function getTierForBalance(balance) {
  if (balance >= 50000) return 5;
  if (balance >= 10000) return 4;
  if (balance >= 2500) return 3;
  if (balance >= 500) return 2;
  return 1;
}

function runAutomatedTradeCycle() {
  const state = readState();
  if (!state.aiActive) return;

  const tradeSize = Math.max(15, Number((state.tradingBalance * 0.35).toFixed(2)));
  const planRateMap = {
    conservative: 0.008,
    balanced: 0.015,
    aggressive: 0.026,
  };
  const rate = planRateMap[state.selectedPlan] || 0.015;
  const grossProfit = Number((tradeSize * rate).toFixed(4));
  const ownerFee = Number((grossProfit * (state.ownerFeePercent / 100)).toFixed(4));
  const netProfit = Number((grossProfit - ownerFee).toFixed(4));

  if (state.autoCompound) {
    state.tradingBalance = Number((state.tradingBalance + netProfit).toFixed(2));
  } else {
    state.pendingFluo = Number((state.pendingFluo + netProfit * 1000).toFixed(2));
  }

  state.tier = getTierForBalance(state.tradingBalance);
  state.lastTradeAt = new Date().toISOString();
  state.tradesExecuted += 1;
  writeState(state);

  appendLog(
    'AI_TRADE',
    `Trade AI (${state.selectedPlan}) su $${tradeSize}: netto +$${netProfit} (fee titolare $${ownerFee})`,
    { tradeSize, netProfit, ownerFee, tier: state.tier }
  );
}

setInterval(() => {
  try {
    runAutomatedTradeCycle();
  } catch (err) {
    appendLog('ENGINE_ERROR', `Errore ciclo AI: ${err.message}`);
  }
}, 25000);

app.get('/api/state', (req, res) => {
  const state = readState();
  res.json({
    ...state,
    mode: 'withdrawal_address_only',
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

app.post('/api/wallet/connect', (req, res) => {
  const { walletAddress } = req.body || {};
  const state = readState();
  if (typeof walletAddress === 'string' && walletAddress.trim().length >= 6) {
    state.walletAddress = walletAddress.trim();
  }
  writeState(state);
  appendLog('WALLET_CONNECT', `Indirizzo di prelievo impostato: ${state.walletAddress}`);
  res.json({ ok: true, walletAddress: state.walletAddress });
});

app.post('/api/ai/toggle', (req, res) => {
  const state = readState();
  state.aiActive = !state.aiActive;
  writeState(state);
  appendLog('AI_TOGGLE', `Motore AI ${state.aiActive ? 'ATTIVATO' : 'IN PAUSA'}`);
  res.json({ ok: true, aiActive: state.aiActive });
});

app.post('/api/settings', (req, res) => {
  const { selectedPlan, tradingBalance, autoCompound, walletAddress } = req.body || {};
  const state = readState();

  if (typeof walletAddress === 'string' && walletAddress.trim().length >= 6) {
    state.walletAddress = walletAddress.trim();
  }
  if (selectedPlan && ['conservative', 'balanced', 'aggressive'].includes(selectedPlan)) {
    state.selectedPlan = selectedPlan;
  }
  if (typeof autoCompound === 'boolean') {
    state.autoCompound = autoCompound;
  }
  if (tradingBalance !== undefined && !Number.isNaN(Number(tradingBalance))) {
    const parsedBalance = Number(tradingBalance);
    if (parsedBalance < 50) {
      return res.status(400).json({ ok: false, error: 'Adesione minima consentita: $50' });
    }
    if (parsedBalance > 50000) {
      return res.status(400).json({ ok: false, error: 'Limite massimo Tier 5: $50.000' });
    }
    state.tradingBalance = Number(parsedBalance.toFixed(2));
    state.tier = getTierForBalance(state.tradingBalance);
  }

  writeState(state);
  appendLog('SETTINGS_UPDATE', 'Parametri aggiornati', {
    selectedPlan: state.selectedPlan,
    tradingBalance: state.tradingBalance,
    tier: state.tier,
    walletAddress: state.walletAddress,
  });
  res.json({ ok: true, state });
});

app.post('/api/trade/execute', (req, res) => {
  const state = readState();
  const tradeSize = Math.max(15, Number((state.tradingBalance * 0.35).toFixed(2)));
  const planRateMap = {
    conservative: 0.009,
    balanced: 0.017,
    aggressive: 0.028,
  };
  const rate = planRateMap[state.selectedPlan] || 0.017;
  const grossProfit = Number((tradeSize * rate).toFixed(4));
  const ownerFee = Number((grossProfit * (state.ownerFeePercent / 100)).toFixed(4));
  const netProfit = Number((grossProfit - ownerFee).toFixed(4));

  if (state.autoCompound) {
    state.tradingBalance = Number((state.tradingBalance + netProfit).toFixed(2));
  } else {
    state.pendingFluo = Number((state.pendingFluo + netProfit * 1000).toFixed(2));
  }

  state.tier = getTierForBalance(state.tradingBalance);
  state.lastTradeAt = new Date().toISOString();
  state.tradesExecuted += 1;
  writeState(state);

  const log = appendLog(
    'MANUAL_TRADE',
    `Trade eseguito su $${tradeSize} (${state.selectedPlan}): netto +$${netProfit}`,
    { tradeSize, netProfit, ownerFee, tier: state.tier }
  );

  res.json({ ok: true, state, log });
});

app.post('/api/tap', (req, res) => {
  const state = readState();
  const gain = Number((0.25 * state.multiplier).toFixed(2));
  state.tapCount += 1;
  state.pendingFluo = Number((state.pendingFluo + gain).toFixed(2));
  writeState(state);

  res.json({
    ok: true,
    gain,
    pendingFluo: state.pendingFluo,
    tapCount: state.tapCount,
    multiplier: state.multiplier,
  });
});

app.post('/api/tap/claim', (req, res) => {
  const state = readState();
  const recipient =
    (req.body && typeof req.body.walletAddress === 'string' && req.body.walletAddress.trim()) ||
    state.walletAddress ||
    OWNER_WALLET_ADDRESS;

  const amountToClaim = Number(state.pendingFluo || 0);
  if (amountToClaim <= 0) {
    return res.status(400).json({
      ok: false,
      error: 'Nessun saldo FLUO pendente da prelevare',
    });
  }

  state.pendingFluo = 0;
  state.totalClaimedFluo = Number((state.totalClaimedFluo + amountToClaim).toFixed(2));
  state.walletAddress = recipient;
  writeState(state);

  const log = appendLog(
    'WITHDRAWAL_RECORDED',
    `Prelievo di +${amountToClaim} FLUO registrato verso l'indirizzo ${recipient}`,
    { amount: amountToClaim, recipient }
  );

  return res.json({
    ok: true,
    claimedAmount: amountToClaim,
    recipient,
    message: `Prelievo di +${amountToClaim} FLUO registrato verso ${recipient}`,
    state,
    log,
  });
});

app.listen(PORT, () => {
  ensureStorage();
  console.log(`TOKEN FLUO SOLANA ENGINE attivo sulla porta ${PORT}`);
});
