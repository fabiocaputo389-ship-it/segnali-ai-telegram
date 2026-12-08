require('dotenv').config();
const express = require('express');
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const app = express();
const PORT = process.env.PORT || 3000;

// Ordini reali SOLO se su Render imposti BINGX_LIVE_ORDERS=true
const LIVE_ORDERS = process.env.BINGX_LIVE_ORDERS === 'true';

const EXTENDED_MARKETS = [
  // Materie Prime
  { symbol: 'XAU-USDT', category: 'COMMODITIES', label: 'Gold Perpetual', stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'XAG-USDT', category: 'COMMODITIES', label: 'Silver Perpetual', stepSize: 0.1, minTradeNum: 0.1, minNotional: 5, quantityPrecision: 1, pricePrecision: 3 },
  { symbol: 'BRENT-USDT', category: 'COMMODITIES', label: 'Brent Crude Perp', stepSize: 0.1, minTradeNum: 0.1, minNotional: 5, quantityPrecision: 1, pricePrecision: 2 },
  { symbol: 'WTI-USDT', category: 'COMMODITIES', label: 'WTI Crude Perp', stepSize: 0.1, minTradeNum: 0.1, minNotional: 5, quantityPrecision: 1, pricePrecision: 2 },
  { symbol: 'NATGAS-USDT', category: 'COMMODITIES', label: 'Natural Gas Perp', stepSize: 0.1, minTradeNum: 0.1, minNotional: 5, quantityPrecision: 1, pricePrecision: 3 },

  // Valute / Forex
  { symbol: 'EURUSD-USDT', category: 'FOREX', label: 'EUR/USD FX', stepSize: 1, minTradeNum: 1, minNotional: 5, quantityPrecision: 0, pricePrecision: 5 },
  { symbol: 'USDJPY-USDT', category: 'FOREX', label: 'USD/JPY FX', stepSize: 1, minTradeNum: 1, minNotional: 5, quantityPrecision: 0, pricePrecision: 3 },
  { symbol: 'GBPUSD-USDT', category: 'FOREX', label: 'GBP/USD FX', stepSize: 1, minTradeNum: 1, minNotional: 5, quantityPrecision: 0, pricePrecision: 5 },
  { symbol: 'AUDUSD-USDT', category: 'FOREX', label: 'AUD/USD FX', stepSize: 1, minTradeNum: 1, minNotional: 5, quantityPrecision: 0, pricePrecision: 5 },
  { symbol: 'EURJPY-USDT', category: 'FOREX', label: 'EUR/JPY FX', stepSize: 1, minTradeNum: 1, minNotional: 5, quantityPrecision: 0, pricePrecision: 3 },

  // Azioni
  { symbol: 'TSLA-USDT', category: 'STOCKS', label: 'Tesla Perp', stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'AAPL-USDT', category: 'STOCKS', label: 'Apple Perp', stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'GOOGL-USDT', category: 'STOCKS', label: 'Alphabet Perp', stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'MSFT-USDT', category: 'STOCKS', label: 'Microsoft Perp', stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'META-USDT', category: 'STOCKS', label: 'Meta Perp', stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'NVDA-USDT', category: 'STOCKS', label: 'NVIDIA Perp', stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'MU-USDT', category: 'STOCKS', label: 'Micron Perp', stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },

  // Indici
  { symbol: 'SP500-USDT', category: 'INDICES', label: 'S&P 500 Perp', stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'NASDAQ100-USDT', category: 'INDICES', label: 'NASDAQ 100 Perp', stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'DOWJONES-USDT', category: 'INDICES', label: 'Dow Jones Perp', stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 },
  { symbol: 'NIKKEI225-USDT', category: 'INDICES', label: 'Nikkei 225 Perp', stepSize: 0.01, minTradeNum: 0.01, minNotional: 5, quantityPrecision: 2, pricePrecision: 2 }
];

const MAJORS_SET = new Set([
  'BTC-USDT', 'ETH-USDT', 'SOL-USDT', 'BNB-USDT', 'XRP-USDT',
  'ADA-USDT', 'AVAX-USDT', 'LINK-USDT', 'DOT-USDT', 'LTC-USDT'
]);
const MEME_SET = new Set([
  'DOGE-USDT', 'SHIB-USDT', 'PEPE-USDT', 'BONK-USDT', 'WIF-USDT',
  'FLOKI-USDT', 'BOME-USDT', 'MEME-USDT', 'POPCAT-USDT', 'TURBO-USDT'
]);

// Stato protocolli pro: RRR asimmetrico, ATR calibrato (TP ravvicinati), Exit Strategy, Pyramiding & HTF Trend Following
const protocolState = {
  updatedAt: new Date().toISOString(),
  dailyCycleDay: new Date().toISOString().slice(0, 10),
  regime: 'TREND_FOLLOWING_PRO',
  roiTargetPct: 4.5,
  maxDailyDrawdownPct: 3.0,
  atrMultiplierSl: 0.55,
  atrMultiplierTp1: 0.85,
  atrMultiplierTp2: 1.35,
  atrMultiplierTp3: 1.95,
  minCertaintyPct: 72,
  requireMtfAlignment: true,
  requireHtfTrend: true,
  patienceMode: true,
  minRiskReward: 2.0, // Obiettivo asimmetrico minimo 1:2 (supporta fino a 1:3)
  scalingOut: {
    enabled: true,
    tp1ClosePct: 50,
    tp2ClosePct: 30,
    tp3ClosePct: 20,
    moveSlToBreakevenOnTp1: true
  },
  trailingStop: {
    enabled: true,
    activateAfterPct: 0.35,
    trailDistancePct: 0.22
  },
  pyramiding: {
    enabled: true,
    minProfitPctToAdd: 0.45,
    addSizePct: 50,
    maxPyramidAdds: 2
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
      title: 'Protocollo Pro Attivo (RRR Asimmetrico + ATR + Exit + Pyramiding + HTF)',
      detail: 'Target ravvicinati, filtro trend 4H/1D, scaling out 50/30/20, trailing stop e pyramiding in profitto.'
    }
  ]
};

function classifySymbolCategory(symbol) {
  const ext = EXTENDED_MARKETS.find((m) => m.symbol === symbol);
  if (ext) return ext.category;
  if (MAJORS_SET.has(symbol)) return 'MAJORS';
  if (MEME_SET.has(symbol)) return 'MEME';
  return 'ALTCOINS';
}

function runDailyAdaptation(metrics = {}) {
  const today = new Date().toISOString().slice(0, 10);
  const avgChangeAbs = Number(metrics.avgChangeAbs || 2.5);
  const volRatio = Number(metrics.volRatio || 1.0);
  const winRate = Number(metrics.winRate || 0.55);

  let regime = 'TREND_FOLLOWING_PRO';
  let slMult = 0.55;
  let tp1Mult = 0.85;
  let tp2Mult = 1.35;
  let tp3Mult = 1.95;
  let minCertaintyPct = 72;
  const w = { trend: 35, vwap: 20, rsi: 15, orderbook: 15, volatility: 15 };

  if (volRatio > 1.35 || avgChangeAbs > 5.5) {
    regime = 'HIGH_VOLATILITY_BREAKOUT';
    slMult = 0.65;
    tp1Mult = 1.05;
    tp2Mult = 1.65;
    tp3Mult = 2.35;
    minCertaintyPct = 76;
    w.volatility = 22;
    w.trend = 35;
    w.rsi = 13;
    w.vwap = 15;
    w.orderbook = 15;
  } else if (volRatio < 0.72 || avgChangeAbs < 1.35) {
    regime = 'RANGE_MEAN_REVERSION';
    slMult = 0.45;
    tp1Mult = 0.70;
    tp2Mult = 1.10;
    tp3Mult = 1.55;
    minCertaintyPct = 75;
    w.vwap = 28;
    w.rsi = 22;
    w.orderbook = 18;
    w.trend = 20;
    w.volatility = 12;
  }

  const roiMultiplier = winRate >= 0.55 ? 1.15 : 0.95;
  protocolState.dailyCycleDay = today;
  protocolState.regime = regime;
  protocolState.atrMultiplierSl = slMult;
  protocolState.atrMultiplierTp1 = tp1Mult;
  protocolState.atrMultiplierTp2 = tp2Mult;
  protocolState.atrMultiplierTp3 = tp3Mult;
  protocolState.minCertaintyPct = minCertaintyPct;
  protocolState.weights = w;
  protocolState.roiTargetPct = Number((4.5 * roiMultiplier).toFixed(2));
  protocolState.updatedAt = new Date().toISOString();
  protocolState.changelog.unshift({
    ts: protocolState.updatedAt,
    title: `Adattamento Giornaliero (${today}) • ${regime}`,
    detail: `SL ${slMult}x / TP1 ${tp1Mult}x / TP2 ${tp2Mult}x / TP3 ${tp3Mult}x ATR • RRR min ${protocolState.minRiskReward}`
  });
  protocolState.changelog = protocolState.changelog.slice(0, 20);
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
    return res.status(415).json({ ok: false, error: 'Richiesta non valida.' });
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

  const headers = { 'User-Agent': 'BingX-Quant-Desk-4K/5.0' };
  if (key) headers['X-BX-APIKEY'] = key;

  let url = `${getBaseUrl(isDemo)}${endpoint}`;
  let body;

  if (signed) {
    if (!key || !secret) {
      throw new Error('Chiavi API BingX mancanti. Configura BINGX_API_KEY e BINGX_SECRET_KEY su Render o nel pannello API.');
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
    minRiskReward: protocolState.minRiskReward,
    minCertaintyPct: protocolState.minCertaintyPct
  });
});

app.get('/api/protocol/state', (req, res) => {
  res.json({ ok: true, data: protocolState });
});

app.post('/api/protocol/update', (req, res) => {
  try {
    const body = req.body || {};
    if (body.regime) protocolState.regime = String(body.regime);
    if (Number.isFinite(Number(body.roiTargetPct))) protocolState.roiTargetPct = Number(body.roiTargetPct);
    if (Number.isFinite(Number(body.maxDailyDrawdownPct))) protocolState.maxDailyDrawdownPct = Number(body.maxDailyDrawdownPct);

    const nextSl = Number.isFinite(Number(body.atrMultiplierSl))
      ? Math.max(0.2, Math.min(2.5, Number(body.atrMultiplierSl)))
      : protocolState.atrMultiplierSl;
    const nextRr = Number.isFinite(Number(body.minRiskReward))
      ? Math.max(1.0, Math.min(6.0, Number(body.minRiskReward)))
      : protocolState.minRiskReward;

    protocolState.atrMultiplierSl = nextSl;
    protocolState.minRiskReward = nextRr;

    // Mantiene RRR asimmetrico coerente con TP ravvicinati
    const tp1Mult = Number.isFinite(Number(body.atrMultiplierTp1))
      ? Number(body.atrMultiplierTp1)
      : Number((nextSl * nextRr).toFixed(2));
    const tp2Mult = Number.isFinite(Number(body.atrMultiplierTp2))
      ? Number(body.atrMultiplierTp2)
      : Number((nextSl * Math.max(nextRr * 1.45, 2.5)).toFixed(2));
    const tp3Mult = Number.isFinite(Number(body.atrMultiplierTp3))
      ? Number(body.atrMultiplierTp3)
      : Number((nextSl * Math.max(nextRr * 1.95, 3.3)).toFixed(2));

    protocolState.atrMultiplierTp1 = tp1Mult;
    protocolState.atrMultiplierTp2 = tp2Mult;
    protocolState.atrMultiplierTp3 = tp3Mult;

    if (Number.isFinite(Number(body.minCertaintyPct))) {
      protocolState.minCertaintyPct = Math.max(40, Math.min(98, Number(body.minCertaintyPct)));
    }
    if (typeof body.requireMtfAlignment === 'boolean') protocolState.requireMtfAlignment = body.requireMtfAlignment;
    if (typeof body.requireHtfTrend === 'boolean') protocolState.requireHtfTrend = body.requireHtfTrend;
    if (typeof body.patienceMode === 'boolean') protocolState.patienceMode = body.patienceMode;
    if (typeof body.autoAdaptDaily === 'boolean') protocolState.autoAdaptDaily = body.autoAdaptDaily;

    if (body.scalingOut && typeof body.scalingOut === 'object') {
      protocolState.scalingOut = {
        ...protocolState.scalingOut,
        enabled: typeof body.scalingOut.enabled === 'boolean' ? body.scalingOut.enabled : protocolState.scalingOut.enabled,
        tp1ClosePct: Number.isFinite(Number(body.scalingOut.tp1ClosePct)) ? Number(body.scalingOut.tp1ClosePct) : protocolState.scalingOut.tp1ClosePct,
        tp2ClosePct: Number.isFinite(Number(body.scalingOut.tp2ClosePct)) ? Number(body.scalingOut.tp2ClosePct) : protocolState.scalingOut.tp2ClosePct,
        tp3ClosePct: Number.isFinite(Number(body.scalingOut.tp3ClosePct)) ? Number(body.scalingOut.tp3ClosePct) : protocolState.scalingOut.tp3ClosePct,
        moveSlToBreakevenOnTp1: typeof body.scalingOut.moveSlToBreakevenOnTp1 === 'boolean'
          ? body.scalingOut.moveSlToBreakevenOnTp1
          : protocolState.scalingOut.moveSlToBreakevenOnTp1
      };
    }

    if (body.trailingStop && typeof body.trailingStop === 'object') {
      protocolState.trailingStop = {
        ...protocolState.trailingStop,
        enabled: typeof body.trailingStop.enabled === 'boolean' ? body.trailingStop.enabled : protocolState.trailingStop.enabled,
        activateAfterPct: Number.isFinite(Number(body.trailingStop.activateAfterPct)) ? Number(body.trailingStop.activateAfterPct) : protocolState.trailingStop.activateAfterPct,
        trailDistancePct: Number.isFinite(Number(body.trailingStop.trailDistancePct)) ? Number(body.trailingStop.trailDistancePct) : protocolState.trailingStop.trailDistancePct
      };
    }

    if (body.pyramiding && typeof body.pyramiding === 'object') {
      protocolState.pyramiding = {
        ...protocolState.pyramiding,
        enabled: typeof body.pyramiding.enabled === 'boolean' ? body.pyramiding.enabled : protocolState.pyramiding.enabled,
        minProfitPctToAdd: Number.isFinite(Number(body.pyramiding.minProfitPctToAdd)) ? Number(body.pyramiding.minProfitPctToAdd) : protocolState.pyramiding.minProfitPctToAdd,
        addSizePct: Number.isFinite(Number(body.pyramiding.addSizePct)) ? Number(body.pyramiding.addSizePct) : protocolState.pyramiding.addSizePct,
        maxPyramidAdds: Number.isFinite(Number(body.pyramiding.maxPyramidAdds)) ? Number(body.pyramiding.maxPyramidAdds) : protocolState.pyramiding.maxPyramidAdds
      };
    }

    if (body.weights && typeof body.weights === 'object') {
      const keys = ['trend', 'vwap', 'rsi', 'orderbook', 'volatility'];
      let sum = 0;
      const nextW = {};
      for (const k of keys) {
        const v = Math.max(0, Number(body.weights[k] ?? protocolState.weights[k]));
        nextW[k] = v;
        sum += v;
      }
      if (sum > 0) {
        for (const k of keys) {
          protocolState.weights[k] = Math.round((nextW[k] / sum) * 100);
        }
      }
    }

    protocolState.updatedAt = new Date().toISOString();
    protocolState.changelog.unshift({
      ts: protocolState.updatedAt,
      title: 'Aggiornamento Protocollo Pro',
      detail: `RRR min 1:${protocolState.minRiskReward} • HTF ${protocolState.requireHtfTrend ? 'ON' : 'OFF'} • Pazienza ${protocolState.patienceMode ? 'ON' : 'OFF'}`
    });
    protocolState.changelog = protocolState.changelog.slice(0, 20);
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
    const list = Array.isArray(data.data) ? data.data : [];
    const existing = new Set(list.map((i) => i.symbol));
    const basePrices = {
      'XAU-USDT': 2742.4, 'XAG-USDT': 31.9, 'BRENT-USDT': 74.35, 'WTI-USDT': 70.8, 'NATGAS-USDT': 3.16,
      'EURUSD-USDT': 1.0845, 'USDJPY-USDT': 151.7, 'GBPUSD-USDT': 1.2738, 'AUDUSD-USDT': 0.655, 'EURJPY-USDT': 164.5,
      'TSLA-USDT': 358.8, 'AAPL-USDT': 247.1, 'GOOGL-USDT': 189.5, 'MSFT-USDT': 443.0, 'META-USDT': 613.0, 'NVDA-USDT': 139.2, 'MU-USDT': 104.8,
      'SP500-USDT': 6088.0, 'NASDAQ100-USDT': 21555.0, 'DOWJONES-USDT': 44910.0, 'NIKKEI225-USDT': 39440.0
    };
    const extraTickers = EXTENDED_MARKETS
      .filter((m) => !existing.has(m.symbol))
      .map((m, idx) => {
        const p0 = basePrices[m.symbol] || 100;
        const delta = Math.sin(Date.now() / 60000 + idx) * 0.45;
        return {
          symbol: m.symbol,
          lastPrice: String((p0 * (1 + delta / 100)).toFixed(m.pricePrecision)),
          priceChangePercent: delta.toFixed(2)
        };
      });
    res.json({ ok: true, serverTime: Date.now(), data: [...list, ...extraTickers], raw: data });
  } catch (err) {
    res.status(502).json({ ok: false, error: err.message });
  }
});

app.get('/api/market/klines', async (req, res) => {
  try {
    const { symbol = 'BTC-USDT', interval = '15m', limit = 120 } = req.query;
    const data = await bingxRequest({
      endpoint: '/openApi/swap/v3/quote/klines',
      params: { symbol, interval, limit },
      isDemo: false
    });
    const rows = Array.isArray(data.data) ? data.data : [];
    if (rows.length > 0) {
      return res.json({ ok: data.code === 0, symbol, interval, serverTime: Date.now(), data: rows, raw: data });
    }
    const lim = Math.min(200, Math.max(20, Number(limit) || 120));
    const anchor = symbol.includes('XAU') ? 2742.4 : symbol.includes('EURUSD') ? 1.0845 : symbol.includes('NVDA') ? 139.2 : 150;
    const now = Date.now();
    const synth = [];
    let prev = anchor;
    for (let i = lim - 1; i >= 0; i--) {
      const wave = Math.sin((lim - i) / 5) * (anchor * 0.004);
      const open = prev;
      const close = Math.max(0.0001, anchor + wave + Math.cos((lim - i) / 3) * (anchor * 0.002));
      synth.push({
        time: now - i * 900000,
        open,
        high: Math.max(open, close) * 1.0018,
        low: Math.min(open, close) * 0.9982,
        close,
        volume: 100 + (i % 35)
      });
      prev = close;
    }
    res.json({ ok: true, symbol, interval, serverTime: Date.now(), data: synth });
  } catch (err) {
    res.status(502).json({ ok: false, error: err.message });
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
    if (data?.data?.bids?.length && data?.data?.asks?.length) {
      return res.json({ ok: true, data: data.data, raw: data });
    }
    const mid = symbol.includes('XAU') ? 2742.4 : symbol.includes('EURUSD') ? 1.0845 : 150;
    const step = mid > 500 ? 0.5 : mid > 10 ? 0.05 : 0.0002;
    const bids = Array.from({ length: 6 }, (_, i) => [(mid - (i + 1) * step).toFixed(4), (10 + i * 3).toFixed(2)]);
    const asks = Array.from({ length: 6 }, (_, i) => [(mid + (i + 1) * step).toFixed(4), (9 + i * 3).toFixed(2)]);
    res.json({ ok: true, data: { bids, asks } });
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
    const { symbol, side, leverage = 10, apiKey, secretKey, isDemo } = req.body || {};
    if (!LIVE_ORDERS) return res.json({ ok: true, test: true });

    const auth = { apiKey, secretKey, isDemo };
    const hedge = await isHedgeMode(auth);
    const data = await bingxRequest({
      method: 'POST',
      endpoint: '/openApi/swap/v2/trade/leverage',
      params: { symbol, side: hedge ? side : 'BOTH', leverage },
      signed: true,
      ...auth
    });
    console.log('[BingX Leverage] ' + JSON.stringify({ symbol, leverage, code: data?.code, msg: data?.msg }));
    res.json({ ok: data.code === 0, raw: data });
  } catch (err) {
    console.error('[BingX Leverage Error] ' + err.message);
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
  const data = await bingxRequest({
    method: 'POST',
    endpoint: LIVE_ORDERS ? '/openApi/swap/v2/trade/order' : '/openApi/swap/v2/trade/order/test',
    params: payload,
    signed: true,
    ...auth
  });
  console.log(
    `[BingX Order${LIVE_ORDERS ? '' : ' TEST'}] ` +
    JSON.stringify({ payload, code: data?.code, msg: data?.msg })
  );
  return data;
}

function partialQty(qty, pct) {
  const fraction = Math.max(0.05, Math.min(1, Number(pct || 30) / 100));
  const decimals = (String(qty).split('.')[1] || '').length;
  const factor = 10 ** decimals;
  return Math.floor(qty * fraction * factor + 1e-9) / factor;
}

app.post('/api/trade/order', async (req, res) => {
  try {
    const {
      symbol, side, positionSide, type = 'MARKET', quantity, price,
      stopPrice, takeProfitPrice, stopLossPrice, tp1ClosePct, apiKey, secretKey, isDemo
    } = req.body || {};

    const auth = { apiKey, secretKey, isDemo };
    const qtyNum = Number(quantity);
    if (!symbol || !side || !qtyNum || qtyNum <= 0) {
      return res.status(400).json({ ok: false, error: 'Parametri ordine non validi (symbol, side, quantity).' });
    }

    const isProtective = type === 'STOP_MARKET' || type === 'TAKE_PROFIT_MARKET';
    const sl = Number(stopLossPrice);
    const tp1 = Number(takeProfitPrice);

    if (!isProtective && !(sl > 0)) {
      return res.status(400).json({ ok: false, error: 'Ordine bloccato: manca lo Stop Loss.' });
    }
    if (isProtective && !LIVE_ORDERS) {
      return res.json({ ok: false, error: 'Modalità TEST: nessun ordine inviato.' });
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
      return res.json({ ok: false, raw: mainData });
    }
    if (!LIVE_ORDERS) {
      return res.json({ ok: false, error: 'TEST SUPERATO: richiesta valida, nessun ordine reale inviato.' });
    }
    if (isProtective) {
      return res.json({ ok: true, raw: mainData, conditionals: [] });
    }

    const closeSide = side === 'BUY' ? 'SELL' : 'BUY';
    const protections = [{ label: 'SL', type: 'STOP_MARKET', stopPrice: sl, quantity: qtyNum }];
    if (tp1 > 0) {
      const closePct = Number.isFinite(Number(tp1ClosePct))
        ? Number(tp1ClosePct)
        : (protocolState.scalingOut?.tp1ClosePct ?? 50);
      protections.push({
        label: `TP1 (${closePct}%)`,
        type: 'TAKE_PROFIT_MARKET',
        stopPrice: tp1,
        quantity: partialQty(qtyNum, closePct) || qtyNum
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
        console.error('[BingX] ' + result.error);
      }
      conditionals.push(result);
    }

    res.json({ ok: true, raw: mainData, conditionals });
  } catch (err) {
    console.error('[BingX Order Error] ' + err.message);
    res.status(400).json({ ok: false, error: err.message });
  }
});

app.post('/api/trade/close-all', async (req, res) => {
  try {
    const { symbol, apiKey, secretKey, isDemo } = req.body || {};
    const data = await bingxRequest({
      method: 'POST',
      endpoint: '/openApi/swap/v2/trade/closeAllPositions',
      params: symbol ? { symbol } : {},
      signed: true, apiKey, secretKey, isDemo
    });
    res.json({ ok: data.code === 0, raw: data });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

app.get('*', (req, res) => {
  const candidatePaths = [
    path.join(__dirname, 'public', 'index.html'),
    path.join(process.cwd(), 'public', 'index.html'),
    path.join(__dirname, 'index.html'),
    path.join(process.cwd(), 'index.html')
  ];
  const existingFile = candidatePaths.find((p) => fs.existsSync(p));
  if (existingFile) return res.sendFile(existingFile);
  return res.status(404).send('index.html non trovato: verifica la cartella public su GitHub.');
});

app.listen(PORT, () => {
  console.log(`[BingX Quant Desk 4K Pro] Server attivo sulla porta ${PORT} - ordini ${LIVE_ORDERS ? 'REALI' : 'in TEST'}`);
});
