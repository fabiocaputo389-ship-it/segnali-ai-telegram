require('dotenv').config();
const express = require('express');
const crypto = require('crypto');
const path = require('path');

const app = express();
const PORT = process.env.PORT || 3000;

const BINGX_BASE_URL = (process.env.BINGX_BASE_URL || 'https://open-api.bingx.com').replace(/\/+$/, '');
const RENDER_API_KEY = (process.env.BINGX_API_KEY || '').trim();
const RENDER_API_SECRET = (process.env.BINGX_SECRET_KEY || process.env.BINGX_API_SECRET || '').trim();
const RENDER_LIVE_ORDERS =
  String(process.env.BINGX_LIVE_ORDERS || process.env.BINGX_LIVE_FUTURES || 'false').toLowerCase() === 'true';
const RENDER_VST_DEMO =
  String(process.env.BINGX_USE_VST_DEMO || 'false').toLowerCase() === 'true';
const RENDER_AUTO_TRADE =
  String(process.env.AUTO_TRADE_ENABLED || 'false').toLowerCase() === 'true';

app.use(express.json({ limit: '1mb' }));

function normalizeFuturesSymbol(raw) {
  const cleaned = String(raw || '')
    .trim()
    .toUpperCase()
    .replace(/_/g, '-')
    .replace(/\s+/g, '');
  if (!cleaned) return 'BTC-USDT';
  if (cleaned.includes('-')) return cleaned;
  if (cleaned.endsWith('USDT') && cleaned.length > 4) {
    return `${cleaned.slice(0, -4)}-USDT`;
  }
  return `${cleaned}-USDT`;
}

function priceDecimals(p) {
  const n = Number(p);
  if (!Number.isFinite(n) || n <= 0) return 4;
  if (n < 0.01) return 6;
  if (n < 1) return 5;
  if (n < 100) return 4;
  return 2;
}

function createInitialEngineState() {
  return {
    running: false,
    killSwitchTriggered: false,
    mode: 'GRID_PRO',
    symbol: 'BTC-USDT',
    leverage: 10,
    accountBalance: 50,
    riskPerTradePct: 1.5,
    useAutoRiskSizing: true,
    marginPerTrade: 5,
    grids: 4,
    minPrice: 0,
    maxPrice: 0,
    tpPct: 1.5,
    slPct: 0.8,
    trailingEnabled: true,
    trailingActivationPct: 0.6,
    trailingCallbackPct: 0.35,
    maxDrawdownUsdt: 5.0,
    tickIntervalMs: 1500,
    hedgeMode: false,
    livePrice: 0,
    markPrice: 0,
    priceHistory: [],
    realizedPnl: 0,
    closedTrades: 0,
    wins: 0,
    losses: 0,
    positions: [],
    gridLevels: [],
    signals: [],
    logs: [],
    updatedAt: new Date().toISOString(),
  };
}

let engine = createInitialEngineState();
let runtimePrefs = {
  demoMode: RENDER_VST_DEMO,
  sendRealOrders: RENDER_LIVE_ORDERS,
};
let loopTimer = null;
let isLoopBusy = false;

function getRenderCredentials(override = {}) {
  const apiKey = RENDER_API_KEY;
  const apiSecret = RENDER_API_SECRET;
  const demoMode = override.demoMode !== undefined ? Boolean(override.demoMode) : Boolean(runtimePrefs.demoMode);
  const sendRealOrders =
    override.sendRealOrders !== undefined
      ? Boolean(override.sendRealOrders)
      : Boolean(runtimePrefs.sendRealOrders || RENDER_LIVE_ORDERS);
  return {
    apiKey,
    apiSecret,
    hasRenderKeys: Boolean(apiKey && apiSecret),
    demoMode,
    sendRealOrders,
  };
}

function logEvent(message, level = 'INFO') {
  const entry = {
    time: new Date().toISOString(),
    level,
    message: String(message),
  };
  engine.logs = [entry, ...(engine.logs || [])].slice(0, 140);
  return entry;
}

function pushSignal({ type, price, qty, reason = '', pnl = null }) {
  const sig = {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    time: new Date().toISOString(),
    type,
    price: Number(price),
    qty: Number(qty),
    reason,
    pnl: pnl !== null ? Number(pnl) : null,
  };
  engine.signals = [...(engine.signals || []), sig].slice(-80);
  return sig;
}

function signBingxQuery(paramsObj, apiSecret) {
  const sorted = Object.keys(paramsObj)
    .filter((k) => paramsObj[k] !== undefined && paramsObj[k] !== null && paramsObj[k] !== '')
    .sort();
  const qs = sorted.map((k) => `${k}=${encodeURIComponent(String(paramsObj[k]))}`).join('&');
  const signature = crypto.createHmac('sha256', apiSecret).update(qs).digest('hex');
  return `${qs}&signature=${signature}`;
}

async function bingxSwapPrivate(method, endpoint, params = {}, override = {}) {
  const { apiKey, apiSecret } = getRenderCredentials(override);
  if (!apiKey || !apiSecret) {
    throw new Error('Imposta BINGX_API_KEY e BINGX_SECRET_KEY nelle variabili ambiente di Render.');
  }
  const fullParams = {
    ...params,
    timestamp: Date.now(),
    recvWindow: 10000,
  };
  const signed = signBingxQuery(fullParams, apiSecret);
  const url = `${BINGX_BASE_URL}${endpoint}?${signed}`;
  const resp = await fetch(url, {
    method,
    headers: {
      'X-BX-APIKEY': apiKey,
      'Content-Type': 'application/json',
    },
  });
  const text = await resp.text();
  let data = {};
  try {
    data = JSON.parse(text);
  } catch (_) {
    throw new Error(`BingX [${endpoint}] risposta non JSON (HTTP ${resp.status})`);
  }
  if (!resp.ok || (data && data.code !== undefined && Number(data.code) !== 0)) {
    throw new Error(
      `BingX [${endpoint}] ${data?.msg || data?.message || resp.statusText} (code=${data?.code ?? resp.status})`
    );
  }
  return data;
}

async function fetchFuturesTicker(symbol) {
  const sym = normalizeFuturesSymbol(symbol);
  const url = `${BINGX_BASE_URL}/openApi/swap/v2/quote/ticker?symbol=${encodeURIComponent(sym)}`;
  const resp = await fetch(url);
  const text = await resp.text();
  let raw = {};
  try {
    raw = JSON.parse(text);
  } catch (_) {
    throw new Error(`Ticker BingX non JSON per ${sym}`);
  }
  const d = Array.isArray(raw?.data) ? raw.data[0] : raw?.data || raw;
  const lastPrice = Number(d?.lastPrice ?? d?.price ?? d?.close ?? 0);
  const markPrice = Number(d?.markPrice ?? lastPrice);
  if (!Number.isFinite(lastPrice) || lastPrice <= 0) {
    throw new Error(`Prezzo Futures non disponibile per ${sym}`);
  }
  return {
    symbol: sym,
    lastPrice,
    markPrice: Number.isFinite(markPrice) && markPrice > 0 ? markPrice : lastPrice,
    priceChangePercent: Number(d?.priceChangePercent ?? 0),
    high24h: Number(d?.highPrice ?? lastPrice),
    low24h: Number(d?.lowPrice ?? lastPrice),
    volume24h: Number(d?.volume ?? 0),
  };
}

async function fetchFuturesAccountBalance(override = {}) {
  const { hasRenderKeys } = getRenderCredentials(override);
  if (!hasRenderKeys) {
    return { balance: null, simulated: true, reason: 'Variabili Render BINGX_API_KEY/BINGX_SECRET_KEY non impostate' };
  }
  const data = await bingxSwapPrivate('GET', '/openApi/swap/v2/user/balance', {}, override);
  const balObj = data?.data?.balance || data?.data || {};
  const available = Number(balObj?.availableMargin ?? balObj?.balance ?? balObj?.equity ?? 0);
  return {
    balance: Number.isFinite(available) && available >= 0 ? available : null,
    simulated: false,
    raw: balObj,
  };
}

async function syncPositionModeAndLeverage(symbol, leverage, override = {}) {
  const sym = normalizeFuturesSymbol(symbol);
  const lev = Math.max(1, Math.min(125, Math.trunc(Number(leverage) || 10)));
  const { hasRenderKeys, sendRealOrders } = getRenderCredentials(override);

  if (!sendRealOrders || !hasRenderKeys) {
    return { simulated: true, hedgeMode: engine.hedgeMode, leverage: lev };
  }

  let isHedge = false;
  try {
    const dual = await bingxSwapPrivate('GET', '/openApi/swap/v2/user/dualSidePosition', {}, override);
    isHedge = Boolean(dual?.data?.dualSidePosition);
  } catch (_) {
    isHedge = false;
  }

  engine.hedgeMode = isHedge;
  const sidesToSync = isHedge ? ['LONG', 'SHORT'] : ['BOTH'];

  for (const side of sidesToSync) {
    await bingxSwapPrivate(
      'POST',
      '/openApi/swap/v2/trade/leverage',
      { symbol: sym, side, leverage: lev },
      override
    );
  }

  return { simulated: false, hedgeMode: isHedge, leverage: lev };
}

function computeRiskBasedOrderSize(price, cfg = engine) {
  const px = Number(price);
  const lev = Math.max(1, Number(cfg.leverage) || 10);
  const slRatio = Math.max(0.05, Number(cfg.slPct) || 0.8) / 100;
  const effectiveBalance = Math.max(1, Number(cfg.accountBalance) + Number(cfg.realizedPnl || 0));

  if (!cfg.useAutoRiskSizing) {
    const manualMargin = Math.max(0.5, Number(cfg.marginPerTrade) || 5);
    const notional = manualMargin * lev;
    const qty = Number((notional / px).toFixed(4));
    return {
      qty: Math.max(0.0001, qty),
      marginUsed: Number(manualMargin.toFixed(4)),
      notional: Number(notional.toFixed(4)),
      riskUsdt: Number((notional * slRatio).toFixed(4)),
    };
  }

  const riskPct = Math.max(0.1, Math.min(25, Number(cfg.riskPerTradePct) || 1.5));
  const targetRiskUsdt = effectiveBalance * (riskPct / 100);

  let targetNotional = targetRiskUsdt / slRatio;
  const maxAllowedMargin = effectiveBalance * 0.85;
  let requiredMargin = targetNotional / lev;

  if (requiredMargin > maxAllowedMargin) {
    requiredMargin = maxAllowedMargin;
    targetNotional = requiredMargin * lev;
  }

  const qty = Number((targetNotional / px).toFixed(4));
  const actualNotional = qty * px;
  const actualMargin = actualNotional / lev;
  const actualRiskUsdt = actualNotional * slRatio;

  return {
    qty: Math.max(0.0001, qty),
    marginUsed: Number(actualMargin.toFixed(4)),
    notional: Number(actualNotional.toFixed(4)),
    riskUsdt: Number(actualRiskUsdt.toFixed(4)),
  };
}

async function executeFuturesOrder({ symbol, side, action, qty, price, orderType = 'MARKET', tpPrice = null, slPrice = null, override = {} }) {
  const sym = normalizeFuturesSymbol(symbol);
  const safeQty = Number(qty);
  if (!Number.isFinite(safeQty) || safeQty <= 0) {
    throw new Error(`Quantità Futures non valida: ${safeQty}`);
  }

  const orderSide =
    action === 'OPEN'
      ? (side === 'LONG' ? 'BUY' : 'SELL')
      : (side === 'LONG' ? 'SELL' : 'BUY');

  const positionSide = engine.hedgeMode ? side : 'BOTH';
  const { hasRenderKeys, sendRealOrders } = getRenderCredentials(override);

  if (!sendRealOrders || !hasRenderKeys) {
    return {
      simulated: true,
      symbol: sym,
      side: orderSide,
      positionSide,
      type: orderType,
      quantity: safeQty,
      price,
      reason: !sendRealOrders ? 'Invio API Reale non attivo' : 'Variabili Render BINGX_API_KEY/BINGX_SECRET_KEY mancanti',
    };
  }

  const params = {
    symbol: sym,
    side: orderSide,
    positionSide,
    type: orderType === 'LIMIT' ? 'LIMIT' : 'MARKET',
    quantity: safeQty,
  };

  if (params.type === 'LIMIT' && Number(price) > 0) {
    params.price = Number(price);
  }
  if (action === 'OPEN' && Number(tpPrice) > 0) {
    params.takeProfit = JSON.stringify({ type: 'TAKE_PROFIT_MARKET', stopPrice: Number(tpPrice), workingType: 'MARK_PRICE' });
  }
  if (action === 'OPEN' && Number(slPrice) > 0) {
    params.stopLoss = JSON.stringify({ type: 'STOP_MARKET', stopPrice: Number(slPrice), workingType: 'MARK_PRICE' });
  }

  const resp = await bingxSwapPrivate('POST', '/openApi/swap/v2/trade/order', params, override);
  return {
    simulated: false,
    symbol: sym,
    side: orderSide,
    positionSide,
    type: params.type,
    quantity: safeQty,
    price,
    order: resp.data || resp,
  };
}

function buildGridLevels(cfg) {
  const count = Math.max(2, Math.min(40, Number(cfg.grids) || 4));
  const minP = Number(cfg.minPrice);
  const maxP = Number(cfg.maxPrice);
  if (!Number.isFinite(minP) || !Number.isFinite(maxP) || maxP <= minP) return [];

  const step = (maxP - minP) / (count - 1);
  const dec = priceDecimals(maxP);

  const levels = [];
  for (let i = 0; i < count; i++) {
    const p = Number((minP + step * i).toFixed(dec));
    const sizing = computeRiskBasedOrderSize(p, cfg);
    const action = i < Math.floor(count / 2) ? 'BUY' : 'SELL';
    levels.push({
      id: i + 1,
      price: p,
      action,
      qty: sizing.qty,
      marginUsed: sizing.marginUsed,
      active: true,
    });
  }
  return levels;
}

function calcFloatingPnl(price) {
  const px = Number(price) || engine.livePrice || 0;
  if (px <= 0) return 0;
  return (engine.positions || []).reduce((acc, pos) => {
    const diff = pos.side === 'LONG' ? (px - pos.entryPrice) : (pos.entryPrice - px);
    return acc + diff * pos.qty;
  }, 0);
}

async function openPosition(side, price, reason, customQty = null, customTp = null, customSl = null, orderType = 'MARKET', override = {}) {
  const dec = priceDecimals(price);
  const sizing = computeRiskBasedOrderSize(price, engine);
  const qty = customQty && Number(customQty) > 0 ? Number(Number(customQty).toFixed(4)) : sizing.qty;
  if (qty <= 0) return;

  const usedMarginTotal = (engine.positions || []).reduce((s, p) => s + (Number(p.margin) || 0), 0);
  const effectiveBalance = Math.max(1, Number(engine.accountBalance) + Number(engine.realizedPnl || 0));
  const marginUsed = customQty && Number(customQty) > 0
    ? Number(((qty * price) / Math.max(1, Number(engine.leverage) || 10)).toFixed(4))
    : sizing.marginUsed;

  if (usedMarginTotal + marginUsed > effectiveBalance * 0.95) {
    logEvent(`Ingresso ${side} saltato: margine impegnato (${usedMarginTotal.toFixed(2)} USDT) vicino al saldo (${effectiveBalance.toFixed(2)} USDT).`, 'WARN');
    return;
  }

  const tpFactor = Math.max(0.05, Number(engine.tpPct) || 1.5) / 100;
  const slFactor = Math.max(0.05, Number(engine.slPct) || 0.8) / 100;
  const tpPrice = customTp && Number(customTp) > 0
    ? Number(Number(customTp).toFixed(dec))
    : Number((side === 'LONG' ? price * (1 + tpFactor) : price * (1 - tpFactor)).toFixed(dec));
  const slPrice = customSl && Number(customSl) > 0
    ? Number(Number(customSl).toFixed(dec))
    : Number((side === 'LONG' ? price * (1 - slFactor) : price * (1 + slFactor)).toFixed(dec));

  const res = await executeFuturesOrder({
    symbol: engine.symbol,
    side,
    action: 'OPEN',
    qty,
    price,
    orderType,
    tpPrice,
    slPrice,
    override,
  });

  const pos = {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
    symbol: engine.symbol,
    side,
    entryPrice: price,
    qty,
    margin: marginUsed,
    riskUsdt: sizing.riskUsdt,
    leverage: Number(engine.leverage) || 10,
    tpPrice,
    slPrice,
    peakPrice: price,
    trailingArmed: false,
    simulated: Boolean(res.simulated),
    openedAt: new Date().toISOString(),
    reason,
  };

  engine.positions = [...engine.positions, pos];
  pushSignal({ type: side, price, qty, reason: `${reason}${res.simulated ? ' [SIM]' : ' [LIVE]'}` });
  logEvent(
    `${side} ${qty} ${engine.symbol} @ ${price} (${res.simulated ? 'SIM' : 'LIVE'}) | TP ${tpPrice} / SL ${slPrice} — ${reason}`
  );
  return { pos, execution: res };
}

async function closePositionAtIndex(idx, price, reason, override = {}) {
  const pos = engine.positions[idx];
  if (!pos) return;

  const res = await executeFuturesOrder({
    symbol: pos.symbol || engine.symbol,
    side: pos.side,
    action: 'CLOSE',
    qty: pos.qty,
    price,
    override,
  });

  const rawDiff = pos.side === 'LONG' ? (price - pos.entryPrice) : (pos.entryPrice - price);
  const pnl = Number((rawDiff * pos.qty).toFixed(4));
  engine.realizedPnl = Number((engine.realizedPnl + pnl).toFixed(4));
  engine.closedTrades += 1;
  if (pnl >= 0) engine.wins += 1;
  else engine.losses += 1;

  engine.positions.splice(idx, 1);
  pushSignal({
    type: 'CLOSE',
    price,
    qty: pos.qty,
    reason: `${reason}${res.simulated ? ' [SIM]' : ' [LIVE]'}`,
    pnl,
  });
  logEvent(
    `CHIUSO ${pos.side} ${pos.qty} ${pos.symbol || engine.symbol} @ ${price} | PnL: ${pnl >= 0 ? '+' : ''}${pnl} USDT (${reason})`,
    pnl < 0 ? 'WARN' : 'INFO'
  );
}

async function evaluateRiskAndExits(price) {
  const dec = priceDecimals(price);
  const trailOn = Boolean(engine.trailingEnabled);
  const actPct = Math.max(0.05, Number(engine.trailingActivationPct) || 0.6) / 100;
  const cbPct = Math.max(0.05, Number(engine.trailingCallbackPct) || 0.35) / 100;

  for (let i = engine.positions.length - 1; i >= 0; i--) {
    const pos = engine.positions[i];

    if (trailOn) {
      if (pos.side === 'LONG') {
        if (price > (pos.peakPrice || pos.entryPrice)) {
          pos.peakPrice = price;
        }
        const gainRatio = (pos.peakPrice - pos.entryPrice) / pos.entryPrice;
        if (gainRatio >= actPct) {
          if (!pos.trailingArmed) {
            pos.trailingArmed = true;
            logEvent(`Trailing Stop ARMATO su LONG @ ${price} (picco ${pos.peakPrice})`, 'INFO');
          }
          const candidateSl = Number((pos.peakPrice * (1 - cbPct)).toFixed(dec));
          if (candidateSl > pos.slPrice) {
            pos.slPrice = candidateSl;
          }
        }
      } else {
        if (price < (pos.peakPrice || pos.entryPrice)) {
          pos.peakPrice = price;
        }
        const gainRatio = (pos.entryPrice - pos.peakPrice) / pos.entryPrice;
        if (gainRatio >= actPct) {
          if (!pos.trailingArmed) {
            pos.trailingArmed = true;
            logEvent(`Trailing Stop ARMATO su SHORT @ ${price} (minimo ${pos.peakPrice})`, 'INFO');
          }
          const candidateSl = Number((pos.peakPrice * (1 + cbPct)).toFixed(dec));
          if (candidateSl < pos.slPrice) {
            pos.slPrice = candidateSl;
          }
        }
      }
    }

    if (pos.side === 'LONG') {
      if (price >= pos.tpPrice) {
        await closePositionAtIndex(i, price, `TP raggiunto (${pos.tpPrice})`);
      } else if (price <= pos.slPrice) {
        const label = pos.trailingArmed ? `Trailing SL (${pos.slPrice})` : `SL colpito (${pos.slPrice})`;
        await closePositionAtIndex(i, price, label);
      }
    } else {
      if (price <= pos.tpPrice) {
        await closePositionAtIndex(i, price, `TP raggiunto (${pos.tpPrice})`);
      } else if (price >= pos.slPrice) {
        const label = pos.trailingArmed ? `Trailing SL (${pos.slPrice})` : `SL colpito (${pos.slPrice})`;
        await closePositionAtIndex(i, price, label);
      }
    }
  }

  const totalPnl = engine.realizedPnl + calcFloatingPnl(price);
  const maxLoss = Math.abs(Number(engine.maxDrawdownUsdt) || 5.0);
  if (totalPnl <= -maxLoss) {
    engine.killSwitchTriggered = true;
    for (let i = engine.positions.length - 1; i >= 0; i--) {
      await closePositionAtIndex(i, price, `KILL-SWITCH Max Drawdown (-${maxLoss} USDT)`);
    }
    engine.running = false;
    stopEngineLoop();
    logEvent(`KILL-SWITCH ATTIVATO: perdita totale ${totalPnl.toFixed(4)} USDT ha raggiunto il limite -${maxLoss} USDT.`, 'ERROR');
    return true;
  }
  return false;
}

async function runStrategyLogic(price) {
  const hist = engine.priceHistory;
  const maxOpenPositions = Math.max(1, Number(engine.grids) || 4);

  if (engine.mode === 'GRID_PRO') {
    for (const lvl of engine.gridLevels) {
      if (!lvl.active || engine.positions.length >= maxOpenPositions) continue;
      const band = Math.max(lvl.price * 0.0015, (engine.maxPrice - engine.minPrice) / (engine.grids * 6 || 12));
      if (Math.abs(price - lvl.price) <= band) {
        const side = lvl.action === 'BUY' ? 'LONG' : 'SHORT';
        const alreadySameSideNear = engine.positions.some(
          (p) => p.side === side && Math.abs(p.entryPrice - lvl.price) <= band * 1.2
        );
        if (!alreadySameSideNear) {
          await openPosition(side, price, `Grid #${lvl.id} (${lvl.action} @ ${lvl.price})`);
          lvl.action = lvl.action === 'BUY' ? 'SELL' : 'BUY';
        }
      }
    }
    return;
  }

  if (hist.length < 6) return;

  if (engine.mode === 'MOMENTUM_SCALPER') {
    const prev = hist[hist.length - 2];
    const lookback = hist[Math.max(0, hist.length - 6)];
    const impulsePct = ((price - lookback) / lookback) * 100;
    const microMovePct = ((price - prev) / prev) * 100;

    if (engine.positions.length < maxOpenPositions) {
      if (impulsePct >= 0.25 && microMovePct > 0) {
        await openPosition('LONG', price, `Momentum UP (+${impulsePct.toFixed(2)}%)`);
      } else if (impulsePct <= -0.25 && microMovePct < 0) {
        await openPosition('SHORT', price, `Momentum DOWN (${impulsePct.toFixed(2)}%)`);
      }
    }
    return;
  }

  if (engine.mode === 'MEAN_REVERSION') {
    const slice = hist.slice(-20);
    const avg = slice.reduce((a, b) => a + b, 0) / slice.length;
    const devPct = ((price - avg) / avg) * 100;

    if (engine.positions.length < maxOpenPositions) {
      if (devPct <= -0.35) {
        await openPosition('LONG', price, `Sottostima media (${devPct.toFixed(2)}%)`);
      } else if (devPct >= 0.35) {
        await openPosition('SHORT', price, `Sopra media (${devPct.toFixed(2)}%)`);
      }
    }
  }
}

async function engineTickOnce() {
  if (isLoopBusy || !engine.running || engine.killSwitchTriggered) return;
  isLoopBusy = true;
  try {
    const ticker = await fetchFuturesTicker(engine.symbol);
    const price = ticker.lastPrice;
    engine.livePrice = price;
    engine.markPrice = ticker.markPrice;
    engine.priceHistory = [...(engine.priceHistory || []), price].slice(-120);

    const killed = await evaluateRiskAndExits(price);
    if (!killed && engine.running) {
      await runStrategyLogic(price);
    }
    engine.updatedAt = new Date().toISOString();
  } catch (err) {
    logEvent(err.message, 'ERROR');
  } finally {
    isLoopBusy = false;
  }
}

function startEngineLoop() {
  stopEngineLoop();
  const interval = Math.max(800, Math.min(30000, Number(engine.tickIntervalMs) || 1500));
  engineTickOnce();
  loopTimer = setInterval(engineTickOnce, interval);
}

function stopEngineLoop() {
  if (loopTimer) {
    clearInterval(loopTimer);
    loopTimer = null;
  }
}

app.get('/api/futures/ticker', async (req, res) => {
  try {
    const sym = normalizeFuturesSymbol(req.query.symbol || engine.symbol);
    const data = await fetchFuturesTicker(sym);
    return res.json({ ok: true, ticker: data });
  } catch (err) {
    return res.status(500).json({ ok: false, error: err.message });
  }
});

app.get('/api/futures/tickers', async (req, res) => {
  try {
    const q = String(req.query.q || '').trim().toUpperCase();
    const url = `${BINGX_BASE_URL}/openApi/swap/v2/quote/ticker`;
    const resp = await fetch(url);
    const text = await resp.text();
    let raw = {};
    try {
      raw = JSON.parse(text);
    } catch (_) {
      return res.status(502).json({ ok: false, error: 'Risposta tickers BingX non JSON' });
    }
    const list = Array.isArray(raw?.data) ? raw.data : [];

    const tickers = list
      .map((item) => ({
        symbol: normalizeFuturesSymbol(item?.symbol || ''),
        price: Number(item?.lastPrice ?? item?.price ?? 0),
        changePct: Number(item?.priceChangePercent ?? 0),
      }))
      .filter((t) => t.symbol.endsWith('-USDT') && Number.isFinite(t.price) && t.price > 0)
      .filter((t) => (!q ? true : t.symbol.includes(q)))
      .slice(0, 150);

    return res.json({ ok: true, tickers });
  } catch (err) {
    return res.status(500).json({ ok: false, error: err.message });
  }
});

app.get('/api/futures/klines', async (req, res) => {
  try {
    const sym = normalizeFuturesSymbol(req.query.symbol || engine.symbol);
    const interval = String(req.query.interval || '1m');
    const limit = Math.max(20, Math.min(150, Number(req.query.limit) || 60));
    const url = `${BINGX_BASE_URL}/openApi/swap/v3/quote/klines?symbol=${encodeURIComponent(sym)}&interval=${encodeURIComponent(interval)}&limit=${limit}`;
    const resp = await fetch(url);
    const text = await resp.text();
    let raw = {};
    try {
      raw = JSON.parse(text);
    } catch (_) {
      return res.status(502).json({ ok: false, error: 'Risposta klines BingX non JSON' });
    }
    const rows = Array.isArray(raw?.data) ? raw.data : [];

    const candles = rows
      .map((c) => {
        if (Array.isArray(c)) {
          return {
            time: Number(c[0] || Date.now()),
            open: Number(c[1]),
            high: Number(c[2]),
            low: Number(c[3]),
            close: Number(c[4]),
          };
        }
        return {
          time: Number(c?.time ?? c?.t ?? Date.now()),
          open: Number(c?.open ?? c?.o),
          high: Number(c?.high ?? c?.h),
          low: Number(c?.low ?? c?.l),
          close: Number(c?.close ?? c?.c),
        };
      })
      .filter((k) => Number.isFinite(k.close) && k.close > 0);

    return res.json({ ok: true, symbol: sym, interval, candles });
  } catch (err) {
    return res.status(500).json({ ok: false, error: err.message });
  }
});

app.get('/api/futures/balance', async (req, res) => {
  try {
    const info = await fetchFuturesAccountBalance();
    return res.json({ ok: true, ...info });
  } catch (err) {
    return res.status(400).json({ ok: false, error: err.message });
  }
});

async function handleAccountBalanceSync(req, res) {
  try {
    const body = req.body || {};
    if (body.demoMode !== undefined) {
      runtimePrefs.demoMode = Boolean(body.demoMode);
    }
    if (body.sendRealOrders !== undefined) {
      runtimePrefs.sendRealOrders = Boolean(body.sendRealOrders);
    }

    const creds = getRenderCredentials(body);
    if (!creds.hasRenderKeys) {
      return res.json({
        ok: true,
        synced: false,
        hasRenderKeys: false,
        balance: null,
        liveExecutionEnabled: false,
        demoMode: creds.demoMode,
        message: 'Configura BINGX_API_KEY e BINGX_SECRET_KEY nelle variabili ambiente di Render.',
      });
    }

    const balInfo = await fetchFuturesAccountBalance(creds);
    if (Number(balInfo.balance) > 0) {
      engine.accountBalance = Number(balInfo.balance);
    }

    logEvent(
      `Sincronizzazione da Render ENV completata (${creds.demoMode ? 'VST DEMO' : 'USDT LIVE'} | Invio Reale: ${creds.sendRealOrders ? 'ON' : 'OFF'})`
    );

    return res.json({
      ok: true,
      synced: true,
      hasRenderKeys: true,
      balance: balInfo.balance,
      liveExecutionEnabled: creds.sendRealOrders,
      demoMode: creds.demoMode,
    });
  } catch (err) {
    logEvent(`Errore sincronizzazione: ${err.message}`, 'ERROR');
    return res.status(400).json({ ok: false, error: err.message });
  }
}

app.post('/api/account/balance', handleAccountBalanceSync);
app.post('/api/account/sync', handleAccountBalanceSync);

app.post('/api/futures/order', async (req, res) => {
  try {
    const body = req.body || {};
    const symbol = normalizeFuturesSymbol(body.symbol || engine.symbol);
    const side = String(body.side || 'LONG').toUpperCase() === 'SHORT' ? 'SHORT' : 'LONG';
    const orderType = String(body.orderType || 'MARKET').toUpperCase() === 'LIMIT' ? 'LIMIT' : 'MARKET';
    const leverage = Math.max(1, Math.min(125, Math.trunc(Number(body.leverage) || engine.leverage || 10)));
    const ticker = await fetchFuturesTicker(symbol);
    const execPrice = orderType === 'LIMIT' && Number(body.price) > 0 ? Number(body.price) : ticker.lastPrice;

    const creds = getRenderCredentials({
      demoMode: body.demoMode,
      sendRealOrders: body.sendRealOrders,
    });

    engine.symbol = symbol;
    engine.leverage = leverage;
    engine.livePrice = ticker.lastPrice;
    engine.markPrice = ticker.markPrice;

    await syncPositionModeAndLeverage(symbol, leverage, creds);

    const qty = Number(body.qty);
    const created = await openPosition(
      side,
      execPrice,
      body.reason || 'Ordine manuale terminale',
      Number.isFinite(qty) && qty > 0 ? qty : null,
      Number(body.tpPrice) || null,
      Number(body.slPrice) || null,
      orderType,
      creds
    );

    return res.json({
      ok: true,
      simulated: Boolean(created?.execution?.simulated),
      position: created?.pos || null,
      execution: created?.execution || null,
    });
  } catch (err) {
    logEvent(`Errore ordine: ${err.message}`, 'ERROR');
    return res.status(400).json({ ok: false, error: err.message });
  }
});

app.get('/api/engine/state', (req, res) => {
  const floatingPnl = Number(calcFloatingPnl(engine.livePrice).toFixed(4));
  const totalPnl = Number((engine.realizedPnl + floatingPnl).toFixed(4));
  const previewSizing = engine.livePrice > 0 ? computeRiskBasedOrderSize(engine.livePrice, engine) : null;
  const creds = getRenderCredentials();
  return res.json({
    ok: true,
    hasRenderKeys: creds.hasRenderKeys,
    liveExecutionEnabled: Boolean(creds.sendRealOrders && creds.hasRenderKeys),
    demoMode: creds.demoMode,
    engine: {
      ...engine,
      floatingPnl,
      totalPnl,
      previewSizing,
    },
  });
});

app.post('/api/engine/start', async (req, res) => {
  try {
    const body = req.body || {};
    const symbol = normalizeFuturesSymbol(body.symbol || engine.symbol);
    const leverage = Math.max(1, Math.min(125, Math.trunc(Number(body.leverage) || engine.leverage || 10)));
    const accountBalance = Math.max(1, Number(body.accountBalance) || engine.accountBalance || 50);
    const riskPerTradePct = Math.max(0.1, Math.min(25, Number(body.riskPerTradePct) || 1.5));
    const useAutoRiskSizing = body.useAutoRiskSizing !== undefined ? Boolean(body.useAutoRiskSizing) : true;
    const marginPerTrade = Math.max(0.5, Number(body.marginPerTrade) || engine.marginPerTrade || 5);
    const grids = Math.max(2, Math.min(40, Number(body.grids) || engine.grids || 4));
    const mode = ['GRID_PRO', 'MOMENTUM_SCALPER', 'MEAN_REVERSION'].includes(String(body.mode || '').toUpperCase())
      ? String(body.mode).toUpperCase()
      : 'GRID_PRO';

    const ticker = await fetchFuturesTicker(symbol);
    const livePrice = ticker.lastPrice;
    const dec = priceDecimals(livePrice);
    const minPrice = Number(body.minPrice) > 0 ? Number(body.minPrice) : Number((livePrice * 0.985).toFixed(dec));
    const maxPrice = Number(body.maxPrice) > minPrice ? Number(body.maxPrice) : Number((livePrice * 1.015).toFixed(dec));

    const creds = getRenderCredentials(body);
    const levSync = await syncPositionModeAndLeverage(symbol, leverage, creds);

    const nextCfg = {
      ...createInitialEngineState(),
      running: true,
      killSwitchTriggered: false,
      mode,
      symbol,
      leverage,
      accountBalance,
      riskPerTradePct,
      useAutoRiskSizing,
      marginPerTrade,
      grids,
      minPrice,
      maxPrice,
      tpPct: Math.max(0.05, Number(body.tpPct) || 1.5),
      slPct: Math.max(0.05, Number(body.slPct) || 0.8),
      trailingEnabled: body.trailingEnabled !== undefined ? Boolean(body.trailingEnabled) : true,
      trailingActivationPct: Math.max(0.05, Number(body.trailingActivationPct) || 0.6),
      trailingCallbackPct: Math.max(0.05, Number(body.trailingCallbackPct) || 0.35),
      maxDrawdownUsdt: Math.max(0.5, Number(body.maxDrawdownUsdt) || 5.0),
      tickIntervalMs: Math.max(800, Math.min(30000, Number(body.tickIntervalMs) || 1500)),
      hedgeMode: Boolean(levSync.hedgeMode),
      livePrice,
      markPrice: ticker.markPrice,
      priceHistory: [livePrice],
      updatedAt: new Date().toISOString(),
    };

    nextCfg.gridLevels = buildGridLevels(nextCfg);
    engine = nextCfg;

    const sizing = computeRiskBasedOrderSize(livePrice, engine);
    logEvent(
      `AVVIO FUTURES [${mode}] ${symbol} @ ${livePrice} | Leva ${leverage}x | Size ${sizing.qty} (Margine ${sizing.marginUsed} USDT, Rischio ${sizing.riskUsdt} USDT)`
    );
    startEngineLoop();

    return res.json({
      ok: true,
      hasRenderKeys: creds.hasRenderKeys,
      liveExecutionEnabled: Boolean(creds.sendRealOrders && creds.hasRenderKeys),
      leverageSync: levSync,
      engine,
    });
  } catch (err) {
    logEvent(err.message, 'ERROR');
    return res.status(500).json({ ok: false, error: err.message });
  }
});

app.post('/api/engine/stop', (req, res) => {
  engine.running = false;
  stopEngineLoop();
  engine.updatedAt = new Date().toISOString();
  logEvent('Motore Futures fermato dall’utente.');
  return res.json({ ok: true, engine });
});

app.post('/api/engine/kill-switch', async (req, res) => {
  try {
    engine.killSwitchTriggered = true;
    engine.running = false;
    stopEngineLoop();
    const px = engine.livePrice > 0 ? engine.livePrice : (await fetchFuturesTicker(engine.symbol)).lastPrice;
    for (let i = engine.positions.length - 1; i >= 0; i--) {
      await closePositionAtIndex(i, px, 'KILL-SWITCH MANUALE');
    }
    engine.updatedAt = new Date().toISOString();
    return res.json({ ok: true, engine });
  } catch (err) {
    return res.status(500).json({ ok: false, error: err.message });
  }
});

app.post('/api/engine/close-position', async (req, res) => {
  try {
    const id = String(req.body?.id || '');
    const idx = engine.positions.findIndex((p) => p.id === id);
    if (idx === -1) {
      return res.status(404).json({ ok: false, error: 'Posizione non trovata' });
    }
    const px = engine.livePrice > 0 ? engine.livePrice : (await fetchFuturesTicker(engine.symbol)).lastPrice;
    await closePositionAtIndex(idx, px, 'CHIUSURA MANUALE');
    return res.json({ ok: true, engine });
  } catch (err) {
    return res.status(500).json({ ok: false, error: err.message });
  }
});

app.use('/api', (req, res) => {
  return res.status(404).json({ ok: false, error: `Endpoint API non trovato: ${req.method} ${req.originalUrl}` });
});

app.get('/', (req, res) => {
  res.sendFile(path.join(__dirname, 'templates', 'index.html'));
});

app.listen(PORT, () => {
  console.log(
    `BingX Futures Beast Engine running on port ${PORT} (RENDER_KEYS=${Boolean(RENDER_API_KEY && RENDER_API_SECRET)}, LIVE_ORDERS=${RENDER_LIVE_ORDERS}, VST_DEMO=${RENDER_VST_DEMO}, AUTO_TRADE=${RENDER_AUTO_TRADE})`
  );
});
