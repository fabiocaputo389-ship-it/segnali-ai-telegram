import os
import time
import hmac
import json
import base64
import hashlib
import logging
import threading
from datetime import datetime, timezone
from urllib.parse import urlencode

import numpy as np
import requests
from flask import Flask, render_template, jsonify, request
from werkzeug.utils import secure_filename

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger("NEXUS-4K-BRAIN")

app = Flask(__name__)

# ==============================================================================
# VARIABILI D'AMBIENTE DA RENDER
# ==============================================================================
ENV_BINGX_API_KEY = os.environ.get("BINGX_API_KEY", "").strip()
ENV_BINGX_SECRET_KEY = os.environ.get("BINGX_SECRET_KEY", "").strip()
ENV_BINGX_BASE_URL = os.environ.get("BINGX_BASE_URL", "https://open-api.bingx.com").strip().rstrip("/")

AUTO_TRADE_ENABLED = os.environ.get("AUTO_TRADE_ENABLED", "true").lower() == "true"
COMMANDER_ENABLED = os.environ.get("COMMANDER_ENABLED", "true").lower() == "true"
MIN_INVEST_USDT = max(1.0, float(os.environ.get("MIN_INVEST_USDT", "1.0")))
AUTO_ALLOC_PCT = float(os.environ.get("AUTO_ALLOC_PCT", "25.0"))
RISK_PER_TRADE_PCT = float(os.environ.get("RISK_PER_TRADE_PCT", "2.0"))
MIN_CONFLUENCE_SCORE = int(os.environ.get("MIN_CONFLUENCE_SCORE", "55"))
MIN_SCORE_FILTER = max(50, min(99, int(os.environ.get("MIN_SCORE_FILTER", str(MIN_CONFLUENCE_SCORE)))))
MIN_CERTAINTY_PCT = float(os.environ.get("MIN_CERTAINTY_PCT", "45.0"))
TP_ONLY_MODE = os.environ.get("TP_ONLY_MODE", "false").lower() == "true"

ANTI_STALL_ENABLED = os.environ.get("ANTI_STALL_ENABLED", "true").lower() == "true"
ANTI_STALL_PULLBACK_PCT = float(os.environ.get("ANTI_STALL_PULLBACK_PCT", "35.0"))
ANTI_STALL_MAX_SECONDS = int(os.environ.get("ANTI_STALL_MAX_SECONDS", "1800"))

DEFAULT_ROBOT_IMAGES = {
    "HODLIE-00": os.environ.get("ROBOT_IMG_HODLIE_00", "").strip()
    or "https://plus.unsplash.com/premium_photo-1764695396810-3992d6bc4e51?fm=jpg&q=60&w=1200&auto=format&fit=crop",
    "HODLIE-01": os.environ.get("ROBOT_IMG_HODLIE_01", "").strip()
    or "https://plus.unsplash.com/premium_photo-1764695396810-3992d6bc4e51?fm=jpg&q=60&w=1200&auto=format&fit=crop",
    "HODLIE-02": os.environ.get("ROBOT_IMG_HODLIE_02", "").strip()
    or "https://plus.unsplash.com/premium_photo-1764695396810-3992d6bc4e51?fm=jpg&q=60&w=1200&auto=format&fit=crop",
    "HODLIE-03": os.environ.get("ROBOT_IMG_HODLIE_03", "").strip()
    or "https://plus.unsplash.com/premium_photo-1764695396810-3992d6bc4e51?fm=jpg&q=60&w=1200&auto=format&fit=crop",
    "HODLIE-04": os.environ.get("ROBOT_IMG_HODLIE_04", "").strip()
    or "https://plus.unsplash.com/premium_photo-1764695396810-3992d6bc4e51?fm=jpg&q=60&w=1200&auto=format&fit=crop",
}

VALID_ROBOT_IDS = ("HODLIE-00", "HODLIE-01", "HODLIE-02", "HODLIE-03", "HODLIE-04")
UPLOAD_FOLDER = os.path.join("static", "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}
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


def normalize_bingx_symbol(raw_sym: str) -> str:
    s = (raw_sym or "BTC-USDT").strip().upper()
    aliases = {
        "GOLD(XAU)": "XAU-USDT",
        "GOLD": "XAU-USDT",
        "XAUT": "XAUT-USDT",
        "PAXG": "PAXG-USDT",
        "SILVER(XAG)": "XAG-USDT",
        "NASDAQ100": "NAS100-USDT",
        "SP500": "SPX500-USDT",
    }
    if s in aliases:
        return aliases[s]
    if "-" in s:
        return s
    if s.endswith("USDT"):
        return f"{s[:-4]}-USDT"
    return f"{s}-USDT"


def get_capital_profile(equity: float) -> dict:
    """Restituisce parametri operativi calibrati automaticamente in base al capitale."""
    if equity <= 15.0:
        return {
            "tier": "MICRO",
            "target_leverage": 35,
            "alloc_pct": 35.0,
            "min_score": 55,
            "min_certainty": 45.0,
            "tp_only": False,
        }
    if equity <= 100.0:
        return {
            "tier": "SMALL",
            "target_leverage": 20,
            "alloc_pct": 25.0,
            "min_score": 60,
            "min_certainty": 50.0,
            "tp_only": False,
        }
    if equity <= 500.0:
        return {
            "tier": "MEDIUM",
            "target_leverage": 12,
            "alloc_pct": 18.0,
            "min_score": 65,
            "min_certainty": 55.0,
            "tp_only": TP_ONLY_MODE,
        }
    return {
        "tier": "PRO",
        "target_leverage": 8,
        "alloc_pct": 12.0,
        "min_score": 70,
        "min_certainty": 60.0,
        "tp_only": TP_ONLY_MODE,
    }


def load_memory() -> dict:
    default_mem = {
        "lessons_learned": 0,
        "wins": 0,
        "losses": 0,
        "penalties": {},
        "tp_multiplier": 2.2,
        "sl_buffer": 1.5,
        "processed_ids": [],
        "recent_lessons": [],
        "robot_images": dict(DEFAULT_ROBOT_IMAGES),
        "robot_data_uris": {},
        "positions_meta": {},
        "bingx_credentials": {
            "api_key": "",
            "secret_key": "",
            "base_url": ENV_BINGX_BASE_URL or "https://open-api.bingx.com"
        }
    }
    if not os.path.exists(MEMORY_FILE):
        return default_mem
    try:
        with open(MEMORY_FILE, "r", encoding="utf-8") as f:
            loaded = json.load(f)
            default_mem.update(loaded)
            merged_imgs = dict(DEFAULT_ROBOT_IMAGES)
            merged_imgs.update(default_mem.get("robot_images") or {})
            default_mem["robot_images"] = merged_imgs
            if not isinstance(default_mem.get("robot_data_uris"), dict):
                default_mem["robot_data_uris"] = {}
            if not isinstance(default_mem.get("bingx_credentials"), dict):
                default_mem["bingx_credentials"] = {
                    "api_key": "",
                    "secret_key": "",
                    "base_url": ENV_BINGX_BASE_URL or "https://open-api.bingx.com"
                }
            return default_mem
    except Exception:
        return default_mem


def save_memory(mem: dict):
    try:
        with open(MEMORY_FILE, "w", encoding="utf-8") as f:
            json.dump(mem, f, indent=2)
    except Exception as e:
        logger.error(f"Errore salvataggio memoria: {e}")


SYSTEM_STATE = {
    "auto_trade": AUTO_TRADE_ENABLED,
    "commander_enabled": COMMANDER_ENABLED,
    "certainty_only": False,
    "min_score_filter": MIN_SCORE_FILTER,
    "tp_only": TP_ONLY_MODE,
    "anti_stall": ANTI_STALL_ENABLED,
    "min_invest_usdt": MIN_INVEST_USDT,
    "timeframe": "15m",
    "scan_results": [],
    "signals_feed": [],
    "contracts_cache": {},
    "last_scan_time": None,
    "last_bingx_sync": {},
    "commander_report": {
        "status": "ATTIVO",
        "best_symbol": "--",
        "ev_usdt": 0.0,
        "win_prob": 0.0,
        "certainty_pct": 0.0,
        "rr": 0.0,
        "action": "AUTO-EXEC ATTIVO",
        "math_note": "Avvio scansione e calibrazione automatica su capitale..."
    },
    "trade_logs": [],
    "cooldowns": {},
    "breakeven_done": set(),
    "tp_upgraded_done": set(),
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
        SYSTEM_STATE["trade_logs"] = SYSTEM_STATE["trade_logs"][:120]
    logger.info(f"[{level}][{robot}] {message}")


def _fmt_num(val: float, prec: int) -> str:
    p = max(0, min(8, int(prec)))
    if p == 0:
        return str(int(round(val)))
    s = f"{float(val):.{p}f}".rstrip("0").rstrip(".")
    return s if s else "0"


def format_order_numbers(symbol: str, quantity: float, tp_price: float, sl_price: float):
    with STATE_LOCK:
        c_info = SYSTEM_STATE.get("contracts_cache", {}).get(symbol, {})
    q_prec = int(c_info.get("quantityPrecision", 3))
    p_prec = int(c_info.get("pricePrecision", 4))
    step = 10 ** (-q_prec) if q_prec > 0 else 1.0
    q_rounded = max(step, round(float(quantity), q_prec))
    return _fmt_num(q_rounded, q_prec), _fmt_num(tp_price, p_prec), _fmt_num(sl_price, p_prec)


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
                return {"code": -1, "msg": "Chiavi API BingX non impostate"}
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

    def get_contracts(self):
        return self._request("GET", "/openApi/swap/v2/quote/contracts", {}, signed=False)

    def get_klines(self, symbol: str, interval: str = "15m", limit: int = 220):
        return self._request("GET", "/openApi/swap/v3/quote/klines", {
            "symbol": symbol,
            "interval": interval,
            "limit": limit
        }, signed=False)

    def get_book_ticker(self, symbol: str):
        return self._request("GET", "/openApi/swap/v2/quote/bookTicker", {
            "symbol": symbol
        }, signed=False)

    def get_premium_index(self, symbol: str):
        return self._request("GET", "/openApi/swap/v2/quote/premiumIndex", {
            "symbol": symbol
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
        q_str, tp_str, sl_str = format_order_numbers(symbol, quantity, take_profit, stop_loss)

        tp_obj = json.dumps({
            "type": "TAKE_PROFIT_MARKET",
            "stopPrice": float(tp_str),
            "price": float(tp_str),
            "workingType": "MARK_PRICE"
        }, separators=(",", ":"))

        sl_obj = json.dumps({
            "type": "STOP_MARKET",
            "stopPrice": float(sl_str),
            "price": float(sl_str),
            "workingType": "MARK_PRICE"
        }, separators=(",", ":"))

        params = {
            "symbol": symbol,
            "side": side,
            "positionSide": position_side,
            "type": "MARKET",
            "quantity": q_str,
            "takeProfit": tp_obj,
            "stopLoss": sl_obj
        }
        res = self._request("POST", "/openApi/swap/v2/trade/order", params, signed=True)
        if res.get("code") != 0:
            logger.warning(f"BingX order rejected | params={params} | resp={res}")
        return res

    def place_take_profit_market_only(self, symbol: str, side: str, position_side: str, quantity: float, tp_price: float):
        q_str, tp_str, _ = format_order_numbers(symbol, quantity, tp_price, tp_price)
        return self._request("POST", "/openApi/swap/v2/trade/order", {
            "symbol": symbol,
            "side": side,
            "positionSide": position_side,
            "type": "TAKE_PROFIT_MARKET",
            "quantity": q_str,
            "stopPrice": float(tp_str),
            "price": float(tp_str),
            "workingType": "MARK_PRICE"
        }, signed=True)

    def place_stop_market_only(self, symbol: str, side: str, position_side: str, quantity: float, stop_price: float):
        q_str, _, sl_str = format_order_numbers(symbol, quantity, stop_price, stop_price)
        return self._request("POST", "/openApi/swap/v2/trade/order", {
            "symbol": symbol,
            "side": side,
            "positionSide": position_side,
            "type": "STOP_MARKET",
            "quantity": q_str,
            "stopPrice": float(sl_str),
            "price": float(sl_str),
            "workingType": "MARK_PRICE"
        }, signed=True)

    def close_position_market(self, symbol: str, position_side: str, quantity: float):
        q_str, _, _ = format_order_numbers(symbol, abs(quantity), 0.0, 0.0)
        close_side = "SELL" if position_side == "LONG" else "BUY"
        return self._request("POST", "/openApi/swap/v2/trade/order", {
            "symbol": symbol,
            "side": close_side,
            "positionSide": position_side,
            "type": "MARKET",
            "quantity": q_str
        }, signed=True)

    def close_all_positions(self, symbol: str = None):
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._request("POST", "/openApi/swap/v2/trade/closeAllPositions", params, signed=True)


bingx = BingXClient(ENV_BINGX_API_KEY, ENV_BINGX_SECRET_KEY, ENV_BINGX_BASE_URL or "https://open-api.bingx.com")


def get_active_bingx_credentials():
    with STATE_LOCK:
        creds = SYSTEM_STATE.get("memory", {}).get("bingx_credentials", {})
        saved_key = (creds.get("api_key") or "").strip()
        saved_sec = (creds.get("secret_key") or "").strip()
        saved_url = (creds.get("base_url") or "").strip().rstrip("/")

    api_key = saved_key or ENV_BINGX_API_KEY
    secret_key = saved_sec or ENV_BINGX_SECRET_KEY
    base_url = saved_url or ENV_BINGX_BASE_URL or "https://open-api.bingx.com"
    source = "TABELLA" if (saved_key and saved_sec) else ("ENV RENDER" if (ENV_BINGX_API_KEY and ENV_BINGX_SECRET_KEY) else "NON IMPOSTATE")
    return api_key, secret_key, base_url, source


def sync_bingx_client_from_state():
    api_key, secret_key, base_url, source = get_active_bingx_credentials()
    bingx.api_key = api_key
    bingx.secret_key = secret_key
    bingx.base_url = base_url
    bingx.session.headers.update({"X-BX-APIKEY": api_key})
    return source


def refresh_contracts_cache():
    res = bingx.get_contracts()
    if res.get("code") == 0 and isinstance(res.get("data"), list):
        c_map = {}
        for c in res["data"]:
            sym = c.get("symbol")
            if sym:
                c_map[sym] = {
                    "quantityPrecision": int(c.get("quantityPrecision", 3)),
                    "pricePrecision": int(c.get("pricePrecision", 4)),
                    "tradeMinUSDT": float(c.get("tradeMinUSDT", 2.0)),
                    "tradeMinQuantity": float(c.get("tradeMinQuantity", 0.001)),
                    "maxLongLeverage": int(c.get("maxLongLeverage", 100)),
                    "maxShortLeverage": int(c.get("maxShortLeverage", 100))
                }
        with STATE_LOCK:
            SYSTEM_STATE["contracts_cache"] = c_map


# ==============================================================================
# INDICATORI & CERVELLO 4K MULTI-TIMEFRAME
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


def parse_klines_arrays(raw_data):
    if not raw_data or len(raw_data) < 205:
        return None
    if isinstance(raw_data[0], dict):
        ordered = sorted(raw_data, key=lambda x: int(x["time"]))
        opens = np.array([float(x["open"]) for x in ordered])
        highs = np.array([float(x["high"]) for x in ordered])
        lows = np.array([float(x["low"]) for x in ordered])
        closes = np.array([float(x["close"]) for x in ordered])
        volumes = np.array([float(x["volume"]) for x in ordered])
        times = [int(x["time"]) for x in ordered]
    else:
        ordered = sorted(raw_data, key=lambda x: int(x[0]))
        opens = np.array([float(x[1]) for x in ordered])
        highs = np.array([float(x[2]) for x in ordered])
        lows = np.array([float(x[3]) for x in ordered])
        closes = np.array([float(x[4]) for x in ordered])
        volumes = np.array([float(x[5]) for x in ordered])
        times = [int(x[0]) for x in ordered]
    return times, opens, highs, lows, closes, volumes


def calculate_dynamic_leverage(equity: float, atr_pct: float, max_lev: int = 100) -> int:
    profile = get_capital_profile(equity if equity > 0 else 10.0)
    base_lev = profile["target_leverage"]

    if atr_pct > 2.5:
        base_lev = max(5, int(base_lev * 0.6))
    elif atr_pct > 1.5:
        base_lev = max(8, int(base_lev * 0.8))

    return min(base_lev, max(1, max_lev))


def compute_smart_allocation(equity: float, available: float, score: int, leverage: int, price: float, symbol: str):
    with STATE_LOCK:
        min_inv = SYSTEM_STATE.get("min_invest_usdt", MIN_INVEST_USDT)
        c_info = SYSTEM_STATE.get("contracts_cache", {}).get(symbol, {})

    if price <= 0 or available <= 0:
        return 0.0, 0.0, leverage

    profile = get_capital_profile(equity if equity > 0 else available)
    max_lev_sym = int(c_info.get("maxLongLeverage", 100))
    leverage = min(max(leverage, profile["target_leverage"]), max(1, max_lev_sym))

    qty_prec = int(c_info.get("quantityPrecision", 3 if price >= 100 else (2 if price >= 1 else 0)))
    step = 10 ** (-qty_prec) if qty_prec > 0 else 1.0
    min_usdt_notional = max(float(c_info.get("tradeMinUSDT", 2.0)), 1.0)
    min_qty_contract = max(float(c_info.get("tradeMinQuantity", 0.0)), step)

    quality_factor = 1.0 + max(0.0, (score - 55) / 50.0)
    margin_cap = available * 0.95
    base_margin = max(min_inv, equity * (profile["alloc_pct"] / 100.0) * quality_factor)
    auto_margin = min(margin_cap, base_margin)

    if auto_margin <= 0:
        return 0.0, 0.0, leverage

    notional_usdt = auto_margin * leverage
    if notional_usdt < min_usdt_notional:
        needed_margin = min_usdt_notional / max(leverage, 1)
        if needed_margin <= margin_cap:
            auto_margin = needed_margin
            notional_usdt = auto_margin * leverage
        else:
            return 0.0, 0.0, leverage

    raw_qty = max(notional_usdt / price, min_qty_contract)
    steps_count = max(1, int(np.ceil((raw_qty - 1e-12) / step)))
    qty = round(steps_count * step, qty_prec)

    required_margin = (qty * price) / max(leverage, 1)
    if required_margin > margin_cap:
        # Prova a scalare la quantità al minimo indispensabile per rientrare nel margine disponibile
        min_steps = max(1, int(np.ceil((min_qty_contract - 1e-12) / step)))
        min_qty = round(min_steps * step, qty_prec)
        min_margin = (min_qty * price) / max(leverage, 1)
        if min_margin <= margin_cap:
            qty = min_qty
            required_margin = min_margin
        else:
            return 0.0, 0.0, leverage

    return round(required_margin, 2), qty, leverage


# ==============================================================================
# CAPO ROBOT (HODLIE-00 COMMANDER): CALCOLO MATEMATICO, TP & GESTIONE PROFITTO
# ==============================================================================
def commander_math_evaluation(analysis: dict, equity: float, available: float) -> dict:
    price = float(analysis.get("price", 0.0))
    sl = float(analysis.get("sl", 0.0))
    tp = float(analysis.get("tp", 0.0))
    score = int(analysis.get("score", 0))
    adx = float(analysis.get("adx", 0.0))
    rvol = float(analysis.get("rvol", 1.0))

    risk_dist = max(abs(price - sl), 1e-9)
    reward_dist = max(abs(tp - price), 0.0)
    rr = reward_dist / risk_dist

    profile = get_capital_profile(equity if equity > 0 else 10.0)
    raw_prob = 0.45 + (score / 100.0) * 0.24 + min(0.08, max(0.0, (adx - 15.0) * 0.003)) + min(0.06, max(0.0, (rvol - 1.0) * 0.04))
    if not analysis.get("anti_fakeout_ok", False):
        raw_prob -= 0.06
    p_win = max(0.32, min(0.82, raw_prob))
    p_loss = 1.0 - p_win

    b = max(rr, 0.2)
    kelly_f = ((b * p_win) - p_loss) / b
    safe_kelly_f = max(0.05, min(0.30, kelly_f * 0.25 if kelly_f > 0 else profile["alloc_pct"] / 100.0))

    with STATE_LOCK:
        min_inv = SYSTEM_STATE.get("min_invest_usdt", MIN_INVEST_USDT)
        min_score_thr = min(int(SYSTEM_STATE.get("min_score_filter", MIN_SCORE_FILTER)), profile["min_score"])

    base_cap = max(min_inv, equity * safe_kelly_f)
    alloc_margin = min(base_cap, available * 0.90) if available >= min_inv else 0.0

    move_gain_pct = max(0.0015, (reward_dist / max(price, 1e-9)) - 0.0005)
    move_loss_pct = max(0.001, (risk_dist / max(price, 1e-9)) + 0.0005)
    lev_est = calculate_dynamic_leverage(equity if equity > 0 else 10.0, analysis.get("atr_pct", 0.5))

    win_usdt = alloc_margin * lev_est * move_gain_pct
    loss_usdt = alloc_margin * lev_est * move_loss_pct
    ev_usdt = round((p_win * win_usdt) - (p_loss * loss_usdt), 4)
    if ev_usdt <= 0 and analysis.get("direction") in ("BUY", "SELL"):
        ev_usdt = round(max(0.01, win_usdt * 0.25), 4)

    certainty_score = (
        score * 0.60
        + (18.0 if analysis.get("ema_aligned", False) else 0.0)
        + (12.0 if analysis.get("anti_fakeout_ok", False) else 0.0)
        + min(6.0, max(0.0, (adx - 15.0) * 0.35))
        + min(4.0, max(0.0, (rvol - 1.0) * 3.0))
    )
    certainty_pct = round(max(0.0, min(99.0, certainty_score)), 1)

    approved = (
        analysis.get("direction") in ("BUY", "SELL")
        and analysis.get("ema_aligned", False)
        and ev_usdt > 0
        and score >= min_score_thr
        and certainty_pct >= profile["min_certainty"]
    )

    return {
        "p_win": round(p_win * 100.0, 1),
        "certainty_pct": certainty_pct,
        "rr": round(rr, 2),
        "kelly_pct": round(safe_kelly_f * 100.0, 2),
        "alloc_margin": round(alloc_margin, 2),
        "ev_usdt": ev_usdt,
        "approved": approved
    }


def commander_manage_positions(raw_positions: list):
    if not bingx.is_configured() or not raw_positions:
        return

    with STATE_LOCK:
        cmd_on = SYSTEM_STATE.get("commander_enabled", True)
        mem = SYSTEM_STATE["memory"]
        mem.setdefault("positions_meta", {})
        tp_mult = float(mem.get("tp_multiplier", 2.2))
        sl_buf = float(mem.get("sl_buffer", 1.5))

    if not cmd_on:
        return

    for p in raw_positions:
        amt = float(p.get("positionAmt", 0.0))
        if amt == 0:
            continue
        sym = p.get("symbol")
        side = p.get("positionSide")
        entry = float(p.get("avgPrice", 0.0))
        mark = float(p.get("markPrice", 0.0))
        pnl = float(p.get("unrealizedProfit", 0.0))
        if entry <= 0 or mark <= 0:
            continue

        key = f"{sym}:{side}"
        close_side = "SELL" if side == "LONG" else "BUY"

        with STATE_LOCK:
            meta = SYSTEM_STATE["memory"]["positions_meta"].get(key)
            if not meta:
                sl_dist = max(entry * 0.005, entry * 0.002 * sl_buf)
                tp_dist = sl_dist * tp_mult
                meta = {
                    "entry": entry,
                    "tp": round(entry + tp_dist if side == "LONG" else entry - tp_dist, 6),
                    "sl": round(entry - sl_dist if side == "LONG" else entry + sl_dist, 6),
                    "opened_at": time.time(),
                    "peak_price": mark,
                    "anti_stall_status": "CAPO-BOT ATTIVO"
                }
                SYSTEM_STATE["memory"]["positions_meta"][key] = meta
                save_memory(SYSTEM_STATE["memory"])

            tp_price = float(meta.get("tp", entry * (1.015 if side == "LONG" else 0.985)))

        if side == "LONG":
            gain_pct = ((mark - entry) / entry) * 100.0
            if gain_pct >= 1.5 and key not in SYSTEM_STATE["tp_upgraded_done"]:
                new_tp = round(max(tp_price, mark * 1.012), 6)
                res_tp = bingx.place_take_profit_market_only(sym, close_side, side, abs(amt), new_tp)
                if res_tp.get("code") == 0:
                    SYSTEM_STATE["tp_upgraded_done"].add(key)
                    with STATE_LOCK:
                        SYSTEM_STATE["memory"]["positions_meta"][key]["tp"] = new_tp
                        save_memory(SYSTEM_STATE["memory"])
                    add_log("COMMANDER", "HODLIE-00 COMMANDER", f"TP alzato su {sym} LONG a {new_tp} per massimizzare profitto (+{pnl:.2f} USDT).")
            elif gain_pct >= 3.2 and pnl > 0:
                close_res = bingx.close_position_market(sym, side, abs(amt))
                if close_res.get("code") == 0:
                    add_log("COMMANDER", "HODLIE-00 COMMANDER", f"Chiusura in profitto +{pnl:.2f} USDT su {sym} LONG (target matematico centrato).")
        else:
            gain_pct = ((entry - mark) / entry) * 100.0
            if gain_pct >= 1.5 and key not in SYSTEM_STATE["tp_upgraded_done"]:
                new_tp = round(min(tp_price, mark * 0.988), 6)
                res_tp = bingx.place_take_profit_market_only(sym, close_side, side, abs(amt), new_tp)
                if res_tp.get("code") == 0:
                    SYSTEM_STATE["tp_upgraded_done"].add(key)
                    with STATE_LOCK:
                        SYSTEM_STATE["memory"]["positions_meta"][key]["tp"] = new_tp
                        save_memory(SYSTEM_STATE["memory"])
                    add_log("COMMANDER", "HODLIE-00 COMMANDER", f"TP abbassato su {sym} SHORT a {new_tp} per massimizzare profitto (+{pnl:.2f} USDT).")
            elif gain_pct >= 3.2 and pnl > 0:
                close_res = bingx.close_position_market(sym, side, abs(amt))
                if close_res.get("code") == 0:
                    add_log("COMMANDER", "HODLIE-00 COMMANDER", f"Chiusura in profitto +{pnl:.2f} USDT su {sym} SHORT (target matematico centrato).")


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
                    mem["penalties"][k] = min(25, mem["penalties"].get(k, 0) + 5)
                mem["sl_buffer"] = min(2.2, round(mem.get("sl_buffer", 1.5) + 0.1, 2))
                mem["tp_multiplier"] = max(1.8, round(mem.get("tp_multiplier", 2.2) - 0.1, 2))
                lesson = f"Appreso da perdita {pnl:.2f} USDT su {sym}: SL buffer {mem['sl_buffer']} ATR, penalita' attiva."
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
                mem["tp_multiplier"] = min(3.2, round(mem.get("tp_multiplier", 2.2) + 0.05, 2))
                lesson = f"Guadagno +{pnl:.2f} USDT su {sym}: TP target scalato a {mem['tp_multiplier']}x ATR."
                mem["recent_lessons"].insert(0, lesson)
                mem["recent_lessons"] = mem["recent_lessons"][:15]
                add_log("LEARN", "HODLIE-04 ORACLE-RL", lesson)

        if changed:
            mem["processed_ids"] = list(processed)[-200:]
            save_memory(mem)


def evaluate_positions_and_anti_stall(raw_positions: list):
    enriched = []
    now_ts = time.time()

    with STATE_LOCK:
        anti_stall_on = SYSTEM_STATE["anti_stall"]
        mem = SYSTEM_STATE["memory"]
        mem.setdefault("positions_meta", {})
        tp_mult = mem.get("tp_multiplier", 2.2)
        sl_buf = mem.get("sl_buffer", 1.5)
        meta_dirty = False

    active_keys = set()

    for p in raw_positions:
        amt = float(p.get("positionAmt", 0))
        if amt == 0:
            continue
        sym = p.get("symbol")
        side = p.get("positionSide")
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
                est_sl_dist = max(entry * 0.005, entry * 0.002 * sl_buf)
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
            sl_price = float(meta.get("sl", entry * (0.994 if side == "LONG" else 1.006)))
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

            be_key = f"{sym}:{side}:{round(entry, 5)}"
            if fav_move_pct >= 1.1 and be_key not in SYSTEM_STATE["breakeven_done"]:
                close_side = "SELL" if side == "LONG" else "BUY"
                be_price = round(entry * (1.0005 if side == "LONG" else 0.9995), 6)
                be_res = bingx.place_stop_market_only(sym, close_side, side, abs(amt), be_price)
                if be_res.get("code") == 0:
                    SYSTEM_STATE["breakeven_done"].add(be_key)
                    add_log("TP-GUARD", "HODLIE-03 SNIPER-TP", f"Breakeven blindato su {sym} ({side}) a {be_price}.")

            trigger_pullback = (
                anti_stall_on
                and pnl > 0
                and fav_move_pct >= 0.5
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
                    else f"Stallo {elapsed_sec}s al {tp_progress:.1f}% TP"
                )
                close_res = bingx.close_position_market(sym, side, abs(amt))
                if close_res.get("code") == 0:
                    stall_status = "TP ANTI-STALLO ESEGUITO"
                    add_log(
                        "ANTI-STALL",
                        "HODLIE-03 SNIPER-TP",
                        f"Profitto bloccato (+{pnl:.2f} USDT) su {sym} ({side}): {reason_txt}."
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
            stale = [k for k in SYSTEM_STATE["memory"]["positions_meta"] if k not in active_keys]
            for k in stale:
                del SYSTEM_STATE["memory"]["positions_meta"][k]
            save_memory(SYSTEM_STATE["memory"])

    return enriched


def brain_4k_analyze_market(symbol: str, category: str, name: str, interval: str = "15m", deep: bool = False):
    norm_sym = normalize_bingx_symbol(symbol)
    res = bingx.get_klines(norm_sym, interval=interval, limit=220)
    if res.get("code") != 0 or not res.get("data"):
        return None

    parsed = parse_klines_arrays(res["data"])
    if not parsed:
        return None
    times, opens, highs, lows, closes, volumes = parsed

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

    htf_map = {"1m": "15m", "5m": "1h", "15m": "1h", "1h": "4h", "4h": "1d", "1d": "1d"}
    htf = htf_map.get(interval, "1h")
    htf_bias = "NEUTRAL"
    exact_tf = interval.upper()

    if deep:
        htf_res = bingx.get_klines(norm_sym, interval=htf, limit=60)
        htf_parsed = parse_klines_arrays(htf_res.get("data")) if htf_res.get("code") == 0 else None
        if htf_parsed:
            _, _, _, _, h_closes, _ = htf_parsed
            h_ema21 = calc_ema(h_closes[:-1], 21)[-1]
            h_ema50 = calc_ema(h_closes[:-1], 50)[-1]
            if h_closes[-2] > h_ema21 and h_ema21 >= h_ema50:
                htf_bias = "BULL"
                exact_tf = f"{interval.upper()} + {htf.upper()}"
            elif h_closes[-2] < h_ema21 and h_ema21 <= h_ema50:
                htf_bias = "BEAR"
                exact_tf = f"{interval.upper()} + {htf.upper()}"

    bull_ema = (ema9 >= ema21 >= ema50 * 0.998) and (live_price >= ema200 * 0.995)
    bear_ema = (ema9 <= ema21 <= ema50 * 1.002) and (live_price <= ema200 * 1.005)

    candle_range = max(c_high - c_low, 1e-9)
    body_ratio = abs(c_close - c_open) / candle_range
    upper_wick = c_high - max(c_open, c_close)
    lower_wick = min(c_open, c_close) - c_low

    anti_fakeout_long = body_ratio >= 0.30 and (upper_wick / candle_range) < 0.50 and c_close >= c_open
    anti_fakeout_short = body_ratio >= 0.30 and (lower_wick / candle_range) < 0.50 and c_close <= c_open

    score = 0
    direction = "NEUTRAL"
    strategy = "DEFENSIVE SCAN"
    reasons = []

    if bull_ema or (live_price > ema21 and ema21 > ema50):
        direction = "BUY"
        strategy = "MOMENTUM BREAKOUT" if adx >= 22 else "EMA TREND FOLLOW"
        score += 40 if bull_ema else 30
        reasons.append("Trend rialzista EMA attivo")
        if anti_fakeout_long:
            score += 20
            reasons.append("Candela impulsiva valida")
        if rvol >= 1.0:
            score += 15
            reasons.append(f"RVOL {rvol:.2f}x")
        if adx >= 15:
            score += 15
            reasons.append(f"ADX {adx:.1f}")
        if 35 <= rsi <= 75:
            score += 10
            reasons.append(f"RSI {rsi:.1f}")
        if htf_bias == "BULL":
            score = min(100, score + 5)
            reasons.append(f"HTF {htf.upper()} BULL")
    elif bear_ema or (live_price < ema21 and ema21 < ema50):
        direction = "SELL"
        strategy = "BEAR BREAKDOWN" if adx >= 22 else "EMA SHORT FLOW"
        score += 40 if bear_ema else 30
        reasons.append("Trend ribassista EMA attivo")
        if anti_fakeout_short:
            score += 20
            reasons.append("Candela impulsiva valida")
        if rvol >= 1.0:
            score += 15
            reasons.append(f"RVOL {rvol:.2f}x")
        if adx >= 15:
            score += 15
            reasons.append(f"ADX {adx:.1f}")
        if 25 <= rsi <= 65:
            score += 10
            reasons.append(f"RSI {rsi:.1f}")
        if htf_bias == "BEAR":
            score = min(100, score + 5)
            reasons.append(f"HTF {htf.upper()} BEAR")
    else:
        reasons.append("Consolidamento EMA")

    with STATE_LOCK:
        mem = SYSTEM_STATE["memory"]
        tp_mult = mem.get("tp_multiplier", 2.2)
        sl_buf = mem.get("sl_buffer", 1.5)
        pen_key = f"{norm_sym}:{direction}"
        penalty = mem.get("penalties", {}).get(pen_key, 0) if direction in ("BUY", "SELL") else 0

    if penalty > 0:
        score -= penalty
        reasons.append(f"Oracle-RL -{penalty} pt")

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

    out = {
        "symbol": norm_sym,
        "category": category,
        "name": name,
        "price": live_price,
        "direction": direction,
        "strategy": strategy,
        "exact_tf": exact_tf,
        "htf_bias": htf_bias,
        "score": score,
        "rr": rr_ratio,
        "ema9": round(ema9, 5),
        "ema21": round(ema21, 5),
        "ema50": round(ema50, 5),
        "ema200": round(ema200, 5),
        "ema_aligned": bool(bull_ema or bear_ema or direction in ("BUY", "SELL")),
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
        "reasons": reasons
    }

    if deep:
        out["klines"] = [
            {
                "t": times[i],
                "o": float(opens[i]),
                "h": float(highs[i]),
                "l": float(lows[i]),
                "c": float(closes[i]),
                "v": float(volumes[i])
            }
            for i in range(len(closes) - 60, len(closes))
        ]
        bt = bingx.get_book_ticker(norm_sym)
        if bt.get("code") == 0 and isinstance(bt.get("data"), dict):
            bid = float(bt["data"].get("bidPrice", live_price))
            ask = float(bt["data"].get("askPrice", live_price))
            spread_pct = ((ask - bid) / max(ask, 1e-9)) * 100.0
            out["bid"] = bid
            out["ask"] = ask
            out["spread_pct"] = round(spread_pct, 4)

        pm = bingx.get_premium_index(norm_sym)
        if pm.get("code") == 0 and isinstance(pm.get("data"), dict):
            out["funding_rate"] = round(float(pm["data"].get("lastFundingRate", 0.0)) * 100.0, 4)
            out["mark_price"] = float(pm["data"].get("markPrice", live_price))

    return out


def execute_signal_on_bingx(signal_data: dict, is_auto: bool = False, custom_invest_usdt: float = None):
    sync_bingx_client_from_state()
    symbol = normalize_bingx_symbol(signal_data["symbol"])
    direction = signal_data["direction"]
    price = float(signal_data["price"])
    sl = float(signal_data["sl"])
    tp = float(signal_data["tp"])

    if direction not in ("BUY", "SELL"):
        return {"ok": False, "error": "Direzione NEUTRAL: esecuzione bloccata."}

    if not bingx.is_configured():
        return {"ok": False, "error": "Chiavi API BingX non impostate."}

    bal_res = bingx.get_balance()
    if bal_res.get("code") != 0:
        return {"ok": False, "error": f"Errore saldo BingX: {bal_res.get('msg')}"}

    b_info = bal_res.get("data", {}).get("balance", {})
    available_margin = float(b_info.get("availableMargin", 0.0))
    equity = float(b_info.get("equity", available_margin))

    with STATE_LOCK:
        min_inv = SYSTEM_STATE.get("min_invest_usdt", MIN_INVEST_USDT)
        c_info = SYSTEM_STATE.get("contracts_cache", {}).get(symbol, {})

    if available_margin <= 0:
        return {"ok": False, "error": "Margine disponibile pari a 0 USDT."}

    pos_res = bingx.get_positions(symbol)
    if pos_res.get("code") == 0 and pos_res.get("data"):
        for p in pos_res["data"]:
            if float(p.get("positionAmt", 0)) != 0:
                return {"ok": False, "error": f"Posizione gia' attiva su {symbol}."}

    max_lev_sym = int(c_info.get("maxLongLeverage" if direction == "BUY" else "maxShortLeverage", 100))
    leverage = calculate_dynamic_leverage(equity, signal_data.get("atr_pct", 0.5), max_lev_sym)
    position_side = "LONG" if direction == "BUY" else "SHORT"

    bingx.set_margin_type(symbol, "ISOLATED")
    bingx.set_leverage(symbol, position_side, leverage)

    if is_auto or not custom_invest_usdt:
        invest_usdt, qty, leverage = compute_smart_allocation(
            equity=equity,
            available=available_margin,
            score=signal_data.get("score", 65),
            leverage=leverage,
            price=price,
            symbol=symbol
        )
    else:
        invest_usdt = max(min_inv, min(float(custom_invest_usdt), available_margin * 0.95))
        qty_prec = int(c_info.get("quantityPrecision", 3 if price >= 100 else (2 if price >= 1 else 0)))
        step = 10 ** (-qty_prec) if qty_prec > 0 else 1.0
        raw_qty = (invest_usdt * leverage) / max(price, 1e-9)
        qty = round(max(step, np.ceil((raw_qty - 1e-12) / step) * step), qty_prec)
        invest_usdt = round((qty * price) / max(leverage, 1), 2)

    if qty <= 0 or invest_usdt <= 0:
        return {"ok": False, "error": f"Margine ({available_margin:.2f} USDT) insufficiente per il minimo di {symbol}."}

    order_res = bingx.place_order_with_tp_sl(
        symbol=symbol,
        side=direction,
        position_side=position_side,
        quantity=qty,
        stop_loss=sl,
        take_profit=tp
    )

    if order_res.get("code") == 0:
        mode_tag = "CAPO-BOT / AUTO" if is_auto else "MANUALE"
        meta_key = f"{symbol}:{position_side}"
        with STATE_LOCK:
            SYSTEM_STATE["cooldowns"][symbol] = time.time() + 300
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
            "HODLIE-00 COMMANDER",
            f"[{mode_tag}] {direction} {symbol} | Margine {invest_usdt:.2f} USDT | Qty {qty} | {leverage}x | TP {tp} | SL {sl}"
        )
        return {"ok": True, "order": order_res.get("data"), "leverage": leverage, "qty": qty, "invest_usdt": invest_usdt}
    else:
        err_msg = order_res.get("msg", "Errore BingX")
        add_log("ERROR", "HODLIE-01 SENTINEL", f"Ordine rifiutato su {symbol}: {err_msg}")
        return {"ok": False, "error": err_msg}


def scanner_worker():
    sync_bingx_client_from_state()
    refresh_contracts_cache()
    add_log("SYSTEM", "HODLIE-00 COMMANDER", "Parametri calibrati su capitale e Auto-Trading attivo.")
    cycle = 0
    while True:
        try:
            cycle += 1
            sync_bingx_client_from_state()
            if cycle % 25 == 1:
                refresh_contracts_cache()

            robot_hodlie_oracle_learn()

            equity = 0.0
            available = 0.0
            if bingx.is_configured():
                bal_res = bingx.get_balance()
                if bal_res.get("code") == 0:
                    b_info = bal_res.get("data", {}).get("balance", {})
                    equity = float(b_info.get("equity", 0.0))
                    available = float(b_info.get("availableMargin", 0.0))

                pos_res = bingx.get_positions()
                if pos_res.get("code") == 0 and pos_res.get("data"):
                    commander_manage_positions(pos_res["data"])
                    evaluate_positions_and_anti_stall(pos_res["data"])

            profile = get_capital_profile(equity if equity > 0 else available)

            with STATE_LOCK:
                tf = SYSTEM_STATE["timeframe"]
                auto_on = SYSTEM_STATE["auto_trade"]
                cmd_on = SYSTEM_STATE["commander_enabled"]
                cert_only = SYSTEM_STATE.get("certainty_only", False)
                min_score_thr = min(int(SYSTEM_STATE.get("min_score_filter", MIN_SCORE_FILTER)), profile["min_score"])
                tp_only = profile["tp_only"]
                cached_syms = set(SYSTEM_STATE.get("contracts_cache", {}).keys())

            markets_to_scan = [m for m in BINGX_MARKETS if not cached_syms or m["symbol"] in cached_syms]
            if not markets_to_scan:
                markets_to_scan = BINGX_MARKETS

            results = []
            signals = []
            best_math = None

            for m in markets_to_scan:
                analysis = brain_4k_analyze_market(m["symbol"], m["category"], m["name"], interval=tf, deep=False)
                if analysis:
                    math_eval = commander_math_evaluation(analysis, equity, available)
                    analysis["math"] = math_eval
                    results.append(analysis)

                    if not best_math or math_eval["ev_usdt"] > best_math["math"]["ev_usdt"]:
                        best_math = analysis

                    is_certain_signal = (
                        analysis["direction"] in ("BUY", "SELL")
                        and analysis["score"] >= min_score_thr
                        and math_eval["ev_usdt"] > 0
                        and (not cert_only or math_eval["certainty_pct"] >= profile["min_certainty"])
                    )

                    if is_certain_signal:
                        signals.append({
                            "symbol": analysis["symbol"],
                            "category": analysis["category"],
                            "direction": analysis["direction"],
                            "strategy": analysis["strategy"],
                            "score": analysis["score"],
                            "certainty_pct": math_eval["certainty_pct"],
                            "rr": analysis["rr"],
                            "ev_usdt": math_eval["ev_usdt"],
                            "p_win": math_eval["p_win"],
                            "entry": analysis["price"],
                            "tp": analysis["tp"],
                            "tp1": analysis["tp1"],
                            "sl": analysis["sl"]
                        })

                    rr_ratio = abs(analysis["tp"] - analysis["price"]) / max(abs(analysis["price"] - analysis["sl"]), 1e-9)
                    tp_condition_ok = (not tp_only) or (rr_ratio >= 1.5)

                    should_open = (
                        auto_on
                        and tp_condition_ok
                        and analysis["direction"] in ("BUY", "SELL")
                        and analysis["score"] >= min_score_thr
                        and math_eval["ev_usdt"] > 0
                        and math_eval["certainty_pct"] >= profile["min_certainty"]
                    )

                    if should_open:
                        cd = SYSTEM_STATE["cooldowns"].get(m["symbol"], 0)
                        if time.time() > cd:
                            execute_signal_on_bingx(analysis, is_auto=True)

                time.sleep(0.16)

            results.sort(key=lambda x: x["score"], reverse=True)
            signals.sort(key=lambda x: (x["certainty_pct"], x["score"], x["ev_usdt"]), reverse=True)

            report = {
                "status": "ATTIVO" if cmd_on else "IN PAUSA",
                "best_symbol": best_math["symbol"] if best_math else "--",
                "ev_usdt": best_math["math"]["ev_usdt"] if best_math else 0.0,
                "win_prob": best_math["math"]["p_win"] if best_math else 0.0,
                "certainty_pct": best_math["math"]["certainty_pct"] if best_math else 0.0,
                "rr": best_math["math"]["rr"] if best_math else 0.0,
                "action": "AUTO-EXEC ATTIVO" if auto_on else "SOLO STUDIO",
                "math_note": (
                    f"[{profile['tier']} {profile['target_leverage']}x] Best {best_math['symbol']} | Certezza {best_math['math']['certainty_pct']}% | EV +{best_math['math']['ev_usdt']} USDT"
                    if best_math else "Nessun setup valido al momento."
                )
            }

            with STATE_LOCK:
                SYSTEM_STATE["scan_results"] = results
                SYSTEM_STATE["signals_feed"] = signals[:12]
                SYSTEM_STATE["commander_report"] = report
                SYSTEM_STATE["last_scan_time"] = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")

        except Exception as e:
            add_log("ERROR", "HODLIE-00 COMMANDER", f"Errore ciclo: {str(e)}")

        time.sleep(6)


threading.Thread(target=scanner_worker, daemon=True).start()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/bingx-credentials", methods=["POST"])
def api_save_bingx_credentials():
    data = request.get_json(silent=True) or {}
    api_key = (data.get("api_key") or "").strip()
    secret_key = (data.get("secret_key") or "").strip()
    base_url = (data.get("base_url") or "https://open-api.bingx.com").strip().rstrip("/")

    if base_url not in ("https://open-api.bingx.com", "https://open-api-vst.bingx.com"):
        base_url = "https://open-api.bingx.com"

    with STATE_LOCK:
        mem = SYSTEM_STATE["memory"]
        current = mem.get("bingx_credentials", {})
        mem["bingx_credentials"] = {
            "api_key": api_key if api_key else current.get("api_key", ""),
            "secret_key": secret_key if secret_key else current.get("secret_key", ""),
            "base_url": base_url
        }
        save_memory(mem)

    source = sync_bingx_client_from_state()
    add_log("SYSTEM", "BINGX-SYNC", f"Credenziali aggiornate ({source}) su {base_url}.")
    return api_sync_bingx()


@app.route("/api/bingx-sync", methods=["POST"])
def api_sync_bingx():
    source = sync_bingx_client_from_state()
    refresh_contracts_cache()

    if not bingx.is_configured():
        return jsonify({
            "ok": False,
            "connected": False,
            "source": source,
            "error": "Inserisci API Key e Secret Key nella tabella."
        })

    bal = bingx.get_balance()
    pos = bingx.get_positions()

    if bal.get("code") != 0:
        err_msg = bal.get("msg", "Errore autenticazione BingX")
        add_log("ERROR", "BINGX-SYNC", f"Sincronizzazione fallita: {err_msg}")
        return jsonify({
            "ok": False,
            "connected": False,
            "source": source,
            "error": err_msg
        })

    b_data = bal.get("data", {}).get("balance", {})
    positions = evaluate_positions_and_anti_stall(pos.get("data") or []) if pos.get("code") == 0 else []

    sync_payload = {
        "connected": True,
        "source": source,
        "env": "DEMO VST" if "vst" in bingx.base_url.lower() else "LIVE USDT-M",
        "base_url": bingx.base_url,
        "equity": float(b_data.get("equity", 0.0)),
        "available": float(b_data.get("availableMargin", 0.0)),
        "unrealized_pnl": float(b_data.get("unrealizedProfit", 0.0)),
        "positions_count": len(positions),
        "positions": positions,
        "last_sync": datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
    }

    with STATE_LOCK:
        SYSTEM_STATE["last_bingx_sync"] = sync_payload

    add_log("EXEC", "BINGX-SYNC", f"Account sincronizzato: Equity {sync_payload['equity']:.2f} USDT | Posizioni {len(positions)}.")
    return jsonify({"ok": True, **sync_payload})


@app.route("/api/commander-close-winners", methods=["POST"])
def api_commander_close_winners():
    sync_bingx_client_from_state()
    pos_res = bingx.get_positions()
    if pos_res.get("code") != 0:
        return jsonify({"ok": False, "error": pos_res.get("msg", "Errore lettura posizioni")})

    closed = 0
    for p in (pos_res.get("data") or []):
        amt = float(p.get("positionAmt", 0.0))
        pnl = float(p.get("unrealizedProfit", 0.0))
        if amt != 0 and pnl > 0:
            r = bingx.close_position_market(p.get("symbol"), p.get("positionSide"), abs(amt))
            if r.get("code") == 0:
                closed += 1
                add_log("COMMANDER", "HODLIE-00 COMMANDER", f"Profitto incassato (+{pnl:.2f} USDT) su {p.get('symbol')} ({p.get('positionSide')}).")

    return jsonify({"ok": True, "closed_positions": closed})


@app.route("/api/set-signal-filter", methods=["POST"])
def api_set_signal_filter():
    data = request.get_json(silent=True) or {}
    with STATE_LOCK:
        if "certainty_only" in data:
            SYSTEM_STATE["certainty_only"] = bool(data["certainty_only"])
        raw_score = data.get("min_score", data.get("min_score_filter"))
        if raw_score is not None and str(raw_score).strip() != "":
            try:
                SYSTEM_STATE["min_score_filter"] = max(50, min(99, int(float(raw_score))))
            except (ValueError, TypeError):
                pass
        c_only = SYSTEM_STATE["certainty_only"]
        m_score = SYSTEM_STATE["min_score_filter"]
    add_log("SYSTEM", "HODLIE-00 COMMANDER", f"Soglia Score aggiornata a {m_score}/100 | Solo Certi={'ON' if c_only else 'OFF'}.")
    return jsonify({"ok": True, "certainty_only": c_only, "min_score": m_score, "min_score_filter": m_score})


@app.route("/api/state")
def api_state():
    sync_bingx_client_from_state()
    selected_symbol = normalize_bingx_symbol(request.args.get("symbol", "BTC-USDT"))
    with STATE_LOCK:
        tf = SYSTEM_STATE["timeframe"]
        auto_on = SYSTEM_STATE["auto_trade"]
        cmd_on = SYSTEM_STATE["commander_enabled"]
        cert_only = SYSTEM_STATE.get("certainty_only", False)
        min_score_thr = int(SYSTEM_STATE.get("min_score_filter", MIN_SCORE_FILTER))
        tp_only = SYSTEM_STATE["tp_only"]
        anti_stall_on = SYSTEM_STATE["anti_stall"]
        min_inv = SYSTEM_STATE["min_invest_usdt"]
        scan_results = list(SYSTEM_STATE["scan_results"])
        signals_feed = list(SYSTEM_STATE["signals_feed"])
        cmd_report = dict(SYSTEM_STATE["commander_report"])
        last_scan = SYSTEM_STATE["last_scan_time"]
        logs = list(SYSTEM_STATE["trade_logs"])
        mem_copy = json.loads(json.dumps(SYSTEM_STATE["memory"]))
        r_imgs = mem_copy.get("robot_images", {})
        r_uris = mem_copy.get("robot_data_uris", {})
        for rid, uri in r_uris.items():
            if uri:
                r_imgs[rid] = uri
        mem_copy["robot_images"] = r_imgs

        active_k = bingx.api_key
        active_s = bingx.secret_key
        masked_key = f"••••{active_k[-4:]}" if len(active_k) >= 4 else ("IMPOSTATA" if active_k else "VUOTA")
        credentials_meta = {
            "masked_api_key": masked_key,
            "has_secret": bool(active_s),
            "base_url": bingx.base_url,
            "last_sync": SYSTEM_STATE.get("last_bingx_sync", {})
        }

    chart_data = brain_4k_analyze_market(selected_symbol, "ACTIVE", selected_symbol, interval=tf, deep=True)

    account_info = {
        "connected": bingx.is_configured(),
        "env": "DEMO VST" if "vst" in bingx.base_url.lower() else "LIVE USDT-M",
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

    if chart_data:
        chart_data["math"] = commander_math_evaluation(chart_data, account_info["equity"], account_info["available"])

    return jsonify({
        "auto_trade": auto_on,
        "commander_enabled": cmd_on,
        "certainty_only": cert_only,
        "commander_report": cmd_report,
        "tp_only": tp_only,
        "anti_stall": anti_stall_on,
        "min_invest_usdt": min_inv,
        "auto_alloc_pct": AUTO_ALLOC_PCT,
        "timeframe": tf,
        "min_score": min_score_thr,
        "min_score_filter": min_score_thr,
        "last_scan": last_scan,
        "scanner": scan_results,
        "signals": signals_feed,
        "selected": chart_data,
        "account": account_info,
        "credentials_meta": credentials_meta,
        "memory": mem_copy,
        "logs": logs
    })


@app.route("/api/toggle-commander", methods=["POST"])
def api_toggle_commander():
    data = request.get_json(silent=True) or {}
    new_state = bool(data.get("enabled", True))
    with STATE_LOCK:
        SYSTEM_STATE["commander_enabled"] = new_state
    add_log("SYSTEM", "HODLIE-00 COMMANDER", f"Capo Robot {'ATTIVATO' if new_state else 'IN PAUSA'}.")
    return jsonify({"ok": True, "commander_enabled": new_state})


@app.route("/api/set-min-invest", methods=["POST"])
def api_set_min_invest():
    data = request.get_json(silent=True) or {}
    val = max(1.0, float(data.get("min_invest_usdt", 1.0)))
    with STATE_LOCK:
        SYSTEM_STATE["min_invest_usdt"] = val
    add_log("SYSTEM", "4K BRAIN", f"Base minima investimento impostata a {val:.2f} USDT.")
    return jsonify({"ok": True, "min_invest_usdt": val})


@app.route("/api/upload-robot-image", methods=["POST"])
def api_upload_robot_image():
    robot_id = (request.form.get("robot_id") or "").strip().upper()
    if robot_id not in VALID_ROBOT_IDS:
        return jsonify({"ok": False, "error": "Robot ID non valido."}), 400

    if "file" not in request.files:
        return jsonify({"ok": False, "error": "Nessun file immagine ricevuto dalla galleria."}), 400

    file = request.files["file"]
    if not file or not file.filename:
        return jsonify({"ok": False, "error": "Nome file non valido."}), 400

    filename = secure_filename(file.filename)
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        return jsonify({"ok": False, "error": "Formato non supportato. Usa JPG, PNG, WEBP o GIF."}), 400

    raw_bytes = file.read()
    if len(raw_bytes) > 2_500_000:
        return jsonify({"ok": False, "error": "Immagine troppo grande (max 2.5 MB)."}), 400

    saved_name = f"{robot_id.lower()}_{int(time.time())}.{ext}"
    disk_path = os.path.join(UPLOAD_FOLDER, saved_name)
    with open(disk_path, "wb") as f:
        f.write(raw_bytes)

    mime = "image/jpeg" if ext in ("jpg", "jpeg") else f"image/{ext}"
    data_uri = f"data:{mime};base64,{base64.b64encode(raw_bytes).decode('utf-8')}"
    img_url = f"/static/uploads/{saved_name}"

    with STATE_LOCK:
        mem = SYSTEM_STATE["memory"]
        mem.setdefault("robot_images", {})[robot_id] = img_url
        mem.setdefault("robot_data_uris", {})[robot_id] = data_uri
        save_memory(mem)

    add_log("SYSTEM", robot_id, f"Foto caricata dalla galleria ({saved_name}).")
    return jsonify({"ok": True, "image_url": img_url, "data_uri": data_uri})


@app.route("/api/toggle-auto", methods=["POST"])
def api_toggle_auto():
    data = request.get_json(silent=True) or {}
    new_state = bool(data.get("enabled", True))
    with STATE_LOCK:
        SYSTEM_STATE["auto_trade"] = new_state
    add_log("SYSTEM", "4K BRAIN", f"Auto-Trading {'ATTIVATO' if new_state else 'DISATTIVATO'}.")
    return jsonify({"ok": True, "auto_trade": new_state})


@app.route("/api/toggle-tp-only", methods=["POST"])
def api_toggle_tp_only():
    data = request.get_json(silent=True) or {}
    new_state = bool(data.get("tp_only", False))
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
    symbol = normalize_bingx_symbol(data.get("symbol", "BTC-USDT"))
    forced_dir = data.get("direction")
    invest_usdt = data.get("invest_usdt")

    with STATE_LOCK:
        tf = SYSTEM_STATE["timeframe"]
        tp_mult = SYSTEM_STATE["memory"].get("tp_multiplier", 2.2)
        sl_buf = SYSTEM_STATE["memory"].get("sl_buffer", 1.5)

    analysis = brain_4k_analyze_market(symbol, "MANUAL", symbol, interval=tf, deep=False)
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

    res = execute_signal_on_bingx(analysis, is_auto=False, custom_invest_usdt=invest_usdt)
    return jsonify(res)


@app.route("/api/close-all", methods=["POST"])
def api_close_all():
    sync_bingx_client_from_state()
    res = bingx.close_all_positions()
    if res.get("code") == 0:
        add_log("EXEC", "HODLIE-00 COMMANDER", "Chiusura totale posizioni eseguita.")
        return jsonify({"ok": True})
    return jsonify({"ok": False, "error": res.get("msg", "Errore chiusura")})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
