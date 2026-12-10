const express = require('express');
const path = require('path');
const crypto = require('crypto');

const app = express();
app.use(express.json());
app.use(express.static(path.join(__dirname, 'public')));

const PORT = process.env.PORT || 3000;
const BINGX_BASE_URL = process.env.BINGX_BASE_URL || 'https://open-api.bingx.com';
const BINGX_API_KEY = process.env.BINGX_API_KEY || '';
const BINGX_SECRET_KEY = process.env.BINGX_SECRET_KEY || '';
const BINGX_LIVE_ORDERS = process.env.BINGX_LIVE_ORDERS === 'true';

const STRATEGY_CONFIGS = {
  FUTURES_GRID: {
    id: 'FUTURES_GRID',
    label: 'Griglia Futures',
    market: 'FUTURES',
    defaultLeverage: 3,
    defaultGrids: 2,
    rangePct: 0.025,
  },
  FUTURES_SHORT_GRID: {
    id: 'FUTURES_SHORT_GRID',
    label: 'Griglia Futures Ribassista',
    market: 'FUTURES',
    defaultLeverage: 3,
    defaultGrids: 2,
    rangePct: 0.03,
  },
  SPOT_GRID: {
    id: 'SPOT_GRID',
    label: 'Griglia Spot',
    market: 'SPOT',
    defaultLeverage: 1,
    defaultGrids: 2,
    rangePct: 0.03,
  },
  SPOT_INFINITY: {
    id: 'SPOT_INFINITY',
    label: 'Griglia Spot Infinity',
    market: 'SPOT',
    defaultLeverage: 1,
    defaultGrids: 3,
    rangePct: 0.04,
  },
};

let gridState = {
  active: false,
  strategy: 'FUTURES_GRID',
  symbol: 'LTC-USDT',
  livePrice: 36.38,
  minPrice: 35.47,
  maxPrice: 37.29,
  grids: 2,
  margin: 2,
  leverage: 3,
  realizedPnl: 0,
  closedCycles: 0,
  levels: [],
  logs: [],
  updatedAt: null,
};

function pushLog(message, level = 'INFO') {
  const entry = {
    time: new Date().toISOString(),
    level,
    message,
  };
  gridState.logs = [entry, ...gridState.logs].slice(0, 120);
  return entry;
}

function normalizeSpotSymbol(symbol) {
  const clean = String(symbol || '')
    .trim()
    .toUpperCase()
    .replace(/[^A-Z0-9-]/g, '');
  if (!clean) return '';
  if (clean.includes('-')) return clean;
  if (clean.endsWith('USDT')) return `${clean.slice(0, -4)}-USDT`;
  return clean;
}

function buildSignedQuery(params = {}) {
  const sorted = Object.entries({
    ...params,
    timestamp: Date.now(),
    recvWindow: 5000,
  })
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .sort(([a], [b]) => a.localeCompare(b));

  const query = sorted
    .map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`)
    .join('&');

  const signature = crypto
    .createHmac('sha256', BINGX_SECRET_KEY)
    .update(query)
    .digest('hex');

  return `${query}&signature=${signature}`;
}

async function bingxPrivateCall(method, endpoint, params = {}) {
  if (!BINGX_API_KEY || !BINGX_SECRET_KEY) {
    throw new Error('BINGX_API_KEY o BINGX_SECRET_KEY non configurate su Render');
  }

  const url = `${BINGX_BASE_URL}${endpoint}?${buildSignedQuery(params)}`;
  const res = await fetch(url, {
    method,
    headers: {
      'X-BX-APIKEY': BINGX_API_KEY,
      'Content-Type': 'application/json',
    },
  });

  const data = await res.json();
  if (!res.ok || (data && data.code !== undefined && Number(data.code) !== 0)) {
    throw new Error(
      `BingX API [${endpoint}] code=${data?.code ?? res.status} msg=${data?.msg || res.statusText}`
    );
  }
  return data;
}

async function detectHedgeMode() {
  try {
    const resp = await bingxPrivateCall('GET', '/openApi/swap/v1/positionSide/dual');
    const raw = resp?.data?.dualSidePosition ?? resp?.dualSidePosition;
    if (typeof raw === 'boolean') return raw;
    if (typeof raw === 'string') return raw.toLowerCase() === 'true';
    return null;
  } catch (_) {
    return null;
  }
}

async function syncBingxLeverage({ symbol, leverage, side = 'BOTH' }) {
  const cleanSymbol = String(symbol).trim().toUpperCase();
  const cleanLev = Math.max(1, Math.min(125, Math.trunc(Number(leverage) || 3)));

  if (!BINGX_LIVE_ORDERS) {
    return {
      ok: true,
      simulated: true,
      symbol: cleanSymbol,
      leverage: cleanLev,
      message: 'Leva simulata (BINGX_LIVE_ORDERS != true)',
    };
  }

  const dualSide = await detectHedgeMode();
  const requestedSide = String(side || 'BOTH').toUpperCase();

  if (dualSide === false) {
    const resp = await bingxPrivateCall('POST', '/openApi/swap/v2/trade/leverage', {
      symbol: cleanSymbol,
      side: 'BOTH',
      leverage: cleanLev,
    });
    return {
      ok: true,
      simulated: false,
      mode: 'ONE_WAY',
      symbol: cleanSymbol,
      leverage: cleanLev,
      applied: [{ side: 'BOTH', leverage: cleanLev, data: resp.data || resp }],
    };
  }

  if (dualSide === true) {
    const sides = requestedSide === 'BOTH' ? ['LONG', 'SHORT'] : [requestedSide];
    const applied = [];
    for (const s of sides) {
      const resp = await bingxPrivateCall('POST', '/openApi/swap/v2/trade/leverage', {
        symbol: cleanSymbol,
        side: s,
        leverage: cleanLev,
      });
      applied.push({ side: s, leverage: cleanLev, data: resp.data || resp });
    }
    return {
      ok: true,
      simulated: false,
      mode: 'HEDGE',
      symbol: cleanSymbol,
      leverage: cleanLev,
      applied,
    };
  }

  try {
    const resp = await bingxPrivateCall('POST', '/openApi/swap/v2/trade/leverage', {
      symbol: cleanSymbol,
      side: 'BOTH',
      leverage: cleanLev,
    });
    return {
      ok: true,
      simulated: false,
      mode: 'AUTO_BOTH',
      symbol: cleanSymbol,
      leverage: cleanLev,
      applied: [{ side: 'BOTH', leverage: cleanLev, data: resp.data || resp }],
    };
  } catch (_) {
    const applied = [];
    for (const s of ['LONG', 'SHORT']) {
      const resp = await bingxPrivateCall('POST', '/openApi/swap/v2/trade/leverage', {
        symbol: cleanSymbol,
        side: s,
        leverage: cleanLev,
      });
      applied.push({ side: s, leverage: cleanLev, data: resp.data || resp });
    }
    return {
      ok: true,
      simulated: false,
      mode: 'AUTO_HEDGE',
      symbol: cleanSymbol,
      leverage: cleanLev,
      applied,
    };
  }
}

async function placeBingxSpotOrder({ symbol, side, qty, price, type = 'LIMIT' }) {
  const spotSymbol = normalizeSpotSymbol(symbol);
  const orderSide = String(side).toUpperCase() === 'SELL' ? 'SELL' : 'BUY';
  const safeQty = Number(qty);
  const safePrice = Number(price);

  if (!spotSymbol || !Number.isFinite(safeQty) || safeQty <= 0) {
    throw new Error(`Parametri ordine Spot non validi per ${spotSymbol}`);
  }

  if (!BINGX_LIVE_ORDERS) {
    return {
      ok: true,
      simulated: true,
      symbol: spotSymbol,
      side: orderSide,
      type,
      quantity: safeQty,
      price: safePrice,
    };
  }

  const params = {
    symbol: spotSymbol,
    side: orderSide,
    type,
    quantity: safeQty,
  };

  if (type === 'LIMIT' && Number.isFinite(safePrice) && safePrice > 0) {
    params.price = safePrice;
  }

  const resp = await bingxPrivateCall('POST', '/openApi/spot/v1/trade/order', params);
  return {
    ok: true,
    simulated: false,
    symbol: spotSymbol,
    side: orderSide,
    type,
    quantity: safeQty,
    price: safePrice,
    order: resp.data || resp,
  };
}

function generateGridLevels({ minPrice, maxPrice, grids, margin, leverage, strategy }) {
  const count = Math.max(2, Math.min(30, Number(grids) || 2));
  const minP = Number(minPrice);
  const maxP = Number(maxPrice);
  const totalMargin = Math.max(0.1, Number(margin) || 2);
  const isSpot = strategy === 'SPOT_GRID' || strategy === 'SPOT_INFINITY';
  const effLev = isSpot ? 1 : Math.max(1, Math.trunc(Number(leverage) || 3));

  const step = (maxP - minP) / (count - 1 || 1);
  const notionalPerGrid = (totalMargin * effLev) / count;
  const decimals = maxP < 0.01 ? 6 : maxP < 1 ? 5 : maxP < 100 ? 4 : 2;

  const levels = [];
  for (let i = 0; i < count; i++) {
    const price = Number((minP + step * i).toFixed(decimals));
    const qty = price > 0 ? Number((notionalPerGrid / price).toFixed(4)) : 0;
    const upperHalf = i >= Math.floor(count / 2);
    const nextAction = strategy === 'FUTURES_SHORT_GRID' ? 'SELL' : upperHalf ? 'SELL' : 'BUY';

    levels.push({
      id: i + 1,
      price,
      nextAction,
      qty,
      status: 'IN ATTESA',
      entryPrice: null,
    });
  }

  return levels;
}

app.get('/api/bingx/tickers', async (req, res) => {
  try {
    const q = String(req.query.q || '').trim().toUpperCase();
    const market = String(req.query.market || 'ALL').toUpperCase();
    const onlyUsdt = String(req.query.usdtOnly || '1') !== '0';
    const items = [];

    if (market === 'ALL' || market === 'FUTURES') {
      const swapRes = await fetch(`${BINGX_BASE_URL}/openApi/swap/v2/quote/price`);
      const swapJson = await swapRes.json();
      const arr = Array.isArray(swapJson?.data)
        ? swapJson.data
        : swapJson?.data
          ? [swapJson.data]
          : [];

      for (const row of arr) {
        const sym = String(row?.symbol || '').trim().toUpperCase();
        const price = Number(row?.price ?? row?.lastPrice ?? row?.markPrice);
        if (!sym || !Number.isFinite(price) || price <= 0) continue;
        if (onlyUsdt && !sym.endsWith('-USDT')) continue;
        items.push({ symbol: sym, price, market: 'FUTURES' });
      }
    }

    if (market === 'ALL' || market === 'SPOT') {
      const spotRes = await fetch(`${BINGX_BASE_URL}/openApi/spot/v1/ticker/price`);
      const spotJson = await spotRes.json();
      const arr = Array.isArray(spotJson?.data) ? spotJson.data : [];

      for (const row of arr) {
        const sym = normalizeSpotSymbol(row?.symbol);
        const price = Number(row?.price ?? row?.trades?.[0]?.price);
        if (!sym || !Number.isFinite(price) || price <= 0) continue;
        if (onlyUsdt && !sym.endsWith('-USDT')) continue;
        items.push({ symbol: sym, price, market: 'SPOT' });
      }
    }

    const deduped = Array.from(
      new Map(items.map((x) => [`${x.market}:${x.symbol}`, x])).values()
    )
      .filter((x) => (!q ? true : x.symbol.includes(q)))
      .sort((a, b) => a.symbol.localeCompare(b.symbol));

    return res.json({ ok: true, count: deduped.length, tickers: deduped });
  } catch (err) {
    return res.status(500).json({ ok: false, error: err.message });
  }
});

app.get('/api/grid/state', (_req, res) => {
  res.json({
    ok: true,
    liveOrdersEnabled: BINGX_LIVE_ORDERS,
    strategies: STRATEGY_CONFIGS,
    grid: gridState,
  });
});

app.post('/api/grid/activate', async (req, res) => {
  try {
    const {
      strategy = 'FUTURES_GRID',
      symbol = 'LTC-USDT',
      livePrice,
      minPrice,
      maxPrice,
      grids = 2,
      margin = 2,
      leverage = 3,
      side = 'BOTH',
    } = req.body || {};

    const stratObj = STRATEGY_CONFIGS[strategy] || STRATEGY_CONFIGS.FUTURES_GRID;
    const isSpot = stratObj.market === 'SPOT';
    const cleanSymbol = isSpot
      ? normalizeSpotSymbol(symbol)
      : String(symbol).trim().toUpperCase();
    const minP = Number(minPrice);
    const maxP = Number(maxPrice);
    const count = Math.max(2, Math.min(30, Number(grids) || 2));
    const totalMargin = Number(margin) || 2;
    const effLev = isSpot ? 1 : Math.max(1, Math.min(125, Math.trunc(Number(leverage) || 3)));

    if (!cleanSymbol || !Number.isFinite(minP) || !Number.isFinite(maxP) || minP <= 0 || maxP <= minP) {
      return res.status(400).json({ ok: false, error: 'Simbolo o range Prezzo Min / Prezzo Max non validi' });
    }

    const leverageSync = isSpot
      ? { ok: true, simulated: !BINGX_LIVE_ORDERS, symbol: cleanSymbol, leverage: 1, mode: 'SPOT' }
      : await syncBingxLeverage({ symbol: cleanSymbol, leverage: effLev, side });

    const levels = generateGridLevels({
      minPrice: minP,
      maxPrice: maxP,
      grids: count,
      margin: totalMargin,
      leverage: effLev,
      strategy: stratObj.id,
    });

    gridState = {
      ...gridState,
      active: true,
      strategy: stratObj.id,
      symbol: cleanSymbol,
      livePrice:
        Number.isFinite(Number(livePrice)) && Number(livePrice) > 0
          ? Number(livePrice)
          : Number(((minP + maxP) / 2).toFixed(6)),
      minPrice: minP,
      maxPrice: maxP,
      grids: count,
      margin: totalMargin,
      leverage: effLev,
      levels,
      updatedAt: new Date().toISOString(),
    };

    pushLog(
      `Attivato ${stratObj.label} su ${cleanSymbol} (Live: ${gridState.livePrice} • Range: ${minP} - ${maxP}) • ${count} griglie • margine ${totalMargin} USDT • leva ${effLev}x (${leverageSync.simulated ? 'SIMULATA' : 'BINGX LIVE'})`
    );

    return res.json({ ok: true, grid: gridState, leverageSync });
  } catch (err) {
    pushLog(err.message, 'ERROR');
    return res.status(500).json({ ok: false, error: err.message });
  }
});

app.post('/api/grid/tick', async (req, res) => {
  if (!gridState.active || !gridState.levels.length) {
    return res.status(400).json({ ok: false, error: 'Nessuna griglia attiva' });
  }

  const price = Number(req.body?.price);
  if (!Number.isFinite(price) || price <= 0) {
    return res.status(400).json({ ok: false, error: 'Prezzo tick non valido' });
  }

  gridState.livePrice = price;
  const isSpotStrategy = gridState.strategy === 'SPOT_GRID' || gridState.strategy === 'SPOT_INFINITY';
  let triggered = null;

  try {
    for (const lvl of gridState.levels) {
      const tolerance = Math.max(
        lvl.price * 0.015,
        (gridState.maxPrice - gridState.minPrice) / (gridState.grids * 2)
      );

      if (Math.abs(price - lvl.price) <= tolerance) {
        if (lvl.status === 'IN ATTESA') {
          const actionToSend = lvl.nextAction;
          let spotInfo = '';

          if (isSpotStrategy) {
            const spotRes = await placeBingxSpotOrder({
              symbol: gridState.symbol,
              side: actionToSend,
              qty: lvl.qty,
              price: lvl.price,
              type: 'LIMIT',
            });
            spotInfo = spotRes.simulated
              ? ' [Spot simulato]'
              : ` [Spot reale inviato: ${actionToSend} ${lvl.qty} @ ${lvl.price}]`;
          }

          lvl.status = `IN POS @ ${lvl.price}`;
          lvl.entryPrice = price;
          lvl.nextAction = actionToSend === 'BUY' ? 'SELL' : 'BUY';
          triggered = `Livello #${lvl.id} (${lvl.price}) attivato a ${price}${spotInfo}`;
          break;
        } else if (lvl.entryPrice !== null && Math.abs(price - lvl.entryPrice) > tolerance * 0.6) {
          const closeAction = lvl.nextAction;
          let spotInfo = '';

          if (isSpotStrategy) {
            const spotRes = await placeBingxSpotOrder({
              symbol: gridState.symbol,
              side: closeAction,
              qty: lvl.qty,
              price: lvl.price,
              type: 'LIMIT',
            });
            spotInfo = spotRes.simulated
              ? ' [Chiusura Spot simulata]'
              : ` [Chiusura Spot reale: ${closeAction} ${lvl.qty} @ ${lvl.price}]`;
          }

          const cyclePnl = Number((Math.abs(price - lvl.entryPrice) * lvl.qty).toFixed(4));
          gridState.realizedPnl = Number((gridState.realizedPnl + cyclePnl).toFixed(4));
          gridState.closedCycles += 1;
          lvl.status = 'IN ATTESA';
          lvl.entryPrice = null;
          lvl.nextAction = closeAction === 'BUY' ? 'SELL' : 'BUY';
          triggered = `Ciclo chiuso su livello #${lvl.id} a ${price} (+${cyclePnl} USDT)${spotInfo}`;
          break;
        }
      }
    }

    gridState.updatedAt = new Date().toISOString();
    const msg = triggered || `Tick a ${price}: nessun livello attraversato`;
    pushLog(msg);

    return res.json({ ok: true, message: msg, grid: gridState });
  } catch (err) {
    pushLog(err.message, 'ERROR');
    return res.status(500).json({ ok: false, error: err.message });
  }
});

app.post('/api/grid/stop', (_req, res) => {
  gridState.active = false;
  gridState.updatedAt = new Date().toISOString();
  pushLog(`Griglia fermata su ${gridState.symbol}`);
  return res.json({ ok: true, grid: gridState });
});

app.get('*', (_req, res) => {
  res.sendFile(path.join(__dirname, 'templates', 'index.html'));
});

app.listen(PORT, () => {
  console.log(`Server Grid Bot avviato sulla porta ${PORT}`);
});
