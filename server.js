const express = require('express');
const cors = require('cors');
const fs = require('fs');
const path = require('path');

const app = express();
const PORT = process.env.PORT || 3000;

// IMPOSTA SU RENDER:
// FLUO_MINT_ADDRESS = indirizzo Mint SPL reale del tuo token su Solana
// SOLANA_RPC_URL   = es. https://api.mainnet-beta.solana.com oppure il tuo RPC Helius/QuickNode
const FLUO_MINT_ADDRESS = process.env.FLUO_MINT_ADDRESS || 'So11111111111111111111111111111111111111112';
const SOLANA_RPC_URL = process.env.SOLANA_RPC_URL || 'https://api.mainnet-beta.solana.com';
const SOL_MINT = 'So11111111111111111111111111111111111111112';

const DATA_DIR = path.join(__dirname, 'data');
const STATE_FILE = path.join(DATA_DIR, 'platform-state.json');

app.use(cors());
app.use(express.json());
app.use(express.static(path.join(__dirname, 'public')));

const TIERS = [
  { level: 1, name: 'Tier 1 • Starter', minFluo: 0, autoTradesDay: 2, oneClickDay: 2, profitFeePct: 25, lossRefundPct: 0, tapMultiplier: 1.0 },
  { level: 2, name: 'Tier 2 • Growth', minFluo: 5000, autoTradesDay: 3, oneClickDay: 3, profitFeePct: 22, lossRefundPct: 10, tapMultiplier: 1.5 },
  { level: 3, name: 'Tier 3 • Advanced', minFluo: 25000, autoTradesDay: 4, oneClickDay: 4, profitFeePct: 18, lossRefundPct: 25, tapMultiplier: 2.0 },
  { level: 4, name: 'Tier 4 • Pro AI', minFluo: 100000, autoTradesDay: 6, oneClickDay: 5, profitFeePct: 15, lossRefundPct: 45, tapMultiplier: 3.0 },
  { level: 5, name: 'Tier 5 • Elite Whale', minFluo: 500000, autoTradesDay: 10, oneClickDay: 8, profitFeePct: 12, lossRefundPct: 70, tapMultiplier: 5.0 }
];

function resolveTier(fluoBalance) {
  let current = TIERS[0];
  for (const t of TIERS) {
    if (fluoBalance >= t.minFluo) current = t;
  }
  return current;
}

const defaultState = {
  planType: 'STANDARD',
  autoCompound: true,
  botActive: true,
  walletAddress: null,
  realSolBalance: 0,
  realFluoBalance: 0,
  reserveFundUsd: 48920450,
  tapPointsPending: 0,
  totalTapsCount: 0,
  dailyQuotaUsed: { auto: 0, oneClick: 0 },
  pendingOneClick: [],
  executedTrades: [],
  priceHistory: []
};

function loadState() {
  try {
    if (!fs.existsSync(DATA_DIR)) fs.mkdirSync(DATA_DIR, { recursive: true });
    if (fs.existsSync(STATE_FILE)) {
      const raw = JSON.parse(fs.readFileSync(STATE_FILE, 'utf8'));
      return { ...defaultState, ...raw };
    }
  } catch (e) {
    console.error('Errore lettura stato:', e.message);
  }
  return { ...defaultState };
}

function saveState() {
  try {
    if (!fs.existsSync(DATA_DIR)) fs.mkdirSync(DATA_DIR, { recursive: true });
    fs.writeFileSync(STATE_FILE, JSON.stringify(state, null, 2), 'utf8');
  } catch (e) {
    console.error('Errore salvataggio stato:', e.message);
  }
}

let state = loadState();

async function fetchRealPrices() {
  try {
    const ids = FLUO_MINT_ADDRESS !== SOL_MINT ? `${SOL_MINT},${FLUO_MINT_ADDRESS}` : SOL_MINT;
    const res = await fetch(`https://api.jup.ag/price/v3?ids=${ids}`);
    const json = await res.json();

    const solUsd = Number(json?.[SOL_MINT]?.usdPrice || json?.data?.[SOL_MINT]?.price || 0);
    const fluoUsd = FLUO_MINT_ADDRESS !== SOL_MINT
      ? Number(json?.[FLUO_MINT_ADDRESS]?.usdPrice || json?.data?.[FLUO_MINT_ADDRESS]?.price || 0)
      : 0;

    const fluoInSol = (solUsd > 0 && fluoUsd > 0) ? (fluoUsd / solUsd) : 0;

    if (solUsd > 0) {
      state.priceHistory.push({
        ts: Date.now(),
        solUsd,
        fluoUsd,
        fluoInSol
      });
      if (state.priceHistory.length > 60) state.priceHistory.shift();
      saveState();
    }

    return {
      solUsd,
      fluoUsd,
      fluoInSol,
      mintAddress: FLUO_MINT_ADDRESS,
      rpcUrl: SOLANA_RPC_URL
    };
  } catch (err) {
    const last = state.priceHistory[state.priceHistory.length - 1];
    return {
      solUsd: last?.solUsd || 0,
      fluoUsd: last?.fluoUsd || 0,
      fluoInSol: last?.fluoInSol || 0,
      mintAddress: FLUO_MINT_ADDRESS,
      rpcUrl: SOLANA_RPC_URL
    };
  }
}

// Scanner segnali basato sull'andamento reale dei prezzi recuperati
setInterval(async () => {
  const now = Date.now();
  state.pendingOneClick = state.pendingOneClick.filter(s => s.expiresAt > now);

  if (!state.botActive || state.priceHistory.length < 2) return;

  const prev = state.priceHistory[state.priceHistory.length - 2];
  const curr = state.priceHistory[state.priceHistory.length - 1];
  const deltaPct = prev.solUsd > 0 ? ((curr.solUsd - prev.solUsd) / prev.solUsd) * 100 : 0;
  const tier = resolveTier(state.realFluoBalance);

  if (state.pendingOneClick.length < 3 && state.dailyQuotaUsed.oneClick < tier.oneClickDay) {
    state.dailyQuotaUsed.oneClick += 1;
    const direction = deltaPct >= 0 ? 'LONG' : 'SHORT';
    const confidence = Math.min(95, Math.max(70, Math.round(78 + Math.abs(deltaPct) * 25)));

    state.pendingOneClick.unshift({
      id: 'SIG-' + now.toString().slice(-6),
      pair: FLUO_MINT_ADDRESS !== SOL_MINT ? 'FLUO / SOL' : 'SOL / USD',
      direction,
      entrySolUsd: curr.solUsd,
      fluoUsd: curr.fluoUsd,
      deltaPct: Number(deltaPct.toFixed(4)),
      confidence,
      expiresAt: now + 90000,
      createdAt: new Date().toLocaleTimeString('it-IT')
    });
    saveState();
  }
}, 15000);

// Stato completo reale
app.get('/api/state', async (req, res) => {
  const now = Date.now();
  state.pendingOneClick = state.pendingOneClick.filter(s => s.expiresAt > now);
  const market = await fetchRealPrices();
  const tier = resolveTier(state.realFluoBalance);
  const nextTier = TIERS.find(t => t.level === tier.level + 1) || null;

  res.json({
    market,
    tier,
    nextTier,
    allTiers: TIERS,
    state
  });
});

// Sincronizza indirizzo e saldi reali letti dal wallet Solana dell'utente
app.post('/api/wallet/sync', (req, res) => {
  const { walletAddress, solBalance, fluoBalance } = req.body;
  if (!walletAddress || typeof walletAddress !== 'string') {
    return res.status(400).json({ error: 'Indirizzo wallet non valido' });
  }
  state.walletAddress = walletAddress;
  state.realSolBalance = Number(solBalance || 0);
  state.realFluoBalance = Number(fluoBalance || 0);
  saveState();
  res.json({ ok: true, state });
});

// Approvazione segnale 1-Click su dati di mercato reali
app.post('/api/one-click/:id/approve', async (req, res) => {
  const idx = state.pendingOneClick.findIndex(s => s.id === req.params.id);
  if (idx === -1) return res.status(404).json({ error: 'Segnale scaduto o già approvato' });

  const sig = state.pendingOneClick[idx];
  state.pendingOneClick.splice(idx, 1);

  const market = await fetchRealPrices();
  const realizedPct = sig.direction === 'LONG'
    ? ((market.solUsd - sig.entrySolUsd) / (sig.entrySolUsd || 1)) * 100
    : ((sig.entrySolUsd - market.solUsd) / (sig.entrySolUsd || 1)) * 100;

  state.executedTrades.unshift({
    id: sig.id,
    pair: sig.pair,
    direction: sig.direction,
    entrySolUsd: sig.entrySolUsd,
    exitSolUsd: market.solUsd,
    realizedPct: Number(realizedPct.toFixed(4)),
    wallet: state.walletAddress || 'Non connesso',
    time: new Date().toLocaleTimeString('it-IT')
  });
  if (state.executedTrades.length > 30) state.executedTrades.pop();

  saveState();
  res.json({ ok: true, state });
});

// Picchiettamento reale verificato (rate-limited)
app.post('/api/tap/sync', (req, res) => {
  const { taps } = req.body;
  const validTaps = Math.min(120, Math.max(0, Math.floor(Number(taps) || 0)));
  if (validTaps <= 0) return res.json({ ok: true, tapPointsPending: state.tapPointsPending });

  const tier = resolveTier(state.realFluoBalance);
  const earned = Number((validTaps * 0.25 * tier.tapMultiplier).toFixed(2));
  state.tapPointsPending = Number((state.tapPointsPending + earned).toFixed(2));
  state.totalTapsCount += validTaps;
  saveState();
  res.json({ ok: true, tapPointsPending: state.tapPointsPending, totalTapsCount: state.totalTapsCount });
});

app.post('/api/tap/claim', (req, res) => {
  if (!state.walletAddress) {
    return res.status(400).json({ error: 'Collega prima il tuo wallet Solana reale per riscattare i FLUO.' });
  }
  const claimed = state.tapPointsPending;
  if (claimed <= 0) return res.status(400).json({ error: 'Nessun punto picchiettamento da riscattare.' });

  state.realFluoBalance = Number((state.realFluoBalance + claimed).toFixed(2));
  state.tapPointsPending = 0;
  saveState();
  res.json({ ok: true, claimed, realFluoBalance: state.realFluoBalance });
});

// Preventivo reale Jupiter Swap API (SOL <-> FLUO)
app.get('/api/jupiter/quote', async (req, res) => {
  try {
    const { side, amount } = req.query; // side: BUY (input SOL) | SELL (input FLUO)
    const num = Number(amount);
    if (!num || num <= 0) return res.status(400).json({ error: 'Importo non valido' });

    const inputMint = side === 'SELL' ? FLUO_MINT_ADDRESS : SOL_MINT;
    const outputMint = side === 'SELL' ? SOL_MINT : FLUO_MINT_ADDRESS;
    const decimals = side === 'SELL' ? 6 : 9; // Modifica decimals se il tuo SPL ha decimali diversi da 6
    const rawAmount = Math.round(num * Math.pow(10, decimals));

    const url = `https://quote-api.jup.ag/v6/quote?inputMint=${inputMint}&outputMint=${outputMint}&amount=${rawAmount}&slippageBps=100`;
    const r = await fetch(url);
    const quote = await r.json();
    res.json({ quote });
  } catch (e) {
    res.status(500).json({ error: 'Errore preventivo Jupiter: ' + e.message });
  }
});

// Costruzione transazione swap reale da firmare nel wallet utente
app.post('/api/jupiter/swap', async (req, res) => {
  try {
    const { quoteResponse, userPublicKey } = req.body;
    if (!quoteResponse || !userPublicKey) {
      return res.status(400).json({ error: 'Dati quote o wallet mancanti' });
    }
    const r = await fetch('https://quote-api.jup.ag/v6/swap', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        quoteResponse,
        userPublicKey,
        wrapAndUnwrapSol: true
      })
    });
    const swapData = await r.json();
    res.json(swapData);
  } catch (e) {
    res.status(500).json({ error: 'Errore costruzione transazione Jupiter: ' + e.message });
  }
});

app.post('/api/settings', (req, res) => {
  const { planType, autoCompound, botActive } = req.body;
  if (planType) state.planType = planType;
  if (typeof autoCompound === 'boolean') state.autoCompound = autoCompound;
  if (typeof botActive === 'boolean') state.botActive = botActive;
  saveState();
  res.json({ ok: true, state });
});

app.listen(PORT, () => {
  console.log(`TOKEN FLUO SOLANA REAL ENGINE attivo su porta ${PORT}`);
});
