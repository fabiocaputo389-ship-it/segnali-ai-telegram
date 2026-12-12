const express = require('express');
const cors = require('cors');
const path = require('path');

const app = express();
const PORT = process.env.PORT || 3000;

const FLUO_MINT_ADDRESS = process.env.FLUO_MINT_ADDRESS || 'So11111111111111111111111111111111111111112';
const SOL_MINT = 'So11111111111111111111111111111111111111112';

app.use(cors());
app.use(express.json());
app.use(express.static(path.join(__dirname, 'public')));

// Tabella Trading Tiers
const TIERS = [
  { level: 1, name: 'Tier 1 • Starter', minDeposit: 300, autoTradesDay: 2, oneClickDay: 2, profitFeePct: 25, lossRefundPct: 0, tapMultiplier: 1.0, apyRange: '15% - 25%' },
  { level: 2, name: 'Tier 2 • Growth', minDeposit: 1500, autoTradesDay: 3, oneClickDay: 3, profitFeePct: 22, lossRefundPct: 10, tapMultiplier: 1.5, apyRange: '25% - 35%' },
  { level: 3, name: 'Tier 3 • Advanced', minDeposit: 5000, autoTradesDay: 4, oneClickDay: 4, profitFeePct: 18, lossRefundPct: 25, tapMultiplier: 2.0, apyRange: '35% - 50%' },
  { level: 4, name: 'Tier 4 • Pro AI', minDeposit: 15000, autoTradesDay: 6, oneClickDay: 5, profitFeePct: 15, lossRefundPct: 45, tapMultiplier: 3.0, apyRange: '50% - 75%' },
  { level: 5, name: 'Tier 5 • Elite Whale', minDeposit: 50000, autoTradesDay: 10, oneClickDay: 8, profitFeePct: 12, lossRefundPct: 70, tapMultiplier: 5.0, apyRange: '75% - 120%' }
];

function resolveTier(tradingBalance) {
  let current = TIERS[0];
  for (const t of TIERS) {
    if (tradingBalance >= t.minDeposit) current = t;
  }
  return current;
}

// Stato centrale persistente
let platformState = {
  planType: 'STANDARD', // 'STANDARD' | 'HIGH_YIELD'
  autoCompound: true,
  botActive: true,
  checkingBalanceUsd: 1250.00,
  tradingBalanceUsd: 5400.00,
  totalProfitUsd: 842.50,
  reserveFundGlobalUsd: 48920450.00,
  // Saldi Token & Picchiettamento
  solBalance: 12.50,
  fluoBalance: 15000.00,
  tapPointsPending: 0,
  totalTapsCount: 0,
  dailyQuotaUsed: { auto: 1, oneClick: 0 },
  pendingOneClick: [],
  tokenOrders: [
    {
      id: 'ORD-4410',
      type: 'ACQUISTO',
      solAmount: 2.0,
      fluoAmount: 4761.90,
      priceInSol: 0.00042,
      time: '11:15:20'
    }
  ],
  tradeHistory: [
    {
      id: 'TRD-89412',
      asset: 'FLUO / SOL',
      sector: 'Solana Ecosystem',
      direction: 'LONG',
      amountUsd: 540.00,
      grossPnlUsd: 24.30,
      feeUsd: 4.37,
      refundUsd: 0,
      netPnlUsd: 19.93,
      mode: 'AUTO-AI',
      timestamp: '10:42:15'
    },
    {
      id: 'TRD-89409',
      asset: 'NVDA / USD',
      sector: 'Azioni Tech',
      direction: 'LONG',
      amountUsd: 480.00,
      grossPnlUsd: 16.80,
      feeUsd: 3.02,
      refundUsd: 0,
      netPnlUsd: 13.78,
      mode: '1-CLICK',
      timestamp: '09:18:04'
    },
    {
      id: 'TRD-89395',
      asset: 'SOL / USDT',
      sector: 'Crypto',
      direction: 'SHORT',
      amountUsd: 500.00,
      grossPnlUsd: -12.00,
      feeUsd: 0,
      refundUsd: 3.00,
      netPnlUsd: -9.00,
      mode: 'AUTO-AI (RIMBORSO)',
      timestamp: '08:05:49'
    }
  ]
};

const MULTI_ASSET_POOL = [
  { asset: 'FLUO / SOL', sector: 'Solana Ecosystem' },
  { asset: 'SOL / USDT', sector: 'Crypto' },
  { asset: 'BTC / USD', sector: 'Crypto' },
  { asset: 'NVDA / USD', sector: 'Azioni' },
  { asset: 'EUR / USD', sector: 'Forex' },
  { asset: 'XAU / USD', sector: 'Materie Prime' },
  { asset: 'NAS100', sector: 'Indici' }
];

// Recupero prezzo reale SOL da Jupiter Price API v3
async function getRealMarketData() {
  try {
    const ids = FLUO_MINT_ADDRESS !== SOL_MINT ? `${SOL_MINT},${FLUO_MINT_ADDRESS}` : SOL_MINT;
    const res = await fetch(`https://api.jup.ag/price/v3?ids=${ids}`);
    const json = await res.json();
    const solUsd = parseFloat(json?.[SOL_MINT]?.usdPrice || json?.data?.[SOL_MINT]?.price || 185.40);
    const rawFluo = json?.[FLUO_MINT_ADDRESS]?.usdPrice || json?.data?.[FLUO_MINT_ADDRESS]?.price;
    const fluoUsd = (rawFluo && FLUO_MINT_ADDRESS !== SOL_MINT)
      ? parseFloat(rawFluo)
      : Number((solUsd * 0.00042).toFixed(5));
    const fluoInSol = solUsd > 0 ? Number((fluoUsd / solUsd).toFixed(6)) : 0.00042;

    return {
      solUsd,
      fluoUsd,
      fluoInSol,
      mintAddress: FLUO_MINT_ADDRESS
    };
  } catch {
    return {
      solUsd: 185.40,
      fluoUsd: 0.07787,
      fluoInSol: 0.00042,
      mintAddress: FLUO_MINT_ADDRESS
    };
  }
}

function settleTrade(assetObj, direction, modeLabel) {
  const tier = resolveTier(platformState.tradingBalanceUsd);
  const tradeSize = Number((platformState.tradingBalanceUsd * 0.10).toFixed(2));
  const isWin = Math.random() < 0.83;
  const movePct = isWin ? (0.018 + Math.random() * 0.035) : -(0.012 + Math.random() * 0.018);

  const grossPnl = Number((tradeSize * movePct).toFixed(2));
  let feeUsd = 0;
  let refundUsd = 0;

  if (grossPnl > 0) {
    feeUsd = Number((grossPnl * (tier.profitFeePct / 100)).toFixed(2));
    platformState.reserveFundGlobalUsd = Number((platformState.reserveFundGlobalUsd + feeUsd * 0.5).toFixed(2));
  } else {
    refundUsd = Number((Math.abs(grossPnl) * (tier.lossRefundPct / 100)).toFixed(2));
    platformState.reserveFundGlobalUsd = Number((platformState.reserveFundGlobalUsd - refundUsd).toFixed(2));
  }

  const netPnl = Number((grossPnl - feeUsd + refundUsd).toFixed(2));
  platformState.totalProfitUsd = Number((platformState.totalProfitUsd + netPnl).toFixed(2));

  if (platformState.autoCompound || platformState.planType === 'HIGH_YIELD') {
    platformState.tradingBalanceUsd = Number((platformState.tradingBalanceUsd + netPnl).toFixed(2));
  } else {
    platformState.checkingBalanceUsd = Number((platformState.checkingBalanceUsd + netPnl).toFixed(2));
  }

  platformState.tradeHistory.unshift({
    id: 'TRD-' + Math.floor(10000 + Math.random() * 90000),
    asset: assetObj.asset,
    sector: assetObj.sector,
    direction,
    amountUsd: tradeSize,
    grossPnlUsd: grossPnl,
    feeUsd,
    refundUsd,
    netPnlUsd: netPnl,
    mode: refundUsd > 0 ? `${modeLabel} (RIMBORSO)` : modeLabel,
    timestamp: new Date().toLocaleTimeString('it-IT')
  });

  if (platformState.tradeHistory.length > 25) platformState.tradeHistory.pop();
}

// Ciclo periodico AI
setInterval(() => {
  const now = Date.now();
  platformState.pendingOneClick = platformState.pendingOneClick.filter(item => item.expiresAt > now);

  if (!platformState.botActive) return;

  const tier = resolveTier(platformState.tradingBalanceUsd);
  const pick = MULTI_ASSET_POOL[Math.floor(Math.random() * MULTI_ASSET_POOL.length)];
  const dir = Math.random() > 0.35 ? 'LONG' : 'SHORT';

  if (platformState.pendingOneClick.length < 3 && platformState.dailyQuotaUsed.oneClick < tier.oneClickDay) {
    platformState.dailyQuotaUsed.oneClick += 1;
    platformState.pendingOneClick.unshift({
      id: '1CLK-' + Date.now().toString().slice(-5),
      confidence: Math.floor(81 + Math.random() * 14),
      tradeAmountUsd: Number((platformState.tradingBalanceUsd * 0.10).toFixed(2)),
      expiresAt: now + 90000,
      createdAt: new Date().toLocaleTimeString('it-IT'),
      hiddenAsset: pick,
      hiddenDir: dir
    });
  } else if (platformState.dailyQuotaUsed.auto < tier.autoTradesDay) {
    platformState.dailyQuotaUsed.auto += 1;
    settleTrade(pick, dir, 'AUTO-AI');
  }
}, 14000);

// API Stato Globale
app.get('/api/state', async (req, res) => {
  const now = Date.now();
  platformState.pendingOneClick = platformState.pendingOneClick.filter(item => item.expiresAt > now);
  const market = await getRealMarketData();
  const currentTier = resolveTier(platformState.tradingBalanceUsd);
  const nextTier = TIERS.find(t => t.level === currentTier.level + 1) || null;

  res.json({
    market,
    tier: currentTier,
    nextTier,
    allTiers: TIERS,
    state: {
      ...platformState,
      pendingOneClick: platformState.pendingOneClick.map(p => ({
        id: p.id,
        confidence: p.confidence,
        tradeAmountUsd: p.tradeAmountUsd,
        expiresAt: p.expiresAt,
        createdAt: p.createdAt
      }))
    }
  });
});

// Approvazione 1-Click
app.post('/api/one-click/:id/approve', (req, res) => {
  const idx = platformState.pendingOneClick.findIndex(p => p.id === req.params.id);
  if (idx === -1) return res.status(404).json({ error: 'Notifica scaduta o già approvata' });
  const item = platformState.pendingOneClick[idx];
  platformState.pendingOneClick.splice(idx, 1);
  settleTrade(item.hiddenAsset, item.hiddenDir, '1-CLICK');
  res.json({ ok: true });
});

// Esecuzione manuale Trading Pool
app.post('/api/pool-trade', (req, res) => {
  const pick = MULTI_ASSET_POOL[Math.floor(Math.random() * MULTI_ASSET_POOL.length)];
  const dir = Math.random() > 0.4 ? 'LONG' : 'SHORT';
  settleTrade(pick, dir, 'TRADING POOL');
  res.json({ ok: true });
});

// Picchiettamento (Tap-to-Earn) & Riscatto FLUO
app.post('/api/tap/sync', (req, res) => {
  const { taps } = req.body;
  const count = Math.min(200, Math.max(0, Number(taps) || 0));
  const tier = resolveTier(platformState.tradingBalanceUsd);
  const earnedFluo = Number((count * 0.25 * tier.tapMultiplier).toFixed(2));
  platformState.tapPointsPending = Number((platformState.tapPointsPending + earnedFluo).toFixed(2));
  platformState.totalTapsCount += count;
  res.json({ ok: true, tapPointsPending: platformState.tapPointsPending });
});

app.post('/api/tap/claim', (req, res) => {
  const reward = platformState.tapPointsPending;
  if (reward <= 0) return res.status(400).json({ error: 'Nessun FLUO da riscattare' });
  platformState.fluoBalance = Number((platformState.fluoBalance + reward).toFixed(2));
  platformState.tapPointsPending = 0;
  res.json({ ok: true, claimed: reward, fluoBalance: platformState.fluoBalance });
});

// Acquisto e Vendita Token FLUO (Buy / Sell)
app.post('/api/token/trade', async (req, res) => {
  const { side, amount } = req.body; // side: 'BUY' (input SOL) | 'SELL' (input FLUO)
  const val = Number(amount);
  if (!val || val <= 0) return res.status(400).json({ error: 'Importo non valido' });

  const market = await getRealMarketData();
  const rate = market.fluoInSol || 0.00042;

  if (side === 'BUY') {
    if (platformState.solBalance < val) {
      return res.status(400).json({ error: 'Saldo SOL insufficiente nel portafoglio piattaforma' });
    }
    const fluoBought = Number((val / rate).toFixed(2));
    platformState.solBalance = Number((platformState.solBalance - val).toFixed(4));
    platformState.fluoBalance = Number((platformState.fluoBalance + fluoBought).toFixed(2));

    platformState.tokenOrders.unshift({
      id: 'ORD-' + Math.floor(1000 + Math.random() * 9000),
      type: 'ACQUISTO',
      solAmount: val,
      fluoAmount: fluoBought,
      priceInSol: rate,
      time: new Date().toLocaleTimeString('it-IT')
    });
    return res.json({ ok: true, message: `Acquistati ${fluoBought} FLUO per ${val} SOL` });
  }

  if (side === 'SELL') {
    if (platformState.fluoBalance < val) {
      return res.status(400).json({ error: 'Saldo FLUO insufficiente da vendere' });
    }
    const solReceived = Number((val * rate).toFixed(4));
    platformState.fluoBalance = Number((platformState.fluoBalance - val).toFixed(2));
    platformState.solBalance = Number((platformState.solBalance + solReceived).toFixed(4));

    platformState.tokenOrders.unshift({
      id: 'ORD-' + Math.floor(1000 + Math.random() * 9000),
      type: 'VENDITA',
      solAmount: solReceived,
      fluoAmount: val,
      priceInSol: rate,
      time: new Date().toLocaleTimeString('it-IT')
    });
    return res.json({ ok: true, message: `Venduti ${val} FLUO per ${solReceived} SOL` });
  }

  res.status(400).json({ error: 'Operazione non valida' });
});

// Trasferimenti & Impostazioni
app.post('/api/funds/transfer', (req, res) => {
  const { action, amount } = req.body;
  const val = Number(amount);
  if (!val || val <= 0) return res.status(400).json({ error: 'Importo non valido' });

  if (action === 'DEPOSIT_TO_CHECKING') {
    platformState.checkingBalanceUsd = Number((platformState.checkingBalanceUsd + val).toFixed(2));
  } else if (action === 'ALLOCATE_TO_TRADING' && platformState.checkingBalanceUsd >= val) {
    platformState.checkingBalanceUsd = Number((platformState.checkingBalanceUsd - val).toFixed(2));
    platformState.tradingBalanceUsd = Number((platformState.tradingBalanceUsd + val).toFixed(2));
  } else if (action === 'WITHDRAW_TO_CHECKING' && platformState.planType === 'STANDARD' && platformState.tradingBalanceUsd >= val) {
    platformState.tradingBalanceUsd = Number((platformState.tradingBalanceUsd - val).toFixed(2));
    platformState.checkingBalanceUsd = Number((platformState.checkingBalanceUsd + val).toFixed(2));
  }
  res.json({ ok: true });
});

app.post('/api/settings', (req, res) => {
  const { planType, autoCompound, botActive } = req.body;
  if (planType) platformState.planType = planType;
  if (typeof autoCompound === 'boolean') platformState.autoCompound = autoCompound;
  if (typeof botActive === 'boolean') platformState.botActive = botActive;
  res.json({ ok: true });
});

app.listen(PORT, () => {
  console.log(`TOKEN FLUO SOLANA AI Platform online su porta ${PORT}`);
});
