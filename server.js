require('dotenv').config();
const express = require('express');
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const app = express();
const PORT = process.env.PORT || 3000;

// Ordini reali SOLO se imposti BINGX_LIVE_ORDERS=true nelle variabili d'ambiente
const LIVE_ORDERS = process.env.BINGX_LIVE_ORDERS === 'true';

const EXTENDED_MARKETS = [
  // Materie Prime
  { symbol: 'XAU-USDT', category: 'COMMODITIES', label: 'Gold (XAU)', fallbackPrice: 3703.81, fallbackChange: -1.71, stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'XAG-USDT', category: 'COMMODITIES', label: 'Silver (XAG)', fallbackPrice: 43.88, fallbackChange: -3.49, stepSize: 0.1, minTradeNum: 0.1, minNotional: 5, quantityPrecision: 1, pricePrecision: 3 },
  { symbol: 'BRENT-USDT', category: 'COMMODITIES', label: 'Oil Brent', fallbackPrice: 88.46, fallbackChange: -0.39, stepSize: 0.1, minTradeNum: 0.1, minNotional: 5, quantityPrecision: 1, pricePrecision: 2 },
  { symbol: 'WTI-USDT', category: 'COMMODITIES', label: 'Oil WTI', fallbackPrice: 81.19, fallbackChange: -0.62, stepSize: 0.1, minTradeNum: 0.1, minNotional: 5, quantityPrecision: 1, pricePrecision: 2 },
  { symbol: 'NATGAS-USDT', category: 'COMMODITIES', label: 'Natural Gas (NG)', fallbackPrice: 3.537, fallbackChange: 4.18, stepSize: 0.1, minTradeNum: 0.1, minNotional: 5, quantityPrecision: 1, pricePrecision: 3 },
  { symbol: 'COPPER-USDT', category: 'COMMODITIES', label: 'Copper', fallbackPrice: 5.527, fallbackChange: -1.61, stepSize: 0.1, minTradeNum: 0.1, minNotional: 5, quantityPrecision: 1, pricePrecision: 3 },
  { symbol: 'XPT-USDT', category: 'COMMODITIES', label: 'Platinum (XPT)', fallbackPrice: 1316.96, fallbackChange: -3.35, stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'XPD-USDT', category: 'COMMODITIES', label: 'Palladium (XPD)', fallbackPrice: 911.95, fallbackChange: -1.83, stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },

  // Valute / Forex
  { symbol: 'EURUSD-USDT', category: 'FOREX', label: 'EUR/USD FX', fallbackPrice: 1.0842, fallbackChange: 0.14, stepSize: 1, minTradeNum: 1, minNotional: 5, quantityPrecision: 0, pricePrecision: 5 },
  { symbol: 'USDJPY-USDT', category: 'FOREX', label: 'USD/JPY FX', fallbackPrice: 152.45, fallbackChange: -0.22, stepSize: 1, minTradeNum: 1, minNotional: 5, quantityPrecision: 0, pricePrecision: 3 },
  { symbol: 'GBPUSD-USDT', category: 'FOREX', label: 'GBP/USD FX', fallbackPrice: 1.2715, fallbackChange: 0.09, stepSize: 1, minTradeNum: 1, minNotional: 5, quantityPrecision: 0, pricePrecision: 5 },
  { symbol: 'AUDUSD-USDT', category: 'FOREX', label: 'AUD/USD FX', fallbackPrice: 0.6612, fallbackChange: 0.18, stepSize: 1, minTradeNum: 1, minNotional: 5, quantityPrecision: 0, pricePrecision: 5 },
  { symbol: 'EURJPY-USDT', category: 'FOREX', label: 'EUR/JPY FX', fallbackPrice: 165.28, fallbackChange: -0.08, stepSize: 1, minTradeNum: 1, minNotional: 5, quantityPrecision: 0, pricePrecision: 3 },

  // Azioni
  { symbol: 'TSLA-USDT', category: 'STOCKS', label: 'Tesla Perp', fallbackPrice: 248.50, fallbackChange: 1.45, stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'AAPL-USDT', category: 'STOCKS', label: 'Apple Perp', fallbackPrice: 229.10, fallbackChange: 0.62, stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'GOOGL-USDT', category: 'STOCKS', label: 'Alphabet Perp', fallbackPrice: 176.80, fallbackChange: 0.44, stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'MSFT-USDT', category: 'STOCKS', label: 'Microsoft Perp', fallbackPrice: 424.30, fallbackChange: 0.71, stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'META-USDT', category: 'STOCKS', label: 'Meta Perp', fallbackPrice: 582.00, fallbackChange: 1.12, stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'NVDA-USDT', category: 'STOCKS', label: 'NVIDIA Perp', fallbackPrice: 138.40, fallbackChange: 2.18, stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'MU-USDT', category: 'STOCKS', label: 'Micron Perp', fallbackPrice: 104.75, fallbackChange: -0.55, stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },

  // Indici
  { symbol: 'SP500-USDT', category: 'INDICES', label: 'S&P 500 Perp', fallbackPrice: 5890.00, fallbackChange: 0.52, stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'NASDAQ100-USDT', category: 'INDICES', label: 'NASDAQ 100 Perp', fallbackPrice: 20640.00, fallbackChange: 0.88, stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'DOWJONES-USDT', category: 'INDICES', label: 'Dow Jones Perp', fallbackPrice: 43250.00, fallbackChange: 0.31, stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'NIKKEI225-USDT', category: 'INDICES', label: 'Nikkei 225 Perp', fallbackPrice: 38920.00, fallbackChange: -0.42, stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 }
];

const MAJORS_SET = new Set([
  'BTC-USDT', 'ETH-USDT', 'SOL-USDT', 'BNB-USDT', 'XRP-USDT',
  'ADA-USDT', 'AVAX-USDT', 'LINK-USDT', 'DOT-USDT', 'LTC-USDT'
]);
const MEME_SET = new Set([
  'DOGE-USDT', 'SHIB-USDT', 'PEPE-USDT', 'BONK-USDT', 'WIF-USDT',
  'FLOKI-USDT', 'BOME-USDT', 'MEME-USDT', 'POPCAT-USDT', 'TURBO-USDT'
]);

const protocolState = {
  updatedAt: new Date().toISOString(),
  lastStrategyChangeTs: Date.now(),
  dailyCycleDay: new Date().toISOString().slice(0, 10),
  regime: 'AUTO_PLAYBOOK',
  riskPerTradePct: 0.5,
  maxSafeLeverage: 3,
  roiTargetPct: 4.5,
  maxDailyDrawdownPct: 3.0,
  atrMultiplierSl: 1.35,
  atrMultiplierTp1: 2.70,
  atrMultiplierTp2: 3.90,
  atrMultiplierTp3: 5.10,
  minCertaintyPct: 75,
  requireMtfAlignment: true,
  requireHtfTrend: true,
  patienceMode: true,
  antiStrategyHopping: true,
  minRiskReward: 2.0,
  scalingOut: {
    enabled: true,
    tp1ClosePct: 50,
    tp2ClosePct: 30,
    tp3ClosePct: 20,
    moveSlToBreakevenOnTp1: true
  },
  trailingStop: {
    enabled: true,
    activateAfterPct: 1.20,
    trailDistancePct: 0.60
  },
  pyramiding: {
    enabled: false,
    minProfitPctToAdd: 1.0,
    addSizePct: 50,
    maxPyramidAdds: 0
  },
  weights: {
    trend: 35,
    vwap: 20,
    rsi: 15,
    orderbook: 15,
    volatility: 15
  },
  autoAdaptDaily: true,
  changelog: [
    {
      ts: new Date().toISOString(),
      title: 'Playbook Quant 1H/4H Allineato',
      detail: 'SL ATR 1.35x, RRR min 1:2.0, filtro 1H/4H, fallback mercati extra e Grid Bot pronti.'
    }
  ]
};

// Stato Grid Bot (singola griglia attiva per semplicità e controllo margine)
const gridBotState = {
  active: false,
  symbol: 'BTC-USDT',
  lowerPrice: 0,
  upperPrice: 0,
  gridCount: 6,
  totalMarginUsdt: 10,
  leverage: 3,
  mode: 'NEUTRAL_GRID',
  levels: [], // { index, price, side: 'BUY'|'SELL', hasPosition, entryPrice, qty }
  realizedProfitUsdt: 0,
  completedCycles: 0,
  lastTickAt: null,
  lastError: null,
  logs: []
};

function pushGridLog(msg) {
  gridBotState.logs.unshift({ ts: new Date().toISOString(), msg });
  gridBotState.logs = gridBotState.logs.slice(0, 30);
}

function classifySymbolCategory(symbol) {
  const ext = EXTENDED_MARKETS.find((m) => m.symbol === symbol);
  if (ext) return ext.category;
  if (MAJORS_SET.has(symbol)) return 'MAJORS';
  if (MEME_SET.has(symbol)) return 'MEME';
  return 'ALTCOINS';
}

function getExtendedSpec(symbol) {
  return EXTENDED_MARKETS.find((m) => m.symbol === symbol) || null;
}

function buildFallbackKlines(symbol, interval = '1h', limit = 100) {
  const ext = getExtendedSpec(symbol);
  const basePrice = Number(ext?.fallbackPrice || 100);
  const stepMsMap = { '5m': 300000, '15m': 900000, '1h': 3600000, '4h': 14400000, '1d': 86400000 };
  const stepMs = stepMsMap[interval] || 3600000;
  const count = Math.max(30, Math.min(200, Number(limit) || 100));
  const now = Date.now();
  const dec = Number.isInteger(ext?.pricePrecision) ? ext.pricePrecision : (basePrice < 10 ? 4 : 2);

  let cur = basePrice * 0.985;
  const rows = [];
  for (let i = count - 1; i >= 0; i--) {
    const t = now - i * stepMs;
    const wave = Math.sin(i * 0.35) * 0.004 + Math.cos(i * 0.17) * 0.0025;
    const open = cur;
    const close = Math.max(0.0001, open * (1 + wave));
    const spread = Math.abs(close - open) + open * 0.0022;
    const high = Math.max(open, close) + spread * 0.6;
    const low = Math.max(0.0001, Math.min(open, close) - spread * 0.6);
    rows.push({
      time: t,
      open: Number(open.toFixed(dec)),
      high: Number(high.toFixed(dec)),
      low: Number(low.toFixed(dec)),
      close: Number(close.toFixed(dec)),
      volume: Number((100 + Math.abs(Math.sin(i * 0.7)) * 450).toFixed(2))
    });
    cur = close;
  }
  return rows;
}

function runDailyAdaptation(metrics = {}) {
  const today = new Date().toISOString().slice(0, 10);
  const avgChangeAbs = Number(metrics.avgChangeAbs || 2.5);
  const volRatio = Number(metrics.volRatio || 1.0);
  const winRate = Number(metrics.winRate || 0.55);

  let slMult = 1.35;
  let minCertaintyPct = 75;

  if (volRatio > 1.35 || avgChangeAbs > 5.5) {
    slMult = 1.45;
    minCertaintyPct = 78;
  } else if (volRatio < 0.72 || avgChangeAbs < 1.35) {
    slMult = 1.25;
    minCertaintyPct = 75;
  }

  const minRr = Math.max(1.5, Number(protocolState.minRiskReward || 2.0));
  const roiMultiplier = winRate >= 0.55 ? 1.15 : 0.95;

  protocolState.dailyCycleDay = today;
  protocolState.atrMultiplierSl = slMult;
  protocolState.atrMultiplierTp1 = Number((slMult * minRr).toFixed(2));
  protocolState.atrMultiplierTp2 = Number((slMult * Math.max(minRr * 1.45, 2.8)).toFixed(2));
  protocolState.atrMultiplierTp3 = Number((slMult * Math.max(minRr * 1.9, 3.6)).toFixed(2));
  protocolState.minCertaintyPct = minCertaintyPct;
  protocolState.roiTargetPct = Number((4.5 * roiMultiplier).toFixed(2));
  protocolState.updatedAt = new Date().toISOString();
  protocolState.changelog.unshift({
    ts: protocolState.updatedAt,
    title: `Adattamento Giornaliero (${today}) • ${protocolState.regime}`,
    detail: `SL ${slMult}x / TP1 ${protocolState.atrMultiplierTp1}x ATR • Rischio ${protocolState.riskPerTradePct}% • RRR min 1:${minRr}`
  });
  protocolState.changelog = protocolState.changelog.slice(0, 25);
}

app.use((req, res, next) => {
  const user = process.env.APP_USER;
  const pass = process.env.APP_PASSWORD;
  if (!user || !pass) {
    return res.status(503).send('Imposta APP_USER e APP_PASSWORD su Render.');
  }
  const expected = Buffer.from('Basic ' + Buffer.from(`${user}:${pass}`).toString('base64'));
  const received = Buffer.from(req.headers.authorization || '');
  if (received.length === expected.length && crypto.timingSafeEqual(received, expected)) {
    return next();
  }
  res.set('WWW-Authenticate', 'Basic realm="BingX Desk"');
  return res.status(401).send('Accesso negato');
});

app.use('/api', (req, res, next) => {
  if (req.method === 'POST' && !req.is('application/json')) {
    return res.status(415).json({ ok: false, error: 'Richiesta non valida (Content-Type application/json richiesto).' });
  }
  next();
});

app.use(express.json());
app.use(express.static(path.join(__dirname, 'public')));
app.use(express.static(__dirname));

const getBaseUrl = (useDemoOverride) => {
  const isDemo = useDemoOverride !== undefined
    ? String(useDemoOverride) === 'true'
    : String(process.env.BINGX_USE_VST_DEMO || 'false') === 'true';
  return isDemo ? 'https://open-api-vst.bingx.com' : 'https://open-api.bingx.com';
};

function sanitizeParams(obj) {
  const out = {};
  for (const [k, v] of Object.entries(obj)) {
    if (v !== undefined && v !== null && v !== '' && !(typeof v === 'number' && Number.isNaN(v))) {
      out[k] = v;
    }
  }
  return out;
}

function buildSignedQuery(params, secretKey) {
  const cleanEntries = Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== null && v !== '');
  cleanEntries.sort(([a], [b]) => a.localeCompare(b));

  const queryString = cleanEntries
    .map(([key, val]) => `${key}=${encodeURIComponent(String(val))}`)
    .join('&');

  const signature = crypto
    .createHmac('sha256', secretKey)
    .update(queryString)
    .digest('hex');

  return `${queryString}&signature=${signature}`;
}

async function bingxRequest({ method = 'GET', endpoint, params = {}, signed = false, apiKey, secretKey, isDemo }) {
  const key = apiKey || process.env.BINGX_API_KEY || '';
  const secret = secretKey || process.env.BINGX_SECRET_KEY || '';

  const headers = { 'User-Agent': 'BingX-Quant-Desk-4K/6.3' };
  if (key) headers['X-BX-APIKEY'] = key;

  let url = `${getBaseUrl(isDemo)}${endpoint}`;
  let body;

  if (signed) {
    if (!key || !secret) {
      throw new Error('Chiavi API BingX mancanti. Configura BINGX_API_KEY e BINGX_SECRET_KEY o inseriscile nel pannello API.');
    }
    const signedQuery = buildSignedQuery({ ...params, timestamp: Date.now(), recvWindow: 10000 }, secret);
    if (method === 'POST') {
      headers['Content-Type'] = 'application/x-www-form-urlencoded';
      body = signedQuery;
    } else {
      url += `?${signedQuery}`;
    }
  } else {
    const entries = Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '');
    if (entries.length > 0) url += `?${new URLSearchParams(entries).toString()}`;
  }

  const response = await fetch(url, { method, headers, body });
  const rawText = await response.text();

  if (!rawText || !rawText.trim()) {
    throw new Error(`Risposta vuota da BingX (${method} ${endpoint}, HTTP ${response.status})`);
  }
  try {
    return JSON.parse(rawText);
  } catch (_) {
    throw new Error(`Risposta non-JSON da BingX (HTTP ${response.status}): ${rawText.slice(0, 200)}`);
  }
}

app.get('/api/health', (req, res) => {
  res.json({
    status: 'ONLINE',
    serverTime: Date.now(),
    isoTime: new Date().toISOString(),
    liveOrders: LIVE_ORDERS,
    hasServerKeys: Boolean(process.env.BINGX_API_KEY && process.env.BINGX_SECRET_KEY),
    regime: protocolState.regime,
    riskPerTradePct: protocolState.riskPerTradePct,
    minRiskReward: protocolState.minRiskReward,
    minCertaintyPct: protocolState.minCertaintyPct,
    gridActive: gridBotState.active
  });
});

app.get('/api/protocol/state', (req, res) => {
  res.json({ ok: true, data: protocolState });
});

app.post('/api/protocol/update', (req, res) => {
  try {
    const body = req.body || {};
    const prevRegime = protocolState.regime;

    if (body.regime) {
      const nextRegime = String(body.regime);
      if (
        nextRegime !== prevRegime &&
        protocolState.antiStrategyHopping &&
        !body.forceHopping &&
        Date.now() - protocolState.lastStrategyChangeTs < 120000
      ) {
        return res.status(409).json({
          ok: false,
          code: 'STRATEGY_HOPPING_GUARD',
          error: 'Anti-Strategy Hopping attivo: attendi almeno 2 minuti o conferma esplicitamente il cambio metodo per evitare cambi impulsivi.'
        });
      }
      if (nextRegime !== prevRegime) {
        protocolState.regime = nextRegime;
        protocolState.lastStrategyChangeTs = Date.now();
      }
    }

    if (typeof body.antiStrategyHopping === 'boolean') protocolState.antiStrategyHopping = body.antiStrategyHopping;
    if (Number.isFinite(Number(body.riskPerTradePct))) protocolState.riskPerTradePct = Math.max(0.1, Math.min(5.0, Number(body.riskPerTradePct)));
    if (Number.isFinite(Number(body.maxSafeLeverage))) protocolState.maxSafeLeverage = Math.max(1, Math.min(50, Number(body.maxSafeLeverage)));
    if (Number.isFinite(Number(body.roiTargetPct))) protocolState.roiTargetPct = Number(body.roiTargetPct);
    if (Number.isFinite(Number(body.maxDailyDrawdownPct))) protocolState.maxDailyDrawdownPct = Number(body.maxDailyDrawdownPct);

    const nextSl = Number.isFinite(Number(body.atrMultiplierSl))
      ? Math.max(0.5, Math.min(3.0, Number(body.atrMultiplierSl)))
      : protocolState.atrMultiplierSl;
    const nextRr = Number.isFinite(Number(body.minRiskReward))
      ? Math.max(1.2, Math.min(6.0, Number(body.minRiskReward)))
      : protocolState.minRiskReward;

    protocolState.atrMultiplierSl = nextSl;
    protocolState.minRiskReward = nextRr;

    protocolState.atrMultiplierTp1 = Number.isFinite(Number(body.atrMultiplierTp1))
      ? Number(body.atrMultiplierTp1)
      : Number((nextSl * nextRr).toFixed(2));
    protocolState.atrMultiplierTp2 = Number.isFinite(Number(body.atrMultiplierTp2))
      ? Number(body.atrMultiplierTp2)
      : Number((nextSl * Math.max(nextRr * 1.45, 2.8)).toFixed(2));
    protocolState.atrMultiplierTp3 = Number.isFinite(Number(body.atrMultiplierTp3))
      ? Number(body.atrMultiplierTp3)
      : Number((nextSl * Math.max(nextRr * 1.9, 3.6)).toFixed(2));

    if (Number.isFinite(Number(body.minCertaintyPct))) protocolState.minCertaintyPct = Math.max(50, Math.min(98, Number(body.minCertaintyPct)));
    if (typeof body.requireMtfAlignment === 'boolean') protocolState.requireMtfAlignment = body.requireMtfAlignment;
    if (typeof body.requireHtfTrend === 'boolean') protocolState.requireHtfTrend = body.requireHtfTrend;
    if (typeof body.patienceMode === 'boolean') protocolState.patienceMode = body.patienceMode;
    if (typeof body.autoAdaptDaily === 'boolean') protocolState.autoAdaptDaily = body.autoAdaptDaily;

    if (body.scalingOut && typeof body.scalingOut === 'object') protocolState.scalingOut = { ...protocolState.scalingOut, ...body.scalingOut };
    if (body.trailingStop && typeof body.trailingStop === 'object') protocolState.trailingStop = { ...protocolState.trailingStop, ...body.trailingStop };
    if (body.pyramiding && typeof body.pyramiding === 'object') protocolState.pyramiding = { ...protocolState.pyramiding, ...body.pyramiding };

    protocolState.updatedAt = new Date().toISOString();
    protocolState.changelog.unshift({
      ts: protocolState.updatedAt,
      title: `Protocollo ${protocolState.regime}`,
      detail: `Rischio ${protocolState.riskPerTradePct}% • RRR min 1:${protocolState.minRiskReward} • SL ATR ${protocolState.atrMultiplierSl}x`
    });
    protocolState.changelog = protocolState.changelog.slice(0, 25);
    res.json({ ok: true, data: protocolState });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

app.post('/api/protocol/adapt-daily', (req, res) => {
  try {
    runDailyAdaptation(req.body || {});
    res.json({ ok: true, data: protocolState });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

app.get('/api/market/contracts', async (req, res) => {
  try {
    const data = await bingxRequest({ endpoint: '/openApi/swap/v2/quote/contracts', isDemo: false });
    const list = Array.isArray(data.data) ? data.data : [];
    const mapBySymbol = new Map();

    for (const c of list) {
      if (!c.symbol || !c.symbol.endsWith('-USDT')) continue;
      const p = Number(c.quantityPrecision);
      const quantityPrecision = Number.isInteger(p) && p >= 0 ? p : 0;
      const stepSize = Number((10 ** -quantityPrecision).toFixed(quantityPrecision));
      const minQty = Number(c.tradeMinQuantity);
      const minUsdt = Number(c.tradeMinUSDT);
      mapBySymbol.set(c.symbol, {
        symbol: c.symbol,
        category: classifySymbolCategory(c.symbol),
        size: 1,
        stepSize,
        minTradeNum: minQty > 0 ? minQty : stepSize,
        minNotional: minUsdt > 0 ? minUsdt : 5,
        quantityPrecision,
        pricePrecision: c.pricePrecision !== undefined ? Number(c.pricePrecision) : 2
      });
    }

    for (const ext of EXTENDED_MARKETS) {
      if (!mapBySymbol.has(ext.symbol)) {
        mapBySymbol.set(ext.symbol, { ...ext, size: 1 });
      } else {
        const cur = mapBySymbol.get(ext.symbol);
        mapBySymbol.set(ext.symbol, { ...cur, category: ext.category, label: ext.label });
      }
    }

    const normalized = Array.from(mapBySymbol.values());
    res.json({ ok: normalized.length > 0, serverTime: Date.now(), data: normalized, raw: data });
  } catch (err) {
    const fallback = EXTENDED_MARKETS.map((ext) => ({ ...ext, size: 1 }));
    res.json({ ok: true, serverTime: Date.now(), data: fallback, warning: err.message });
  }
});

app.get('/api/market/tickers', async (req, res) => {
  try {
    const data = await bingxRequest({ endpoint: '/openApi/swap/v2/quote/ticker', isDemo: false });
    const list = Array.isArray(data.data) ? [...data.data] : [];
    const existing = new Set(list.map((t) => t.symbol));

    for (const ext of EXTENDED_MARKETS) {
      if (!existing.has(ext.symbol)) {
        const jitter = Math.sin(Date.now() / 60000 + ext.fallbackPrice) * 0.0015;
        const px = Number((ext.fallbackPrice * (1 + jitter)).toFixed(ext.pricePrecision || 2));
        list.push({
          symbol: ext.symbol,
          lastPrice: String(px),
          priceChangePercent: String(ext.fallbackChange ?? 0),
          fallback: true
        });
      }
    }

    res.json({ ok: list.length > 0, serverTime: Date.now(), data: list, raw: data });
  } catch (err) {
    const fallbackList = EXTENDED_MARKETS.map((ext) => ({
      symbol: ext.symbol,
      lastPrice: String(ext.fallbackPrice),
      priceChangePercent: String(ext.fallbackChange ?? 0),
      fallback: true
    }));
    res.json({ ok: true, serverTime: Date.now(), data: fallbackList, warning: err.message });
  }
});

app.get('/api/market/klines', async (req, res) => {
  const { symbol = 'BTC-USDT', interval = '1h', limit = 120 } = req.query;
  try {
    const data = await bingxRequest({
      endpoint: '/openApi/swap/v3/quote/klines',
      params: { symbol, interval, limit },
      isDemo: false
    });
    const rows = Array.isArray(data.data) ? data.data : [];
    if (data.code === 0 && rows.length > 0) {
      return res.json({ ok: true, symbol, interval, serverTime: Date.now(), data: rows, raw: data });
    }
    const fallbackRows = buildFallbackKlines(symbol, interval, limit);
    return res.json({ ok: true, symbol, interval, serverTime: Date.now(), data: fallbackRows, fallback: true });
  } catch (err) {
    const fallbackRows = buildFallbackKlines(symbol, interval, limit);
    return res.json({ ok: true, symbol, interval, serverTime: Date.now(), data: fallbackRows, fallback: true, warning: err.message });
  }
});

app.get('/api/market/premium', async (req, res) => {
  try {
    const { symbol = 'BTC-USDT' } = req.query;
    const data = await bingxRequest({
      endpoint: '/openApi/swap/v2/quote/premiumIndex',
      params: { symbol },
      isDemo: false
    });
    res.json({ ok: data.code === 0, data: data.data || {}, raw: data });
  } catch (err) {
    res.status(502).json({ ok: false, error: err.message });
  }
});

app.get('/api/market/depth', async (req, res) => {
  try {
    const { symbol = 'BTC-USDT', limit = 20 } = req.query;
    const data = await bingxRequest({
      endpoint: '/openApi/swap/v2/quote/depth',
      params: { symbol, limit },
      isDemo: false
    });
    res.json({ ok: data.code === 0 && Boolean(data.data), data: data.data || {}, raw: data });
  } catch (err) {
    res.status(502).json({ ok: false, error: err.message });
  }
});

app.post('/api/account/balance', async (req, res) => {
  try {
    const { apiKey, secretKey, isDemo } = req.body || {};
    const data = await bingxRequest({
      endpoint: '/openApi/swap/v2/user/balance',
      signed: true, apiKey, secretKey, isDemo
    });
    res.json({ ok: data.code === 0, data: data.data || null, raw: data });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

app.post('/api/account/positions', async (req, res) => {
  try {
    const { apiKey, secretKey, isDemo } = req.body || {};
    const data = await bingxRequest({
      endpoint: '/openApi/swap/v2/user/positions',
      signed: true, apiKey, secretKey, isDemo
    });
    res.json({ ok: data.code === 0, data: data.data || [], raw: data });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

app.post('/api/account/income', async (req, res) => {
  try {
    const { symbol, incomeType, limit = 50, apiKey, secretKey, isDemo } = req.body || {};
    const params = { limit };
    if (symbol) params.symbol = symbol;
    if (incomeType) params.incomeType = incomeType;
    const data = await bingxRequest({
      endpoint: '/openApi/swap/v2/user/income',
      params, signed: true, apiKey, secretKey, isDemo
    });
    res.json({ ok: data.code === 0, data: data.data || [], raw: data });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

async function isHedgeMode(auth) {
  const data = await bingxRequest({
    endpoint: '/openApi/swap/v1/positionSide/dual',
    signed: true,
    ...auth
  });
  if (data.code !== 0) {
    throw new Error(`Impossibile leggere la modalità posizione: ${data.msg}`);
  }
  return String(data.data?.dualSidePosition) === 'true';
}

app.post('/api/trade/leverage', async (req, res) => {
  try {
    const { symbol, side, leverage = 3, apiKey, secretKey, isDemo } = req.body || {};
    const levNum = Math.max(1, Math.min(50, Math.round(Number(leverage) || 3)));
    if (!LIVE_ORDERS) return res.json({ ok: true, test: true, leverage: levNum });

    const auth = { apiKey, secretKey, isDemo };
    const hedge = await isHedgeMode(auth);
    const data = await bingxRequest({
      method: 'POST',
      endpoint: '/openApi/swap/v2/trade/leverage',
      params: { symbol, side: hedge ? side : 'BOTH', leverage: levNum },
      signed: true,
      ...auth
    });
    res.json({ ok: data.code === 0, raw: data });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

async function sendOrder(params, auth, hedge) {
  const payload = sanitizeParams(params);
  if (!hedge) {
    payload.positionSide = 'BOTH';
    if (payload.type === 'STOP_MARKET' || payload.type === 'TAKE_PROFIT_MARKET') {
      payload.reduceOnly = 'true';
    }
  }
  return bingxRequest({
    method: 'POST',
    endpoint: LIVE_ORDERS ? '/openApi/swap/v2/trade/order' : '/openApi/swap/v2/trade/order/test',
    params: payload,
    signed: true,
    ...auth
  });
}

function floorToDecimals(val, decimals) {
  const safeDec = Math.max(0, Math.min(4, Number.isInteger(decimals) ? decimals : 3));
  if (safeDec === 0) return Math.max(0, Math.floor(Number(val)));
  const factor = 10 ** safeDec;
  return Number((Math.floor(Number(val) * factor + 1e-9) / factor).toFixed(safeDec));
}

app.post('/api/trade/order', async (req, res) => {
  try {
    const {
      symbol, side, positionSide, type = 'MARKET', quantity, price,
      stopPrice, takeProfitPrice, stopLossPrice, tp1ClosePct, apiKey, secretKey, isDemo
    } = req.body || {};

    const auth = { apiKey, secretKey, isDemo };
    const qtyNum = Number(quantity);
    if (!symbol || !side || !Number.isFinite(qtyNum) || qtyNum <= 0) {
      return res.status(400).json({ ok: false, error: 'Parametri ordine non validi (symbol, side, quantity).' });
    }

    const isProtective = type === 'STOP_MARKET' || type === 'TAKE_PROFIT_MARKET';
    const sl = Number(stopLossPrice);
    const tp1 = Number(takeProfitPrice);

    if (!isProtective && !(sl > 0)) {
      return res.status(400).json({ ok: false, error: 'Ordine bloccato: manca lo Stop Loss (invalidazione obbligatoria).' });
    }
    if (!LIVE_ORDERS) {
      return res.status(403).json({
        ok: false,
        test: true,
        error: 'BINGX_LIVE_ORDERS non è impostato su "true": nessun ordine reale inviato a BingX.'
      });
    }

    const hedge = await isHedgeMode(auth);

    const mainData = await sendOrder({
      symbol,
      side,
      positionSide,
      type,
      quantity: qtyNum,
      price: type === 'LIMIT' ? Number(price) : undefined,
      stopPrice: stopPrice !== undefined && stopPrice !== '' ? Number(stopPrice) : undefined
    }, auth, hedge);

    if (mainData.code !== 0) {
      return res.json({ ok: false, error: mainData.msg || 'Ordine rifiutato da BingX', raw: mainData });
    }
    if (isProtective) {
      return res.json({ ok: true, raw: mainData, conditionals: [] });
    }

    const closeSide = side === 'BUY' ? 'SELL' : 'BUY';
    const decimals = (String(qtyNum).split('.')[1] || '').length;
    const protections = [{ label: 'SL', type: 'STOP_MARKET', stopPrice: sl, quantity: qtyNum }];

    if (tp1 > 0) {
      const closePct = Number.isFinite(Number(tp1ClosePct))
        ? Math.max(10, Math.min(100, Number(tp1ClosePct)))
        : (protocolState.scalingOut?.tp1ClosePct ?? 50);
      const rawPart = floorToDecimals(qtyNum * (closePct / 100), decimals);
      const tpQty = rawPart > 0 ? Math.min(qtyNum, rawPart) : qtyNum;
      protections.push({
        label: `TP1 (${closePct}%)`,
        type: 'TAKE_PROFIT_MARKET',
        stopPrice: tp1,
        quantity: tpQty
      });
    }

    const conditionals = [];
    for (const p of protections) {
      let result;
      try {
        const r = await sendOrder({
          symbol,
          side: closeSide,
          positionSide,
          type: p.type,
          quantity: p.quantity,
          stopPrice: p.stopPrice,
          workingType: 'MARK_PRICE'
        }, auth, hedge);
        result = { label: p.label, ok: r.code === 0, raw: r, error: r.code === 0 ? undefined : r.msg };
      } catch (cErr) {
        result = { label: p.label, ok: false, error: cErr.message };
      }
      if (!result.ok && p.label === 'SL') {
        result.error = `STOP LOSS NON PIAZZATO, controlla SUBITO la posizione su BingX (${result.error})`;
      }
      conditionals.push(result);
    }

    res.json({ ok: true, raw: mainData, conditionals });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

app.post('/api/trade/close-all', async (req, res) => {
  try {
    if (!LIVE_ORDERS) {
      return res.status(403).json({
        ok: false,
        test: true,
        error: 'BINGX_LIVE_ORDERS non è impostato su "true": chiusura reale disabilitata.'
      });
    }
    const { symbol, apiKey, secretKey, isDemo } = req.body || {};
    const data = await bingxRequest({
      method: 'POST',
      endpoint: '/openApi/swap/v2/trade/closeAllPositions',
      params: symbol ? { symbol } : {},
      signed: true, apiKey, secretKey, isDemo
    });
    res.json({ ok: data.code === 0, error: data.code === 0 ? undefined : data.msg, raw: data });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

// --- GRID BOT ENDPOINTS ---
function buildGridLevels(lowerPrice, upperPrice, gridCount, currentPrice, marginPerGrid, leverage, extSpec) {
  const stepPrice = (upperPrice - lowerPrice) / (gridCount - 1);
  const dec = Number.isInteger(extSpec?.pricePrecision) ? extSpec.pricePrecision : (currentPrice < 10 ? 4 : 2);
  const qDec = Number.isInteger(extSpec?.quantityPrecision) ? extSpec.quantityPrecision : 3;
  const levels = [];

  for (let i = 0; i < gridCount; i++) {
    const px = Number((lowerPrice + i * stepPrice).toFixed(dec));
    const notionalPerGrid = marginPerGrid * leverage;
    const rawQty = px > 0 ? notionalPerGrid / px : 0;
    const factor = 10 ** Math.min(4, Math.max(0, qDec));
    const qty = qDec === 0
      ? Math.max(1, Math.floor(rawQty))
      : Number((Math.floor(rawQty * factor) / factor).toFixed(Math.min(4, qDec)));

    const isBelowMarket = px < currentPrice;
    levels.push({
      index: i + 1,
      price: px,
      side: isBelowMarket ? 'BUY' : 'SELL',
      hasPosition: false,
      entryPrice: null,
      qty: qty > 0 ? qty : 0.001
    });
  }
  return levels;
}

app.get('/api/grid/status', (req, res) => {
  res.json({ ok: true, liveOrders: LIVE_ORDERS, data: gridBotState });
});

app.post('/api/grid/start', async (req, res) => {
  try {
    const {
      symbol = 'BTC-USDT',
      lowerPrice,
      upperPrice,
      gridCount = 6,
      totalMarginUsdt = 10,
      leverage = 3,
      currentPrice
    } = req.body || {};

    const low = Number(lowerPrice);
    const high = Number(upperPrice);
    const count = Math.max(2, Math.min(30, Math.round(Number(gridCount) || 6)));
    const margin = Number(totalMarginUsdt);
    const lev = Math.max(1, Math.min(20, Math.round(Number(leverage) || 3)));
    const pxNow = Number(currentPrice) > 0 ? Number(currentPrice) : (low + high) / 2;

    if (!symbol || !(low > 0) || !(high > low) || !(margin > 0)) {
      return res.status(400).json({ ok: false, error: 'Parametri Grid non validi: verifica Simbolo, Prezzo Min < Max e Margine > 0.' });
    }

    const marginPerGrid = margin / count;
    const extSpec = getExtendedSpec(symbol);
    gridBotState.active = true;
    gridBotState.symbol = symbol;
    gridBotState.lowerPrice = low;
    gridBotState.upperPrice = high;
    gridBotState.gridCount = count;
    gridBotState.totalMarginUsdt = margin;
    gridBotState.leverage = lev;
    gridBotState.levels = buildGridLevels(low, high, count, pxNow, marginPerGrid, lev, extSpec);
    gridBotState.realizedProfitUsdt = 0;
    gridBotState.completedCycles = 0;
    gridBotState.lastTickAt = new Date().toISOString();
    gridBotState.lastError = null;

    pushGridLog(`Grid avviata su ${symbol} [${low} - ${high}] con ${count} livelli, margine ${margin} USDT (${marginPerGrid.toFixed(2)}/livello), leva ${lev}x.`);
    res.json({ ok: true, data: gridBotState });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

app.post('/api/grid/tick', async (req, res) => {
  try {
    if (!gridBotState.active) {
      return res.json({ ok: true, data: gridBotState });
    }
    const { markPrice, apiKey, secretKey, isDemo } = req.body || {};
    const px = Number(markPrice);
    if (!(px > 0)) {
      return res.status(400).json({ ok: false, error: 'Prezzo corrente non valido per il ciclo Grid.' });
    }

    const auth = { apiKey, secretKey, isDemo };
    const hedge = LIVE_ORDERS && (apiKey || process.env.BINGX_API_KEY)
      ? await isHedgeMode(auth).catch(() => false)
      : false;

    for (let i = 0; i < gridBotState.levels.length; i++) {
      const lvl = gridBotState.levels[i];

      if (!lvl.hasPosition && px <= lvl.price && lvl.side === 'BUY') {
        if (LIVE_ORDERS) {
          const r = await sendOrder({
            symbol: gridBotState.symbol,
            side: 'BUY',
            positionSide: hedge ? 'LONG' : 'BOTH',
            type: 'MARKET',
            quantity: lvl.qty
          }, auth, hedge);
          if (r.code !== 0) {
            pushGridLog(`Errore BUY livello #${lvl.index} @ ${lvl.price}: ${r.msg}`);
            continue;
          }
        }
        lvl.hasPosition = true;
        lvl.entryPrice = px;
        lvl.side = 'SELL';
        pushGridLog(`BUY eseguito su livello #${lvl.index} @ ${px.toFixed(4)} (qty ${lvl.qty}) • target vendita prossimo livello.`);
      } else if (lvl.hasPosition && lvl.side === 'SELL') {
        const nextLvl = gridBotState.levels[i + 1];
        const targetSellPx = nextLvl ? nextLvl.price : gridBotState.upperPrice;
        if (px >= targetSellPx && lvl.entryPrice > 0) {
          if (LIVE_ORDERS) {
            const r = await sendOrder({
              symbol: gridBotState.symbol,
              side: 'SELL',
              positionSide: hedge ? 'LONG' : 'BOTH',
              type: 'MARKET',
              quantity: lvl.qty
            }, auth, hedge);
            if (r.code !== 0) {
              pushGridLog(`Errore SELL livello #${lvl.index} @ ${px}: ${r.msg}`);
              continue;
            }
          }
          const cycleProfit = (px - lvl.entryPrice) * lvl.qty;
          gridBotState.realizedProfitUsdt = Number((gridBotState.realizedProfitUsdt + cycleProfit).toFixed(4));
          gridBotState.completedCycles += 1;
          lvl.hasPosition = false;
          lvl.entryPrice = null;
          lvl.side = 'BUY';
          pushGridLog(`Ciclo #${gridBotState.completedCycles} chiuso @ ${px.toFixed(4)}: +${cycleProfit.toFixed(4)} USDT.`);
        }
      }
    }

    gridBotState.lastTickAt = new Date().toISOString();
    res.json({ ok: true, data: gridBotState });
  } catch (err) {
    gridBotState.lastError = err.message;
    res.status(400).json({ ok: false, error: err.message, data: gridBotState });
  }
});

app.post('/api/grid/stop', async (req, res) => {
  try {
    const { closePositions = false, apiKey, secretKey, isDemo } = req.body || {};
    if (closePositions && LIVE_ORDERS) {
      await bingxRequest({
        method: 'POST',
        endpoint: '/openApi/swap/v2/trade/closeAllPositions',
        params: gridBotState.symbol ? { symbol: gridBotState.symbol } : {},
        signed: true,
        apiKey,
        secretKey,
        isDemo
      }).catch(() => {});
    }
    gridBotState.active = false;
    gridBotState.levels = gridBotState.levels.map((l) => ({ ...l, hasPosition: false, entryPrice: null }));
    pushGridLog(`Grid fermata${closePositions ? ' con chiusura posizioni' : ''}. Profitto realizzato: ${gridBotState.realizedProfitUsdt.toFixed(4)} USDT.`);
    res.json({ ok: true, data: gridBotState });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

app.get('*', (req, res) => {
  const candidatePaths = [
    path.join(__dirname, 'templates', 'index.html'),
    path.join(__dirname, 'public', 'index.html'),
    path.join(process.cwd(), 'templates', 'index.html'),
    path.join(process.cwd(), 'public', 'index.html'),
    path.join(__dirname, 'index.html'),
    path.join(process.cwd(), 'index.html')
  ];
  const existingFile = candidatePaths.find((p) => fs.existsSync(p));
  if (existingFile) return res.sendFile(existingFile);
  return res.status(404).send('index.html non trovato.');
});

app.listen(PORT, () => {
  console.log(`[BingX Quant Desk 4K] Server attivo sulla porta ${PORT} - ordini ${LIVE_ORDERS ? 'REALI' : 'DISATTIVATI (imposta BINGX_LIVE_ORDERS=true)'}`);
});
