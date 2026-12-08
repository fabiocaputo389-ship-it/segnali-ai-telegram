require('dotenv').config();
const express = require('express');
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const app = express();
const PORT = process.env.PORT || 3000;

// Ordini reali SOLO se su Render imposti BINGX_LIVE_ORDERS=true
const LIVE_ORDERS = process.env.BINGX_LIVE_ORDERS === 'true';

// Password obbligatoria: senza, chiunque conosca l'URL potrebbe operare sul tuo conto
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

  const headers = { 'User-Agent': 'BingX-Quant-Desk-4K/4.3' };
  if (key) headers['X-BX-APIKEY'] = key;

  let url = `${getBaseUrl(isDemo)}${endpoint}`;
  let body;

  if (signed) {
    if (!key || !secret) {
      throw new Error('Chiavi API BingX mancanti. Configura BINGX_API_KEY e BINGX_SECRET_KEY su Render o nel pannello API.');
    }
    const signedQuery = buildSignedQuery({ ...params, timestamp: Date.now(), recvWindow: 10000 }, secret);
    if (method === 'POST') {
      // CORREZIONE 109400: nelle POST i parametri vanno nel body come form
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
    hasServerKeys: Boolean(process.env.BINGX_API_KEY && process.env.BINGX_SECRET_KEY)
  });
});

app.get('/api/market/contracts', async (req, res) => {
  try {
    const data = await bingxRequest({ endpoint: '/openApi/swap/v2/quote/contracts', isDemo: false });
    const list = Array.isArray(data.data) ? data.data : [];
    const normalized = list
      .filter((c) => c.symbol && c.symbol.endsWith('-USDT'))
      .map((c) => {
        const p = Number(c.quantityPrecision);
        const quantityPrecision = Number.isInteger(p) && p >= 0 ? p : 0;
        const stepSize = Number((10 ** -quantityPrecision).toFixed(quantityPrecision));
        const minQty = Number(c.tradeMinQuantity);
        const minUsdt = Number(c.tradeMinUSDT);
        return {
          symbol: c.symbol,
          // CORREZIONE: la quantità dell'ordine è in monete, non va divisa per c.size
          size: 1,
          stepSize,
          minTradeNum: minQty > 0 ? minQty : stepSize,
          minNotional: minUsdt > 0 ? minUsdt : 5,
          quantityPrecision,
          pricePrecision: c.pricePrecision !== undefined ? Number(c.pricePrecision) : 2
        };
      });
    res.json({ ok: data.code === 0, serverTime: Date.now(), data: normalized, raw: data });
  } catch (err) {
    res.status(502).json({ ok: false, error: err.message });
  }
});

app.get('/api/market/tickers', async (req, res) => {
  try {
    const data = await bingxRequest({ endpoint: '/openApi/swap/v2/quote/ticker', isDemo: false });
    res.json({ ok: data.code === 0, serverTime: Date.now(), data: data.data || [], raw: data });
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
    res.json({ ok: data.code === 0, symbol, interval, serverTime: Date.now(), data: data.data || [], raw: data });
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
    res.json({ ok: data.code === 0, data: data.data || {}, raw: data });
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

// Hedge (LONG/SHORT) oppure One-way (BOTH): lo chiediamo a BingX invece di tentare a caso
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

// Quota parziale arrotondata per difetto agli stessi decimali della quantità totale
function partialQty(qty, fraction) {
  const decimals = (String(qty).split('.')[1] || '').length;
  const factor = 10 ** decimals;
  return Math.floor(qty * fraction * factor + 1e-9) / factor;
}

app.post('/api/trade/order', async (req, res) => {
  try {
    const {
      symbol, side, positionSide, type = 'MARKET', quantity, price,
      stopPrice, takeProfitPrice, stopLossPrice, apiKey, secretKey, isDemo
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
      // TP1 chiude il 30%: TP2 e TP3 (35% ciascuno) li invia la pagina
      protections.push({
        label: 'TP1',
        type: 'TAKE_PROFIT_MARKET',
        stopPrice: tp1,
        quantity: partialQty(qtyNum, 0.3) || qtyNum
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
  console.log(`[BingX Quant Desk 4K] Server attivo sulla porta ${PORT} - ordini ${LIVE_ORDERS ? 'REALI' : 'in TEST'}`);
});
