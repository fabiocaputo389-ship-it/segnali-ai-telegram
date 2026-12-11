require('dotenv').config();
const express = require('express');
const crypto = require('crypto');
const path = require('path');

const app = express();
const PORT = process.env.PORT || 3000;

const BINGX_BASE_URL = (process.env.BINGX_BASE_URL || 'https://open-api.bingx.com').replace(/\/+$/, '');
const BINGX_API_KEY = (process.env.BINGX_API_KEY || '').trim();
const BINGX_API_SECRET = (process.env.BINGX_API_SECRET || '').trim();
const BINGX_LIVE_FUTURES = String(process.env.BINGX_LIVE_FUTURES || 'false').toLowerCase() === 'true';

app.use(express.json());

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
    mode: 'GRID_PRO', // 'GRID_PRO' | 'MOMENTUM_SCALPER' | 'MEAN_REVERSION'
    symbol: 'BTC-USDT',
    leverage: 10,
    marginPerTrade: 5,
    grids: 4,
    minPrice: 0,
    maxPrice: 0,
    tpPct: 1.2,
    slPct: 0.8,
    maxDrawdownUsdt: 2.5,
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
let loopTimer = null;
let isLoopBusy = false;

function logEvent(message, level = 'INFO') {
  const entry = {
    time: new Date().toISOString(),
    level,
    message: String(message),
  };
  engine.logs = [entry, ...(engine.logs || [])].slice(0, 120);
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

function signBingxQuery(paramsObj) {
  const sorted = Object.keys(paramsObj)
    .filter((k) => paramsObj[k] !== undefined && paramsObj[k] !== null && paramsObj[k] !== '')
    .sort();
  const qs = sorted.map((k) => `${k}=${encodeURIComponent(String(paramsObj[k]))}`).join('&');
  const signature = crypto.createHmac('sha256', BINGX_API_SECRET).update(qs).digest('hex');
  return `${qs}&signature=${signature}`;
}

async function bingxSwapPrivate(method, endpoint, params = {}) {
  if (!BINGX_API_KEY || !BINGX_API_SECRET) {
    throw new Error('BINGX_API_KEY o BINGX_API_SECRET mancanti nelle variabili ambiente.');
  }
  const fullParams = {
    ...params,
    timestamp: Date.now(),
    recvWindow: 10000,
  };
  const signed = signBingxQuery(fullParams);
  const url = `${BINGX_BASE_URL}${endpoint}?${signed}`;
  const resp = await fetch(url, {
    method,
    headers: {
      'X-BX-APIKEY': BINGX_API_KEY,
      'Content-Type': 'application/json',
    },
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok || (data && data.code !== undefined && Number(data.code) !== 0)) {
    throw new Error(`BingX [${endpoint}] ${data?.msg || data?.message || resp.statusText} (code=${data?.code ?? resp.status})`);
  }
  return data;
}

async function fetchFuturesTicker(symbol) {
  const sym = normalizeFuturesSymbol(symbol);
  const url = `${BINGX_BASE_URL}/openApi/swap/v2/quote/ticker?symbol=${encodeURIComponent(sym)}`;
  const resp = await fetch(url);
  const raw = await resp.json().catch(() => ({}));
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

async function syncPositionModeAndLeverage(symbol, leverage) {
  const sym = normalizeFuturesSymbol(symbol);
  const lev = Math.max(1, Math.min(125, Math.trunc(Number(leverage) || 10)));

  if (!BINGX_LIVE_FUTURES || !BINGX_API_KEY || !BINGX_API_SECRET) {
    return { simulated: true, hedgeMode: engine.hedgeMode, leverage: lev };
  }

  let isHedge = false;
  try {
    const dual = await bingxSwapPrivate('GET', '/openApi/swap/v2/user/dualSidePosition');
    isHedge = Boolean(dual?.data?.dualSidePosition);
  } catch (_) {
    isHedge = false;
  }

  engine.hedgeMode = isHedge;
  const sidesToSync = isHedge ? ['LONG', 'SHORT'] : ['BOTH'];

  for (const side of sidesToSync) {
    await bingxSwapPrivate('POST', '/openApi/swap/v2/trade/leverage', {
      symbol: sym,
      side,
      leverage: lev,
    });
  }

  return { simulated: false, hedgeMode: isHedge, leverage: lev };
}

async function executeFuturesOrder({ symbol, side, action, qty, price }) {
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

  if (!BINGX_LIVE_FUTURES) {
    return {
      simulated: true,
      symbol: sym,
      side: orderSide,
      positionSide,
      type: 'MARKET',
      quantity: safeQty,
      price,
    };
  }

  const params = {
    symbol: sym,
    side: orderSide,
    positionSide,
    type: 'MARKET',
    quantity: safeQty,
  };

  const resp = await bingxSwapPrivate('POST', '/openApi/swap/v2/trade/order', params);
  return {
    simulated: false,
    symbol: sym,
    side: orderSide,
    positionSide,
    type: 'MARKET',
    quantity: safeQty,
    price,
    order: resp.data || resp,
  };
}

function buildGridLevels({ minPrice, maxPrice, grids, marginPerTrade, leverage }) {
  const count = Math.max(2, Math.min(40, Number(grids) || 4));
  const minP = Number(minPrice);
  const maxP = Number(maxPrice);
  if (!Number.isFinite(minP) || !Number.isFinite(maxP) || maxP <= minP) return [];

  const step = (maxP - minP) / (count - 1);
  const dec = priceDecimals(maxP);
  const lev = Math.max(1, Number(leverage) || 10);
  const m = Math.max(0.5, Number(marginPerTrade) || 5);

  const levels = [];
  for (let i = 0; i < count; i++) {
    const p = Number((minP + step * i).toFixed(dec));
    const notional = m * lev;
    const qty = Number((notional / p).toFixed(4));
    const action = i < Math.floor(count / 2) ? 'BUY' : 'SELL';
    levels.push({
      id: i + 1,
      price: p,
      action,
      qty: Math.max(0.0001, qty),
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

async function openPosition(side, price, reason) {
  const dec = priceDecimals(price);
  const notional = Math.max(1, Number(engine.marginPerTrade) || 5) * Math.max(1, Number(engine.leverage) || 10);
  const qty = Number((notional / price).toFixed(4));
  if (qty <= 0) return;

  const res = await executeFuturesOrder({
    symbol: engine.symbol,
    side,
    action: 'OPEN',
    qty,
    price,
  });

  const tpFactor = Math.max(0.05, Number(engine.tpPct) || 1.2) / 100;
  const slFactor = Math.max(0.05, Number(engine.slPct) || 0.8) / 100;
  const tpPrice = Number((side === 'LONG' ? price * (1 + tpFactor) : price * (1 - tpFactor)).toFixed(dec));
  const slPrice = Number((side === 'LONG' ? price * (1 - slFactor) : price * (1 + slFactor)).toFixed(dec));

  const pos = {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
    side,
    entryPrice: price,
    qty,
    margin: Number(engine.marginPerTrade) || 5,
    leverage: Number(engine.leverage) || 10,
    tpPrice,
    slPrice,
    openedAt: new Date().toISOString(),
    reason,
  };

  engine.positions = [...engine.positions, pos];
  pushSignal({ type: side, price, qty, reason: `${reason}${res.simulated ? ' [SIM]' : ' [LIVE]'}` });
  logEvent(`${side} ${qty} ${engine.symbol} @ ${price} (TP ${tpPrice} / SL ${slPrice}) — ${reason}`);
}

async function closePositionAtIndex(idx, price, reason) {
  const pos = engine.positions[idx];
  if (!pos) return;

  const res = await executeFuturesOrder({
    symbol: engine.symbol,
    side: pos.side,
    action: 'CLOSE',
    qty: pos.qty,
    price,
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
    `CHIUSO ${pos.side} ${pos.qty} ${engine.symbol} @ ${price} | PnL: ${pnl >= 0 ? '+' : ''}${pnl} USDT (${reason})`,
    pnl < 0 ? 'WARN' : 'INFO'
  );
}

async function evaluateRiskAndExits(price) {
  for (let i = engine.positions.length - 1; i >= 0; i--) {
    const pos = engine.positions[i];
    if (pos.side === 'LONG') {
      if (price >= pos.tpPrice) {
        await closePositionAtIndex(i, price, `TP raggiunto (${pos.tpPrice})`);
      } else if (price <= pos.slPrice) {
        await closePositionAtIndex(i, price, `SL colpito (${pos.slPrice})`);
      }
    } else {
      if (price <= pos.tpPrice) {
        await closePositionAtIndex(i, price, `TP raggiunto (${pos.tpPrice})`);
      } else if (price >= pos.slPrice) {
        await closePositionAtIndex(i, price, `SL colpito (${pos.slPrice})`);
      }
    }
  }

  const totalPnl = engine.realizedPnl + calcFloatingPnl(price);
  const maxLoss = Math.abs(Number(engine.maxDrawdownUsdt) || 2.5);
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
    const raw = await resp.json().catch(() => ({}));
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
    const raw = await resp.json().catch(() => ({}));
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

app.get('/api/engine/state', (req, res) => {
  const floatingPnl = Number(calcFloatingPnl(engine.livePrice).toFixed(4));
  const totalPnl = Number((engine.realizedPnl + floatingPnl).toFixed(4));
  return res.json({
    ok: true,
    liveExecutionEnabled: BINGX_LIVE_FUTURES,
    engine: {
      ...engine,
      floatingPnl,
      totalPnl,
    },
  });
});

app.post('/api/engine/start', async (req, res) => {
  try {
    const body = req.body || {};
    const symbol = normalizeFuturesSymbol(body.symbol || engine.symbol);
    const leverage = Math.max(1, Math.min(125, Math.trunc(Number(body.leverage) || engine.leverage || 10)));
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

    const levSync = await syncPositionModeAndLeverage(symbol, leverage);

    engine = {
      ...createInitialEngineState(),
      running: true,
      killSwitchTriggered: false,
      mode,
      symbol,
      leverage,
      marginPerTrade,
      grids,
      minPrice,
      maxPrice,
      tpPct: Math.max(0.05, Number(body.tpPct) || 1.2),
      slPct: Math.max(0.05, Number(body.slPct) || 0.8),
      maxDrawdownUsdt: Math.max(0.5, Number(body.maxDrawdownUsdt) || 2.5),
      tickIntervalMs: Math.max(800, Math.min(30000, Number(body.tickIntervalMs) || 1500)),
      hedgeMode: Boolean(levSync.hedgeMode),
      livePrice,
      markPrice: ticker.markPrice,
      priceHistory: [livePrice],
      gridLevels: buildGridLevels({ minPrice, maxPrice, grids, marginPerTrade, leverage }),
      updatedAt: new Date().toISOString(),
    };

    logEvent(
      `AVVIO FUTURES BEAST [${mode}] su ${symbol} @ ${livePrice} | Leva ${leverage}x | Margine ${marginPerTrade} USDT | TP ${engine.tpPct}% / SL ${engine.slPct}%`
    );
    startEngineLoop();

    return res.json({
      ok: true,
      liveExecutionEnabled: BINGX_LIVE_FUTURES,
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

app.get('/', (req, res) => {
  res.sendFile(path.join(__dirname, 'templates', 'index.html'));
});

app.listen(PORT, () => {
  console.log(`BingX Futures Beast Engine running on port ${PORT} (LIVE=${BINGX_LIVE_FUTURES})`);
});
