const express = require('express');
const path = require('path');
const cors = require('cors');

const app = express();
const PORT = process.env.PORT || 3000;

app.use(cors());
app.use(express.json());
app.use(express.static(path.join(__dirname, 'public')));

// Endpoint di stato per Render Health Check
app.get('/api/health', (req, res) => {
  res.json({
    status: 'ONLINE',
    system: 'FLUO CRIPTO QUANT ENGINE v4.0',
    timestamp: new Date().toISOString()
  });
});

// Endpoint Gateway per inoltro ordini API Exchange (evita blocchi CORS)
app.post('/api/execute', async (req, res) => {
  const { broker, symbol, side, size, leverage, mode } = req.body;

  if (!symbol || !side || !size) {
    return res.status(400).json({ error: 'Parametri ordine incompleti' });
  }

  // In modalità REAL puoi inserire qui la firma HMAC-SHA256 verso Binance/Bybit/BingX
  res.json({
    success: true,
    orderId: 'FLUO-' + Math.floor(100000 + Math.random() * 900000),
    broker: broker || 'BINANCE',
    symbol,
    side,
    size,
    leverage: leverage || 10,
    mode: mode || 'PAPER',
    executedAt: new Date().toISOString()
  });
});

// Fallback per tutte le rotte verso la dashboard
app.get('*', (req, res) => {
  res.sendFile(path.join(__dirname, 'public', 'index.html'));
});

app.listen(PORT, () => {
  console.log(`⚡ FLUO CRIPTO attivo su http://localhost:${PORT}`);
});
