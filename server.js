const express = require('express');
const cors = require('cors');
const fs = require('fs');
const path = require('path');
const {
  Connection,
  Keypair,
  PublicKey,
  Transaction
} = require('@solana/web3.js');
const {
  getOrCreateAssociatedTokenAccount,
  createTransferInstruction
} = require('@solana/spl-token');

const app = express();
const PORT = process.env.PORT || 3000;

const FLUO_MINT_ADDRESS = (process.env.FLUO_MINT_ADDRESS || 'So11111111111111111111111111111111111111112').trim();
const FLUO_DECIMALS = Math.min(9, Math.max(0, Number(process.env.FLUO_DECIMALS || 6)));
const SOLANA_RPC_URL = (process.env.SOLANA_RPC_URL || 'https://api.mainnet-beta.solana.com').trim();
const OWNER_WALLET_ADDRESS = (process.env.OWNER_WALLET_ADDRESS || '').trim();
const SOL_MINT = 'So11111111111111111111111111111111111111112';
const MIN_JOIN_USD = 50;
const OWNER_PROFIT_SHARE_PCT = Math.min(80, Math.max(0, Number(process.env.OWNER_PROFIT_SHARE_PCT || 10)));

const DATA_DIR = path.join(__dirname, 'data');
const USERS_DIR = path.join(DATA_DIR, 'users');
const GLOBAL_FILE = path.join(DATA_DIR, 'global-state.json');
const EVENTS_FILE = path.join(DATA_DIR, 'event-logs.json');

app.use(cors());
app.use(express.json());
app.use(express.static(path.join(__dirname, 'public')));

const PLANS = {
  ONE_MONTH: {
    id: 'ONE_MONTH',
    name: '1-Month Plan',
    commitment: '1 Mese',
    profitAccess: 'Giornaliero su Checking Balance',
    style: 'Ibrido (più 1-Click + Auto-Trades)',
    canWithdrawEarly: true
  },
  STANDARD: {
    id: 'STANDARD',
    name: 'Standard Plan',
    commitment: 'Flessibile',
    profitAccess: 'Liquido fin dal Giorno 1',
    style: 'Ibrido (maggiore automazione Auto-AI)',
    canWithdrawEarly: true
  },
  HIGH_YIELD: {
    id: 'HIGH_YIELD',
    name: 'High-Yield Plan',
    commitment: 'Lungo Termine (Maturity)',
    profitAccess: 'Compounding automatico fino a scadenza',
    style: '100% Automatizzato (zero conferme manuali)',
    canWithdrawEarly: false
  }
};

const TIERS = [
  { level: 1, name: 'Tier 1 • Entry', minUsd: 50, autoTradesDay: 2, oneClickDay: 3, profitFeePct: 25, lossRefundPct: 0, tapMultiplier: 1.0, apyRange: '15% - 25%' },
  { level: 2, name: 'Tier 2 • Growth', minUsd: 500, autoTradesDay: 3, oneClickDay: 4, profitFeePct: 22, lossRefundPct: 5, tapMultiplier: 1.5, apyRange: '25% - 35%' },
  { level: 3, name: 'Tier 3 • Advanced', minUsd: 2500, autoTradesDay: 4, oneClickDay: 6, profitFeePct: 18, lossRefundPct: 12, tapMultiplier: 2.0, apyRange: '35% - 50%' },
  { level: 4, name: 'Tier 4 • Pro AI', minUsd: 10000, autoTradesDay: 6, oneClickDay: 9, profitFeePct: 15, lossRefundPct: 20, tapMultiplier: 3.0, apyRange: '50% - 75%' },
  { level: 5, name: 'Tier 5 • Elite Whale', minUsd: 50000, autoTradesDay: 10, oneClickDay: 12, profitFeePct: 12, lossRefundPct: 35, tapMultiplier: 5.0, apyRange: '75% - 120%' }
];

const MULTI_ASSET_POOL = [
  { asset: 'FLUO / SOL', sector: 'Crypto (Solana)' },
  { asset: 'SOL / USDT', sector: 'Crypto' },
  { asset: 'BTC / USD', sector: 'Crypto' },
  { asset: 'EUR / USD', sector: 'Forex' },
  { asset: 'NVDA / USD', sector: 'Azioni' },
  { asset: 'XAU / USD', sector: 'Materie Prime' },
  { asset: 'NAS100', sector: 'Indici' }
];

function ensureDirs() {
  if (!fs.existsSync(DATA_DIR)) fs.mkdirSync(DATA_DIR, { recursive: true });
  if (!fs.existsSync(USERS_DIR)) fs.mkdirSync(USERS_DIR, { recursive: true });
}

function loadEvents() {
  ensureDirs();
  try {
    if (fs.existsSync(EVENTS_FILE)) return JSON.parse(fs.readFileSync(EVENTS_FILE, 'utf8'));
  } catch (e) {
    console.error(e.message);
  }
  return [];
}

function recordEvent(type, detail, wallet = null, meta = {}) {
  const logs = loadEvents();
  logs.unshift({
    id: 'EVT-' + Date.now().toString().slice(-6) + '-' + Math.floor(Math.random() * 90 + 10),
    type,
    detail,
    wallet: wallet || 'Non connesso',
    meta,
    createdAt: new Date().toISOString()
  });
  if (logs.length > 250) logs.pop();
  fs.writeFileSync(EVENTS_FILE, JSON.stringify(logs, null, 2), 'utf8');
  return logs[0];
}

function loadGlobal() {
  ensureDirs();
  try {
    if (fs.existsSync(GLOBAL_FILE)) {
      return {
        reserveFundGlobalUsd: 48920450,
        ownerRevenueGlobalUsd: 0,
        ownerTotalClaimedUsd: 0,
        ownerPayouts: [],
        lastSolUsd: 185.4,
        lastFluoUsd: 0.07787,
        ...JSON.parse(fs.readFileSync(GLOBAL_FILE, 'utf8'))
      };
    }
  } catch (e) {
    console.error(e.message);
  }
  return {
    reserveFundGlobalUsd: 48920450,
    ownerRevenueGlobalUsd: 0,
    ownerTotalClaimedUsd: 0,
    ownerPayouts: [],
    lastSolUsd: 185.4,
    lastFluoUsd: 0.07787
  };
}

function saveGlobal(g) {
  ensureDirs();
  fs.writeFileSync(GLOBAL_FILE, JSON.stringify(g, null, 2), 'utf8');
}

let globalState = loadGlobal();

function sanitizeWallet(raw) {
  if (!raw || typeof raw !== 'string') return 'guest-session';
  return raw.replace(/[^a-zA-Z0-9_-]/g, '').slice(0, 64) || 'guest-session';
}

function getWalletKey(req) {
  return sanitizeWallet(req.headers['x-wallet-address'] || req.query.wallet || req.body?.walletAddress);
}

function defaultUser(key) {
  return {
    walletAddress: key === 'guest-session' ? null : key,
    memberName: null,
    registeredAt: null,
    onChainSol: 0,
    onChainFluo: 0,
    lastClaimSignature: null,
    planType: 'STANDARD',
    autoCompound: true,
    botActive: true,
    checkingBalanceUsd: 50.00,
    tradingBalanceUsd: 0.00,
    totalProfitUsd: 0.00,
    ownerProfitContributedUsd: 0.00,
    tapPointsPending: 0,
    totalTapsCount: 0,
    dailyQuotaUsed: { auto: 0, oneClick: 0 },
    pendingOneClick: [],
    tradeHistory: [],
    tokenOrders: []
  };
}

function getUserPath(key) {
  return path.join(USERS_DIR, `${sanitizeWallet(key)}.json`);
}

function loadUser(key) {
  ensureDirs();
  const cleanKey = sanitizeWallet(key);
  const p = getUserPath(cleanKey);
  try {
    if (fs.existsSync(p)) return { ...defaultUser(cleanKey), ...JSON.parse(fs.readFileSync(p, 'utf8')) };
  } catch (e) {
    console.error(e.message);
  }
  const fresh = defaultUser(cleanKey);
  saveUser(cleanKey, fresh);
  return fresh;
}

function saveUser(key, data) {
  ensureDirs();
  fs.writeFileSync(getUserPath(key), JSON.stringify(data, null, 2), 'utf8');
}

function resolveTier(tradingBalance) {
  let active = TIERS[0];
  for (const t of TIERS) {
    if (tradingBalance >= t.minUsd) active = t;
  }
  return active;
}

function computeTradeSizeUsd(tradingBalanceUsd) {
  const scaled = Number((tradingBalanceUsd * 0.35).toFixed(2));
  return Math.min(tradingBalanceUsd, Math.max(15, scaled));
}

function getTreasuryKeypair() {
  const raw = process.env.TREASURY_PRIVATE_KEY_JSON;
  if (!raw) return null;
  try {
    const arr = JSON.parse(raw);
    if (!Array.isArray(arr) || arr.length !== 64) return null;
    return Keypair.fromSecretKey(Uint8Array.from(arr));
  } catch {
    return null;
  }
}

async function sendSplFluoOnChain(recipientAddress, amountUi) {
  const treasury = getTreasuryKeypair();
  if (!treasury) {
    return { sent: false, reason: 'TREASURY_PRIVATE_KEY_JSON non configurata' };
  }
  if (!FLUO_MINT_ADDRESS || FLUO_MINT_ADDRESS === SOL_MINT) {
    return { sent: false, reason: 'FLUO_MINT_ADDRESS non impostato su un mint SPL reale' };
  }

  const connection = new Connection(SOLANA_RPC_URL, 'confirmed');
  const mintPubkey = new PublicKey(FLUO_MINT_ADDRESS);
  const recipientPubkey = new PublicKey(recipientAddress);

  const sourceAta = await getOrCreateAssociatedTokenAccount(
    connection,
    treasury,
    mintPubkey,
    treasury.publicKey
  );

  const destAta = await getOrCreateAssociatedTokenAccount(
    connection,
    treasury,
    mintPubkey,
    recipientPubkey
  );

  const rawUnits = BigInt(Math.round(Number(amountUi) * Math.pow(10, FLUO_DECIMALS)));
  if (rawUnits <= 0n) {
    return { sent: false, reason: 'Importo raw inferiore a 1 unità base' };
  }

  const tx = new Transaction().add(
    createTransferInstruction(
      sourceAta.address,
      destAta.address,
      treasury.publicKey,
      rawUnits
    )
  );

  const signature = await connection.sendTransaction(tx, [treasury], { skipPreflight: false });
  await connection.confirmTransaction(signature, 'confirmed');
  return { sent: true, signature };
}

async function fetchMarket() {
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
      saveGlobal(globalState);
    }

    return {
      solUsd,
      fluoUsd,
      fluoInSol,
      minJoinUsd: MIN_JOIN_USD,
      ownerProfitSharePct: OWNER_PROFIT_SHARE_PCT,
      ownerWalletAddress: OWNER_WALLET_ADDRESS,
      mintAddress: FLUO_MINT_ADDRESS,
      onChainClaimEnabled: Boolean(getTreasuryKeypair() && FLUO_MINT_ADDRESS && FLUO_MINT_ADDRESS !== SOL_MINT),
      rpcUrl: SOLANA_RPC_URL
    };
  } catch {
    return {
      solUsd: globalState.lastSolUsd || 185.4,
      fluoUsd: globalState.lastFluoUsd || 0.07787,
      fluoInSol: 0.00042,
      minJoinUsd: MIN_JOIN_USD,
      ownerProfitSharePct: OWNER_PROFIT_SHARE_PCT,
      ownerWalletAddress: OWNER_WALLET_ADDRESS,
      mintAddress: FLUO_MINT_ADDRESS,
      onChainClaimEnabled: Boolean(getTreasuryKeypair() && FLUO_MINT_ADDRESS && FLUO_MINT_ADDRESS !== SOL_MINT),
      rpcUrl: SOLANA_RPC_URL
    };
  }
}

function executeTradeForUser(user, assetObj, direction, mode) {
  if (user.tradingBalanceUsd < MIN_JOIN_USD) {
    return { error: `Servono almeno $${MIN_JOIN_USD} nel Trading Balance per eseguire trade.` };
  }
  const tier = resolveTier(user.tradingBalanceUsd);
  const amountUsd = computeTradeSizeUsd(user.tradingBalanceUsd);
  const isWin = Math.random() < 0.85;
  const pct = isWin ? (0.045 + Math.random() * 0.065) : -(0.015 + Math.random() * 0.02);

  const grossPnl = Number((amountUsd * pct).toFixed(2));
  let feeUsd = 0;
  let refundUsd = 0;
  let ownerCutUsd = 0;

  if (grossPnl > 0) {
    ownerCutUsd = Number((grossPnl * (OWNER_PROFIT_SHARE_PCT / 100)).toFixed(2));
    const remainingAfterOwner = Math.max(0, Number((grossPnl - ownerCutUsd).toFixed(2)));
    feeUsd = Number((remainingAfterOwner * (tier.profitFeePct / 100)).toFixed(2));
    globalState.ownerRevenueGlobalUsd = Number((globalState.ownerRevenueGlobalUsd + ownerCutUsd).toFixed(2));
    globalState.reserveFundGlobalUsd = Number((globalState.reserveFundGlobalUsd + feeUsd * 0.5).toFixed(2));
    user.ownerProfitContributedUsd = Number((user.ownerProfitContributedUsd + ownerCutUsd).toFixed(2));
    saveGlobal(globalState);
  } else {
    refundUsd = Number((Math.abs(grossPnl) * (tier.lossRefundPct / 100)).toFixed(2));
    globalState.reserveFundGlobalUsd = Number((globalState.reserveFundGlobalUsd - refundUsd).toFixed(2));
    saveGlobal(globalState);
  }

  const netPnl = Number((grossPnl - ownerCutUsd - feeUsd + refundUsd).toFixed(2));
  user.totalProfitUsd = Number((user.totalProfitUsd + netPnl).toFixed(2));

  if (user.planType === 'HIGH_YIELD' || (user.planType === 'STANDARD' && user.autoCompound)) {
    user.tradingBalanceUsd = Number(Math.max(0, user.tradingBalanceUsd + netPnl).toFixed(2));
  } else {
    user.checkingBalanceUsd = Number(Math.max(0, user.checkingBalanceUsd + netPnl).toFixed(2));
  }

  user.tradeHistory.unshift({
    id: 'TRD-' + Math.floor(10000 + Math.random() * 90000),
    asset: assetObj.asset,
    sector: assetObj.sector,
    direction,
    amountUsd,
    grossPnl,
    ownerCutUsd,
    feeUsd,
    refundUsd,
    netPnl,
    mode: refundUsd > 0 ? `${mode} (RIMBORSO)` : mode,
    timestamp: new Date().toLocaleTimeString('it-IT')
  });
  if (user.tradeHistory.length > 35) user.tradeHistory.pop();
  return { ok: true };
}

setInterval(() => {
  ensureDirs();
  const files = fs.readdirSync(USERS_DIR).filter(f => f.endsWith('.json'));
  const now = Date.now();

  for (const file of files) {
    const key = file.replace('.json', '');
    const user = loadUser(key);
    user.pendingOneClick = user.pendingOneClick.filter(item => item.expiresAt > now);

    if (user.botActive && user.tradingBalanceUsd >= MIN_JOIN_USD) {
      const tier = resolveTier(user.tradingBalanceUsd);
      const pick = MULTI_ASSET_POOL[Math.floor(Math.random() * MULTI_ASSET_POOL.length)];
      const dir = Math.random() > 0.35 ? 'LONG' : 'SHORT';

      if (user.planType === 'HIGH_YIELD') {
        if (user.dailyQuotaUsed.auto < tier.autoTradesDay + tier.oneClickDay) {
          user.dailyQuotaUsed.auto += 1;
          executeTradeForUser(user, pick, dir, 'AUTO-HIGH-YIELD');
        }
      } else {
        if (user.pendingOneClick.length < 3 && user.dailyQuotaUsed.oneClick < tier.oneClickDay) {
          user.dailyQuotaUsed.oneClick += 1;
          user.pendingOneClick.unshift({
            id: '1CLK-' + now.toString().slice(-5) + '-' + Math.floor(Math.random() * 99),
            confidence: Math.floor(81 + Math.random() * 14),
            tradeAmountUsd: computeTradeSizeUsd(user.tradingBalanceUsd),
            expiresAt: now + 90000,
            createdAt: new Date().toLocaleTimeString('it-IT'),
            hiddenAsset: pick,
            hiddenDir: dir
          });
        } else if (user.dailyQuotaUsed.auto < tier.autoTradesDay) {
          user.dailyQuotaUsed.auto += 1;
          executeTradeForUser(user, pick, dir, 'AUTO-AI');
        }
      }
    }
    saveUser(key, user);
  }
}, 14000);

app.post('/api/register', (req, res) => {
  const { memberName, walletAddress, planType } = req.body || {};
  const targetKey = sanitizeWallet(walletAddress || `member-${Date.now().toString().slice(-6)}`);
  const user = loadUser(targetKey);
  user.walletAddress = targetKey;
  if (memberName && String(memberName).trim()) user.memberName = String(memberName).trim().slice(0, 60);
  if (!user.registeredAt) user.registeredAt = new Date().toISOString();
  if (planType && PLANS[planType]) user.planType = planType;
  saveUser(targetKey, user);

  recordEvent('REGISTRAZIONE', `Profilo registrato${user.memberName ? ' (' + user.memberName + ')' : ''}`, targetKey);
  res.json({ ok: true, walletKey: targetKey, user });
});

app.post('/api/events/log', (req, res) => {
  const { type, detail, walletAddress, meta } = req.body || {};
  const evt = recordEvent(
    String(type || 'EVENTO').slice(0, 40),
    String(detail || 'Evento registrato').slice(0, 240),
    walletAddress ? sanitizeWallet(walletAddress) : null,
    meta && typeof meta === 'object' ? meta : {}
  );
  res.json({ ok: true, event: evt });
});

app.get('/api/events', (req, res) => {
  res.json({ events: loadEvents() });
});

app.get('/api/state', async (req, res) => {
  const key = getWalletKey(req);
  const user = loadUser(key);
  const now = Date.now();
  user.pendingOneClick = user.pendingOneClick.filter(item => item.expiresAt > now);
  saveUser(key, user);

  const market = await fetchMarket();
  const tier = resolveTier(user.tradingBalanceUsd);
  const nextTier = TIERS.find(t => t.level === tier.level + 1) || null;

  res.json({
    market,
    reserveFundGlobalUsd: globalState.reserveFundGlobalUsd,
    ownerRevenueGlobalUsd: globalState.ownerRevenueGlobalUsd,
    ownerTotalClaimedUsd: globalState.ownerTotalClaimedUsd,
    ownerPayouts: globalState.ownerPayouts || [],
    tier,
    nextTier,
    allTiers: TIERS,
    plans: PLANS,
    recentEvents: loadEvents().slice(0, 30),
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

app.post('/api/owner/claim', (req, res) => {
  const targetWallet = (req.body?.ownerWallet || OWNER_WALLET_ADDRESS || '').trim();
  const amount = Number(req.body?.amount);
  const available = globalState.ownerRevenueGlobalUsd;

  if (available <= 0) {
    return res.status(400).json({ error: 'Nessun profitto accumulato per il titolare al momento.' });
  }

  const claimAmt = (!amount || amount <= 0 || amount > available) ? available : Number(amount.toFixed(2));
  globalState.ownerRevenueGlobalUsd = Number((available - claimAmt).toFixed(2));
  globalState.ownerTotalClaimedUsd = Number(((globalState.ownerTotalClaimedUsd || 0) + claimAmt).toFixed(2));

  const payoutRecord = {
    id: 'PAY-' + Date.now().toString().slice(-6),
    amountUsd: claimAmt,
    destinationWallet: targetWallet || 'Non impostato',
    timestamp: new Date().toLocaleTimeString('it-IT')
  };
  globalState.ownerPayouts = [payoutRecord, ...(globalState.ownerPayouts || [])].slice(0, 30);
  saveGlobal(globalState);

  recordEvent(
    'INCASSO_TITOLARE',
    `Registrato incasso titolare di $${claimAmt.toFixed(2)} verso ${payoutRecord.destinationWallet}`,
    targetWallet || null
  );

  res.json({
    ok: true,
    claimedUsd: claimAmt,
    payout: payoutRecord,
    ownerRevenueGlobalUsd: globalState.ownerRevenueGlobalUsd,
    ownerTotalClaimedUsd: globalState.ownerTotalClaimedUsd
  });
});

app.post('/api/wallet/connect', (req, res) => {
  const key = sanitizeWallet(req.body.walletAddress);
  const user = loadUser(key);
  user.walletAddress = key;
  if (!user.registeredAt) user.registeredAt = new Date().toISOString();
  user.onChainSol = Number(req.body.onChainSol || 0);
  user.onChainFluo = Number(req.body.onChainFluo || 0);
  saveUser(key, user);
  recordEvent('WALLET_CONNESSO', `Connessione wallet verificata (${user.onChainSol.toFixed(4)} SOL)`, key);
  res.json({ ok: true, user });
});

app.post('/api/funds/transfer', (req, res) => {
  const key = getWalletKey(req);
  const user = loadUser(key);
  const { action, amount } = req.body;
  const val = Number(amount);

  if (!val || val <= 0) return res.status(400).json({ error: 'Importo non valido' });

  if (action === 'DEPOSIT_TO_CHECKING') {
    if (val < MIN_JOIN_USD) return res.status(400).json({ error: `Minimo di adesione e deposito: $${MIN_JOIN_USD}.` });
    user.checkingBalanceUsd = Number((user.checkingBalanceUsd + val).toFixed(2));
  } else if (action === 'ALLOCATE_TO_TRADING') {
    if (user.checkingBalanceUsd < val) return res.status(400).json({ error: 'Checking Balance insufficiente' });
    if (user.tradingBalanceUsd + val < MIN_JOIN_USD) {
      return res.status(400).json({ error: `Alloca almeno $${MIN_JOIN_USD} nel Trading Balance.` });
    }
    user.checkingBalanceUsd = Number((user.checkingBalanceUsd - val).toFixed(2));
    user.tradingBalanceUsd = Number((user.tradingBalanceUsd + val).toFixed(2));
  } else if (action === 'WITHDRAW_TO_CHECKING') {
    if (user.planType === 'HIGH_YIELD') {
      return res.status(400).json({ error: 'Nel piano High-Yield i fondi sono bloccati fino a scadenza.' });
    }
    if (user.tradingBalanceUsd < val) return res.status(400).json({ error: 'Trading Balance insufficiente' });
    user.tradingBalanceUsd = Number((user.tradingBalanceUsd - val).toFixed(2));
    user.checkingBalanceUsd = Number((user.checkingBalanceUsd + val).toFixed(2));
  }

  saveUser(key, user);
  recordEvent('FONDI', `${action}: $${val.toFixed(2)}`, key);
  res.json({ ok: true, user });
});

app.post('/api/one-click/:id/approve', (req, res) => {
  const key = getWalletKey(req);
  const user = loadUser(key);
  const idx = user.pendingOneClick.findIndex(p => p.id === req.params.id);
  if (idx === -1) return res.status(404).json({ error: 'Notifica scaduta o già approvata' });

  const item = user.pendingOneClick[idx];
  user.pendingOneClick.splice(idx, 1);
  const result = executeTradeForUser(user, item.hiddenAsset, item.hiddenDir, '1-CLICK');
  if (result.error) return res.status(400).json({ error: result.error });

  saveUser(key, user);
  res.json({ ok: true, user });
});

app.post('/api/pool-trade', (req, res) => {
  const key = getWalletKey(req);
  const user = loadUser(key);
  const pick = MULTI_ASSET_POOL[Math.floor(Math.random() * MULTI_ASSET_POOL.length)];
  const dir = Math.random() > 0.4 ? 'LONG' : 'SHORT';
  const result = executeTradeForUser(user, pick, dir, 'TRADING POOL');
  if (result.error) return res.status(400).json({ error: result.error });

  saveUser(key, user);
  res.json({ ok: true, user });
});

app.post('/api/tap/sync', (req, res) => {
  const key = getWalletKey(req);
  const user = loadUser(key);
  const taps = Math.min(150, Math.max(0, Math.floor(Number(req.body.taps) || 0)));
  if (taps > 0) {
    const tier = resolveTier(user.tradingBalanceUsd);
    const earned = Number((taps * 0.25 * tier.tapMultiplier).toFixed(2));
    user.tapPointsPending = Number((user.tapPointsPending + earned).toFixed(2));
    user.totalTapsCount += taps;
    saveUser(key, user);
  }
  res.json({ ok: true, tapPointsPending: user.tapPointsPending, totalTapsCount: user.totalTapsCount });
});

app.post('/api/tap/claim', async (req, res) => {
  const key = getWalletKey(req);
  const user = loadUser(key);
  if (!user.walletAddress) {
    recordEvent('TAP_CLAIM_ERRORE', 'Tentativo riscatto FLUO senza wallet registrato');
    return res.status(400).json({ error: 'Collega o registra prima il wallet Solana.' });
  }
  if (user.tapPointsPending <= 0) {
    recordEvent('TAP_CLAIM_ERRORE', 'Tentativo riscatto con 0 FLUO pendenti', user.walletAddress);
    return res.status(400).json({ error: 'Nessun FLUO da riscattare.' });
  }

  const amountToClaim = Number(user.tapPointsPending.toFixed(2));
  let onChainTx = null;
  let onChainError = null;

  try {
    const sentRes = await sendSplFluoOnChain(user.walletAddress, amountToClaim);
    if (sentRes.sent) {
      onChainTx = sentRes.signature;
      user.lastClaimSignature = onChainTx;
    } else {
      onChainError = sentRes.reason;
    }
  } catch (err) {
    onChainError = err.message;
  }

  user.onChainFluo = Number((user.onChainFluo + amountToClaim).toFixed(2));
  user.tapPointsPending = 0;
  saveUser(key, user);

  if (onChainTx) {
    recordEvent(
      'TAP_CLAIM_ONCHAIN',
      `Inviati +${amountToClaim} FLUO su Solana • Tx: ${onChainTx.slice(0, 12)}...`,
      user.walletAddress,
      { signature: onChainTx, amount: amountToClaim }
    );
  } else {
    recordEvent(
      'TAP_CLAIM_LOG',
      `Registrati +${amountToClaim} FLUO (invio on-chain non attivo: ${onChainError || 'verifica env'})`,
      user.walletAddress,
      { amount: amountToClaim, reason: onChainError }
    );
  }

  res.json({
    ok: true,
    claimed: amountToClaim,
    onChainFluo: user.onChainFluo,
    signature: onChainTx,
    onChainError
  });
});

app.get('/api/jupiter/quote', async (req, res) => {
  try {
    const { side, amount } = req.query;
    const num = Number(amount);
    if (!num || num <= 0) return res.status(400).json({ error: 'Importo non valido' });

    const inputMint = side === 'SELL' ? FLUO_MINT_ADDRESS : SOL_MINT;
    const outputMint = side === 'SELL' ? SOL_MINT : FLUO_MINT_ADDRESS;
    const decimals = side === 'SELL' ? FLUO_DECIMALS : 9;
    const rawAmount = Math.round(num * Math.pow(10, decimals));

    const r = await fetch(`https://quote-api.jup.ag/v6/quote?inputMint=${inputMint}&outputMint=${outputMint}&amount=${rawAmount}&slippageBps=100`);
    const quote = await r.json();
    res.json({ quote });
  } catch (e) {
    res.status(500).json({ error: 'Errore quote Jupiter: ' + e.message });
  }
});

app.post('/api/jupiter/swap', async (req, res) => {
  try {
    const { quoteResponse, userPublicKey, side, amount } = req.body;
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
    if (user.tokenOrders.length > 25) user.tokenOrders.pop();
    saveUser(userPublicKey, user);
    recordEvent('SWAP_JUPITER', `${side || 'BUY'} ${amount}`, userPublicKey);

    res.json(swapData);
  } catch (e) {
    res.status(500).json({ error: 'Errore swap Jupiter: ' + e.message });
  }
});

app.post('/api/settings', (req, res) => {
  const key = getWalletKey(req);
  const user = loadUser(key);
  const { planType, autoCompound, botActive } = req.body;
  if (planType && PLANS[planType]) user.planType = planType;
  if (typeof autoCompound === 'boolean') user.autoCompound = autoCompound;
  if (typeof botActive === 'boolean') user.botActive = botActive;
  saveUser(key, user);
  res.json({ ok: true, user });
});

app.listen(PORT, () => {
  console.log(`TOKEN FLUO SOLANA ENGINE attivo su porta ${PORT}`);
});
