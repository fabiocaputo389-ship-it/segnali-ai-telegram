import os
import time
import hmac
import json
import hashlib
import logging
import threading
from datetime import datetime, timezone
from urllib.parse import urlencode

import numpy as np
import requests
from flask import Flask, render_template, jsonify, request

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger("NEXUS-HODLIE-PRO")

app = Flask(__name__)

# ==============================================================================
# VARIABILI D'AMBIENTE DA RENDER
# ==============================================================================
BINGX_API_KEY = os.environ.get("BINGX_API_KEY", "").strip()
BINGX_SECRET_KEY = os.environ.get("BINGX_SECRET_KEY", "").strip()
BINGX_BASE_URL = os.environ.get("BINGX_BASE_URL", "https://open-api.bingx.com").strip().rstrip("/")

AUTO_TRADE_ENABLED = os.environ.get("AUTO_TRADE_ENABLED", "false").lower() == "true"
RISK_PER_TRADE_PCT = float(os.environ.get("RISK_PER_TRADE_PCT", "2.0"))
MIN_CONFLUENCE_SCORE = int(os.environ.get("MIN_CONFLUENCE_SCORE", "85"))
TP_ONLY_MODE = os.environ.get("TP_ONLY_MODE", "true").lower() == "true"

ANTI_STALL_ENABLED = os.environ.get("ANTI_STALL_ENABLED", "true").lower() == "true"
ANTI_STALL_PULLBACK_PCT = float(os.environ.get("ANTI_STALL_PULLBACK_PCT", "35.0"))
ANTI_STALL_MAX_SECONDS = int(os.environ.get("ANTI_STALL_MAX_SECONDS", "1800"))

DEFAULT_ROBOT_IMAGES = {
    "HODLIE-01": os.environ.get("ROBOT_IMG_HODLIE_01", "").strip()
    or "https://plus.unsplash.com/premium_photo-1764695396810-3992d6bc4e51?fm=jpg&q=60&w=1200&auto=format&fit=crop",
    "HODLIE-02": os.environ.get("ROBOT_IMG_HODLIE_02", "").strip()
    or "https://plus.unsplash.com/premium_photo-1764695396810-3992d6bc4e51?fm=jpg&q=60&w=1200&auto=format&fit=crop",
    "HODLIE-03": os.environ.get("ROBOT_IMG_HODLIE_03", "").strip()
    or "https://plus.unsplash.com/premium_photo-1764695396810-3992d6bc4e51?fm=jpg&q=60&w=1200&auto=format&fit=crop",
    "HODLIE-04": os.environ.get("ROBOT_IMG_HODLIE_04", "").strip()
    or "https://plus.unsplash.com/premium_photo-1764695396810-3992d6bc4e51?fm=jpg&q=60&w=1200&auto=format&fit=crop",
}

MEMORY_FILE = "robot_memory.json"

BINGX_MARKETS = [
    {"symbol": "BTC-USDT", "category": "CRYPTO", "name": "Bitcoin Perpetual"},
    {"symbol": "ETH-USDT", "category": "CRYPTO", "name": "Ethereum Perpetual"},
    {"symbol": "SOL-USDT", "category": "CRYPTO", "name": "Solana Perpetual"},
    {"symbol": "XRP-USDT", "category": "CRYPTO", "name": "Ripple Perpetual"},
    {"symbol": "BNB-USDT", "category": "CRYPTO", "name": "BNB Perpetual"},
    {"symbol": "SUI-USDT", "category": "CRYPTO", "name": "Sui Perpetual"},
    {"symbol": "DOGE-USDT", "category": "CRYPTO", "name": "Dogecoin Perpetual"},
    {"symbol": "AVAX-USDT", "category": "CRYPTO", "name": "Avalanche Perpetual"},
    {"symbol": "LINK-USDT", "category": "CRYPTO", "name": "Chainlink Perpetual"},
    {"symbol": "XAU-USDT", "category": "COMMODITY", "name": "Gold Spot/Perp"},
    {"symbol": "XAG-USDT", "category": "COMMODITY", "name": "Silver Spot/Perp"},
    {"symbol": "USOIL-USDT", "category": "COMMODITY", "name": "WTI Crude Oil"},
    {"symbol": "UKOIL-USDT", "category": "COMMODITY", "name": "Brent Crude Oil"},
    {"symbol": "NAS100-USDT", "category": "INDEX", "name": "Nasdaq 100"},
    {"symbol": "SPX500-USDT", "category": "INDEX", "name": "S&P 500"},
    {"symbol": "EUR-USDT", "category": "FOREX", "name": "EUR/USD Perp"},
    {"symbol": "GBP-USDT", "category": "FOREX", "name": "GBP/USD Perp"},
    {"symbol": "JPY-USDT", "category": "FOREX", "name": "USD/JPY Perp"},
    {"symbol": "NVDA-USDT", "category": "STOCK", "name": "NVIDIA Corp"},
    {"symbol": "TSLA-USDT", "category": "STOCK", "name": "Tesla Inc"},
    {"symbol": "AAPL-USDT", "category": "STOCK", "name": "Apple Inc"},
    {"symbol": "MSFT-USDT", "category": "STOCK", "name": "Microsoft Corp"},
    {"symbol": "AMZN-USDT", "category": "STOCK", "name": "Amazon.com Inc"},
    {"symbol": "META-USDT", "category": "STOCK", "name": "Meta Platforms"},
]


def load_memory() -> dict:
    default_mem = {
        "lessons_learned": 0,
        "wins": 0,
        "losses": 0,
        "penalties": {},
        "tp_multiplier": 2.4,
        "sl_buffer": 1.65,
        "processed_ids": [],
        "recent_lessons": [],
        "robot_images": dict(DEFAULT_ROBOT_IMAGES),
        "positions_meta": {}  # chiave: "SYMBOL:SIDE" -> {entry, tp, sl, opened_at, peak_price, tp_progress_pct}
    }
    if not os.path.exists(MEMORY_FILE):
        return default_mem
    try:
        with open(MEMORY_FILE, "r", encoding="utf-8") as f:
            loaded = json.load(f)
            default_mem.update(loaded)
            if not default_mem.get("robot_images"):
                default_mem["robot_images"] = dict(DEFAULT_ROBOT_IMAGES)
            return default_mem
    except Exception:
        return default_mem


def save_memory(mem: dict):
    try:
        with open(MEMORY_FILE, "w", encoding="utf-8") as f:
            json.dump(mem, f, indent=2)
    except Exception as e:
        logger.error(f"Errore salvataggio memoria robot: {e}")


SYSTEM_STATE = {
    "auto_trade": AUTO_TRADE_ENABLED,
    "tp_only": TP_ONLY_MODE,
    "anti_stall": ANTI_STALL_ENABLED,
    "timeframe": "15m",
    "scan_results": [],
    "signals_feed": [],
    "last_scan_time": None,
    "trade_logs": [],
    "cooldowns": {},
    "breakeven_done": set(),
    "memory": load_memory()
}
STATE_LOCK = threading.Lock()


def add_log(level: str, robot: str, message: str):
    with STATE_LOCK:
        SYSTEM_STATE["trade_logs"].insert(0, {
            "time": datetime.now(timezone.utc).strftime("%H:%M:%S"),
            "level": level,
            "robot": robot,
            "message": message
        })
        SYSTEM_STATE["trade_logs"] = SYSTEM_STATE["trade_logs"][:90]
    logger.info(f"[{level}][{robot}] {message}")


# ==============================================================================
# CLIENT BINGX SWAP V2
# ==============================================================================
class BingXClient:
    def __init__(self, api_key: str, secret_key: str, base_url: str):
        self.api_key = api_key
        self.secret_key = secret_key
        self.base_url = base_url
        self.session = requests.Session()
        self.session.headers.update({
            "X-BX-APIKEY": self.api_key,
            "Content-Type": "application/json"
        })

    def is_configured(self) -> bool:
        return bool(self.api_key and self.secret_key)

    def _sign(self, params: dict) -> str:
        sorted_items = sorted(params.items(), key=lambda x: x[0])
        query_string = "&".join([f"{k}={v}" for k, v in sorted_items])
        signature = hmac.new(
            self.secret_key.encode("utf-8"),
            query_string.encode("utf-8"),
            hashlib.sha256
        ).hexdigest()
        return f"{query_string}&signature={signature}"

    def _request(self, method: str, path: str, params: dict = None, signed: bool = False):
        params = params.copy() if params else {}
        if signed:
            if not self.is_configured():
                return {"code": -1, "msg": "Chiavi API BingX non impostate su Render"}
            params["timestamp"] = int(time.time() * 1000)
            params["recvWindow"] = 5000
            signed_query = self._sign(params)
            url = f"{self.base_url}{path}?{signed_query}"
        else:
            query = urlencode(params)
            url = f"{self.base_url}{path}?{query}" if query else f"{self.base_url}{path}"

        try:
            if method == "GET":
                resp = self.session.get(url, timeout=8)
            elif method == "POST":
                resp = self.session.post(url, timeout=8)
            elif method == "DELETE":
                resp = self.session.delete(url, timeout=8)
            else:
                return {"code": -1, "msg": f"Metodo HTTP non supportato: {method}"}
            return resp.json()
        except Exception as e:
            return {"code": -500, "msg": str(e)}

    def get_klines(self, symbol: str, interval: str = "15m", limit: int = 220):
        return self._request("GET", "/openApi/swap/v3/quote/klines", {
            "symbol": symbol,
            "interval": interval,
            "limit": limit
        }, signed=False)

    def get_balance(self):
        return self._request("GET", "/openApi/swap/v2/user/balance", {}, signed=True)

    def get_positions(self, symbol: str = None):
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._request("GET", "/openApi/swap/v2/user/positions", params, signed=True)

    def get_income_history(self, income_type: str = "REALIZED_PNL", limit: int = 50):
        return self._request("GET", "/openApi/swap/v2/user/income", {
            "incomeType": income_type,
            "limit": limit
        }, signed=True)

    def set_leverage(self, symbol: str, side: str, leverage: int):
        return self._request("POST", "/openApi/swap/v2/trade/leverage", {
            "symbol": symbol,
            "side": side,
            "leverage": leverage
        }, signed=True)

    def set_margin_type(self, symbol: str, margin_type: str = "ISOLATED"):
        return self._request("POST", "/openApi/swap/v2/trade/marginType", {
            "symbol": symbol,
            "marginType": margin_type
        }, signed=True)

    def place_order_with_tp_sl(
        self,
        symbol: str,
        side: str,
        position_side: str,
        quantity: float,
        stop_loss: float,
        take_profit: float
    ):
        tp_obj = json.dumps({
            "type": "TAKE_PROFIT_MARKET",
            "stopPrice": round(take_profit, 6),
            "price": round(take_profit, 6),
            "workingType": "MARK_PRICE"
        }, separators=(",", ":"))

        sl_obj = json.dumps({
            "type": "STOP_MARKET",
            "stopPrice": round(stop_loss, 6),
            "price": round(stop_loss, 6),
            "workingType": "MARK_PRICE"
        }, separators=(",", ":"))

        params = {
            "symbol": symbol,
            "side": side,
            "positionSide": position_side,
            "type": "MARKET",
            "quantity": quantity,
            "takeProfit": tp_obj,
            "stopLoss": sl_obj
        }
        return self._request("POST", "/openApi/swap/v2/trade/order", params, signed=True)

    def place_stop_market_only(self, symbol: str, side: str, position_side: str, quantity: float, stop_price: float):
        return self._request("POST", "/openApi/swap/v2/trade/order", {
            "symbol": symbol,
            "side": side,
            "positionSide": position_side,
            "type": "STOP_MARKET",
            "quantity": quantity,
            "stopPrice": round(stop_price, 6),
            "workingType": "MARK_PRICE"
        }, signed=True)

    def close_position_market(self, symbol: str, position_side: str, quantity: float):
        close_side = "SELL" if position_side == "LONG" else "BUY"
        return self._request("POST", "/openApi/swap/v2/trade/order", {
            "symbol": symbol,
            "side": close_side,
            "positionSide": position_side,
            "type": "MARKET",
            "quantity": abs(quantity)
        }, signed=True)

    def close_all_positions(self, symbol: str = None):
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._request("POST", "/openApi/swap/v2/trade/closeAllPositions", params, signed=True)


bingx = BingXClient(BINGX_API_KEY, BINGX_SECRET_KEY, BINGX_BASE_URL)


# ==============================================================================
# INDICATORI & ROBOT UMANOIDI HODLIE
# ==============================================================================
def calc_ema(series: np.ndarray, period: int) -> np.ndarray:
    alpha = 2.0 / (period + 1.0)
    ema = np.zeros_like(series, dtype=float)
    ema[0] = series[0]
    for i in range(1, len(series)):
        ema[i] = alpha * series[i] + (1.0 - alpha) * ema[i - 1]
    return ema


def calc_rsi(closes: np.ndarray, period: int = 14) -> float:
    if len(closes) < period + 1:
        return 50.0
    deltas = np.diff(closes)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    avg_gain = np.mean(gains[-period:])
    avg_loss = np.mean(losses[-period:])
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return float(100.0 - (100.0 / (1.0 + rs)))


def calc_atr_and_adx(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int = 14):
    if len(closes) < period + 2:
        return 0.0, 0.0
    tr_list, plus_dm, minus_dm = [], [], []
    for i in range(1, len(closes)):
        hl = highs[i] - lows[i]
        hpc = abs(highs[i] - closes[i - 1])
        lpc = abs(lows[i] - closes[i - 1])
        tr_list.append(max(hl, hpc, lpc))

        up_move = highs[i] - highs[i - 1]
        down_move = lows[i - 1] - lows[i]
        plus_dm.append(up_move if (up_move > down_move and up_move > 0) else 0.0)
        minus_dm.append(down_move if (down_move > up_move and down_move > 0) else 0.0)

    atr = float(np.mean(np.array(tr_list)[-period:]))
    if atr == 0:
        return 0.0, 0.0

    plus_di = 100.0 * (np.mean(plus_dm[-period:]) / atr)
    minus_di = 100.0 * (np.mean(minus_dm[-period:]) / atr)
    di_sum = plus_di + minus_di
    dx = 100.0 * abs(plus_di - minus_di) / di_sum if di_sum > 0 else 0.0
    return atr, float(dx)


def calculate_dynamic_leverage(equity: float, atr_pct: float) -> int:
    if equity <= 20.0:
        base_lev = 20
    elif equity <= 200.0:
        base_lev = 12
    else:
        base_lev = 7
    if atr_pct > 1.8:
        base_lev = max(3, int(base_lev * 0.6))
    return base_lev


def robot_hodlie_oracle_learn():
    if not bingx.is_configured():
        return
    res = bingx.get_income_history(income_type="REALIZED_PNL", limit=40)
    if res.get("code") != 0 or not res.get("data"):
        return

    with STATE_LOCK:
        mem = SYSTEM_STATE["memory"]
        processed = set(mem.get("processed_ids", []))
        changed = False

        for item in res["data"]:
            uid = str(item.get("tranId") or item.get("time") or "")
            if not uid or uid in processed:
                continue
            processed.add(uid)
            changed = True

            pnl = float(item.get("income", 0.0))
            sym = item.get("symbol", "UNKNOWN")

            if pnl < 0:
                mem["losses"] = mem.get("losses", 0) + 1
                mem["lessons_learned"] = mem.get("lessons_learned", 0) + 1
                for suffix in ("BUY", "SELL"):
                    k = f"{sym}:{suffix}"
                    mem["penalties"][k] = min(35, mem["penalties"].get(k, 0) + 10)
                mem["sl_buffer"] = min(2.4, round(mem.get("sl_buffer", 1.65) + 0.1, 2))
                mem["tp_multiplier"] = max(1.8, round(mem.get("tp_multiplier", 2.4) - 0.1, 2))
                lesson = f"Errore {pnl:.2f} USDT su {sym}: penalita' +10 e buffer SL portato a {mem['sl_buffer']} ATR."
                mem["recent_lessons"].insert(0, lesson)
                mem["recent_lessons"] = mem["recent_lessons"][:15]
                add_log("LEARN", "HODLIE-04 ORACLE-RL", lesson)
            elif pnl > 0:
                mem["wins"] = mem.get("wins", 0) + 1
                mem["lessons_learned"] = mem.get("lessons_learned", 0) + 1
                for suffix in ("BUY", "SELL"):
                    k = f"{sym}:{suffix}"
                    if k in mem["penalties"]:
                        mem["penalties"][k] = max(0, mem["penalties"][k] - 5)
                mem["tp_multiplier"] = min(3.2, round(mem.get("tp_multiplier", 2.4) + 0.05, 2))
                lesson = f"Profitto +{pnl:.2f} USDT su {sym}: moltiplicatore TP ottimizzato a {mem['tp_multiplier']}x ATR."
                mem["recent_lessons"].insert(0, lesson)
                mem["recent_lessons"] = mem["recent_lessons"][:15]
                add_log("LEARN", "HODLIE-04 ORACLE-RL", lesson)

        if changed:
            mem["processed_ids"] = list(processed)[-200:]
            save_memory(mem)


def evaluate_positions_and_anti_stall(raw_positions: list):
    """
    HODLIE-03 // SNIPER-TP:
    Calcola avanzamento percentuale verso il TP, aggiorna il picco di prezzo,
    sposta a Breakeven e applica il TP ANTI-STALLO in caso di ritracciamento
    dal picco o stallo prolungato sotto il TP.
    """
    enriched = []
    now_ts = time.time()

    with STATE_LOCK:
        anti_stall_on = SYSTEM_STATE["anti_stall"]
        mem = SYSTEM_STATE["memory"]
        pos_meta_map = mem.setdefault("positions_meta", {})
        tp_mult = mem.get("tp_multiplier", 2.4)
        sl_buf = mem.get("sl_buffer", 1.65)
        meta_dirty = False

    active_keys = set()

    for p in raw_positions:
        amt = float(p.get("positionAmt", 0))
        if amt == 0:
            continue
        sym = p.get("symbol")
        side = p.get("positionSide")  # LONG o SHORT
        entry = float(p.get("avgPrice", 0))
        mark = float(p.get("markPrice", 0))
        pnl = float(p.get("unrealizedProfit", 0))
        lev = str(p.get("leverage", "10"))
        if entry <= 0 or mark <= 0:
            continue

        key = f"{sym}:{side}"
        active_keys.add(key)

        with STATE_LOCK:
            meta = SYSTEM_STATE["memory"]["positions_meta"].get(key)
            if not meta:
                # Ricostruisce stima TP/SL se aperta fuori dal terminale
                est_sl_dist = max(entry * 0.006, entry * 0.0025 * sl_buf)
                est_tp_dist = est_sl_dist * tp_mult
                tp_val = entry + est_tp_dist if side == "LONG" else entry - est_tp_dist
                sl_val = entry - est_sl_dist if side == "LONG" else entry + est_sl_dist
                meta = {
                    "entry": entry,
                    "tp": round(tp_val, 6),
                    "sl": round(sl_val, 6),
                    "opened_at": now_ts,
                    "peak_price": mark,
                    "anti_stall_status": "MONITORAGGIO"
                }
                SYSTEM_STATE["memory"]["positions_meta"][key] = meta
                meta_dirty = True

            tp_price = float(meta.get("tp", entry * (1.015 if side == "LONG" else 0.985)))
            sl_price = float(meta.get("sl", entry * (0.993 if side == "LONG" else 1.007)))
            opened_at = float(meta.get("opened_at", now_ts))
            peak_price = float(meta.get("peak_price", mark))

            if side == "LONG":
                if mark > peak_price:
                    peak_price = mark
                    meta["peak_price"] = peak_price
                    meta_dirty = True
                total_span = max(tp_price - entry, 1e-9)
                current_gain = mark - entry
                peak_gain = max(0.0, peak_price - entry)
                pullback_from_peak = max(0.0, peak_gain - max(0.0, current_gain))
                pullback_ratio_pct = (pullback_from_peak / peak_gain * 100.0) if peak_gain > 0 else 0.0
                fav_move_pct = ((mark - entry) / entry) * 100.0
            else:
                if mark < peak_price:
                    peak_price = mark
                    meta["peak_price"] = peak_price
                    meta_dirty = True
                total_span = max(entry - tp_price, 1e-9)
                current_gain = entry - mark
                peak_gain = max(0.0, entry - peak_price)
                pullback_from_peak = max(0.0, peak_gain - max(0.0, current_gain))
                pullback_ratio_pct = (pullback_from_peak / peak_gain * 100.0) if peak_gain > 0 else 0.0
                fav_move_pct = ((entry - mark) / entry) * 100.0

            tp_progress = max(0.0, min(100.0, (current_gain / total_span) * 100.0))
            elapsed_sec = int(now_ts - opened_at)
            stall_status = "ATTIVO"

            # Breakeven automatico sopra +1.2% favorevole
            be_key = f"{sym}:{side}:{round(entry, 5)}"
            if fav_move_pct >= 1.2 and be_key not in SYSTEM_STATE["breakeven_done"]:
                close_side = "SELL" if side == "LONG" else "BUY"
                be_price = round(entry * (1.0005 if side == "LONG" else 0.9995), 6)
                be_res = bingx.place_stop_market_only(sym, close_side, side, abs(amt), be_price)
                if be_res.get("code") == 0:
                    SYSTEM_STATE["breakeven_done"].add(be_key)
                    add_log("TP-GUARD", "HODLIE-03 SNIPER-TP", f"Breakeven blindato su {sym} ({side}) a {be_price}.")

            # TP ANTI-STALLO: chiude in anticipo proteggendo il guadagno se c'e' ritracciamento dal picco
            # oppure stallo prolungato con profitto positivo ma sotto il TP
            trigger_pullback = (
                anti_stall_on
                and pnl > 0
                and fav_move_pct >= 0.55
                and pullback_ratio_pct >= ANTI_STALL_PULLBACK_PCT
            )
            trigger_stagnation = (
                anti_stall_on
                and pnl > 0
                and elapsed_sec >= ANTI_STALL_MAX_SECONDS
                and tp_progress >= 25.0
            )

            if trigger_pullback or trigger_stagnation:
                reason_txt = (
                    f"Ritracciamento picco {pullback_ratio_pct:.1f}%"
                    if trigger_pullback
                    else f"Stallo {elapsed_sec}s al {tp_progress:.1f}% del TP"
                )
                close_res = bingx.close_position_market(sym, side, abs(amt))
                if close_res.get("code") == 0:
                    stall_status = "TP ANTI-STALLO ESEGUITO"
                    add_log(
                        "ANTI-STALL",
                        "HODLIE-03 SNIPER-TP",
                        f"Chiusura anticipata in guadagno (+{pnl:.2f} USDT) su {sym} ({side}): {reason_txt}."
                    )
                    meta_dirty = True

            meta["anti_stall_status"] = stall_status

        enriched.append({
            "symbol": sym,
            "side": side,
            "amt": amt,
            "entryPrice": entry,
            "markPrice": mark,
            "tpPrice": round(tp_price, 6),
            "slPrice": round(sl_price, 6),
            "tpProgress": round(tp_progress, 1),
            "peakPrice": round(peak_price, 6),
            "pullbackPct": round(pullback_ratio_pct, 1),
            "elapsedSec": elapsed_sec,
            "antiStallStatus": stall_status,
            "pnl": pnl,
            "pnlPct": round(fav_move_pct, 2),
            "leverage": lev
        })

    if meta_dirty:
        with STATE_LOCK:
            # Rimuove metadati posizioni ormai chiuse
            stale = [k for k in SYSTEM_STATE["memory"]["positions_meta"] if k not in active_keys]
            for k in stale:
                del SYSTEM_STATE["memory"]["positions_meta"][k]
            save_memory(SYSTEM_STATE["memory"])

    return enriched


def analyze_market_math(symbol: str, category: str, name: str, interval: str = "15m"):
    res = bingx.get_klines(symbol, interval=interval, limit=220)
    if res.get("code") != 0 or not res.get("data"):
        return None

    raw = res["data"]
    if isinstance(raw[0], dict):
        raw = sorted(raw, key=lambda x: int(x["time"]))
        opens = np.array([float(x["open"]) for x in raw])
        highs = np.array([float(x["high"]) for x in raw])
        lows = np.array([float(x["low"]) for x in raw])
        closes = np.array([float(x["close"]) for x in raw])
        volumes = np.array([float(x["volume"]) for x in raw])
    else:
        raw = sorted(raw, key=lambda x: int(x[0]))
        opens = np.array([float(x[1]) for x in raw])
        highs = np.array([float(x[2]) for x in raw])
        lows = np.array([float(x[3]) for x in raw])
        closes = np.array([float(x[4]) for x in raw])
        volumes = np.array([float(x[5]) for x in raw])

    if len(closes) < 205:
        return None

    live_price = float(closes[-1])
    c_open, c_high, c_low, c_close, c_vol = opens[-2], highs[-2], lows[-2], closes[-2], volumes[-2]

    ema9 = calc_ema(closes[:-1], 9)[-1]
    ema21 = calc_ema(closes[:-1], 21)[-1]
    ema50 = calc_ema(closes[:-1], 50)[-1]
    ema200 = calc_ema(closes[:-1], 200)[-1]
    rsi = calc_rsi(closes[:-1], 14)
    atr, adx = calc_atr_and_adx(highs[:-1], lows[:-1], closes[:-1], 14)
    atr_pct = (atr / c_close) * 100.0 if c_close > 0 else 0.0
    avg_vol = float(np.mean(volumes[-22:-2]))
    rvol = (c_vol / avg_vol) if avg_vol > 0 else 1.0

    bull_ema = (ema9 > ema21 > ema50) and (c_close > ema200)
    bear_ema = (ema9 < ema21 < ema50) and (c_close < ema200)

    candle_range = max(c_high - c_low, 1e-9)
    body_ratio = abs(c_close - c_open) / candle_range
    upper_wick = c_high - max(c_open, c_close)
    lower_wick = min(c_open, c_close) - c_low

    anti_fakeout_long = (
        body_ratio >= 0.45 and
        (upper_wick / candle_range) < 0.35 and
        c_close > c_open and
        c_close > ema9
    )
    anti_fakeout_short = (
        body_ratio >= 0.45 and
        (lower_wick / candle_range) < 0.35 and
        c_close < c_open and
        c_close < ema9
    )

    score = 0
    direction = "NEUTRAL"
    reasons = []

    if bull_ema:
        direction = "BUY"
        score += 30
        reasons.append("HODLIE-02 VECTOR: EMA 9>21>50>200 allineate")
        if anti_fakeout_long:
            score += 25
            reasons.append("HODLIE-01 SENTINEL: Scudo anti-rottura superato")
        if rvol >= 1.3:
            score += 15
            reasons.append(f"HODLIE-02 VECTOR: RVOL {rvol:.2f}x confermato")
        if adx >= 22:
            score += 15
            reasons.append(f"HODLIE-02 VECTOR: ADX {adx:.1f} trend forte")
        if 48 <= rsi <= 68:
            score += 15
            reasons.append(f"RSI {rsi:.1f} zona momentum sana")
        elif rsi > 74:
            score -= 25
            reasons.append("HODLIE-01 SENTINEL: Blocco ipercomprato RSI")
    elif bear_ema:
        direction = "SELL"
        score += 30
        reasons.append("HODLIE-02 VECTOR: EMA 9<21<50<200 allineate")
        if anti_fakeout_short:
            score += 25
            reasons.append("HODLIE-01 SENTINEL: Scudo anti-rottura superato")
        if rvol >= 1.3:
            score += 15
            reasons.append(f"HODLIE-02 VECTOR: RVOL {rvol:.2f}x confermato")
        if adx >= 22:
            score += 15
            reasons.append(f"HODLIE-02 VECTOR: ADX {adx:.1f} trend forte")
        if 32 <= rsi <= 52:
            score += 15
            reasons.append(f"RSI {rsi:.1f} zona momentum sana")
        elif rsi < 26:
            score -= 25
            reasons.append("HODLIE-01 SENTINEL: Blocco ipervenduto RSI")
    else:
        reasons.append("HODLIE-02 VECTOR: Mercato in consolidamento")

    with STATE_LOCK:
        mem = SYSTEM_STATE["memory"]
        tp_mult = mem.get("tp_multiplier", 2.4)
        sl_buf = mem.get("sl_buffer", 1.65)
        pen_key = f"{symbol}:{direction}"
        penalty = mem.get("penalties", {}).get(pen_key, 0) if direction in ("BUY", "SELL") else 0

    if penalty > 0:
        score -= penalty
        reasons.append(f"HODLIE-04 ORACLE-RL: Penalita' storica -{penalty} pt")

    score = max(0, min(100, score))

    sl_distance = max(atr * sl_buf, live_price * 0.0025)
    tp_distance = sl_distance * tp_mult
    tp1_distance = tp_distance * 0.55

    if direction == "BUY":
        sl_price = live_price - sl_distance
        tp1_price = live_price + tp1_distance
        tp_price = live_price + tp_distance
    elif direction == "SELL":
        sl_price = live_price + sl_distance
        tp1_price = live_price - tp1_distance
        tp_price = live_price - tp_distance
    else:
        sl_price = live_price - sl_distance
        tp1_price = live_price + tp1_distance
        tp_price = live_price + tp_distance

    rr_ratio = round(abs(tp_price - live_price) / max(abs(live_price - sl_price), 1e-9), 2)

    return {
        "symbol": symbol,
        "category": category,
        "name": name,
        "price": live_price,
        "direction": direction,
        "score": score,
        "rr": rr_ratio,
        "ema9": round(ema9, 5),
        "ema21": round(ema21, 5),
        "ema50": round(ema50, 5),
        "ema200": round(ema200, 5),
        "ema_aligned": bool(bull_ema or bear_ema),
        "anti_fakeout_ok": bool((direction == "BUY" and anti_fakeout_long) or (direction == "SELL" and anti_fakeout_short)),
        "rsi": round(rsi, 2),
        "adx": round(adx, 2),
        "rvol": round(rvol, 2),
        "atr": round(atr, 6),
        "atr_pct": round(atr_pct, 3),
        "sl": round(sl_price, 6),
        "tp1": round(tp1_price, 6),
        "tp": round(tp_price, 6),
        "tp_multiplier": tp_mult,
        "reasons": reasons,
        "klines": [
            {
                "t": int(raw[i]["time"]) if isinstance(raw[i], dict) else int(raw[i][0]),
                "o": float(opens[i]),
                "h": float(highs[i]),
                "l": float(lows[i]),
                "c": float(closes[i]),
                "v": float(volumes[i])
            }
            for i in range(len(closes) - 60, len(closes))
        ]
    }


def execute_signal_on_bingx(signal_data: dict, is_auto: bool = False):
    symbol = signal_data["symbol"]
    direction = signal_data["direction"]
    price = signal_data["price"]
    sl = signal_data["sl"]
    tp = signal_data["tp"]

    if direction not in ("BUY", "SELL"):
        return {"ok": False, "error": "Direzione NEUTRAL: esecuzione bloccata."}

    if not bingx.is_configured():
        return {"ok": False, "error": "Chiavi API BingX non impostate su Render."}

    bal_res = bingx.get_balance()
    if bal_res.get("code") != 0:
        return {"ok": False, "error": f"Errore saldo BingX: {bal_res.get('msg')}"}

    b_info = bal_res.get("data", {}).get("balance", {})
    available_margin = float(b_info.get("availableMargin", 0.0))
    equity = float(b_info.get("equity", available_margin))

    if available_margin < 1.0:
        return {"ok": False, "error": f"Margine insufficiente ({available_margin:.2f} USDT)."}

    pos_res = bingx.get_positions(symbol)
    if pos_res.get("code") == 0 and pos_res.get("data"):
        for p in pos_res["data"]:
            if float(p.get("positionAmt", 0)) != 0:
                return {"ok": False, "error": f"Posizione gia' attiva su {symbol}."}

    leverage = calculate_dynamic_leverage(equity, signal_data.get("atr_pct", 0.5))
    position_side = "LONG" if direction == "BUY" else "SHORT"

    bingx.set_margin_type(symbol, "ISOLATED")
    bingx.set_leverage(symbol, position_side, leverage)

    risk_usdt = equity * (RISK_PER_TRADE_PCT / 100.0)
    sl_dist = abs(price - sl)
    if sl_dist <= 0:
        return {"ok": False, "error": "Distanza SL non valida."}

    raw_qty = risk_usdt / sl_dist
    max_notional = available_margin * leverage * 0.85
    if (raw_qty * price) > max_notional:
        raw_qty = max_notional / price

    if price >= 1000:
        qty = round(raw_qty, 3)
    elif price >= 10:
        qty = round(raw_qty, 2)
    elif price >= 0.1:
        qty = round(raw_qty, 1)
    else:
        qty = round(raw_qty, 0)

    if qty <= 0:
        return {"ok": False, "error": "Quantita' troppo piccola per BingX."}

    order_res = bingx.place_order_with_tp_sl(
        symbol=symbol,
        side=direction,
        position_side=position_side,
        quantity=qty,
        stop_loss=sl,
        take_profit=tp
    )

    if order_res.get("code") == 0:
        mode_tag = "AUTO-BOT" if is_auto else "MANUALE"
        meta_key = f"{symbol}:{position_side}"
        with STATE_LOCK:
            SYSTEM_STATE["cooldowns"][symbol] = time.time() + 900
            SYSTEM_STATE["memory"]["positions_meta"][meta_key] = {
                "entry": price,
                "tp": tp,
                "sl": sl,
                "opened_at": time.time(),
                "peak_price": price,
                "anti_stall_status": "ATTIVO"
            }
            save_memory(SYSTEM_STATE["memory"])

        add_log(
            "EXEC",
            "HODLIE-03 SNIPER-TP",
            f"[{mode_tag}] {direction} {symbol} | Qty {qty} | {leverage}x | TP {tp} | SL {sl}"
        )
        return {"ok": True, "order": order_res.get("data"), "leverage": leverage, "qty": qty}
    else:
        err_msg = order_res.get("msg", "Errore BingX")
        add_log("ERROR", "HODLIE-01 SENTINEL", f"Ordine rifiutato su {symbol}: {err_msg}")
        return {"ok": False, "error": err_msg}


def scanner_worker():
    add_log("SYSTEM", "HODLIE SQUAD", "Sala Segnali & Scanner 4K avviati con TP Anti-Stallo.")
    while True:
        try:
            robot_hodlie_oracle_learn()

            if bingx.is_configured():
                pos_res = bingx.get_positions()
                if pos_res.get("code") == 0 and pos_res.get("data"):
                    evaluate_positions_and_anti_stall(pos_res["data"])

            with STATE_LOCK:
                tf = SYSTEM_STATE["timeframe"]
                auto_on = SYSTEM_STATE["auto_trade"]
                tp_only = SYSTEM_STATE["tp_only"]

            results = []
            signals = []

            for m in BINGX_MARKETS:
                analysis = analyze_market_math(m["symbol"], m["category"], m["name"], interval=tf)
                if analysis:
                    summary = {k: v for k, v in analysis.items() if k != "klines"}
                    results.append(summary)

                    if analysis["direction"] in ("BUY", "SELL") and analysis["score"] >= 65:
                        signals.append({
                            "symbol": analysis["symbol"],
                            "category": analysis["category"],
                            "direction": analysis["direction"],
                            "score": analysis["score"],
                            "rr": analysis["rr"],
                            "entry": analysis["price"],
                            "tp": analysis["tp"],
                            "tp1": analysis["tp1"],
                            "sl": analysis["sl"],
                            "anti_fakeout_ok": analysis["anti_fakeout_ok"],
                            "ema_aligned": analysis["ema_aligned"]
                        })

                    rr_ratio = abs(analysis["tp"] - analysis["price"]) / max(abs(analysis["price"] - analysis["sl"]), 1e-9)
                    tp_condition_ok = (not tp_only) or (rr_ratio >= 2.0)

                    if (
                        auto_on
                        and tp_condition_ok
                        and analysis["direction"] in ("BUY", "SELL")
                        and analysis["score"] >= MIN_CONFLUENCE_SCORE
                        and analysis["ema_aligned"]
                        and analysis["anti_fakeout_ok"]
                    ):
                        cd = SYSTEM_STATE["cooldowns"].get(m["symbol"], 0)
                        if time.time() > cd:
                            execute_signal_on_bingx(analysis, is_auto=True)

                time.sleep(0.18)

            results.sort(key=lambda x: x["score"], reverse=True)
            signals.sort(key=lambda x: x["score"], reverse=True)

            with STATE_LOCK:
                SYSTEM_STATE["scan_results"] = results
                SYSTEM_STATE["signals_feed"] = signals[:12]
                SYSTEM_STATE["last_scan_time"] = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")

        except Exception as e:
            add_log("ERROR", "HODLIE-04 ORACLE-RL", f"Errore ciclo: {str(e)}")

        time.sleep(6)


threading.Thread(target=scanner_worker, daemon=True).start()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/state")
def api_state():
    selected_symbol = request.args.get("symbol", "BTC-USDT")
    with STATE_LOCK:
        tf = SYSTEM_STATE["timeframe"]
        auto_on = SYSTEM_STATE["auto_trade"]
        tp_only = SYSTEM_STATE["tp_only"]
        anti_stall_on = SYSTEM_STATE["anti_stall"]
        scan_results = list(SYSTEM_STATE["scan_results"])
        signals_feed = list(SYSTEM_STATE["signals_feed"])
        last_scan = SYSTEM_STATE["last_scan_time"]
        logs = list(SYSTEM_STATE["trade_logs"])
        mem_copy = json.loads(json.dumps(SYSTEM_STATE["memory"]))

    chart_data = analyze_market_math(selected_symbol, "ACTIVE", selected_symbol, interval=tf)

    account_info = {
        "connected": bingx.is_configured(),
        "env": "DEMO VST" if "vst" in BINGX_BASE_URL.lower() else "LIVE USDT-M",
        "equity": 0.0,
        "available": 0.0,
        "unrealized_pnl": 0.0,
        "positions": [],
        "error": None
    }

    if bingx.is_configured():
        bal = bingx.get_balance()
        if bal.get("code") == 0:
            b_data = bal.get("data", {}).get("balance", {})
            account_info["equity"] = float(b_data.get("equity", 0.0))
            account_info["available"] = float(b_data.get("availableMargin", 0.0))
            account_info["unrealized_pnl"] = float(b_data.get("unrealizedProfit", 0.0))
        else:
            account_info["error"] = bal.get("msg")

        pos = bingx.get_positions()
        if pos.get("code") == 0 and pos.get("data"):
            account_info["positions"] = evaluate_positions_and_anti_stall(pos["data"])

    return jsonify({
        "auto_trade": auto_on,
        "tp_only": tp_only,
        "anti_stall": anti_stall_on,
        "anti_stall_pullback_pct": ANTI_STALL_PULLBACK_PCT,
        "anti_stall_max_sec": ANTI_STALL_MAX_SECONDS,
        "timeframe": tf,
        "min_score": MIN_CONFLUENCE_SCORE,
        "last_scan": last_scan,
        "scanner": scan_results,
        "signals": signals_feed,
        "selected": chart_data,
        "account": account_info,
        "memory": mem_copy,
        "logs": logs
    })


@app.route("/api/set-robot-image", methods=["POST"])
def api_set_robot_image():
    data = request.get_json(silent=True) or {}
    robot_id = (data.get("robot_id") or "").strip().upper()
    img_url = (data.get("image_url") or "").strip()

    if robot_id not in ("HODLIE-01", "HODLIE-02", "HODLIE-03", "HODLIE-04") or not img_url:
        return jsonify({"ok": False, "error": "Robot ID o URL immagine non valido."})

    with STATE_LOCK:
        SYSTEM_STATE["memory"].setdefault("robot_images", {})[robot_id] = img_url
        save_memory(SYSTEM_STATE["memory"])

    add_log("SYSTEM", robot_id, "Immagine avatar aggiornata e salvata nella memoria.")
    return jsonify({"ok": True})


@app.route("/api/toggle-auto", methods=["POST"])
def api_toggle_auto():
    data = request.get_json(silent=True) or {}
    new_state = bool(data.get("enabled", False))
    with STATE_LOCK:
        SYSTEM_STATE["auto_trade"] = new_state
    add_log("SYSTEM", "HODLIE SQUAD", f"Auto-Trading {'ATTIVATO' if new_state else 'DISATTIVATO'}.")
    return jsonify({"ok": True, "auto_trade": new_state})


@app.route("/api/toggle-tp-only", methods=["POST"])
def api_toggle_tp_only():
    data = request.get_json(silent=True) or {}
    new_state = bool(data.get("tp_only", True))
    with STATE_LOCK:
        SYSTEM_STATE["tp_only"] = new_state
    add_log("SYSTEM", "HODLIE-03 SNIPER-TP", f"Modalita' TP-Only {'ATTIVA' if new_state else 'DISATTIVA'}.")
    return jsonify({"ok": True, "tp_only": new_state})


@app.route("/api/toggle-anti-stall", methods=["POST"])
def api_toggle_anti_stall():
    data = request.get_json(silent=True) or {}
    new_state = bool(data.get("anti_stall", True))
    with STATE_LOCK:
        SYSTEM_STATE["anti_stall"] = new_state
    add_log("SYSTEM", "HODLIE-03 SNIPER-TP", f"TP Anti-Stallo {'ATTIVO' if new_state else 'DISATTIVO'}.")
    return jsonify({"ok": True, "anti_stall": new_state})


@app.route("/api/set-timeframe", methods=["POST"])
def api_set_timeframe():
    data = request.get_json(silent=True) or {}
    tf = data.get("timeframe", "15m")
    if tf in ("1m", "5m", "15m", "1h", "4h", "1d"):
        with STATE_LOCK:
            SYSTEM_STATE["timeframe"] = tf
        add_log("SYSTEM", "HODLIE-02 VECTOR", f"Timeframe aggiornato a {tf.upper()}")
    return jsonify({"ok": True, "timeframe": tf})


@app.route("/api/manual-order", methods=["POST"])
def api_manual_order():
    data = request.get_json(silent=True) or {}
    symbol = data.get("symbol", "BTC-USDT")
    forced_dir = data.get("direction")

    with STATE_LOCK:
        tf = SYSTEM_STATE["timeframe"]
        tp_mult = SYSTEM_STATE["memory"].get("tp_multiplier", 2.4)
        sl_buf = SYSTEM_STATE["memory"].get("sl_buffer", 1.65)

    analysis = analyze_market_math(symbol, "MANUAL", symbol, interval=tf)
    if not analysis:
        return jsonify({"ok": False, "error": f"Dati non disponibili per {symbol}."})

    if forced_dir in ("BUY", "SELL") and forced_dir != analysis["direction"]:
        price = analysis["price"]
        sl_dist = max(analysis["atr"] * sl_buf, price * 0.0025)
        tp_dist = sl_dist * tp_mult
        analysis["direction"] = forced_dir
        if forced_dir == "BUY":
            analysis["sl"] = round(price - sl_dist, 6)
            analysis["tp"] = round(price + tp_dist, 6)
        else:
            analysis["sl"] = round(price + sl_dist, 6)
            analysis["tp"] = round(price - tp_dist, 6)

    res = execute_signal_on_bingx(analysis, is_auto=False)
    return jsonify(res)


@app.route("/api/close-all", methods=["POST"])
def api_close_all():
    res = bingx.close_all_positions()
    if res.get("code") == 0:
        add_log("EXEC", "HODLIE-03 SNIPER-TP", "Chiusura totale posizioni eseguita.")
        return jsonify({"ok": True})
    return jsonify({"ok": False, "error": res.get("msg", "Errore chiusura")})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
