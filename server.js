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
    note: 'Cicli su range con leva contenuta (2x-3x)',
  },
  FUTURES_SHORT_GRID: {
    id: 'FUTURES_SHORT_GRID',
    label: 'Griglia Futures Ribassista',
    market: 'FUTURES',
    defaultLeverage: 3,
    defaultGrids: 2,
    rangePct: 0.03,
    note: 'Orientata a fasi ribassiste o deboli con leva bassa',
  },
  SPOT_GRID: {
    id: 'SPOT_GRID',
    label: 'Griglia Spot',
    market: 'SPOT',
    defaultLeverage: 1,
    defaultGrids: 2,
    rangePct: 0.03,
    note: 'Griglia classica senza leva e senza rischio liquidazione',
  },
  SPOT_INFINITY: {
    id: 'SPOT_INFINITY',
    label: 'Griglia Spot Infinity',
    market: 'SPOT',
    defaultLeverage: 1,
    defaultGrids: 3,
    rangePct: 0.04,
    note: 'Senza tetto massimo rigido per fasi rialziste estese',
  },
};

let gridState = {
  active: false,
  strategy: 'FUTURES_GRID',
  symbol: 'LTC-USDT',
  minPrice: 35.4,
  maxPrice: 37.35,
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
  gridState.logs = [entry, ...gridState.logs].slice(0, 100);
  return entry;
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

async function syncBingxLeverage({ symbol, leverage, side = 'BOTH' }) {
  const cleanSymbol = String(symbol).trim().toUpperCase();
  const cleanLev = Math.max(1, Math.min(125, Number(leverage) || 3));

  if (!BINGX_LIVE_ORDERS) {
    return {
      ok: true,
      simulated: true,
      symbol: cleanSymbol,
      leverage: cleanLev,
      message: 'Leva simulata (BINGX_LIVE_ORDERS != true)',
    };
  }

  const sidesToTry = side === 'BOTH' ? ['LONG', 'SHORT'] : [String(side).toUpperCase()];
  const applied = [];

  for (const s of sidesToTry) {
    try {
      const resp = await bingxPrivateCall('POST', '/openApi/swap/v2/trade/leverage', {
        symbol: cleanSymbol,
        side: s,
        leverage: cleanLev,
      });
      applied.push({ side: s, leverage: cleanLev, ok: true, data: resp.data || resp });
    } catch (err) {
      if (s === 'BOTH') {
        const fallbackResp = await bingxPrivateCall('POST', '/openApi/swap/v2/trade/leverage', {
          symbol: cleanSymbol,
          side: 'BOTH',
          leverage: cleanLev,
        });
        applied.push({ side: 'BOTH', leverage: cleanLev, ok: true, data: fallbackResp.data || fallbackResp });
        break;
      }
      throw err;
    }
  }

  return {
    ok: true,
    simulated: false,
    symbol: cleanSymbol,
    leverage: cleanLev,
    applied,
  };
}

function generateGridLevels({ minPrice, maxPrice, grids, margin, leverage, strategy }) {
  const count = Math.max(2, Math.min(30, Number(grids) || 2));
  const minP = Number(minPrice);
  const maxP = Number(maxPrice);
  const totalMargin = Math.max(0.1, Number(margin) || 2);
  const isSpot = strategy === 'SPOT_GRID' || strategy === 'SPOT_INFINITY';
  const effLev = isSpot ? 1 : Math.max(1, Number(leverage) || 3);

  const step = (maxP - minP) / (count - 1 || 1);
  const notionalPerGrid = (totalMargin * effLev) / count;
  const decimals = maxP < 1 ? 6 : 2;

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
      minPrice,
      maxPrice,
      grids = 2,
      margin = 2,
      leverage = 3,
      side = 'BOTH',
    } = req.body || {};

    const stratObj = STRATEGY_CONFIGS[strategy] || STRATEGY_CONFIGS.FUTURES_GRID;
    const cleanSymbol = String(symbol).trim().toUpperCase();
    const minP = Number(minPrice);
    const maxP = Number(maxPrice);
    const count = Math.max(2, Math.min(30, Number(grids) || 2));
    const totalMargin = Number(margin) || 2;
    const isSpot = stratObj.market === 'SPOT';
    const effLev = isSpot ? 1 : Math.max(1, Math.min(125, Number(leverage) || 3));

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
      minPrice: minP,
      maxPrice: maxP,
      grids: count,
      margin: totalMargin,
      leverage: effLev,
      levels,
      updatedAt: new Date().toISOString(),
    };

    pushLog(
      `Attivato ${stratObj.label} su ${cleanSymbol} [${minP} - ${maxP}] • ${count} griglie • margine ${totalMargin} USDT • leva ${effLev}x (${leverageSync.simulated ? 'SIMULATA' : 'BINGX LIVE'})`
    );

    return res.json({ ok: true, grid: gridState, leverageSync });
  } catch (err) {
    pushLog(err.message, 'ERROR');
    return res.status(500).json({ ok: false, error: err.message });
  }
});

app.post('/api/grid/tick', (req, res) => {
  if (!gridState.active || !gridState.levels.length) {
    return res.status(400).json({ ok: false, error: 'Nessuna griglia attiva' });
  }

  const price = Number(req.body?.price);
  if (!Number.isFinite(price) || price <= 0) {
    return res.status(400).json({ ok: false, error: 'Prezzo tick non valido' });
  }

  let triggered = null;

  for (const lvl of gridState.levels) {
    const tolerance = Math.max(lvl.price * 0.015, (gridState.maxPrice - gridState.minPrice) / (gridState.grids * 2));
    if (Math.abs(price - lvl.price) <= tolerance) {
      if (lvl.status === 'IN ATTESA') {
        lvl.status = `IN POS @ ${lvl.price}`;
        lvl.entryPrice = price;
        lvl.nextAction = lvl.nextAction === 'BUY' ? 'SELL' : 'BUY';
        triggered = `Livello #${lvl.id} (${lvl.price}) attivato a prezzo ${price}`;
        break;
      } else if (lvl.entryPrice !== null && Math.abs(price - lvl.entryPrice) > tolerance * 0.6) {
        const cyclePnl = Number((Math.abs(price - lvl.entryPrice) * lvl.qty).toFixed(4));
        gridState.realizedPnl = Number((gridState.realizedPnl + cyclePnl).toFixed(4));
        gridState.closedCycles += 1;
        lvl.status = 'IN ATTESA';
        lvl.entryPrice = null;
        lvl.nextAction = lvl.nextAction === 'BUY' ? 'SELL' : 'BUY';
        triggered = `Ciclo chiuso su livello #${lvl.id} a ${price} (+${cyclePnl} USDT)`;
        break;
      }
    }
  }

  gridState.updatedAt = new Date().toISOString();
  const msg = triggered || `Tick a ${price}: nessun livello attraversato`;
  pushLog(msg);

  return res.json({ ok: true, message: msg, grid: gridState });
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
