const express = require('express');
const path = require('path');
const cors = require('cors');
const crypto = require('crypto');
require('dotenv').config();

const app = express();
const PORT = process.env.PORT || 3000;
const ACCESS_CODE = process.env.ACCESS_CODE || 'FLUO2026';

app.use(cors());
app.use(express.json());
app.use(express.static(path.join(__dirname, 'public')));

function signHmacSha256(secret, payload) {
  return crypto.createHmac('sha256', secret).update(payload).digest('hex');
}

function getBaseUrl(broker, testnet = false) {
  if (broker === 'BINANCE') {
    return testnet ? 'https://testnet.binancefuture.com' : 'https://fapi.binance.com';
  }
  if (broker === 'BYBIT') {
    return testnet ? 'https://api-testnet.bybit.com' : 'https://api.bybit.com';
  }
  if (broker === 'BINGX') {
    return testnet ? 'https://open-api-vst.bingx.com' : 'https://open-api.bingx.com';
  }
  return 'https://fapi.binance.com';
}

// LOGIN JSON (evita sempre risposte HTML su /api/login)
app.post('/api/login', (req, res) => {
  const { password } = req.body || {};
  if (!password || String(password).trim() !== ACCESS_CODE) {
    return res.status(401).json({ ok: false, error: 'Codice di accesso non valido' });
  }
  const token = crypto.createHash('sha256').update(ACCESS_CODE + ':hodlie').digest('hex');
  return res.json({ ok: true, token });
});

// PREZZO REALE DI MERCATO
app.get('/api/ticker', async (req, res) => {
  try {
    const symbol = String(req.query.symbol || 'BTCUSDT').replace('/', '').toUpperCase();
    const r = await fetch(`https://fapi.binance.com/fapi/v1/ticker/24hr?symbol=${symbol}`);
    const data = await r.json();
    if (!r.ok) {
      return res.status(r.status).json({ error: data.msg || 'Errore lettura ticker' });
    }
    return res.json({
      symbol,
      price: parseFloat(data.lastPrice),
      change24h: parseFloat(data.priceChangePercent)
    });
  } catch (err) {
    return res.status(500).json({ error: err.message });
  }
});

// SALDO E POSIZIONI REALI
app.post('/api/account', async (req, res) => {
  try {
    const { broker = 'BINANCE', apiKey, apiSecret, testnet = false } = req.body || {};
    if (!apiKey || !apiSecret) {
      return res.status(400).json({ error: 'Inserisci API Key e API Secret' });
    }

    const baseUrl = getBaseUrl(broker, testnet);

    if (broker === 'BINANCE') {
      const timestamp = Date.now();
      const query = `timestamp=${timestamp}`;
      const signature = signHmacSha256(apiSecret, query);
      const r = await fetch(`${baseUrl}/fapi/v2/account?${query}&signature=${signature}`, {
        headers: { 'X-MBX-APIKEY': apiKey }
      });
      const data = await r.json();
      if (!r.ok) {
        return res.status(r.status).json({ error: data.msg || 'Credenziali Binance non valide' });
      }
      const usdt = (data.assets || []).find(a => a.asset === 'USDT');
      const activePositions = (data.positions || []).filter(p => parseFloat(p.positionAmt) !== 0);

      return res.json({
        connected: true,
        broker,
        availableBalance: usdt ? parseFloat(usdt.availableBalance) : 0,
        walletBalance: usdt ? parseFloat(usdt.walletBalance) : 0,
        unrealizedPnl: parseFloat(data.totalUnrealizedProfit || 0),
        positions: activePositions.map(p => ({
          symbol: p.symbol,
          amt: parseFloat(p.positionAmt),
          entryPrice: parseFloat(p.entryPrice),
          unrealizedProfit: parseFloat(p.unrealizedProfit),
          leverage: parseInt(p.leverage || 1, 10)
        }))
      });
    }

    if (broker === 'BYBIT') {
      const timestamp = Date.now().toString();
      const recvWindow = '5000';
      const queryString = 'accountType=UNIFIED';
      const signature = signHmacSha256(apiSecret, timestamp + apiKey + recvWindow + queryString);
      const r = await fetch(`${baseUrl}/v5/account/wallet-balance?${queryString}`, {
        headers: {
          'X-BAPI-API-KEY': apiKey,
          'X-BAPI-TIMESTAMP': timestamp,
          'X-BAPI-RECV-WINDOW': recvWindow,
          'X-BAPI-SIGN': signature
        }
      });
      const data = await r.json();
      if (data.retCode !== 0) {
        return res.status(400).json({ error: data.retMsg || 'Errore Bybit API' });
      }
      const acc = data.result?.list?.[0];
      const usdt = (acc?.coin || []).find(c => c.coin === 'USDT');
      return res.json({
        connected: true,
        broker,
        availableBalance: usdt ? parseFloat(usdt.availableToWithdraw || usdt.walletBalance || 0) : 0,
        walletBalance: usdt ? parseFloat(usdt.walletBalance || 0) : 0,
        unrealizedPnl: parseFloat(acc?.totalPerpUPL || 0),
        positions: []
      });
    }

    if (broker === 'BINGX') {
      const timestamp = Date.now();
      const params = `timestamp=${timestamp}`;
      const signature = signHmacSha256(apiSecret, params);
      const r = await fetch(`${baseUrl}/openApi/swap/v2/user/balance?${params}&signature=${signature}`, {
        headers: { 'X-BX-APIKEY': apiKey }
      });
      const data = await r.json();
      if (data.code !== 0) {
        return res.status(400).json({ error: data.msg || 'Errore BingX API' });
      }
      const bal = data.data?.balance;
      return res.json({
        connected: true,
        broker,
        availableBalance: parseFloat(bal?.availableMargin || 0),
        walletBalance: parseFloat(bal?.balance || 0),
        unrealizedPnl: parseFloat(bal?.unrealizedProfit || 0),
        positions: []
      });
    }

    return res.status(400).json({ error: 'Broker non supportato' });
  } catch (err) {
    return res.status(500).json({ error: err.message });
  }
});

// INVIO ORDINE REALE
app.post('/api/order', async (req, res) => {
  try {
    const {
      broker = 'BINANCE',
      apiKey,
      apiSecret,
      testnet = false,
      symbol,
      side,
      quantity
    } = req.body || {};

    if (!apiKey || !apiSecret || !symbol || !side || !quantity) {
      return res.status(400).json({ error: 'Parametri ordine o chiavi API mancanti' });
    }

    const cleanSymbol = String(symbol).replace('/', '').toUpperCase();
    const baseUrl = getBaseUrl(broker, testnet);

    if (broker === 'BINANCE') {
      const timestamp = Date.now();
      const query = `symbol=${cleanSymbol}&side=${side.toUpperCase()}&type=MARKET&quantity=${quantity}&timestamp=${timestamp}`;
      const signature = signHmacSha256(apiSecret, query);

      const r = await fetch(`${baseUrl}/fapi/v1/order?${query}&signature=${signature}`, {
        method: 'POST',
        headers: {
          'X-MBX-APIKEY': apiKey,
          'Content-Type': 'application/x-www-form-urlencoded'
        }
      });
      const data = await r.json();
      if (!r.ok) {
        return res.status(r.status).json({ error: data.msg || 'Ordine rifiutato da Binance' });
      }
      return res.json({ success: true, exchangeOrder: data });
    }

    if (broker === 'BYBIT') {
      const timestamp = Date.now().toString();
      const recvWindow = '5000';
      const bodyStr = JSON.stringify({
        category: 'linear',
        symbol: cleanSymbol,
        side: side.toUpperCase() === 'BUY' ? 'Buy' : 'Sell',
        orderType: 'Market',
        qty: String(quantity)
      });
      const signature = signHmacSha256(apiSecret, timestamp + apiKey + recvWindow + bodyStr);

      const r = await fetch(`${baseUrl}/v5/order/create`, {
        method: 'POST',
        headers: {
          'X-BAPI-API-KEY': apiKey,
          'X-BAPI-TIMESTAMP': timestamp,
          'X-BAPI-RECV-WINDOW': recvWindow,
          'X-BAPI-SIGN': signature,
          'Content-Type': 'application/json'
        },
        body: bodyStr
      });
      const data = await r.json();
      if (data.retCode !== 0) {
        return res.status(400).json({ error: data.retMsg || 'Ordine rifiutato da Bybit' });
      }
      return res.json({ success: true, exchangeOrder: data.result });
    }

    return res.status(400).json({ error: 'Ordini reali non ancora configurati per questo broker' });
  } catch (err) {
    return res.status(500).json({ error: err.message });
  }
});

app.get('/api/health', (req, res) => {
  res.json({ status: 'ONLINE', system: 'HODLIE AI — FLUO CRIPTO 4K' });
});

// SEMPRE IN FONDO DOPO TUTTE LE ROTTE /api/*
app.get('*', (req, res) => {
  res.sendFile(path.join(__dirname, 'public', 'index.html'));
});

app.listen(PORT, () => {
  console.log(`⚡ HODLIE AI / FLUO CRIPTO attivo su http://localhost:${PORT}`);
});
