import hmac
import hashlib
import json
import time
import asyncio
import logging
from urllib.parse import urlencode
from datetime import datetime, timezone

import aiohttp
from aiohttp import web
import pandas as pd
from ta.trend import EMAIndicator, MACD, ADXIndicator
from ta.momentum import RSIIndicator
from ta.volatility import AverageTrueRange

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

from config_render import RenderConfig
from dashboard import DASHBOARD_HTML

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger("ScannerTradingVIPFabio")

# ==================== CARICAMENTO VARIABILI RENDER ====================
CFG = RenderConfig.from_render_env()
CFG.log_summary()

missing_vars = CFG.validate()
if missing_vars:
    logger.warning(f"Variabili Render mancanti o vuote: {', '.join(missing_vars)}")

TELEGRAM_TOKEN = CFG.telegram_token
SIGNAL_CHAT_ID = CFG.signal_chat_id
BINGX_API_KEY = CFG.bingx_api_key
BINGX_SECRET_KEY = CFG.bingx_secret_key
BASE_URL = CFG.bingx_base_url

DASHBOARD_URL = (
    f"{CFG.render_external_url.rstrip('/')}/dashboard"
    if CFG.render_external_url
    else "https://scanner-trading-preciso.onrender.com/dashboard"
)

LIVE_TRADING = CFG.live_trading
RISK_PER_TRADE_PCT = CFG.risk_per_trade_pct
DEFAULT_LEVERAGE = CFG.default_leverage
MIN_CONFIDENCE_SCORE = CFG.min_confidence_score
SCAN_INTERVAL_SEC = CFG.scan_interval_sec
TIMEFRAME = CFG.timeframe
DAILY_REPORT_HOUR_UTC = CFG.daily_report_hour_utc
DAILY_REPORT_MINUTE_UTC = CFG.daily_report_minute_utc

# Stato in memoria
ACTIVE_SIGNALS = {}
LAST_BALANCE_USDT = 0.0

DAILY_STATS = {
    "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    "signals_sent": 0,
    "tp1_hits": 0,
    "tp2_hits": 0,
    "tp3_hits": 0,
    "sl_hits": 0,
    "wins": 0,
    "losses": 0,
    "total_roe_pct": 0.0,
    "best_trade": None,
    "worst_trade": None,
    "last_report_date": "",
}


# ==================== UTILITY GRAFICHE & STATISTICHE ====================
def progress_bar(percentage: float, length: int = 10) -> str:
    pct = max(0.0, min(100.0, percentage))
    filled = int(round(length * pct / 100.0))
    return "🟩" * filled + "⬜" * (length - filled)


def format_price(price: float) -> str:
    if price >= 1000:
        return f"{price:,.2f}"
    if price >= 1:
        return f"{price:.4f}"
    return f"{price:.6f}"


def reset_daily_stats_if_needed():
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if DAILY_STATS["date"] != today:
        DAILY_STATS.update({
            "date": today,
            "signals_sent": 0,
            "tp1_hits": 0,
            "tp2_hits": 0,
            "tp3_hits": 0,
            "sl_hits": 0,
            "wins": 0,
            "losses": 0,
            "total_roe_pct": 0.0,
            "best_trade": None,
            "worst_trade": None,
        })


def calc_roe_pct(sig: dict, exit_price: float) -> float:
    if sig["direction"] == "LONG":
        raw_pct = (exit_price - sig["price"]) / sig["price"] * 100.0
    else:
        raw_pct = (sig["price"] - exit_price) / sig["price"] * 100.0
    return raw_pct * DEFAULT_LEVERAGE


def record_trade_result(symbol: str, roe_pct: float, is_win: bool):
    reset_daily_stats_if_needed()
    DAILY_STATS["total_roe_pct"] += roe_pct
    if is_win:
        DAILY_STATS["wins"] += 1
    else:
        DAILY_STATS["losses"] += 1

    best = DAILY_STATS["best_trade"]
    if best is None or roe_pct > best[1]:
        DAILY_STATS["best_trade"] = (symbol, roe_pct)

    worst = DAILY_STATS["worst_trade"]
    if worst is None or roe_pct < worst[1]:
        DAILY_STATS["worst_trade"] = (symbol, roe_pct)


def build_daily_report_text() -> str:
    reset_daily_stats_if_needed()
    closed_total = DAILY_STATS["wins"] + DAILY_STATS["losses"]
    winrate = (DAILY_STATS["wins"] / closed_total * 100.0) if closed_total > 0 else 0.0

    best_str = (
        f"`{DAILY_STATS['best_trade'][0]}` ({DAILY_STATS['best_trade'][1]:+.2f}%)"
        if DAILY_STATS["best_trade"] else "N/D"
    )
    worst_str = (
        f"`{DAILY_STATS['worst_trade'][0]}` ({DAILY_STATS['worst_trade'][1]:+.2f}%)"
        if DAILY_STATS["worst_trade"] else "N/D"
    )

    return (
        f"🧾 **REPORT GIORNALIERO — SCANNER TRADING VIP FABIO | {DAILY_STATS['date']}**\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📡 Segnali inviati: **{DAILY_STATS['signals_sent']}**\n"
        f"🟢 Trade chiusi in profitto: **{DAILY_STATS['wins']}**\n"
        f"🔴 Trade chiusi in perdita/BE: **{DAILY_STATS['losses']}**\n"
        f"🎯 Win Rate: **{winrate:.1f}%**\n"
        f"{progress_bar(winrate)}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🥇 TP1 presi: `{DAILY_STATS['tp1_hits']}` | 🥈 TP2: `{DAILY_STATS['tp2_hits']}` | 🥉 TP3: `{DAILY_STATS['tp3_hits']}`\n"
        f"🛑 SL colpiti: `{DAILY_STATS['sl_hits']}`\n"
        f"📈 ROE Totale Stimato: **{DAILY_STATS['total_roe_pct']:+.2f}%**\n"
        f"🚀 Miglior trade: {best_str}\n"
        f"📉 Peggior trade: {worst_str}\n"
        f"📌 Segnali ancora attivi: **{len(ACTIVE_SIGNALS)}**"
    )


async def send_target_alert(app: Application, sig: dict, event_title: str, cur_price: float, roe_pct: float, extra_note: str = ""):
    if not SIGNAL_CHAT_ID:
        return
    text = (
        f"{event_title}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📌 Asset: **{sig['symbol']}** ({sig['direction']} {DEFAULT_LEVERAGE}x)\n"
        f"💵 Entry: `{format_price(sig['price'])}`\n"
        f"📍 Prezzo: `{format_price(cur_price)}`\n"
        f"📊 ROE: **{roe_pct:+.2f}%**\n"
        f"{extra_note}"
    ).strip()
    try:
        await app.bot.send_message(chat_id=SIGNAL_CHAT_ID, text=text, parse_mode="Markdown")
    except Exception as e:
        logger.error(f"Errore invio alert TP/SL [{sig['symbol']}]: {e}")


async def maybe_send_daily_report(app: Application, force: bool = False):
    if not SIGNAL_CHAT_ID:
        return
    now_utc = datetime.now(timezone.utc)
    today = now_utc.strftime("%Y-%m-%d")

    if not force:
        if DAILY_STATS["last_report_date"] == today:
            return
        if (now_utc.hour, now_utc.minute) < (DAILY_REPORT_HOUR_UTC, DAILY_REPORT_MINUTE_UTC):
            return

    await app.bot.send_message(
        chat_id=SIGNAL_CHAT_ID,
        text=build_daily_report_text(),
        parse_mode="Markdown",
    )
    DAILY_STATS["last_report_date"] = today


# ==================== CLIENT BINGX API (REALE) ====================
class BingXClient:
    def __init__(self, api_key: str, secret_key: str, base_url: str):
        self.api_key = api_key
        self.secret_key = secret_key
        self.base_url = base_url.rstrip("/")

    def _sign(self, params: dict) -> str:
        query_string = urlencode(sorted(params.items()))
        signature = hmac.new(
            self.secret_key.encode("utf-8"),
            query_string.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return f"{query_string}&signature={signature}"

    async def request(self, session: aiohttp.ClientSession, method: str, endpoint: str, params: dict = None, signed: bool = False):
        params = params or {}
        headers = {"X-BX-APIKEY": self.api_key} if self.api_key else {}

        if signed:
            params["timestamp"] = int(time.time() * 1000)
            query = self._sign(params)
            url = f"{self.base_url}{endpoint}?{query}"
        else:
            url = f"{self.base_url}{endpoint}"
            if params:
                url += "?" + urlencode(params)

        try:
            async with session.request(method, url, headers=headers, timeout=15) as resp:
                return await resp.json()
        except Exception as e:
            logger.error(f"Errore API BingX [{endpoint}]: {e}")
            return {}

    async def get_all_contracts(self, session: aiohttp.ClientSession) -> list:
        data = await self.request(session, "GET", "/openApi/swap/v2/quote/contracts")
        if data.get("code") == 0 and "data" in data:
            symbols = [c["symbol"] for c in data["data"] if c.get("status") == 1]
            excluded = set(CFG.excluded_symbols)
            symbols = [s for s in symbols if s not in excluded]
            priority = [s for s in CFG.priority_symbols if s in symbols]
            rest = [s for s in symbols if s not in priority]
            return priority + rest
        return []

    async def get_klines(self, session: aiohttp.ClientSession, symbol: str, interval: str = "15m", limit: int = 120):
        params = {"symbol": symbol, "interval": interval, "limit": limit}
        data = await self.request(session, "GET", "/openApi/swap/v2/quote/klines", params)
        if data.get("code") == 0 and data.get("data"):
            df = pd.DataFrame(data["data"])
            for col in ["open", "high", "low", "close", "volume"]:
                df[col] = df[col].astype(float)
            df = df.sort_values("time").reset_index(drop=True)
            return df
        return None

    async def get_balance(self, session: aiohttp.ClientSession) -> float:
        if not self.api_key or not self.secret_key:
            return 0.0
        data = await self.request(session, "GET", "/openApi/swap/v2/user/balance", signed=True)
        if data.get("code") == 0 and "data" in data:
            bal = data["data"].get("balance", {})
            return float(bal.get("availableMargin", bal.get("balance", 0.0)))
        return 0.0

    async def set_leverage(self, session: aiohttp.ClientSession, symbol: str, side: str, leverage: int):
        params = {"symbol": symbol, "side": side, "leverage": leverage}
        return await self.request(session, "POST", "/openApi/swap/v2/trade/leverage", params, signed=True)

    async def place_market_order(self, session: aiohttp.ClientSession, symbol: str, side: str, position_side: str, quantity: float, sl: float, tp: float):
        params = {
            "symbol": symbol,
            "side": side,
            "positionSide": position_side,
            "type": "MARKET",
            "quantity": round(quantity, 4),
            "takeProfit": json.dumps({"type": "TAKE_PROFIT_MARKET", "stopPrice": tp, "workingType": "MARK_PRICE"}),
            "stopLoss": json.dumps({"type": "STOP_MARKET", "stopPrice": sl, "workingType": "MARK_PRICE"}),
        }
        return await self.request(session, "POST", "/openApi/swap/v2/trade/order", params, signed=True)


bingx = BingXClient(BINGX_API_KEY, BINGX_SECRET_KEY, BASE_URL)


# ==================== ANALISI TECNICA ====================
def analyze_market(df: pd.DataFrame, symbol: str) -> dict | None:
    if df is None or len(df) < 60:
        return None

    close = df["close"]
    high = df["high"]
    low = df["low"]
    vol = df["volume"]

    ema9 = EMAIndicator(close, window=9).ema_indicator().iloc[-1]
    ema21 = EMAIndicator(close, window=21).ema_indicator().iloc[-1]
    ema50 = EMAIndicator(close, window=50).ema_indicator().iloc[-1]
    rsi = RSIIndicator(close, window=14).rsi().iloc[-1]
    macd_diff = MACD(close).macd_diff().iloc[-1]
    adx = ADXIndicator(high, low, close, window=14).adx().iloc[-1]
    atr = AverageTrueRange(high, low, close, window=14).average_true_range().iloc[-1]

    vol_sma = vol.rolling(20).mean().iloc[-1]
    vol_ratio = (vol.iloc[-1] / vol_sma) if vol_sma > 0 else 1.0
    price = float(close.iloc[-1])

    score_long = 0
    score_short = 0

    if ema9 > ema21 > ema50:
        score_long += 30
    elif ema9 < ema21 < ema50:
        score_short += 30

    if 45 < rsi < 68:
        score_long += 20
    elif 32 < rsi < 55:
        score_short += 20

    if macd_diff > 0:
        score_long += 20
    elif macd_diff < 0:
        score_short += 20

    if adx > 22:
        score_long += 15
        score_short += 15

    if vol_ratio > 1.3:
        score_long += 15
        score_short += 15

    if score_long >= MIN_CONFIDENCE_SCORE and score_long > score_short:
        direction, confidence = "LONG", score_long
        sl, tp1, tp2, tp3 = price - atr * 1.5, price + atr * 1.5, price + atr * 2.8, price + atr * 4.2
    elif score_short >= MIN_CONFIDENCE_SCORE and score_short > score_long:
        direction, confidence = "SHORT", score_short
        sl, tp1, tp2, tp3 = price + atr * 1.5, price - atr * 1.5, price - atr * 2.8, price - atr * 4.2
    else:
        return None

    return {
        "symbol": symbol,
        "direction": direction,
        "price": price,
        "sl": sl,
        "tp1": tp1,
        "tp2": tp2,
        "tp3": tp3,
        "rsi": float(rsi),
        "adx": float(adx),
        "vol_ratio": float(vol_ratio),
        "confidence": confidence,
        "atr": float(atr),
        "timestamp": datetime.now().strftime("%H:%M:%S"),
    }


def build_signal_text(sig: dict, current_price: float = None, status: str = "ATTIVO") -> str:
    cur = current_price if current_price is not None else sig["price"]
    icon = "🟢 LONG" if sig["direction"] == "LONG" else "🔴 SHORT"

    total_dist = (sig["tp3"] - sig["price"]) if sig["direction"] == "LONG" else (sig["price"] - sig["tp3"])
    done_dist = (cur - sig["price"]) if sig["direction"] == "LONG" else (sig["price"] - cur)
    progress = (done_dist / total_dist * 100.0) if total_dist > 0 else 0.0
    roe_pct = calc_roe_pct(sig, cur)

    return (
        f"⚡ **SCANNER TRADING VIP FABIO | {sig['symbol']}**\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📊 Direzione: **{icon}** (Leva {DEFAULT_LEVERAGE}x)\n"
        f"🎯 Confidenza AI/Tech: **{sig['confidence']}%**\n"
        f"{progress_bar(sig['confidence'])}\n\n"
        f"💵 Entry: `{format_price(sig['price'])}`\n"
        f"📍 Prezzo Attuale: `{format_price(cur)}` (**{roe_pct:+.2f}%** ROE)\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🥇 TP1: `{format_price(sig['tp1'])}`\n"
        f"🥈 TP2: `{format_price(sig['tp2'])}`\n"
        f"🥉 TP3: `{format_price(sig['tp3'])}`\n"
        f"🛑 Stop Loss: `{format_price(sig['sl'])}`\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📈 **Avanzamento verso TP3:** `{max(0.0, min(100.0, progress)):.1f}%`\n"
        f"{progress_bar(progress)}\n"
        f"🔍 RSI: `{sig['rsi']:.1f}` | ADX: `{sig['adx']:.1f}` | Vol: `{sig['vol_ratio']:.2f}x`\n"
        f"⚙️ Stato: **{status}** | 🕒 {sig['timestamp']}"
    )


def serialize_active_signals() -> list:
    out = []
    for sym, data in ACTIVE_SIGNALS.items():
        sig = data["sig"]
        cur = data.get("last_price", sig["price"])
        total_dist = (sig["tp3"] - sig["price"]) if sig["direction"] == "LONG" else (sig["price"] - sig["tp3"])
        done_dist = (cur - sig["price"]) if sig["direction"] == "LONG" else (sig["price"] - cur)
        progress = (done_dist / total_dist * 100.0) if total_dist > 0 else 0.0
        out.append({
            "symbol": sym,
            "direction": sig["direction"],
            "confidence": sig["confidence"],
            "price": sig["price"],
            "current_price": cur,
            "tp1": sig["tp1"],
            "tp2": sig["tp2"],
            "tp3": sig["tp3"],
            "sl": sig["sl"],
            "roe_pct": calc_roe_pct(sig, cur),
            "progress_pct": max(0.0, min(100.0, progress)),
            "status": data.get("status", "IN CORSO"),
        })
    return out


# ==================== LOOP SCANNER & MONITORAGGIO ====================
async def scanner_loop(app: Application):
    global LAST_BALANCE_USDT
    logger.info("Avvio Scanner Trading VIP Fabio...")
    async with aiohttp.ClientSession() as session:
        contracts = await bingx.get_all_contracts(session)
        logger.info(f"Mercati caricati da BingX: {len(contracts)} coppie.")

        while True:
            try:
                reset_daily_stats_if_needed()

                if LIVE_TRADING and BINGX_API_KEY and BINGX_SECRET_KEY:
                    LAST_BALANCE_USDT = await bingx.get_balance(session)

                # 1. Monitoraggio TP1 / TP2 / TP3 / SL / Break-Even
                for sym, data in list(ACTIVE_SIGNALS.items()):
                    df = await bingx.get_klines(session, sym, TIMEFRAME, limit=5)
                    if df is None or len(df) == 0:
                        continue

                    cur_price = float(df["close"].iloc[-1])
                    sig = data["sig"]
                    msg_id = data["msg_id"]
                    state = data.setdefault("state", {
                        "tp1": False, "tp2": False, "tp3": False, "sl": False, "be_active": False
                    })

                    roe_pct = calc_roe_pct(sig, cur_price)
                    status = "IN CORSO"
                    closed = False
                    is_long = sig["direction"] == "LONG"

                    if ((cur_price >= sig["tp1"]) if is_long else (cur_price <= sig["tp1"])) and not state["tp1"]:
                        state["tp1"] = True
                        DAILY_STATS["tp1_hits"] += 1
                        if CFG.auto_breakeven_on_tp1:
                            state["be_active"] = True
                        await send_target_alert(
                            app, sig, "🥇 **TP1 RAGGIUNTO**", cur_price, roe_pct,
                            "🛡️ Stop Loss spostato a **Break-Even**." if CFG.auto_breakeven_on_tp1 else ""
                        )

                    if ((cur_price >= sig["tp2"]) if is_long else (cur_price <= sig["tp2"])) and not state["tp2"]:
                        state["tp2"] = True
                        DAILY_STATS["tp2_hits"] += 1
                        await send_target_alert(app, sig, "🥈 **TP2 RAGGIUNTO**", cur_price, roe_pct, "🔥 Momentum verso TP3.")

                    if ((cur_price >= sig["tp3"]) if is_long else (cur_price <= sig["tp3"])) and not state["tp3"]:
                        state["tp3"] = True
                        status, closed = "🏆 TP3 RAGGIUNTO", True
                        DAILY_STATS["tp3_hits"] += 1
                        record_trade_result(sym, roe_pct, is_win=True)
                        await send_target_alert(app, sig, "🏆 **TP3 RAGGIUNTO — TARGET COMPLETO**", cur_price, roe_pct, "✅ Operazione chiusa in profitto.")

                    sl_hit = (cur_price <= sig["sl"]) if is_long else (cur_price >= sig["sl"])
                    if not closed and sl_hit and not state["sl"]:
                        state["sl"] = True
                        status, closed = "❌ STOP LOSS COLPITO", True
                        DAILY_STATS["sl_hits"] += 1
                        record_trade_result(sym, roe_pct, is_win=False)
                        await send_target_alert(app, sig, "🛑 **STOP LOSS COLPITO**", cur_price, roe_pct, "⚠️ Posizione chiusa a protezione del capitale.")
                    elif not closed and state["be_active"]:
                        be_hit = (cur_price <= sig["price"]) if is_long else (cur_price >= sig["price"])
                        if be_hit:
                            status, closed = "🛡️ BREAK-EVEN CHIUSO", True
                            record_trade_result(sym, 0.0, is_win=True)
                            await send_target_alert(app, sig, "🛡️ **CHIUSO A BREAK-EVEN**", cur_price, 0.0, "ℹ️ TP1 già incassato.")

                    if not closed and state["be_active"]:
                        status = "✅ TP1 PRESO (SL a Break-Even)"

                    data["last_price"] = cur_price
                    data["status"] = status

                    if SIGNAL_CHAT_ID:
                        try:
                            await app.bot.edit_message_text(
                                chat_id=SIGNAL_CHAT_ID,
                                message_id=msg_id,
                                text=build_signal_text(sig, cur_price, status),
                                parse_mode="Markdown",
                            )
                        except Exception:
                            pass

                    if closed:
                        del ACTIVE_SIGNALS[sym]

                # 2. Scansione mercati
                for symbol in contracts[:CFG.max_contracts_scan]:
                    if symbol in ACTIVE_SIGNALS or len(ACTIVE_SIGNALS) >= CFG.max_open_trades:
                        continue

                    df = await bingx.get_klines(session, symbol, TIMEFRAME, limit=80)
                    signal = analyze_market(df, symbol)

                    if signal and SIGNAL_CHAT_ID:
                        keyboard = [[
                            InlineKeyboardButton("🚀 Esegui Reale", callback_data=f"exec_{symbol}_{signal['direction']}"),
                            InlineKeyboardButton("🔄 Aggiorna", callback_data=f"upd_{symbol}"),
                        ]]
                        msg = await app.bot.send_message(
                            chat_id=SIGNAL_CHAT_ID,
                            text=build_signal_text(signal),
                            parse_mode="Markdown",
                            reply_markup=InlineKeyboardMarkup(keyboard),
                        )
                        ACTIVE_SIGNALS[symbol] = {
                            "sig": signal,
                            "msg_id": msg.message_id,
                            "last_price": signal["price"],
                            "status": "ATTIVO",
                        }
                        DAILY_STATS["signals_sent"] += 1

                        if LIVE_TRADING and BINGX_API_KEY and BINGX_SECRET_KEY:
                            bal = LAST_BALANCE_USDT
                            if bal >= CFG.min_balance_usdt:
                                margin = bal * (RISK_PER_TRADE_PCT / 100.0)
                                notional = margin * DEFAULT_LEVERAGE
                                qty = notional / signal["price"]
                                side = "BUY" if signal["direction"] == "LONG" else "SELL"
                                await bingx.set_leverage(session, symbol, signal["direction"], DEFAULT_LEVERAGE)
                                res = await bingx.place_market_order(
                                    session, symbol, side, signal["direction"], qty, signal["sl"], signal["tp2"]
                                )
                                logger.info(f"Ordine Reale [{symbol}]: {res}")

                    await asyncio.sleep(0.25)

                await maybe_send_daily_report(app)

            except Exception as e:
                logger.error(f"Errore nel ciclo scanner: {e}")

            await asyncio.sleep(SCAN_INTERVAL_SEC)


# ==================== COMANDI TELEGRAM ====================
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = "🟢 REALE (LIVE)" if LIVE_TRADING else "🟡 SOLO SEGNALI"
    text = (
        f"🤖 **SCANNER TRADING VIP FABIO**\n"
        f"Modalità: **{mode}**\n"
        f"Timeframe: `{TIMEFRAME}` | Rischio/Trade: `{RISK_PER_TRADE_PCT}%`\n\n"
        f"**Comandi:**\n"
        f"/dashboard - Apri Dashboard Live in Telegram\n"
        f"/saldo - Controlla saldo reale BingX\n"
        f"/attivi - Segnali attivi con barre avanzamento\n"
        f"/report - Report giornaliero immediato\n"
        f"/env - Verifica variabili Render (mascherate)"
    )
    keyboard = [
        [InlineKeyboardButton("📊 Apri Dashboard Live", web_app=WebAppInfo(url=DASHBOARD_URL))]
    ]
    await update.message.reply_text(
        text,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def cmd_dashboard(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("📊 Apri Dashboard Live", web_app=WebAppInfo(url=DASHBOARD_URL))]
    ]
    await update.message.reply_text(
        "📊 **Scanner Trading VIP Fabio — Dashboard**\nTocca il pulsante qui sotto per aprirla dentro Telegram:",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def cmd_saldo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global LAST_BALANCE_USDT
    async with aiohttp.ClientSession() as session:
        bal = await bingx.get_balance(session)
    LAST_BALANCE_USDT = bal
    await update.message.reply_text(f"💰 **Saldo Disponibile BingX:** `{bal:,.2f} USDT`", parse_mode="Markdown")


async def cmd_attivi(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not ACTIVE_SIGNALS:
        await update.message.reply_text("Nessun segnale attivo al momento.")
        return
    lines = [f"• **{s}** ({d['sig']['direction']}) - Conf: {d['sig']['confidence']}%" for s, d in ACTIVE_SIGNALS.items()]
    await update.message.reply_text("📡 **Segnali Attivi:**\n" + "\n".join(lines), parse_mode="Markdown")


async def cmd_report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(build_daily_report_text(), parse_mode="Markdown")


async def cmd_env(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = str(update.effective_chat.id)
    if CFG.admin_chat_ids and chat_id not in CFG.admin_chat_ids:
        await update.message.reply_text("⛔ Comando riservato agli amministratori.")
        return

    safe = CFG.to_safe_dict()
    missing = CFG.validate()
    text = (
        f"⚙️ **VARIABILI RENDER CARICATE**\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🌐 Servizio: `{safe['render']['service']}` (porta `{safe['render']['port']}`)\n"
        f"🔗 URL: `{safe['render']['url']}`\n"
        f"🤖 Telegram Token: `{safe['telegram']['token']}`\n"
        f"📣 Signal Chat ID: `{safe['telegram']['signal_chat_id']}`\n"
        f"🔑 BingX API Key: `{safe['bingx']['api_key']}`\n"
        f"🔐 BingX Secret: `{safe['bingx']['secret_key']}`\n"
        f"⚡ Live Trading: `{safe['bingx']['live_trading']}`\n"
        f"📊 TF / Scan: `{safe['trading']['timeframe']}` / `{safe['trading']['scan_interval_sec']}s`\n"
        f"🎯 Confidenza Min: `{safe['trading']['min_confidence_score']}%`\n"
        f"⚖️ Rischio / Leva: `{safe['trading']['risk_per_trade_pct']}%` / `{safe['trading']['default_leverage']}x`\n"
        f"🧾 Report UTC: `{safe['report']['utc']}`\n"
        f"📦 Chiavi extra rilevate: `{len(safe['extra_env_keys'])}`\n"
        f"⚠️ Mancanti: `{', '.join(missing) if missing else 'Nessuna'}`"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    if data.startswith("exec_"):
        _, symbol, direction = data.split("_")
        await query.message.reply_text(f"⚡ Richiesta esecuzione manuale ricevuta per **{symbol} ({direction})**.", parse_mode="Markdown")


# ==================== KEEP-ALIVE SERVER & DASHBOARD ====================
async def health_check(request):
    raise web.HTTPFound("/dashboard")


async def dashboard_handler(request):
    return web.Response(text=DASHBOARD_HTML, content_type="text/html")


async def api_state_handler(request):
    reset_daily_stats_if_needed()
    return web.json_response({
        "config": CFG.to_safe_dict(),
        "balance_usdt": LAST_BALANCE_USDT,
        "daily_stats": DAILY_STATS,
        "active_signals": serialize_active_signals(),
    })


async def start_web_server():
    app = web.Application()
    app.router.add_get("/", health_check)
    app.router.add_get("/dashboard", dashboard_handler)
    app.router.add_get("/api/state", api_state_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", CFG.port)
    await site.start()
    logger.info(f"Server Keep-Alive e Dashboard attivi su porta {CFG.port}")


# ==================== MAIN ====================
async def main():
    if not TELEGRAM_TOKEN:
        logger.error("Manca TELEGRAM_TOKEN nelle variabili d'ambiente!")
        return

    await start_web_server()

    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("dashboard", cmd_dashboard))
    app.add_handler(CommandHandler("saldo", cmd_saldo))
    app.add_handler(CommandHandler("attivi", cmd_attivi))
    app.add_handler(CommandHandler("report", cmd_report))
    app.add_handler(CommandHandler("env", cmd_env))
    app.add_handler(CallbackQueryHandler(button_handler))

    await app.initialize()
    await app.start()
    await app.updater.start_polling()

    await scanner_loop(app)


if __name__ == "__main__":
    asyncio.run(main())
