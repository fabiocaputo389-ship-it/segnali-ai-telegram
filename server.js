require('dotenv').config();
const express = require('express');
const cors = require('cors');
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const app = express();
const PORT = process.env.PORT || 3000;

app.use(cors());
app.use(express.json());
app.use(express.static(path.join(__dirname, 'public')));

const getBaseUrl = (useDemoOverride) => {
  const isDemo = useDemoOverride !== undefined
    ? String(useDemoOverride) === 'true'
    : String(process.env.BINGX_USE_VST_DEMO || 'false') === 'true';
  return isDemo ? 'https://open-api-vst.bingx.com' : 'https://open-api.bingx.com';
};

function signParams(params, secretKey) {
  const sortedKeys = Object.keys(params).sort();
  const queryString = sortedKeys
    .map((key) => `${key}=${params[key]}`)
    .join('&');
  const signature = crypto
    .createHmac('sha256', secretKey)
    .update(queryString)
    .digest('hex');
  return `${queryString}&signature=${signature}`;
}

async function bingxRequest({ method = 'GET', endpoint, params = {}, signed = false, apiKey, secretKey, isDemo }) {
  const baseUrl = getBaseUrl(isDemo);
  const key = apiKey || process.env.BINGX_API_KEY || '';
  const secret = secretKey || process.env.BINGX_SECRET_KEY || '';

  const queryParams = { ...params };
  if (signed) {
    if (!key || !secret) {
      throw new Error('Chiavi API BingX mancanti. Configura BINGX_API_KEY e BINGX_SECRET_KEY su Render o nel pannello API.');
    }
    queryParams.timestamp = Date.now();
    queryParams.recvWindow = 5000;
  }

  let url = `${baseUrl}${endpoint}`;
  if (signed) {
    url += `?${signParams(queryParams, secret)}`;
  } else if (Object.keys(queryParams).length > 0) {
    const qs = new URLSearchParams(queryParams).toString();
    url += `?${qs}`;
  }

  const headers = {
    'Content-Type': 'application/json',
    'User-Agent': 'BingX-Quant-Desk-4K/3.2'
  };
  if (key) headers['X-BX-APIKEY'] = key;

  const response = await fetch(url, { method, headers });
  const rawText = await response.text();

  if (!rawText || !rawText.trim()) {
    console.error('[BingX Empty Response]', {
      method,
      endpoint,
      status: response.status,
      contentType: response.headers.get('content-type'),
      requestId: response.headers.get('x-request-id') || response.headers.get('bx-request-id') || response.headers.get('x-bingx-traceid'),
      paramsSummary: {
        symbol: queryParams.symbol,
        side: queryParams.side,
        positionSide: queryParams.positionSide,
        type: queryParams.type,
        quantity: queryParams.quantity,
        hasTakeProfit: Boolean(queryParams.takeProfit),
        hasStopLoss: Boolean(queryParams.stopLoss),
        hasStopPrice: queryParams.stopPrice !== undefined,
        hasApiKey: Boolean(key)
      }
    });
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
    hasServerKeys: Boolean(process.env.BINGX_API_KEY && process.env.BINGX_SECRET_KEY)
  });
});

// Contratti reali disponibili su BingX Perpetual Swap
app.get('/api/market/contracts', async (req, res) => {
  try {
    const data = await bingxRequest({
      endpoint: '/openApi/swap/v2/quote/contracts',
      signed: false,
      isDemo: false
    });
    res.json({ ok: data.code === 0, serverTime: Date.now(), data: data.data || [], raw: data });
  } catch (err) {
    res.status(502).json({ ok: false, error: err.message });
  }
});

// Ticker reali BingX
app.get('/api/market/tickers', async (req, res) => {
  try {
    const data = await bingxRequest({
      endpoint: '/openApi/swap/v2/quote/ticker',
      signed: false,
      isDemo: false
    });
    res.json({ ok: data.code === 0, serverTime: Date.now(), data: data.data || [], raw: data });
  } catch (err) {
    res.status(502).json({ ok: false, error: err.message });
  }
});

// Candele reali OHLCV (Klines)
app.get('/api/market/klines', async (req, res) => {
  try {
    const { symbol = 'BTC-USDT', interval = '15m', limit = 120 } = req.query;
    const data = await bingxRequest({
      endpoint: '/openApi/swap/v3/quote/klines',
      params: { symbol, interval, limit },
      signed: false,
      isDemo: false
    });
    res.json({ ok: data.code === 0, symbol, interval, serverTime: Date.now(), data: data.data || [], raw: data });
  } catch (err) {
    res.status(502).json({ ok: false, error: err.message });
  }
});

// Funding Rate & Mark Price reale
app.get('/api/market/premium', async (req, res) => {
  try {
    const { symbol = 'BTC-USDT' } = req.query;
    const data = await bingxRequest({
      endpoint: '/openApi/swap/v2/quote/premiumIndex',
      params: { symbol },
      signed: false,
      isDemo: false
    });
    res.json({ ok: data.code === 0, data: data.data || {}, raw: data });
  } catch (err) {
    res.status(502).json({ ok: false, error: err.message });
  }
});

// Orderbook L2 reale
app.get('/api/market/depth', async (req, res) => {
  try {
    const { symbol = 'BTC-USDT', limit = 20 } = req.query;
    const data = await bingxRequest({
      endpoint: '/openApi/swap/v2/quote/depth',
      params: { symbol, limit },
      signed: false,
      isDemo: false
    });
    res.json({ ok: data.code === 0, data: data.data || {}, raw: data });
  } catch (err) {
    res.status(502).json({ ok: false, error: err.message });
  }
});

// Saldo reale account BingX
app.post('/api/account/balance', async (req, res) => {
  try {
    const { apiKey, secretKey, isDemo } = req.body || {};
    const data = await bingxRequest({
      method: 'GET',
      endpoint: '/openApi/swap/v2/user/balance',
      signed: true,
      apiKey,
      secretKey,
      isDemo
    });
    res.json({ ok: data.code === 0, data: data.data || null, raw: data });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

// Posizioni aperte reali su BingX
app.post('/api/account/positions', async (req, res) => {
  try {
    const { apiKey, secretKey, isDemo } = req.body || {};
    const data = await bingxRequest({
      method: 'GET',
      endpoint: '/openApi/swap/v2/user/positions',
      signed: true,
      apiKey,
      secretKey,
      isDemo
    });
    res.json({ ok: data.code === 0, data: data.data || [], raw: data });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

// Storico reddito / operazioni chiuse reale su BingX
app.post('/api/account/income', async (req, res) => {
  try {
    const { symbol, incomeType, limit = 50, apiKey, secretKey, isDemo } = req.body || {};
    const params = { limit };
    if (symbol) params.symbol = symbol;
    if (incomeType) params.incomeType = incomeType;

    const data = await bingxRequest({
      method: 'GET',
      endpoint: '/openApi/swap/v2/user/income',
      params,
      signed: true,
      apiKey,
      secretKey,
      isDemo
    });
    res.json({ ok: data.code === 0, data: data.data || [], raw: data });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

// Imposta leva reale su BingX
app.post('/api/trade/leverage', async (req, res) => {
  try {
    const { symbol, side = 'BOTH', leverage = 20, apiKey, secretKey, isDemo } = req.body || {};
    const data = await bingxRequest({
      method: 'POST',
      endpoint: '/openApi/swap/v2/trade/leverage',
      params: { symbol, side, leverage },
      signed: true,
      apiKey,
      secretKey,
      isDemo
    });
    res.json({ ok: data.code === 0, raw: data });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

// Esecuzione ordine reale su BingX con TP & SL (e supporto stopPrice / reduceOnly per TP2/TP3)
app.post('/api/trade/order', async (req, res) => {
  try {
    const {
      symbol,
      side,
      positionSide,
      type = 'MARKET',
      quantity,
      price,
      stopPrice,
      reduceOnly,
      takeProfitPrice,
      stopLossPrice,
      apiKey,
      secretKey,
      isDemo
    } = req.body || {};

    const orderParams = {
      symbol,
      side,
      positionSide,
      type,
      quantity
    };

    if (type === 'LIMIT' && price) {
      orderParams.price = price;
    }

    if (stopPrice !== undefined && stopPrice !== null) {
      orderParams.stopPrice = Number(stopPrice);
    }

    if (reduceOnly !== undefined) {
      orderParams.reduceOnly = Boolean(reduceOnly);
    }

    if (takeProfitPrice) {
      orderParams.takeProfit = JSON.stringify({
        type: 'TAKE_PROFIT_MARKET',
        stopPrice: Number(takeProfitPrice),
        price: Number(takeProfitPrice),
        workingType: 'MARK_PRICE'
      });
    }

    if (stopLossPrice) {
      orderParams.stopLoss = JSON.stringify({
        type: 'STOP_MARKET',
        stopPrice: Number(stopLossPrice),
        price: Number(stopLossPrice),
        workingType: 'MARK_PRICE'
      });
    }

    const data = await bingxRequest({
      method: 'POST',
      endpoint: '/openApi/swap/v2/trade/order',
      params: orderParams,
      signed: true,
      apiKey,
      secretKey,
      isDemo
    });

    res.json({ ok: data.code === 0, raw: data });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

// Chiusura tutte le posizioni reali su BingX
app.post('/api/trade/close-all', async (req, res) => {
  try {
    const { symbol, apiKey, secretKey, isDemo } = req.body || {};
    const params = symbol ? { symbol } : {};
    const data = await bingxRequest({
      method: 'POST',
      endpoint: '/openApi/swap/v2/trade/closeAllPositions',
      params,
      signed: true,
      apiKey,
      secretKey,
      isDemo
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
  if (existingFile) {
    return res.sendFile(existingFile);
  }

  return res.status(404).send('index.html non trovato: verifica la cartella public su GitHub.');
});

app.listen(PORT, () => {
  console.log(`[BingX Quant Desk 4K] Server attivo sulla porta ${PORT}`);
});
