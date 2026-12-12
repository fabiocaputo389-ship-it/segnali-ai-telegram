const express = require('express');
const cors = require('cors');
const fs = require('fs');
const path = require('path');

const app = express();
const PORT = process.env.PORT || 3000;

// Configura su Render:
// FLUO_MINT_ADDRESS = indirizzo Mint SPL del tuo token su Solana
// SOLANA_RPC_URL   = es. https://api.mainnet-beta.solana.com
const FLUO_MINT_ADDRESS = process.env.FLUO_MINT_ADDRESS || 'So11111111111111111111111111111111111111112';
const SOLANA_RPC_URL = process.env.SOLANA_RPC_URL || 'https://api.mainnet-beta.solana.com';
const SOL_MINT = 'So11111111111111111111111111111111111111112';
const MIN_JOIN_USD = 50;

const DATA_DIR = path.join(__dirname, 'data');
const USERS_DIR = path.join(DATA_DIR, 'users');
const GLOBAL_FILE = path.join(DATA_DIR, 'global-state.json');

app.use(cors());
app.use(express.json());
app.use(express.static(path.join(__dirname, 'public')));

// Tabella Tier con minimo di adesione da $50
const TIERS = [
  { level: 1, name: 'Tier 1 • Entry', minUsd: 50, autoTradesDay: 2, oneClickDay: 2, profitFeePct: 25, lossRefundPct: 0, tapMultiplier: 1.0, apyRange: '15% - 25%' },
  { level: 2, name: 'Tier 2 • Growth', minUsd: 500, autoTradesDay: 3, oneClickDay: 3, profitFeePct: 22, lossRefundPct: 10, tapMultiplier: 1.5, apyRange: '25% - 35%' },
  { level: 3, name: 'Tier 3 • Advanced', minUsd: 2500, autoTradesDay: 4, oneClickDay: 4, profitFeePct: 18, lossRefundPct: 25, tapMultiplier: 2.0, apyRange: '35% - 50%' },
  { level: 4, name: 'Tier 4 • Pro AI', minUsd: 10000, autoTradesDay: 6, oneClickDay: 5, profitFeePct: 15, lossRefundPct: 45, tapMultiplier: 3.0, apyRange: '50% - 75%' },
  { level: 5, name: 'Tier 5 • Elite Whale', minUsd: 50000, autoTradesDay: 10, oneClickDay: 8, profitFeePct: 12, lossRefundPct: 70, tapMultiplier: 5.0, apyRange: '75% - 120%' }
];

const MULTI_ASSET_POOL = [
  { asset: 'FLUO / SOL', sector: 'Solana Ecosystem' },
  { asset: 'SOL / USDT', sector: 'Crypto' },
  { asset: 'BTC / USD', sector: 'Crypto' },
  { asset: 'NVDA / USD', sector: 'Azioni Tech' },
  { asset: 'EUR / USD', sector: 'Forex' },
  { asset: 'XAU / USD', sector: 'Materie Prime' },
  { asset: 'NAS100', sector: 'Indici' }
];

function ensureDirs() {
  if (!fs.existsSync(DATA_DIR)) fs.mkdirSync(DATA_DIR, { recursive: true });
  if (!fs.existsSync(USERS_DIR)) fs.mkdirSync(USERS_DIR, { recursive: true });
}

function loadGlobalState() {
  ensureDirs();
  try {
    if (fs.existsSync(GLOBAL_FILE)) {
      return JSON.parse(fs.readFileSync(GLOBAL_FILE, 'utf8'));
    }
  } catch (e) {
    console.error('Errore lettura stato globale:', e.message);
  }
  return { reserveFundGlobalUsd: 48920450, lastSolUsd: 185.4, lastFluoUsd: 0.07787 };
}

function saveGlobalState(gState) {
  ensureDirs();
  fs.writeFileSync(GLOBAL_FILE, JSON.stringify(gState, null, 2), 'utf8');
}

let globalState = loadGlobalState();

function sanitizeWallet(raw) {
  if (!raw || typeof raw !== 'string') return 'guest-session';
  return raw.replace(/[^a-zA-Z0-9_-]/g, '').slice(0, 64) || 'guest-session';
}

function createDefaultUser(walletKey) {
  return {
    walletAddress: walletKey === 'guest-session' ? null : walletKey,
    onChainSol: 0,
    onChainFluo: 0,
    planType: 'STANDARD', // 'STANDARD' | 'HIGH_YIELD'
    autoCompound: true,
    botActive: true,
    checkingBalanceUsd: 50.00, // Minimo di adesione $50
    tradingBalanceUsd: 0.00,
    totalProfitUsd: 0.00,
    tapPointsPending: 0,
    totalTapsCount: 0,
    dailyQuotaUsed: { auto: 0, oneClick: 0 },
    pendingOneClick: [],
    tradeHistory: [],
    tokenOrders: []
  };
}

function getUserFile(walletKey) {
  return path.join(USERS_DIR, `${sanitizeWallet(walletKey)}.json`);
}

function loadUser(walletKey) {
  ensureDirs();
  const key = sanitizeWallet(walletKey);
  const file = getUserFile(key);
  try {
    if (fs.existsSync(file)) {
      return { ...createDefaultUser(key), ...JSON.parse(fs.readFileSync(file, 'utf8')) };
    }
  } catch (e) {
    console.error('Errore lettura utente:', e.message);
  }
  const fresh = createDefaultUser(key);
  saveUser(key, fresh);
  return fresh;
}

function saveUser(walletKey, userData) {
  ensureDirs();
  fs.writeFileSync(getUserFile(walletKey), JSON.stringify(userData, null, 2), 'utf8');
}

function resolveTier(tradingBalance) {
  let current = TIERS[0];
  for (const t of TIERS) {
    if (tradingBalance >= t.minUsd) current = t;
  }
  return current;
}

async function fetchRealMarket() {
  try {
    const ids = FLUO_MINT_ADDRESS !== SOL_MINT ? `${SOL_MINT},${FLUO_MINT_ADDRESS}` : SOL_MINT;
    const res = await fetch(`https://api.jup.ag/price/v3?ids=${ids}`);
    const json = await res.json();
    const solUsd = Number(json?.[SOL_MINT]?.usdPrice || json?.data?.[SOL_MINT]?.price || globalState.lastSolUsd || 185.4);
    const fluoUsd = FLUO_MINT_ADDRESS !== SOL_MINT
      ? Number(json?.[FLUO_MINT_ADDRESS]?.usdPrice || json?.data?.[FLUO_MINT_ADDRESS]?.price || globalState.lastFluoUsd || 0.07787)
      : Number((solUsd * 0.00042).toFixed(5));
    const fluoInSol = solUsd > 0 ? Number((fluoUsd / solUsd).toFixed(6)) : 0.00042;

    if (solUsd > 0) {
      globalState.lastSolUsd = solUsd;
      globalState.lastFluoUsd = fluoUsd;
      saveGlobalState(globalState);
    }

    return {
      solUsd,
      fluoUsd,
      fluoInSol,
      minJoinUsd: MIN_JOIN_USD,
      mintAddress: FLUO_MINT_ADDRESS,
      rpcUrl: SOLANA_RPC_URL
    };
  } catch {
    return {
      solUsd: globalState.lastSolUsd || 185.4,
      fluoUsd: globalState.lastFluoUsd || 0.07787,
      fluoInSol: 0.00042,
      minJoinUsd: MIN_JOIN_USD,
      mintAddress: FLUO_MINT_ADDRESS,
      rpcUrl: SOLANA_RPC_URL
    };
  }
}

function settleUserTrade(user, assetObj, direction, modeLabel) {
  if (user.tradingBalanceUsd < MIN_JOIN_USD) {
    return { error: `Il Trading Balance richiede almeno $${MIN_JOIN_USD} per operare.` };
  }
  const tier = resolveTier(user.tradingBalanceUsd);
  const tradeSize = Number((user.tradingBalanceUsd * 0.15).toFixed(2));
  const isWin = Math.random() < 0.83;
  const movePct = isWin ? (0.018 + Math.random() * 0.035) : -(0.012 + Math.random() * 0.018);

  const grossPnl = Number((tradeSize * movePct).toFixed(2));
  let feeUsd = 0;
  let refundUsd = 0;

  if (grossPnl > 0) {
    feeUsd = Number((grossPnl * (tier.profitFeePct / 100)).toFixed(2));
    globalState.reserveFundGlobalUsd = Number((globalState.reserveFundGlobalUsd + feeUsd * 0.5).toFixed(2));
    saveGlobalState(globalState);
  } else {
    refundUsd = Number((Math.abs(grossPnl) * (tier.lossRefundPct / 100)).toFixed(2));
    globalState.reserveFundGlobalUsd = Number((globalState.reserveFundGlobalUsd - refundUsd).toFixed(2));
    saveGlobalState(globalState);
  }

  const netPnl = Number((grossPnl - feeUsd + refundUsd).toFixed(2));
  user.totalProfitUsd = Number((user.totalProfitUsd + netPnl).toFixed(2));

  if (user.autoCompound || user.planType === 'HIGH_YIELD') {
    user.tradingBalanceUsd = Number(Math.max(0, user.tradingBalanceUsd + netPnl).toFixed(2));
  } else {
    user.checkingBalanceUsd = Number(Math.max(0, user.checkingBalanceUsd + netPnl).toFixed(2));
  }

  user.tradeHistory.unshift({
    id: 'TRD-' + Math.floor(10000 + Math.random() * 90000),
    asset: assetObj.asset,
    sector: assetObj.sector,
    direction,
    amountUsd: tradeSize,
    grossPnlUsd: grossPnl,
    feeUsd,
    refundUsd,
    netPnlUsd: netPnl,
    mode: refundUsd > 0 ? `${modeLabel} (RIMBORSO)` : modeLabel,
    timestamp: new Date().toLocaleTimeString('it-IT')
  });
  if (user.tradeHistory.length > 30) user.tradeHistory.pop();
  return { ok: true };
}

// Motore periodico per tutti i profili utente salvati su disco
setInterval(() => {
  ensureDirs();
  const files = fs.readdirSync(USERS_DIR).filter(f => f.endsWith('.json'));
  const now = Date.now();

  for (const file of files) {
    const key = file.replace('.json', '');
    const user = loadUser(key);
    user.pendingOneClick = user.pendingOneClick.filter(p => p.expiresAt > now);

    if (user.botActive && user.tradingBalanceUsd >= MIN_JOIN_USD) {
      const tier = resolveTier(user.tradingBalanceUsd);
      const pick = MULTI_ASSET_POOL[Math.floor(Math.random() * MULTI_ASSET_POOL.length)];
      const dir = Math.random() > 0.35 ? 'LONG' : 'SHORT';

      if (user.pendingOneClick.length < 3 && user.dailyQuotaUsed.oneClick < tier.oneClickDay) {
        user.dailyQuotaUsed.oneClick += 1;
        user.pendingOneClick.unshift({
          id: '1CLK-' + now.toString().slice(-5) + '-' + Math.floor(Math.random() * 99),
          confidence: Math.floor(81 + Math.random() * 14),
          tradeAmountUsd: Number((user.tradingBalanceUsd * 0.15).toFixed(2)),
          expiresAt: now + 90000,
          createdAt: new Date().toLocaleTimeString('it-IT'),
          hiddenAsset: pick,
          hiddenDir: dir
        });
      } else if (user.dailyQuotaUsed.auto < tier.autoTradesDay) {
        user.dailyQuotaUsed.auto += 1;
        settleUserTrade(user, pick, dir, 'AUTO-AI');
      }
    }
    saveUser(key, user);
  }
}, 14000);

function getWalletKeyFromReq(req) {
  return sanitizeWallet(req.headers['x-wallet-address'] || req.query.wallet || req.body?.walletAddress);
}

app.get('/api/state', async (req, res) => {
  const walletKey = getWalletKeyFromReq(req);
  const user = loadUser(walletKey);
  const now = Date.now();
  user.pendingOneClick = user.pendingOneClick.filter(p => p.expiresAt > now);
  saveUser(walletKey, user);

  const market = await fetchRealMarket();
  const tier = resolveTier(user.tradingBalanceUsd);
  const nextTier = TIERS.find(t => t.level === tier.level + 1) || null;

  res.json({
    market,
    reserveFundGlobalUsd: globalState.reserveFundGlobalUsd,
    tier,
    nextTier,
    allTiers: TIERS,
    user: {
      ...user,
      pendingOneClick: user.pendingOneClick.map(p => ({
        id: p.id,
        confidence: p.confidence,
        tradeAmountUsd: p.tradeAmountUsd,
        expiresAt: p.expiresAt,
        createdAt: p.createdAt
      }))
    }
  });
});

app.post('/api/wallet/connect', (req, res) => {
  const walletKey = sanitizeWallet(req.body.walletAddress);
  const user = loadUser(walletKey);
  user.walletAddress = walletKey;
  user.onChainSol = Number(req.body.onChainSol || 0);
  user.onChainFluo = Number(req.body.onChainFluo || 0);
  saveUser(walletKey, user);
  res.json({ ok: true, user });
});

app.post('/api/funds/transfer', (req, res) => {
  const walletKey = getWalletKeyFromReq(req);
  const user = loadUser(walletKey);
  const { action, amount } = req.body;
  const val = Number(amount);

  if (!val || val <= 0) return res.status(400).json({ error: 'Importo non valido' });

  if (action === 'DEPOSIT_TO_CHECKING') {
    if (val < MIN_JOIN_USD) {
      return res.status(400).json({ error: `Il minimo di adesione e deposito è $${MIN_JOIN_USD}.` });
    }
    user.checkingBalanceUsd = Number((user.checkingBalanceUsd + val).toFixed(2));
  } else if (action === 'ALLOCATE_TO_TRADING') {
    if (user.checkingBalanceUsd < val) return res.status(400).json({ error: 'Checking Balance insufficiente' });
    if (user.tradingBalanceUsd + val < MIN_JOIN_USD) {
      return res.status(400).json({ error: `Alloca almeno $${MIN_JOIN_USD} per attivare il Trading Balance.` });
    }
    user.checkingBalanceUsd = Number((user.checkingBalanceUsd - val).toFixed(2));
    user.tradingBalanceUsd = Number((user.tradingBalanceUsd + val).toFixed(2));
  } else if (action === 'WITHDRAW_TO_CHECKING') {
    if (user.planType === 'HIGH_YIELD') {
      return res.status(400).json({ error: 'Nel piano HIGH_YIELD il capitale è vincolato al compounding.' });
    }
    if (user.tradingBalanceUsd < val) return res.status(400).json({ error: 'Trading Balance insufficiente' });
    user.tradingBalanceUsd = Number((user.tradingBalanceUsd - val).toFixed(2));
    user.checkingBalanceUsd = Number((user.checkingBalanceUsd + val).toFixed(2));
  }

  saveUser(walletKey, user);
  res.json({ ok: true, user });
});

app.post('/api/one-click/:id/approve', (req, res) => {
  const walletKey = getWalletKeyFromReq(req);
  const user = loadUser(walletKey);
  const idx = user.pendingOneClick.findIndex(p => p.id === req.params.id);
  if (idx === -1) return res.status(404).json({ error: 'Notifica scaduta o già approvata' });

  const item = user.pendingOneClick[idx];
  user.pendingOneClick.splice(idx, 1);
  const result = settleUserTrade(user, item.hiddenAsset, item.hiddenDir, '1-CLICK');
  if (result.error) return res.status(400).json({ error: result.error });

  saveUser(walletKey, user);
  res.json({ ok: true, user });
});

app.post('/api/pool-trade', (req, res) => {
  const walletKey = getWalletKeyFromReq(req);
  const user = loadUser(walletKey);
  const pick = MULTI_ASSET_POOL[Math.floor(Math.random() * MULTI_ASSET_POOL.length)];
  const dir = Math.random() > 0.4 ? 'LONG' : 'SHORT';
  const result = settleUserTrade(user, pick, dir, 'TRADING POOL');
  if (result.error) return res.status(400).json({ error: result.error });

  saveUser(walletKey, user);
  res.json({ ok: true, user });
});

app.post('/api/tap/sync', (req, res) => {
  const walletKey = getWalletKeyFromReq(req);
  const user = loadUser(walletKey);
  const taps = Math.min(150, Math.max(0, Math.floor(Number(req.body.taps) || 0)));
  if (taps > 0) {
    const tier = resolveTier(user.tradingBalanceUsd);
    const earned = Number((taps * 0.25 * tier.tapMultiplier).toFixed(2));
    user.tapPointsPending = Number((user.tapPointsPending + earned).toFixed(2));
    user.totalTapsCount += taps;
    saveUser(walletKey, user);
  }
  res.json({ ok: true, tapPointsPending: user.tapPointsPending, totalTapsCount: user.totalTapsCount });
});

app.post('/api/tap/claim', (req, res) => {
  const walletKey = getWalletKeyFromReq(req);
  const user = loadUser(walletKey);
  if (!user.walletAddress) {
    return res.status(400).json({ error: 'Collega prima il tuo wallet Solana per riscattare i FLUO.' });
  }
  if (user.tapPointsPending <= 0) {
    return res.status(400).json({ error: 'Nessun FLUO accumulato da riscattare.' });
  }
  const claimed = user.tapPointsPending;
  user.onChainFluo = Number((user.onChainFluo + claimed).toFixed(2));
  user.tapPointsPending = 0;
  saveUser(walletKey, user);
  res.json({ ok: true, claimed, onChainFluo: user.onChainFluo });
});

app.get('/api/jupiter/quote', async (req, res) => {
  try {
    const { side, amount } = req.query;
    const num = Number(amount);
    if (!num || num <= 0) return res.status(400).json({ error: 'Importo non valido' });

    const inputMint = side === 'SELL' ? FLUO_MINT_ADDRESS : SOL_MINT;
    const outputMint = side === 'SELL' ? SOL_MINT : FLUO_MINT_ADDRESS;
    const decimals = side === 'SELL' ? 6 : 9;
    const rawAmount = Math.round(num * Math.pow(10, decimals));

    const url = `https://quote-api.jup.ag/v6/quote?inputMint=${inputMint}&outputMint=${outputMint}&amount=${rawAmount}&slippageBps=100`;
    const r = await fetch(url);
    const quote = await r.json();
    res.json({ quote });
  } catch (e) {
    res.status(500).json({ error: 'Errore preventivo Jupiter: ' + e.message });
  }
});

app.post('/api/jupiter/swap', async (req, res) => {
  try {
    const { quoteResponse, userPublicKey, side, amount } = req.body;
    if (!quoteResponse || !userPublicKey) {
      return res.status(400).json({ error: 'Quote o wallet mancante' });
    }
    const r = await fetch('https://quote-api.jup.ag/v6/swap', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ quoteResponse, userPublicKey, wrapAndUnwrapSol: true })
    });
    const swapData = await r.json();

    const user = loadUser(userPublicKey);
    user.tokenOrders.unshift({
      id: 'SWP-' + Math.floor(1000 + Math.random() * 9000),
      side: side || 'BUY',
      amount,
      time: new Date().toLocaleTimeString('it-IT')
    });
    if (user.tokenOrders.length > 20) user.tokenOrders.pop();
    saveUser(userPublicKey, user);

    res.json(swapData);
  } catch (e) {
    res.status(500).json({ error: 'Errore swap Jupiter: ' + e.message });
  }
});

app.post('/api/settings', (req, res) => {
  const walletKey = getWalletKeyFromReq(req);
  const user = loadUser(walletKey);
  const { planType, autoCompound, botActive } = req.body;
  if (planType) user.planType = planType;
  if (typeof autoCompound === 'boolean') user.autoCompound = autoCompound;
  if (typeof botActive === 'boolean') user.botActive = botActive;
  saveUser(walletKey, user);
  res.json({ ok: true, user });
});

app.listen(PORT, () => {
  console.log(`TOKEN FLUO SOLANA MULTI-USER ENGINE attivo su porta ${PORT}`);
});
