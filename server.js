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

function sanitizeParams(obj) {
  const out = {};
  for (const [k, v] of Object.entries(obj)) {
    if (v !== undefined && v !== null && v !== '' && !(typeof v === 'number' && Number.isNaN(v))) {
      out[k] = v;
    }
  }
  return out;
}

function normalizeOrderQuantity(rawQty, spec = {}, options = {}) {
  const qty = Number(rawQty);
  if (!Number.isFinite(qty) || qty <= 0) return null;

  const step = Number(spec.stepSize) > 0 ? Number(spec.stepSize) : 0.001;
  const minQty = Number(spec.minTradeNum) > 0 ? Number(spec.minTradeNum) : step;
  const prec = Number.isInteger(spec.quantityPrecision) && spec.quantityPrecision >= 0
    ? Math.min(spec.quantityPrecision, 3)
    : 3;

  const steps = Math.floor((qty + 1e-12) / step);
  const factor = Math.pow(10, prec);
  const floored = Number((Math.floor(steps * step * factor + 1e-9) / factor).toFixed(prec));

  if (!Number.isFinite(floored) || floored <= 0) return null;
  if (floored < minQty) return null;

  const balanceUsdt = Number(options.accountBalanceUsdt);
  const leverage = Number(options.leverage) > 0 ? Math.min(Number(options.leverage), 50) : 20;
  const referencePrice = Number(options.referencePrice);
  const contractSize = Number(spec.size) > 0 ? Number(spec.size) : 1;

  if (Number.isFinite(balanceUsdt) && balanceUsdt > 0 && Number.isFinite(referencePrice) && referencePrice > 0) {
    const maxNotional = balanceUsdt * 0.95 * leverage;
    const maxUnits = maxNotional / (referencePrice * contractSize);
    if (floored > maxUnits * 1.02) {
      return null;
    }
  }

  return floored;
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
  const baseUrl = getBaseUrl(isDemo);
  const key = apiKey || process.env.BINGX_API_KEY || '';
  const secret = secretKey || process.env.BINGX_SECRET_KEY || '';

  const queryParams = { ...params };
  if (signed) {
    if (!key || !secret) {
      throw new Error('Chiavi API BingX mancanti. Configura BINGX_API_KEY e BINGX_SECRET_KEY su Render o nel pannello API.');
    }
    queryParams.timestamp = Date.now();
    queryParams.recvWindow = 10000;
  }

  let url = `${baseUrl}${endpoint}`;
  if (signed) {
    url += `?${buildSignedQuery(queryParams, secret)}`;
  } else {
    const entries = Object.entries(queryParams).filter(([, v]) => v !== undefined && v !== null && v !== '');
    if (entries.length > 0) {
      const qs = new URLSearchParams(entries).toString();
      url += `?${qs}`;
    }
  }

  const headers = {
    'Content-Type': 'application/json',
    'User-Agent': 'BingX-Quant-Desk-4K/4.7'
  };
  if (key) headers['X-BX-APIKEY'] = key;

  const response = await fetch(url, { method, headers });
  const rawText = await response.text();

  if (!rawText || !rawText.trim()) {
    console.error('[BingX Empty Response]', {
      method,
      endpoint,
      baseUrl,
      status: response.status,
      contentType: response.headers.get('content-type'),
      requestId: response.headers.get('x-request-id') || response.headers.get('bx-request-id') || response.headers.get('x-bingx-traceid'),
      paramsSummary: {
        symbol: queryParams.symbol,
        side: queryParams.side,
        positionSide: queryParams.positionSide,
        type: queryParams.type,
        quantity: queryParams.quantity,
        stopPrice: queryParams.stopPrice,
        hasTakeProfit: Boolean(queryParams.takeProfit),
        hasStopLoss: Boolean(queryParams.stopLoss),
        hasApiKey: Boolean(key)
      }
    });
    const err = new Error(`Risposta vuota da BingX (${method} ${endpoint}, HTTP ${response.status})`);
    err.statusCode = response.status;
    throw err;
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

app.get('/api/market/contracts', async (req, res) => {
  try {
    const data = await bingxRequest({ endpoint: '/openApi/swap/v2/quote/contracts', signed: false, isDemo: false });
    const list = Array.isArray(data.data) ? data.data : [];
    const normalized = list
      .filter((c) => c.symbol && c.symbol.endsWith('-USDT'))
      .map((c) => {
        const rawStep = Number(
          c.stepSize ??
          c.tradeMinQuantity ??
          c.minTradeNum ??
          c.minQty ??
          0.001
        );
        const stepSize = Number.isFinite(rawStep) && rawStep > 0 ? rawStep : 0.001;
        const minTradeNum = Number(c.minTradeNum ?? c.tradeMinQuantity ?? stepSize);
        const minNotional = Number(c.minNotional ?? c.tradeMinUsdt ?? 5);
        return {
          symbol: c.symbol,
          size: Number(c.size || 1),
          stepSize,
          minTradeNum: Number.isFinite(minTradeNum) && minTradeNum > 0 ? minTradeNum : stepSize,
          minNotional: Number.isFinite(minNotional) && minNotional > 0 ? minNotional : 5,
          quantityPrecision: c.quantityPrecision !== undefined ? Number(c.quantityPrecision) : 3,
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
    const data = await bingxRequest({ endpoint: '/openApi/swap/v2/quote/ticker', signed: false, isDemo: false });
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
      signed: false,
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
      signed: false,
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
      signed: false,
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

app.post('/api/trade/leverage', async (req, res) => {
  try {
    const { symbol, side = 'BOTH', leverage = 10, apiKey, secretKey, isDemo } = req.body || {};
    const safeLev = Math.max(1, Math.min(Number(leverage) || 10, 50));
    let data;
    try {
      data = await bingxRequest({
        method: 'POST',
        endpoint: '/openApi/swap/v2/trade/leverage',
        params: { symbol, side, leverage: safeLev },
        signed: true,
        apiKey,
        secretKey,
        isDemo
      });
    } catch (_) {
      data = await bingxRequest({
        method: 'POST',
        endpoint: '/openApi/swap/v2/trade/leverage',
        params: { symbol, side: 'BOTH', leverage: safeLev },
        signed: true,
        apiKey,
        secretKey,
        isDemo
      });
    }
    res.json({ ok: data.code === 0, leverage: safeLev, raw: data });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

async function placeBingxOrderWithModeFallback(baseParams, auth) {
  const cleanBase = sanitizeParams(baseParams);
  const attempts = [cleanBase];

  if (cleanBase.workingType) {
    const withoutWorkingType = { ...cleanBase };
    delete withoutWorkingType.workingType;
    attempts.push(withoutWorkingType);
  }

  if (cleanBase.positionSide) {
    const withoutPosSide = { ...cleanBase };
    delete withoutPosSide.positionSide;
    attempts.push(withoutPosSide);

    if (withoutPosSide.workingType) {
      const cleanOneWay = { ...withoutPosSide };
      delete cleanOneWay.workingType;
      attempts.push(cleanOneWay);
    }
  }

  let lastRes = null;
  let lastErr = null;

  for (let i = 0; i < attempts.length; i++) {
    const payload = attempts[i];
    try {
      const data = await bingxRequest({
        method: 'POST',
        endpoint: '/openApi/swap/v2/trade/order',
        params: payload,
        signed: true,
        ...auth
      });
      lastRes = data;
      console.log(
        `[BingX Order Attempt ${i + 1}/${attempts.length}] ` +
        JSON.stringify({ payload, code: data?.code, msg: data?.msg })
      );
      if (data && data.code === 0) {
        return data;
      }
      const msg = String(data?.msg || '');
      if (!msg.toLowerCase().includes('parameter') && !msg.toLowerCase().includes('position')) {
        return data;
      }
    } catch (err) {
      lastErr = err;
      console.error(
        `[BingX Order Attempt ${i + 1}/${attempts.length} Error] ` +
        JSON.stringify({ payload, error: err.message })
      );
    }
  }

  if (lastRes) return lastRes;
  throw lastErr || new Error('Errore sconosciuto invio ordine BingX');
}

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
      takeProfitPrice,
      stopLossPrice,
      contractSpec,
      accountBalanceUsdt,
      leverage,
      referencePrice,
      apiKey,
      secretKey,
      isDemo
    } = req.body || {};

    const auth = { apiKey, secretKey, isDemo };
    const safeQty = normalizeOrderQuantity(quantity, contractSpec || {}, {
      accountBalanceUsdt,
      leverage,
      referencePrice: referencePrice || price
    });

    if (!symbol || !side || !safeQty) {
      return res.status(400).json({
        ok: false,
        error: `Quantità ${quantity} non valida o eccessiva rispetto al capitale/contratto per ${symbol || 'sconosciuto'}.`
      });
    }

    const mainParams = sanitizeParams({
      symbol,
      side,
      positionSide,
      type,
      quantity: safeQty,
      price: type === 'LIMIT' ? Number(price) : undefined,
      stopPrice: stopPrice !== undefined && stopPrice !== '' ? Number(stopPrice) : undefined
    });

    const mainData = await placeBingxOrderWithModeFallback(mainParams, auth);
    if (mainData.code !== 0) {
      return res.json({ ok: false, raw: mainData });
    }

    const closeSide = side === 'BUY' ? 'SELL' : 'BUY';
    const conditionalOrders = [];

    if (stopLossPrice !== undefined && stopLossPrice !== null && stopLossPrice !== '' && !Number.isNaN(Number(stopLossPrice))) {
      conditionalOrders.push({
        label: 'SL',
        params: {
          symbol,
          side: closeSide,
          positionSide,
          type: 'STOP_MARKET',
          quantity: safeQty,
          stopPrice: Number(stopLossPrice),
          workingType: 'MARK_PRICE'
        }
      });
    }

    if (takeProfitPrice !== undefined && takeProfitPrice !== null && takeProfitPrice !== '' && !Number.isNaN(Number(takeProfitPrice))) {
      conditionalOrders.push({
        label: 'TP1',
        params: {
          symbol,
          side: closeSide,
          positionSide,
          type: 'TAKE_PROFIT_MARKET',
          quantity: safeQty,
          stopPrice: Number(takeProfitPrice),
          workingType: 'MARK_PRICE'
        }
      });
    }

    const condResults = [];
    for (const item of conditionalOrders) {
      try {
        const r = await placeBingxOrderWithModeFallback(item.params, auth);
        condResults.push({ label: item.label, ok: r.code === 0, raw: r });
      } catch (cErr) {
        condResults.push({ label: item.label, ok: false, error: cErr.message });
      }
    }

    res.json({ ok: true, raw: mainData, conditionals: condResults });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
});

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
