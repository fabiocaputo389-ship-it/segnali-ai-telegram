const express = require('express');
const path = require('path');
const cors = require('cors');
const crypto = require('crypto');
require('dotenv').config();

const app = express();
const PORT = process.env.PORT || 3000;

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

// 1. PREZZO REALE DI MERCATO (es. BTCUSDT, ETHUSDT, SOLUSDT)
app.get('/api/ticker', async (req, res) => {
  try {
    const symbol = (req.query.symbol || 'BTCUSDT').replace('/', '').toUpperCase();
    const r = await fetch(`https://fapi.binance.com/fapi/v1/ticker/24hr?symbol=${symbol}`);
    if (!r.ok) {
      return res.status(r.status).json({ error: 'Errore lettura ticker reale' });
    }
    const data = await r.json();
    res.json({
      symbol,
      price: parseFloat(data.lastPrice),
      change24h: parseFloat(data.priceChangePercent),
      high24h: parseFloat(data.highPrice),
      low24h: parseFloat(data.lowPrice),
      volume24h: parseFloat(data.volume)
    });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// 2. VERIFICA ACCOUNT E SALDO REALE
app.post('/api/account', async (req, res) => {
  try {
    const { broker = 'BINANCE', apiKey, apiSecret, testnet = false } = req.body;
    if (!apiKey || !apiSecret) {
      return res.status(400).json({ error: 'API Key e API Secret sono obbligatorie' });
    }

    const baseUrl = getBaseUrl(broker, testnet);

    if (broker === 'BINANCE') {
      const timestamp = Date.now();
      const query = `timestamp=${timestamp}`;
      const signature = signHmacSha256(apiSecret, query);
      const url = `${baseUrl}/fapi/v2/account?${query}&signature=${signature}`;

      const r = await fetch(url, {
        headers: { 'X-MBX-APIKEY': apiKey }
      });
      const data = await r.json();
      if (!r.ok) {
        return res.status(r.status).json({ error: data.msg || 'Credenziali Binance non valide' });
      }

      const usdtAsset = (data.assets || []).find(a => a.asset === 'USDT');
      const activePositions = (data.positions || []).filter(p => parseFloat(p.positionAmt) !== 0);

      return res.json({
        connected: true,
        broker,
        availableBalance: usdtAsset ? parseFloat(usdtAsset.availableBalance) : 0,
        walletBalance: usdtAsset ? parseFloat(usdtAsset.walletBalance) : 0,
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
      const preSign = timestamp + apiKey + recvWindow + queryString;
      const signature = signHmacSha256(apiSecret, preSign);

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
      const url = `${baseUrl}/openApi/swap/v2/user/balance?${params}&signature=${signature}`;

      const r = await fetch(url, {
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

    return res.status(400).json({ error: 'Broker non supportato in questo endpoint' });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// 3. INVIO ORDINE REALE SULL'EXCHANGE
app.post('/api/order', async (req, res) => {
  try {
    const {
      broker = 'BINANCE',
      apiKey,
      apiSecret,
      testnet = false,
      symbol,
      side, // 'BUY' o 'SELL'
      quantity
    } = req.body;

    if (!apiKey || !apiSecret || !symbol || !side || !quantity) {
      return res.status(400).json({ error: 'Parametri ordine o chiavi API mancanti' });
    }

    const cleanSymbol = symbol.replace('/', '').toUpperCase();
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
      const bodyObj = {
        category: 'linear',
        symbol: cleanSymbol,
        side: side.toUpperCase() === 'BUY' ? 'Buy' : 'Sell',
        orderType: 'Market',
        qty: String(quantity)
      };
      const bodyStr = JSON.stringify(bodyObj);
      const preSign = timestamp + apiKey + recvWindow + bodyStr;
      const signature = signHmacSha256(apiSecret, preSign);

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

    return res.status(400).json({ error: 'Esecuzione ordine non configurata per questo broker' });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

app.get('/api/health', (req, res) => {
  res.json({ status: 'ONLINE', engine: 'FLUO CRIPTO REAL API BRIDGE' });
});

app.get('*', (req, res) => {
  res.sendFile(path.join(__dirname, 'public', 'index.html'));
});

app.listen(PORT, () => {
  console.log(`⚡ FLUO CRIPTO Real API Server attivo su http://localhost:${PORT}`);
});
