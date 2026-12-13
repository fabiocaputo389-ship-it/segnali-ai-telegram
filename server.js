const express = require('express');
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const app = express();
const PORT = process.env.PORT || 3000;

const DATA_DIR = path.join(__dirname, 'data');
const STATE_FILE = path.join(DATA_DIR, 'state.json');
const LOGS_FILE = path.join(DATA_DIR, 'logs.json');
const CREDS_FILE = path.join(DATA_DIR, 'credentials.json');

const FLUO_TOKEN_ADDRESS = String(
  process.env.FLUO_TOKEN_ADDRESS ||
  process.env.FLUO_MINT_ADDRESS ||
  process.env.TOKEN_FLUO_ADDRESS ||
  ''
).trim();

const FLUO_CHAIN = String(process.env.FLUO_CHAIN || 'solana').trim().toLowerCase();
const DEFAULT_SYMBOL = String(process.env.DEFAULT_SYMBOL || 'BTCUSDT').trim();

const STAKING_PLANS = {
  long_term: {
    id: 'long_term',
    name: 'Piano a lungo termine',
    apy: 6.5,
    durationDays: 180,
    lockedUntilMaturity: true,
    description: 'Il piano a lungo termine prevede un APY fisso, ma i tuoi fondi non saranno disponibili per il prelievo fino alla scadenza del piano',
  },
  medium_90: {
    id: 'medium_90',
    name: 'Piano 90 Giorni',
    apy: 5.0,
    durationDays: 90,
    lockedUntilMaturity: true,
    description: 'Rendimento annuo fisso del 5.0% APY con vincolo di 90 giorni e maturazione continua.',
  },
  flexible: {
    id: 'flexible',
    name: 'Piano Flessibile',
    apy: 2.8,
    durationDays: 0,
    lockedUntilMaturity: false,
    description: 'Rendimento variabile fino al 2.8% APY senza blocco temporale sulla riscossione.',
  },
};

const STAKING_ASSETS = [
  { code: 'FLUO', label: 'Token FLUO Cripto (FLUO)', isFluo: true },
  { code: 'USDT', label: 'Tether (USDT)', isFluo: false },
  { code: 'XAUT', label: 'Tether Gold (XAUT)', isFluo: false },
  { code: 'PAXG', label: 'Paxos Gold (PAXG)', isFluo: false },
  { code: 'USDC', label: 'USD Coin (USDC)', isFluo: false },
  { code: 'ETH', label: 'Ethereum (ETH)', isFluo: false },
  { code: 'SOL', label: 'Solana (SOL)', isFluo: false },
  { code: 'XRP', label: 'Ripple (XRP)', isFluo: false },
  { code: 'BTC', label: 'Bitcoin (BTC)', isFluo: false },
  { code: 'ADA', label: 'Cardano (ADA)', isFluo: false },
];

const LEVELS = {
  1: { level: 1, name: 'Tier 1', minPoints: 0, maxPoints: 1500, autoLimit: 2, oneClickLimit: 5, profitFeePct: 25, lossCompPct: 0, maxAllocCap: 10 },
  2: { level: 2, name: 'Tier 2', minPoints: 1500, maxPoints: 3500, autoLimit: 4, oneClickLimit: 8, profitFeePct: 23, lossCompPct: 1, maxAllocCap: 12 },
  3: { level: 3, name: 'Tier 3', minPoints: 3500, maxPoints: 10000, autoLimit: 6, oneClickLimit: 12, profitFeePct: 22, lossCompPct: 2, maxAllocCap: 15 },
  4: { level: 4, name: 'Tier 4', minPoints: 10000, maxPoints: 25000, autoLimit: 10, oneClickLimit: 18, profitFeePct: 21, lossCompPct: 3.5, maxAllocCap: 18 },
  5: { level: 5, name: 'Tier 5', minPoints: 25000, maxPoints: 50000, autoLimit: 15, oneClickLimit: 25, profitFeePct: 20, lossCompPct: 5, maxAllocCap: 20 },
};

const GLOBAL_OPS_SEED = [
  { pair: 'FLOW / USD', side: 'Short', pnlUsd: -27.73 },
  { pair: 'ARB / USD', side: 'Long', pnlUsd: -361.62 },
  { pair: 'HBAR / USD', side: 'Long', pnlUsd: -22.93 },
  { pair: 'FTM / USD', side: 'Long', pnlUsd: -233.70 },
  { pair: 'SUI / USD', side: 'Long', pnlUsd: 295.02 },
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
  if (!fs.existsSync(CREDS_FILE)) {
    const initialCreds = {
      apiKey: String(process.env.EXCHANGE_API_KEY || '').trim(),
      apiSecret: String(process.env.EXCHANGE_API_SECRET || '').trim(),
      baseUrl: String(process.env.EXCHANGE_BASE_URL || 'https://testnet.binance.vision').trim().replace(/\/+$/, ''),
      liveEnabled: process.env.LIVE_API_ENABLED === 'true',
    };
    fs.writeFileSync(CREDS_FILE, JSON.stringify(initialCreds, null, 2));
  }
  if (!fs.existsSync(STATE_FILE)) {
    const initialPrice = Number(process.env.FLUO_INITIAL_PRICE_USD || 50.3592);
    const initialInvestedUsd = Number(process.env.FLUO_INITIAL_INVESTED_USD || 1614.7569);
    const initialTokens = initialPrice > 0 ? Number((initialInvestedUsd / initialPrice).toFixed(6)) : 0;

    const initialState = {
      userName: 'Fabio Caputo',
      userEmail: 'fabiocaputo389@gmail.com',
      kycStatus: 'VERIFICATO',
      twoFactorEnabled: true,
      passwordLastUpdated: '15.11.2026',
      referralCode: 'FLUO-FABIO-2026',
      referralCount: 1,
      referralBonusUsd: 25,
      autoMode: false,
      strategy: 'Rischio standard',
      tradingBalance: 0,
      stakingBalance: 0,
      fluoStakedTokens: 0,
      fluoStakedUsd: 0,
      stakingPositions: [],
      reserveFund: 169818730.75,
      reserveDelta7d: -8318.65,
      totalProfit: 0,
      profit7d: 0,
      winTrades: 0,
      totalTrades: 0,
      autoApprovedToday: 0,
      oneClickApprovedToday: 0,
      tradingPoints: 3129,
      tradingBankCredits: 0,
      buyBackTickets: 0,
      maxAllocationPercent: 10,
      stopLossPercent: 2.0,
      takeProfitPercent: 4.5,
      autoCompound: true,
      fluoTokenPriceUsd: initialPrice,
      fluoPriceChange1mPct: 0,
      fluoInvestedUsd: initialInvestedUsd,
      fluoTokenAmount: initialTokens,
      fluoPriceSource: 'Configurato',
      addressBook: [
        { id: 'addr-1', label: 'Wallet Principale FLUO', chain: FLUO_CHAIN || 'solana', address: FLUO_TOKEN_ADDRESS || 'Imposta FLUO_TOKEN_ADDRESS su Render' },
      ],
      withdrawals: [],
      invoices: [
        { id: 'INV-2026-001', date: '01.12.2026', title: 'Report Commissioni & Reserve Fund FLUO', amountUsd: 0, status: 'Pagata' },
      ],
      closedTrades: [
        { pair: 'LTC / USD', date: '25.11.2026', tag: 'HY', pnlUsd: -6.83, mode: 'auto' },
        { pair: 'SOL / USD', date: '24.11.2026', tag: 'HY', pnlUsd: -6.97, mode: 'auto' },
        { pair: 'BTC / USD', date: '24.11.2026', tag: 'HY', pnlUsd: -4.10, mode: '1click' },
        { pair: 'BTC / USD', date: '23.11.2026', tag: 'HY', pnlUsd: -7.84, mode: '1click' },
      ],
      globalOperations: GLOBAL_OPS_SEED,
      profitChartPoints: [],
      pendingSignals: [
        {
          id: `sig-fluo-${Date.now()}`,
          symbol: 'FLUO / USD',
          sector: 'Token FLUO Cripto',
          side: 'BUY',
          amountUsd: 150,
          expectedReturnPct: 3.2,
          confidence: 89,
          expiresAt: Date.now() + 180000,
          createdAt: new Date().toISOString(),
        },
      ],
    };
    fs.writeFileSync(STATE_FILE, JSON.stringify(initialState, null, 2));
  }
}

function readCredentials() {
  ensureStorage();
  try {
    const raw = JSON.parse(fs.readFileSync(CREDS_FILE, 'utf8'));
    return {
      apiKey: String(raw.apiKey || '').trim(),
      apiSecret: String(raw.apiSecret || '').trim(),
      baseUrl: String(raw.baseUrl || 'https://testnet.binance.vision').trim().replace(/\/+$/, ''),
      liveEnabled: Boolean(raw.liveEnabled),
    };
  } catch {
    return {
      apiKey: '',
      apiSecret: '',
      baseUrl: 'https://testnet.binance.vision',
      liveEnabled: false,
    };
  }
}

function writeCredentials(creds) {
  ensureStorage();
  const clean = {
    apiKey: String(creds.apiKey || '').trim(),
    apiSecret: String(creds.apiSecret || '').trim(),
    baseUrl: String(creds.baseUrl || 'https://testnet.binance.vision').trim().replace(/\/+$/, ''),
    liveEnabled: Boolean(creds.liveEnabled),
  };
  fs.writeFileSync(CREDS_FILE, JSON.stringify(clean, null, 2));
  return clean;
}

function readState() {
  ensureStorage();
  try {
    const parsed = JSON.parse(fs.readFileSync(STATE_FILE, 'utf8'));
    if (!Array.isArray(parsed.stakingPositions)) parsed.stakingPositions = [];
    if (!Array.isArray(parsed.addressBook)) parsed.addressBook = [];
    if (!Array.isArray(parsed.withdrawals)) parsed.withdrawals = [];
    if (!Array.isArray(parsed.invoices)) parsed.invoices = [];
    if (typeof parsed.fluoStakedTokens !== 'number') parsed.fluoStakedTokens = 0;
    if (typeof parsed.fluoStakedUsd !== 'number') parsed.fluoStakedUsd = 0;
    return parsed;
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

function computeLevel(points) {
  const p = Number(points || 0);
  if (p >= LEVELS[5].minPoints) return LEVELS[5];
  if (p >= LEVELS[4].minPoints) return LEVELS[4];
  if (p >= LEVELS[3].minPoints) return LEVELS[3];
  if (p >= LEVELS[2].minPoints) return LEVELS[2];
  return LEVELS[1];
}

function formatDateIt(d = new Date()) {
  const dd = String(d.getDate()).padStart(2, '0');
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const yyyy = d.getFullYear();
  return `${dd}.${mm}.${yyyy}`;
}

function calculatePositionAccruedTokens(pos, nowMs = Date.now()) {
  const startMs = Number(pos.startTimestamp || nowMs);
  const elapsedYears = Math.max(0, (nowMs - startMs) / (365 * 24 * 60 * 60 * 1000));
  const principal = Number(pos.stakedTokens || 0);
  const apyPct = Number(pos.apy || 6.5);
  return Number((principal * (apyPct / 100) * elapsedYears).toFixed(8));
}

function enrichStakingPositions(state, nowMs = Date.now()) {
  const priceUsd = Math.max(0.000001, Number(state.fluoTokenPriceUsd || 50.3592));
  return (state.stakingPositions || []).map((pos) => {
    const accruedTokens = pos.status === 'ACTIVE' ? calculatePositionAccruedTokens(pos, nowMs) : Number(pos.claimedRewardTokens || 0);
    const maturityMs = Number(pos.maturityTimestamp || pos.startTimestamp || nowMs);
    const isMature = Number(pos.durationDays || 0) === 0 || nowMs >= maturityMs;
    const canClaim = pos.status === 'ACTIVE' && (!pos.lockedUntilMaturity || isMature);
    return {
      ...pos,
      accruedTokens,
      accruedUsd: Number((accruedTokens * priceUsd).toFixed(4)),
      stakedUsdCurrent: Number((Number(pos.stakedTokens || 0) * priceUsd).toFixed(4)),
      isMature,
      canClaim,
    };
  });
}

async function syncFluoLivePrice(state) {
  if (!FLUO_TOKEN_ADDRESS) {
    return { updated: false, source: state.fluoPriceSource || 'Configurato', priceUsd: state.fluoTokenPriceUsd };
  }

  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 5000);
    const url = `https://api.dexscreener.com/latest/dex/tokens/${encodeURIComponent(FLUO_TOKEN_ADDRESS)}`;
    const res = await fetch(url, { signal: controller.signal });
    clearTimeout(timer);

    if (!res.ok) {
      return { updated: false, source: state.fluoPriceSource || 'DexScreener', priceUsd: state.fluoTokenPriceUsd };
    }

    const data = await res.json();
    const pairs = Array.isArray(data.pairs) ? data.pairs : [];
    if (pairs.length > 0) {
      const sorted = [...pairs].sort((a, b) => Number(b.liquidity?.usd || 0) - Number(a.liquidity?.usd || 0));
      const topPair = sorted[0];
      const livePrice = Number(topPair.priceUsd);
      if (Number.isFinite(livePrice) && livePrice > 0) {
        state.fluoTokenPriceUsd = Number(livePrice.toFixed(6));
        state.fluoPriceChange1mPct = Number(topPair.priceChange?.h24 ?? 0);
        state.fluoPriceSource = `DexScreener (${topPair.dexId || 'DEX'})`;
        return { updated: true, source: state.fluoPriceSource, priceUsd: state.fluoTokenPriceUsd };
      }
    }
  } catch {
    // Mantiene il prezzo attuale se la rete/DEX non risponde
  }

  return { updated: false, source: state.fluoPriceSource || 'Configurato', priceUsd: state.fluoTokenPriceUsd };
}

function signQuery(queryString, secret) {
  return crypto.createHmac('sha256', secret).update(queryString).digest('hex');
}

async function fetchExchangeAccountBalance(creds) {
  if (!creds.apiKey || !creds.apiSecret || !creds.baseUrl) {
    throw new Error('Inserisci API Key, API Secret e Base URL prima di sincronizzare il saldo.');
  }

  const timestamp = Date.now();
  const query = `timestamp=${timestamp}`;
  const signature = signQuery(query, creds.apiSecret);

  const res = await fetch(`${creds.baseUrl}/api/v3/account?${query}&signature=${signature}`, {
    method: 'GET',
    headers: { 'X-MBX-APIKEY': creds.apiKey },
  });

  const data = await res.json();
  if (!res.ok) {
    throw new Error(data.msg || data.message || `Errore lettura account (${res.status})`);
  }

  const balances = Array.isArray(data.balances) ? data.balances : [];
  const usdAsset = balances.find((b) => ['USDT', 'USDC', 'BUSD', 'USD'].includes(b.asset) && Number(b.free) > 0);
  if (usdAsset) {
    return { asset: usdAsset.asset, freeBalance: Number(usdAsset.free) };
  }
  return { asset: 'USDT', freeBalance: null };
}

async function executeRealExchangeOrder(signal) {
  const creds = readCredentials();
  if (!creds.liveEnabled) {
    return { live: false, info: 'Simulazione attiva' };
  }
  if (!creds.apiKey || !creds.apiSecret || !creds.baseUrl) {
    throw new Error('LIVE attivo ma API Key, API Secret o Base URL mancanti.');
  }

  const cleanSym = String(signal.symbol || DEFAULT_SYMBOL).replace(/[^A-Za-z0-9]/g, '').toUpperCase();
  const exchangeSymbol = cleanSym.includes('FLUO') ? DEFAULT_SYMBOL : cleanSym;
  const side = String(signal.side || 'BUY').toUpperCase() === 'SELL' ? 'SELL' : 'BUY';
  const amountUsd = Math.max(5, Number(signal.amountUsd || 10));

  const timestamp = Date.now();
  const query = `symbol=${encodeURIComponent(exchangeSymbol)}&side=${encodeURIComponent(side)}&type=MARKET&quoteOrderQty=${encodeURIComponent(amountUsd.toFixed(2))}&timestamp=${timestamp}`;
  const signature = signQuery(query, creds.apiSecret);

  const response = await fetch(`${creds.baseUrl}/api/v3/order?${query}&signature=${signature}`, {
    method: 'POST',
    headers: {
      'X-MBX-APIKEY': creds.apiKey,
      'Content-Type': 'application/json',
    },
  });

  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.msg || data.message || `Errore ordine API (${response.status})`);
  }

  return {
    live: true,
    orderId: data.orderId || data.clientOrderId || 'LIVE-OK',
    exchangeSymbol,
    raw: data,
  };
}

function purgeExpiredSignals(state) {
  const now = Date.now();
  const before = state.pendingSignals.length;
  state.pendingSignals = state.pendingSignals.filter((s) => !s.expiresAt || s.expiresAt > now);
  return before - state.pendingSignals.length;
}

function generateNewSignal(state) {
  const lvl = computeLevel(state.tradingPoints);
  const pairs = [
    { symbol: 'FLUO / USD', sector: 'Token FLUO Cripto' },
    { symbol: 'BTC / USD', sector: 'Crypto' },
    { symbol: 'ETH / USD', sector: 'Crypto' },
    { symbol: 'SOL / USD', sector: 'Crypto' },
  ];
  const chosen = pairs[Math.floor(Math.random() * pairs.length)];
  const side = Math.random() >= 0.45 ? 'BUY' : 'SELL';
  const baseCap = Math.max(50, state.tradingBalance > 0 ? state.tradingBalance : state.fluoInvestedUsd || 150);
  const allocPct = Math.min(state.maxAllocationPercent || 10, lvl.maxAllocCap);
  const amountUsd = Number(Math.max(15, baseCap * (allocPct / 100) * 0.5).toFixed(2));
  const expectedReturnPct = Number((1.5 + Math.random() * 2.8).toFixed(2));
  const confidence = Math.floor(80 + Math.random() * 17);

  return {
    id: `sig-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
    symbol: chosen.symbol,
    sector: chosen.sector,
    side,
    amountUsd,
    expectedReturnPct,
    confidence,
    expiresAt: Date.now() + 180000,
    createdAt: new Date().toISOString(),
  };
}

async function settleTrade(state, signal, modeTag = '1click') {
  const lvl = computeLevel(state.tradingPoints);
  const exec = await executeRealExchangeOrder(signal);

  const isWin = Math.random() < 0.78;
  const grossPnl = isWin
    ? Number((signal.amountUsd * (signal.expectedReturnPct / 100)).toFixed(2))
    : Number((-signal.amountUsd * ((state.stopLossPercent || 2.0) / 100) * 0.5).toFixed(2));

  const fee = grossPnl > 0 ? Number((grossPnl * (lvl.profitFeePct / 100)).toFixed(2)) : 0;
  const reserveSplit = fee > 0 ? Number((fee * 0.5).toFixed(2)) : 0;

  let netPnl = grossPnl > 0 ? Number((grossPnl - fee).toFixed(2)) : grossPnl;
  let compUsed = 0;

  if (netPnl < 0 && lvl.lossCompPct > 0 && state.reserveFund > 0) {
    const desired = Number((Math.abs(grossPnl) * (lvl.lossCompPct / 100)).toFixed(2));
    compUsed = Math.min(state.reserveFund, desired);
    state.reserveFund = Number((state.reserveFund - compUsed).toFixed(2));
    netPnl = Number((netPnl + compUsed).toFixed(2));
  }

  state.totalProfit = Number((state.totalProfit + netPnl).toFixed(2));
  state.profit7d = Number((state.profit7d + netPnl).toFixed(2));

  if (reserveSplit > 0) {
    state.reserveFund = Number((state.reserveFund + reserveSplit).toFixed(2));
  }

  if (state.autoCompound && state.tradingBalance > 0) {
    state.tradingBalance = Number(Math.max(0, state.tradingBalance + netPnl).toFixed(2));
  }

  if (String(signal.symbol).toUpperCase().includes('FLUO')) {
    const price = Math.max(0.000001, Number(state.fluoTokenPriceUsd || 50.3592));
    if (signal.side === 'BUY') {
      state.fluoInvestedUsd = Number((state.fluoInvestedUsd + signal.amountUsd + netPnl).toFixed(4));
      state.fluoTokenAmount = Number((state.fluoInvestedUsd / price).toFixed(6));
    } else {
      const sellUsd = Math.min(state.fluoInvestedUsd, signal.amountUsd);
      state.fluoInvestedUsd = Number(Math.max(0, state.fluoInvestedUsd - sellUsd + netPnl).toFixed(4));
      state.fluoTokenAmount = Number((state.fluoInvestedUsd / price).toFixed(6));
    }
  }

  const earnedPoints = Math.max(25, Math.round(signal.amountUsd * 1.2 + (isWin ? 85 : 15)));
  state.tradingPoints = Number(state.tradingPoints || 0) + earnedPoints;
  state.totalTrades += 1;
  if (netPnl >= 0) state.winTrades += 1;
  if (modeTag === 'auto') state.autoApprovedToday += 1;
  if (modeTag === '1click') state.oneClickApprovedToday += 1;

  state.closedTrades.unshift({
    pair: signal.symbol,
    date: formatDateIt(new Date()),
    tag: 'HY',
    pnlUsd: netPnl,
    mode: modeTag,
  });
  state.closedTrades = state.closedTrades.slice(0, 30);

  state.profitChartPoints.push({
    label: formatDateIt(new Date()),
    pnl: netPnl,
    total: state.totalProfit,
    mode: modeTag,
  });
  state.profitChartPoints = state.profitChartPoints.slice(-30);

  if (fee > 0) {
    state.invoices.unshift({
      id: `INV-${Date.now().toString().slice(-6)}`,
      date: formatDateIt(new Date()),
      title: `Commissione Profitto ${signal.symbol}`,
      amountUsd: fee,
      status: 'Registrata',
    });
    state.invoices = state.invoices.slice(0, 20);
  }

  state.pendingSignals = state.pendingSignals.filter((s) => s.id !== signal.id);
  writeState(state);

  const log = appendLog(
    exec.live ? `LIVE_${modeTag.toUpperCase()}` : `TRADE_${modeTag.toUpperCase()}`,
    `${signal.side} ${signal.symbol} ($${signal.amountUsd}) -> Netto ${netPnl >= 0 ? '+' : ''}$${netPnl} (+${earnedPoints} pts) [${exec.live ? `Order ${exec.orderId}` : 'Simulato'}]`,
    { netPnl, earnedPoints, live: exec.live }
  );

  return { ok: true, netPnl, earnedPoints, live: exec.live, log };
}

function buildPublicPayload(state, creds) {
  const lvl = computeLevel(state.tradingPoints);
  const priceUsd = Math.max(0.000001, Number(state.fluoTokenPriceUsd || 50.3592));
  const investedUsd = Number(state.fluoInvestedUsd || 0);
  const tokenAmount = priceUsd > 0 ? Number((investedUsd / priceUsd).toFixed(6)) : 0;
  const portfolioValueUsd = Number((tokenAmount * priceUsd).toFixed(4));
  const enrichedPositions = enrichStakingPositions(state);
  const activeStakedTokens = Number(
    enrichedPositions
      .filter((p) => p.status === 'ACTIVE')
      .reduce((acc, p) => acc + Number(p.stakedTokens || 0), 0)
      .toFixed(6)
  );
  const activeStakedUsd = Number((activeStakedTokens * priceUsd).toFixed(4));
  const accruedRewardsTokens = Number(
    enrichedPositions
      .filter((p) => p.status === 'ACTIVE')
      .reduce((acc, p) => acc + Number(p.accruedTokens || 0), 0)
      .toFixed(6)
  );
  const winRate = state.totalTrades > 0
    ? Number(((state.winTrades / state.totalTrades) * 100).toFixed(1))
    : 82.0;

  return {
    ...state,
    title: 'Token FLUO Cripto',
    fluoTokenAddress: FLUO_TOKEN_ADDRESS || 'Non impostato su Render (FLUO_TOKEN_ADDRESS)',
    fluoTokenConfigured: Boolean(FLUO_TOKEN_ADDRESS),
    fluoChain: FLUO_CHAIN,
    fluoTokenPriceUsd: priceUsd,
    fluoTokenAmount: tokenAmount,
    fluoPortfolioValueUsd: portfolioValueUsd,
    stakingPlans: STAKING_PLANS,
    stakingAssets: STAKING_ASSETS,
    stakingPositions: enrichedPositions,
    fluoStakedTokens: activeStakedTokens,
    fluoStakedUsd: activeStakedUsd,
    fluoAccruedRewardsTokens: accruedRewardsTokens,
    levelInfo: lvl,
    levelsCatalog: LEVELS,
    winRate,
    apiConfigured: Boolean(creds.apiKey && creds.apiSecret && creds.baseUrl),
    liveApiEnabled: creds.liveEnabled,
    baseUrl: creds.baseUrl,
    maskedApiKey: creds.apiKey ? `${creds.apiKey.slice(0, 4)}...${creds.apiKey.slice(-4)}` : 'Non impostata',
  };
}

app.get('/api/fluo/token', async (req, res) => {
  const state = readState();
  const creds = readCredentials();
  await syncFluoLivePrice(state);
  writeState(state);
  const payload = buildPublicPayload(state, creds);
  res.json({
    ok: true,
    title: 'Token FLUO Cripto',
    address: payload.fluoTokenAddress,
    configured: payload.fluoTokenConfigured,
    chain: payload.fluoChain,
    priceUsd: payload.fluoTokenPriceUsd,
    priceChange1mPct: payload.fluoPriceChange1mPct,
    priceSource: payload.fluoPriceSource,
    investedUsd: payload.fluoInvestedUsd,
    tokenAmount: payload.fluoTokenAmount,
    portfolioValueUsd: payload.fluoPortfolioValueUsd,
    fluoStakedTokens: payload.fluoStakedTokens,
    fluoStakedUsd: payload.fluoStakedUsd,
  });
});

app.get('/api/staking/fluo', async (req, res) => {
  const state = readState();
  const creds = readCredentials();
  await syncFluoLivePrice(state);
  writeState(state);
  const payload = buildPublicPayload(state, creds);
  res.json({
    ok: true,
    plans: STAKING_PLANS,
    assets: STAKING_ASSETS,
    fluoStakedTokens: payload.fluoStakedTokens,
    fluoStakedUsd: payload.fluoStakedUsd,
    fluoAccruedRewardsTokens: payload.fluoAccruedRewardsTokens,
    positions: payload.stakingPositions,
    state: payload,
  });
});

app.post('/api/staking/fluo', async (req, res) => {
  const { assetCode, planId, amountTokens, amountUsd } = req.body || {};
  const state = readState();
  const creds = readCredentials();
  await syncFluoLivePrice(state);

  const plan = STAKING_PLANS[planId] || STAKING_PLANS.long_term;
  const asset = STAKING_ASSETS.find((a) => a.code === String(assetCode || 'FLUO').toUpperCase()) || STAKING_ASSETS[0];
  const priceUsd = Math.max(0.000001, Number(state.fluoTokenPriceUsd || 50.3592));

  let stakedTokens = Number(amountTokens);
  if (!Number.isFinite(stakedTokens) || stakedTokens <= 0) {
    const usdVal = Number(amountUsd);
    if (Number.isFinite(usdVal) && usdVal > 0) {
      stakedTokens = Number((usdVal / priceUsd).toFixed(6));
    }
  }

  if (!Number.isFinite(stakedTokens) || stakedTokens <= 0) {
    return res.status(400).json({ ok: false, error: 'Inserisci una quantità di token valida maggiore di 0 per lo staking.' });
  }

  const stakedUsd = Number((stakedTokens * priceUsd).toFixed(4));

  if (asset.code === 'FLUO') {
    const currentTokens = Number(state.fluoTokenAmount || 0);
    if (currentTokens >= stakedTokens) {
      state.fluoInvestedUsd = Number(Math.max(0, state.fluoInvestedUsd - stakedUsd).toFixed(4));
      state.fluoTokenAmount = Number((state.fluoInvestedUsd / priceUsd).toFixed(6));
    }
  }

  const now = Date.now();
  const maturityTimestamp = plan.durationDays > 0
    ? now + plan.durationDays * 24 * 60 * 60 * 1000
    : now;

  const position = {
    id: `stk-fluo-${now}-${Math.random().toString(36).slice(2, 6)}`,
    tokenSymbol: 'FLUO',
    tokenTitle: 'Token FLUO Cripto',
    assetCode: asset.code,
    assetLabel: asset.label,
    planId: plan.id,
    planName: plan.name,
    apy: plan.apy,
    durationDays: plan.durationDays,
    lockedUntilMaturity: plan.lockedUntilMaturity,
    stakedTokens: Number(stakedTokens.toFixed(6)),
    stakedUsd,
    entryPriceUsd: priceUsd,
    startTimestamp: now,
    maturityTimestamp,
    status: 'ACTIVE',
  };

  state.stakingPositions.unshift(position);
  state.fluoStakedTokens = Number(
    state.stakingPositions
      .filter((p) => p.status === 'ACTIVE')
      .reduce((acc, p) => acc + Number(p.stakedTokens || 0), 0)
      .toFixed(6)
  );
  state.fluoStakedUsd = Number((state.fluoStakedTokens * priceUsd).toFixed(4));
  state.stakingBalance = state.fluoStakedUsd;
  state.tradingPoints = Number(state.tradingPoints || 0) + Math.max(30, Math.round(stakedUsd * 0.5));

  writeState(state);
  appendLog(
    'FLUO_STAKING_CREATED',
    `Staking attivato su Token FLUO Cripto (${asset.code}): ${position.stakedTokens} FLUO ($${stakedUsd.toFixed(2)}) • ${plan.name} (${plan.apy}% APY)`
  );

  res.json({ ok: true, position, state: buildPublicPayload(state, creds) });
});

app.post('/api/staking/fluo/:id/claim', (req, res) => {
  const { id } = req.params;
  const state = readState();
  const creds = readCredentials();
  const pos = state.stakingPositions.find((p) => p.id === id);

  if (!pos) {
    return res.status(404).json({ ok: false, error: 'Posizione di staking non trovata.' });
  }
  if (pos.status !== 'ACTIVE') {
    return res.status(400).json({ ok: false, error: 'Posizione già riscattata.' });
  }

  const now = Date.now();
  const maturityMs = Number(pos.maturityTimestamp || pos.startTimestamp || now);
  const isMature = Number(pos.durationDays || 0) === 0 || now >= maturityMs;
  if (pos.lockedUntilMaturity && !isMature) {
    return res.status(400).json({
      ok: false,
      error: `Fondi bloccati fino alla scadenza del ${pos.planName} (${formatDateIt(new Date(maturityMs))}).`,
    });
  }

  const priceUsd = Math.max(0.000001, Number(state.fluoTokenPriceUsd || 50.3592));
  const rewardTokens = calculatePositionAccruedTokens(pos, now);
  const totalReturnTokens = Number((Number(pos.stakedTokens || 0) + rewardTokens).toFixed(6));
  const totalReturnUsd = Number((totalReturnTokens * priceUsd).toFixed(4));

  pos.status = 'CLAIMED';
  pos.claimedAt = new Date().toISOString();
  pos.claimedRewardTokens = rewardTokens;

  state.fluoInvestedUsd = Number((state.fluoInvestedUsd + totalReturnUsd).toFixed(4));
  state.fluoTokenAmount = Number((state.fluoInvestedUsd / priceUsd).toFixed(6));
  state.fluoStakedTokens = Number(
    state.stakingPositions
      .filter((p) => p.status === 'ACTIVE')
      .reduce((acc, p) => acc + Number(p.stakedTokens || 0), 0)
      .toFixed(6)
  );
  state.fluoStakedUsd = Number((state.fluoStakedTokens * priceUsd).toFixed(4));
  state.stakingBalance = state.fluoStakedUsd;

  writeState(state);
  appendLog(
    'FLUO_STAKING_CLAIMED',
    `Riscattati ${totalReturnTokens} FLUO (+${rewardTokens} FLUO ricompensa APY) da ${pos.planName}`
  );

  res.json({ ok: true, rewardTokens, totalReturnTokens, state: buildPublicPayload(state, creds) });
});

app.post('/api/withdraw', (req, res) => {
  const { amount, address, note } = req.body || {};
  const val = Number(amount);
  const cleanAddr = String(address || '').trim();
  if (!Number.isFinite(val) || val <= 0) {
    return res.status(400).json({ ok: false, error: 'Inserisci un importo di prelievo valido maggiore di 0.' });
  }
  if (!cleanAddr) {
    return res.status(400).json({ ok: false, error: 'Inserisci un indirizzo di destinazione per il prelievo.' });
  }

  const state = readState();
  const creds = readCredentials();

  if (Number(state.tradingBalance || 0) < val) {
    return res.status(400).json({ ok: false, error: 'Saldo di trading insufficiente per il prelievo richiesto.' });
  }

  state.tradingBalance = Number((state.tradingBalance - val).toFixed(2));
  const item = {
    id: `WD-${Date.now().toString().slice(-6)}`,
    date: formatDateIt(new Date()),
    amountUsd: val,
    address: cleanAddr,
    note: String(note || '').trim(),
    status: 'Completato',
  };
  state.withdrawals.unshift(item);
  state.withdrawals = state.withdrawals.slice(0, 30);

  writeState(state);
  appendLog('WITHDRAWAL_EXECUTED', `Prelievo registrato: -$${val.toFixed(2)} verso ${cleanAddr}`);
  res.json({ ok: true, withdrawal: item, state: buildPublicPayload(state, creds) });
});

app.post('/api/address-book', (req, res) => {
  const { label, chain, address } = req.body || {};
  const cleanAddr = String(address || '').trim();
  if (!cleanAddr) {
    return res.status(400).json({ ok: false, error: 'Inserisci un indirizzo valido in rubrica.' });
  }
  const state = readState();
  const creds = readCredentials();

  const entry = {
    id: `addr-${Date.now()}`,
    label: String(label || 'Indirizzo salvato').trim(),
    chain: String(chain || FLUO_CHAIN || 'solana').trim().toLowerCase(),
    address: cleanAddr,
  };
  state.addressBook.unshift(entry);
  state.addressBook = state.addressBook.slice(0, 25);

  writeState(state);
  appendLog('ADDRESS_BOOK_ADDED', `Aggiunto in rubrica: ${entry.label} (${entry.address})`);
  res.json({ ok: true, entry, state: buildPublicPayload(state, creds) });
});

app.post('/api/account/profile', (req, res) => {
  const { userName, userEmail, twoFactorEnabled, passwordUpdated } = req.body || {};
  const state = readState();
  const creds = readCredentials();

  if (typeof userName === 'string' && userName.trim()) state.userName = userName.trim();
  if (typeof userEmail === 'string' && userEmail.trim()) state.userEmail = userEmail.trim();
  if (typeof twoFactorEnabled === 'boolean') state.twoFactorEnabled = twoFactorEnabled;
  if (passwordUpdated) state.passwordLastUpdated = formatDateIt(new Date());

  writeState(state);
  appendLog('ACCOUNT_UPDATED', `Profilo/sicurezza aggiornato per ${state.userName}`);
  res.json({ ok: true, state: buildPublicPayload(state, creds) });
});

app.get('/api/state', async (req, res) => {
  const state = readState();
  const creds = readCredentials();
  purgeExpiredSignals(state);
  await syncFluoLivePrice(state);
  writeState(state);
  res.json(buildPublicPayload(state, creds));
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

app.post('/api/deposit', (req, res) => {
  const { amount, target } = req.body || {};
  const val = Number(amount);
  if (!Number.isFinite(val) || val <= 0) {
    return res.status(400).json({ ok: false, error: 'Inserisci un importo valido maggiore di 0.' });
  }
  const state = readState();
  const creds = readCredentials();

  if (target === 'staking') {
    const priceUsd = Math.max(0.000001, Number(state.fluoTokenPriceUsd || 50.3592));
    const tokens = Number((val / priceUsd).toFixed(6));
    state.fluoInvestedUsd = Number((state.fluoInvestedUsd + val).toFixed(4));
    state.fluoTokenAmount = Number((state.fluoInvestedUsd / priceUsd).toFixed(6));
    appendLog('STAKING_FUND_ADDED', `Fondi aggiunti per staking Token FLUO Cripto: +$${val.toFixed(2)} (~${tokens} FLUO)`);
  } else {
    state.tradingBalance = Number((state.tradingBalance + val).toFixed(2));
    appendLog('TRADING_DEPOSIT', `Deposito sul saldo di trading: +$${val.toFixed(2)}`);
  }

  writeState(state);
  res.json({ ok: true, state: buildPublicPayload(state, creds) });
});

app.post('/api/trade/fluo', async (req, res) => {
  const state = readState();
  const creds = readCredentials();
  await syncFluoLivePrice(state);

  const requestedUsd = Number(req.body && req.body.amountUsd);
  const fallbackBase = state.tradingBalance > 0 ? state.tradingBalance : Math.max(150, state.fluoInvestedUsd || 150);
  const tradeUsd = Number.isFinite(requestedUsd) && requestedUsd >= 5
    ? Number(requestedUsd.toFixed(2))
    : Number(Math.max(15, fallbackBase * 0.1).toFixed(2));

  const side = (req.body && String(req.body.side || 'BUY').toUpperCase() === 'SELL') ? 'SELL' : 'BUY';

  if (side === 'BUY' && state.tradingBalance > 0 && state.tradingBalance < tradeUsd) {
    return res.status(400).json({ ok: false, error: 'Saldo di trading insufficiente per l’importo richiesto.' });
  }
  if (side === 'BUY' && state.tradingBalance >= tradeUsd) {
    state.tradingBalance = Number((state.tradingBalance - tradeUsd).toFixed(2));
  }

  const sig = {
    id: `fluo-${Date.now()}`,
    symbol: 'FLUO / USD',
    sector: 'Token FLUO Cripto',
    side,
    amountUsd: tradeUsd,
    expectedReturnPct: Number(state.takeProfitPercent || 4.5),
    confidence: 90,
    expiresAt: Date.now() + 180000,
    createdAt: new Date().toISOString(),
  };

  try {
    const result = await settleTrade(state, sig, 'fluo');
    const latest = readState();
    res.json({ ...result, tradeUsd, state: buildPublicPayload(latest, creds) });
  } catch (err) {
    appendLog('FLUO_TRADE_ERROR', `Errore trade Token FLUO Cripto: ${err.message}`);
    res.status(500).json({ ok: false, error: err.message });
  }
});

app.post('/api/fluo/position', (req, res) => {
  const { investedUsd, tokenPriceUsd } = req.body || {};
  const state = readState();
  const creds = readCredentials();

  if (tokenPriceUsd !== undefined && Number(tokenPriceUsd) > 0) {
    state.fluoTokenPriceUsd = Number(Number(tokenPriceUsd).toFixed(6));
    state.fluoPriceSource = 'Manuale / Configurato';
  }
  if (investedUsd !== undefined && Number(investedUsd) >= 0) {
    state.fluoInvestedUsd = Number(Number(investedUsd).toFixed(4));
  }
  const price = Math.max(0.000001, Number(state.fluoTokenPriceUsd || 50.3592));
  state.fluoTokenAmount = Number((state.fluoInvestedUsd / price).toFixed(6));
  state.fluoStakedUsd = Number((Number(state.fluoStakedTokens || 0) * price).toFixed(4));
  state.stakingBalance = state.fluoStakedUsd;

  writeState(state);
  appendLog('FLUO_POSITION_UPDATED', `Portafoglio Token FLUO Cripto aggiornato: $${state.fluoInvestedUsd.toFixed(4)} @ $${price}`);
  res.json({ ok: true, state: buildPublicPayload(state, creds) });
});

app.post('/api/signals/generate', (req, res) => {
  const state = readState();
  const creds = readCredentials();
  const sig = generateNewSignal(state);
  state.pendingSignals.push(sig);
  writeState(state);
  res.json({ ok: true, signal: sig, state: buildPublicPayload(state, creds) });
});

app.post('/api/signals/:id/decision', async (req, res) => {
  const { id } = req.params;
  const { approve } = req.body || {};
  const state = readState();
  const creds = readCredentials();
  purgeExpiredSignals(state);
  const sig = state.pendingSignals.find((s) => s.id === id);

  if (!sig) {
    writeState(state);
    return res.status(404).json({ ok: false, error: 'Segnale non trovato o scaduto.' });
  }

  if (!approve) {
    state.pendingSignals = state.pendingSignals.filter((s) => s.id !== id);
    writeState(state);
    return res.json({ ok: true, dismissed: true, state: buildPublicPayload(state, creds) });
  }

  try {
    const result = await settleTrade(state, sig, '1click');
    res.json({ ...result, state: buildPublicPayload(readState(), creds) });
  } catch (err) {
    appendLog('API_ORDER_ERROR', `Errore ordine 1-Click: ${err.message}`);
    res.status(500).json({ ok: false, error: err.message });
  }
});

app.post('/api/settings', (req, res) => {
  const { autoMode, strategy, maxAllocationPercent, stopLossPercent, takeProfitPercent, autoCompound, tradingBalance } = req.body || {};
  const state = readState();
  const creds = readCredentials();
  const lvl = computeLevel(state.tradingPoints);

  if (typeof autoMode === 'boolean') state.autoMode = autoMode;
  if (typeof strategy === 'string' && strategy.trim()) state.strategy = strategy.trim();
  if (typeof autoCompound === 'boolean') state.autoCompound = autoCompound;
  if (maxAllocationPercent !== undefined && !Number.isNaN(Number(maxAllocationPercent))) {
    state.maxAllocationPercent = Math.min(lvl.maxAllocCap, Math.max(1, Number(maxAllocationPercent)));
  }
  if (stopLossPercent !== undefined && !Number.isNaN(Number(stopLossPercent))) {
    state.stopLossPercent = Math.min(25, Math.max(0.2, Number(stopLossPercent)));
  }
  if (takeProfitPercent !== undefined && !Number.isNaN(Number(takeProfitPercent))) {
    state.takeProfitPercent = Math.min(100, Math.max(0.5, Number(takeProfitPercent)));
  }
  if (tradingBalance !== undefined && !Number.isNaN(Number(tradingBalance)) && Number(tradingBalance) >= 0) {
    state.tradingBalance = Number(Number(tradingBalance).toFixed(2));
  }

  writeState(state);
  appendLog('SETTINGS_UPDATED', 'Impostazioni account e strategia aggiornate');
  res.json({ ok: true, state: buildPublicPayload(state, creds) });
});

app.post('/api/credentials', (req, res) => {
  const { apiKey, apiSecret, baseUrl, liveEnabled } = req.body || {};
  const current = readCredentials();
  const state = readState();

  const updated = writeCredentials({
    apiKey: apiKey && apiKey.trim() ? apiKey.trim() : current.apiKey,
    apiSecret: apiSecret && apiSecret.trim() ? apiSecret.trim() : current.apiSecret,
    baseUrl: baseUrl && baseUrl.trim() ? baseUrl.trim() : current.baseUrl,
    liveEnabled: typeof liveEnabled === 'boolean' ? liveEnabled : current.liveEnabled,
  });

  if (updated.liveEnabled && (!updated.apiKey || !updated.apiSecret || !updated.baseUrl)) {
    return res.status(400).json({ ok: false, error: 'Inserisci API Key, API Secret e Base URL per attivare LIVE API.' });
  }

  appendLog('CREDENTIALS_UPDATED', `Credenziali API salvate (${updated.baseUrl}) • LIVE: ${updated.liveEnabled ? 'ATTIVA' : 'DISATTIVA'}`);
  res.json({ ok: true, state: buildPublicPayload(state, updated) });
});

app.delete('/api/credentials', (req, res) => {
  const current = readCredentials();
  const state = readState();
  const updated = writeCredentials({
    apiKey: '',
    apiSecret: '',
    baseUrl: current.baseUrl,
    liveEnabled: false,
  });
  appendLog('CREDENTIALS_CLEARED', 'Credenziali API rimosse');
  res.json({ ok: true, state: buildPublicPayload(state, updated) });
});

app.post('/api/account/sync', async (req, res) => {
  const creds = readCredentials();
  const state = readState();

  try {
    const info = await fetchExchangeAccountBalance(creds);
    if (typeof info.freeBalance === 'number' && !Number.isNaN(info.freeBalance) && info.freeBalance >= 0) {
      state.tradingBalance = Number(info.freeBalance.toFixed(2));
      writeState(state);
    }
    const log = appendLog(
      'ACCOUNT_SYNC',
      info.freeBalance !== null
        ? `Saldo sincronizzato: $${Number(info.freeBalance).toFixed(2)} (${info.asset})`
        : 'Connessione exchange verificata (nessun saldo quote libero)'
    );
    res.json({ ok: true, balance: info.freeBalance, asset: info.asset, log, state: buildPublicPayload(state, creds) });
  } catch (err) {
    appendLog('ACCOUNT_SYNC_ERROR', `Errore sync saldo: ${err.message}`);
    res.status(400).json({ ok: false, error: err.message });
  }
});

app.listen(PORT, () => {
  ensureStorage();
  console.log(`Token FLUO Cripto Dashboard attiva sulla porta ${PORT} | FLUO_TOKEN_ADDRESS=${FLUO_TOKEN_ADDRESS || 'NON_IMPOSTATO'}`);
});
