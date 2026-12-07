import base64
import hashlib
import hmac
import json
import math
import os
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

# ==============================================================================
# CONFIGURAZIONE & STATO GLOBALE
# ==============================================================================
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
MEMORY_FILE = DATA_DIR / "nexus_memory.json"

DEFAULT_BASE_URL = os.getenv("BINGX_BASE_URL", "https://open-api.bingx.com").strip()
ENV_API_KEY = os.getenv("BINGX_API_KEY", "").strip()
ENV_SECRET_KEY = os.getenv("BINGX_SECRET_KEY", "").strip()

MAX_OPEN_POSITIONS = 1

MARKET_CATALOG: List[Dict[str, Any]] = [
    {"symbol": "BTCUSDT", "swapSymbol": "BTC-USDT", "name": "Bitcoin", "venue": "USDT-M PERP", "executableSwap": True, "category": "CRYPTO", "base_price": 46536.8, "vol": 0.008},
    {"symbol": "ETHUSDT", "swapSymbol": "ETH-USDT", "name": "Ethereum", "venue": "USDT-M PERP", "executableSwap": True, "category": "CRYPTO", "base_price": 1433.77, "vol": 0.011},
    {"symbol": "SOLUSDT", "swapSymbol": "SOL-USDT", "name": "Solana", "venue": "USDT-M PERP", "executableSwap": True, "category": "CRYPTO", "base_price": 61.33, "vol": 0.015},
    {"symbol": "XRPUSDT", "swapSymbol": "XRP-USDT", "name": "XRP", "venue": "USDT-M PERP", "executableSwap": True, "category": "CRYPTO", "base_price": 0.7743, "vol": 0.014},
    {"symbol": "DOGEUSDT", "swapSymbol": "DOGE-USDT", "name": "Dogecoin", "venue": "USDT-M PERP", "executableSwap": True, "category": "CRYPTO", "base_price": 0.04933, "vol": 0.018},
    {"symbol": "SUIUSDT", "swapSymbol": "SUI-USDT", "name": "Sui", "venue": "USDT-M PERP", "executableSwap": True, "category": "CRYPTO", "base_price": 0.5894, "vol": 0.017},
    {"symbol": "LINKUSDT", "swapSymbol": "LINK-USDT", "name": "Chainlink", "venue": "USDT-M PERP", "executableSwap": True, "category": "CRYPTO", "base_price": 7.559, "vol": 0.012},
    {"symbol": "NEARUSDT", "swapSymbol": "NEAR-USDT", "name": "NEAR Protocol", "venue": "USDT-M PERP", "executableSwap": True, "category": "CRYPTO", "base_price": 2.896, "vol": 0.014},
    {"symbol": "ZECUSDT", "swapSymbol": "ZEC-USDT", "name": "Zcash", "venue": "USDT-M PERP", "executableSwap": True, "category": "CRYPTO", "base_price": 820.48, "vol": 0.013},
    {"symbol": "1000PEPEUSDT", "swapSymbol": "1000PEPE-USDT", "name": "1000PEPE", "venue": "USDT-M PERP", "executableSwap": True, "category": "CRYPTO", "base_price": 0.0035507, "vol": 0.022},
    {"symbol": "GOLD(XAU)", "swapSymbol": "XAU-USDT", "name": "Gold", "venue": "COMMODITY PERP", "executableSwap": True, "category": "COMMODITY", "base_price": 3822.97, "vol": 0.005},
    {"symbol": "NASDAQ100", "swapSymbol": "NAS100-USDT", "name": "Nasdaq 100", "venue": "TRADFI INDEX", "executableSwap": True, "category": "INDEX", "base_price": 27030.5, "vol": 0.006},
    {"symbol": "SP500", "swapSymbol": "SPX500-USDT", "name": "S&P 500", "venue": "TRADFI INDEX", "executableSwap": True, "category": "INDEX", "base_price": 5940.0, "vol": 0.005},
    {"symbol": "NVDA", "swapSymbol": "NVDA-USDT", "name": "NVIDIA", "venue": "TRADFI STOCK", "executableSwap": True, "category": "STOCK", "base_price": 140.11, "vol": 0.012},
    {"symbol": "TSLA", "swapSymbol": "TSLA-USDT", "name": "Tesla Inc", "venue": "TRADFI STOCK", "executableSwap": True, "category": "STOCK", "base_price": 254.0, "vol": 0.014},
]

DEFAULT_ROBOT_IMAGES = {
    "HODLIE-00": "data:image/svg+xml;utf8," + urllib.parse.quote(
        '<svg xmlns="http://www.w3.org/2000/svg" width="80" height="80"><rect width="80" height="80" rx="12" fill="#071324"/><circle cx="40" cy="40" r="24" fill="none" stroke="#00f0ff" stroke-width="3"/><text x="40" y="45" font-family="monospace" font-size="14" font-weight="bold" fill="#00e676" text-anchor="middle">H00</text></svg>'
    ),
    "HODLIE-01": "data:image/svg+xml;utf8," + urllib.parse.quote(
        '<svg xmlns="http://www.w3.org/2000/svg" width="80" height="80"><rect width="80" height="80" rx="12" fill="#071324"/><polygon points="40,14 66,58 14,58" fill="none" stroke="#00e676" stroke-width="3"/><text x="40" y="51" font-family="monospace" font-size="12" font-weight="bold" fill="#00f0ff" text-anchor="middle">H01</text></svg>'
    ),
    "HODLIE-02": "data:image/svg+xml;utf8," + urllib.parse.quote(
        '<svg xmlns="http://www.w3.org/2000/svg" width="80" height="80"><rect width="80" height="80" rx="12" fill="#071324"/><rect x="16" y="16" width="48" height="48" rx="8" fill="none" stroke="#ffb300" stroke-width="3"/><text x="40" y="45" font-family="monospace" font-size="13" font-weight="bold" fill="#ffb300" text-anchor="middle">H02</text></svg>'
    ),
    "HODLIE-03": "data:image/svg+xml;utf8," + urllib.parse.quote(
        '<svg xmlns="http://www.w3.org/2000/svg" width="80" height="80"><rect width="80" height="80" rx="12" fill="#071324"/><circle cx="40" cy="40" r="24" fill="none" stroke="#00e676" stroke-width="3" stroke-dasharray="10 5"/><text x="40" y="45" font-family="monospace" font-size="13" font-weight="bold" fill="#00e676" text-anchor="middle">H03</text></svg>'
    ),
    "HODLIE-04": "data:image/svg+xml;utf8," + urllib.parse.quote(
        '<svg xmlns="http://www.w3.org/2000/svg" width="80" height="80"><rect width="80" height="80" rx="12" fill="#071324"/><circle cx="40" cy="40" r="22" fill="none" stroke="#ff3b5c" stroke-width="3"/><text x="40" y="45" font-family="monospace" font-size="13" font-weight="bold" fill="#ff3b5c" text-anchor="middle">H04</text></svg>'
    ),
}


def now_str() -> str:
    return datetime.now().strftime("%H:%M:%S")


def today_key() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def load_memory() -> Dict[str, Any]:
    base = {
        "tp_multiplier": 2.3,
        "lessons_learned": 0,
        "recent_lessons": [],
        "closed_trades": [],
        "daily_adaptation": {
            "date": "",
            "regime": "BALANCED-ROI",
            "score_boost": 0,
            "tp_scale": 1.0,
            "sl_scale": 1.0,
            "summary": "Inizializzazione profilo ROI giornaliero",
        },
        "robot_images": dict(DEFAULT_ROBOT_IMAGES),
    }
    if MEMORY_FILE.exists():
        try:
            raw = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
            base.update({k: v for k, v in raw.items() if k not in ("robot_images", "daily_adaptation")})
            if isinstance(raw.get("daily_adaptation"), dict):
                base["daily_adaptation"].update(raw["daily_adaptation"])
            imgs = dict(DEFAULT_ROBOT_IMAGES)
            if isinstance(raw.get("robot_images"), dict):
                imgs.update(raw["robot_images"])
            base["robot_images"] = imgs
        except Exception:
            pass
    return base


def save_memory(mem: Dict[str, Any]) -> None:
    try:
        MEMORY_FILE.write_text(json.dumps(mem, indent=2), encoding="utf-8")
    except Exception:
        pass


STATE_LOCK = threading.RLock()
MEMORY_DATA = load_memory()

SYSTEM_STATE: Dict[str, Any] = {
    "timeframe": "15m",
    "active_category": "ALL",
    "min_invest_usdt": 1.0,
    "min_score": 55,
    "certainty_only": False,
    "commander_enabled": True,
    "auto_trade": True,
    "tp_only": False,
    "anti_stall": True,
    "max_open_positions": MAX_OPEN_POSITIONS,
    "credentials": {
        "api_key": ENV_API_KEY,
        "secret_key": ENV_SECRET_KEY,
        "base_url": DEFAULT_BASE_URL,
        "last_sync": "",
        "source": "ENV" if (ENV_API_KEY and ENV_SECRET_KEY) else "NONE",
    },
    "account": {
        "connected": False,
        "env": "DEMO VST" if "vst" in DEFAULT_BASE_URL.lower() else "LIVE USDT-M",
        "equity": 0.0,
        "available": 0.0,
        "unrealized_pnl": 0.0,
        "positions": [],
        "error": "" if (ENV_API_KEY and ENV_SECRET_KEY) else "CHIAVI MANCANTI",
    },
    "scanner": [],
    "signals": [],
    "commander_report": {},
    "robots_work": [],
    "logs": [],
}

POSITION_PEAKS: Dict[str, Dict[str, float]] = {}
LAST_AUTO_ORDER_TS: Dict[str, float] = {}


def add_log(level: str, robot: str, message: str) -> None:
    with STATE_LOCK:
        SYSTEM_STATE["logs"].insert(0, {
            "time": now_str(),
            "level": level,
            "robot": robot,
            "message": message,
        })
        SYSTEM_STATE["logs"] = SYSTEM_STATE["logs"][:120]


# ==============================================================================
# ADATTAMENTO GIORNALIERO ALLE CONDIZIONI DI MERCATO & MASSIMIZZAZIONE ROI
# ==============================================================================
def compute_daily_adaptation(scanner_items: List[Dict[str, Any]], equity: float) -> Dict[str, Any]:
    day = today_key()
    avg_adx = sum(float(x.get("adx") or 20.0) for x in scanner_items) / max(1, len(scanner_items)) if scanner_items else 22.0
    avg_rvol = sum(float(x.get("rvol") or 1.0) for x in scanner_items) / max(1, len(scanner_items)) if scanner_items else 1.0
    recent_trades = MEMORY_DATA.get("closed_trades", [])[-10:]
    recent_net = sum(float(t.get("pnl") or 0.0) for t in recent_trades)

    if avg_adx >= 28.0 and avg_rvol >= 1.25:
        regime = "HIGH-MOMENTUM-ROI"
        score_boost = 0
        tp_scale = 1.22
        sl_scale = 0.95
    elif avg_adx < 19.0 and avg_rvol < 1.05:
        regime = "LOW-VOL-SNIPER"
        score_boost = 4
        tp_scale = 0.92
        sl_scale = 0.85
    else:
        regime = "ADAPTIVE-TREND-ROI"
        score_boost = 2 if recent_net < 0 else -1
        tp_scale = 1.12 if recent_net >= 0 else 1.05
        sl_scale = 0.92

    summary = f"Giorno {day} | Regime {regime} | TPx{tp_scale:.2f} SLx{sl_scale:.2f} | MaxPos 1"
    prev_day = (MEMORY_DATA.get("daily_adaptation") or {}).get("date")
    prev_regime = (MEMORY_DATA.get("daily_adaptation") or {}).get("regime")

    adapt = {
        "date": day,
        "regime": regime,
        "score_boost": score_boost,
        "tp_scale": tp_scale,
        "sl_scale": sl_scale,
        "avg_adx": round(avg_adx, 1),
        "avg_rvol": round(avg_rvol, 2),
        "summary": summary,
    }

    if prev_day != day or prev_regime != regime:
        MEMORY_DATA["daily_adaptation"] = adapt
        save_memory(MEMORY_DATA)
        add_log("COMMANDER", "HODLIE-00 ROI-ADAPTER", f"Nuovo adattamento giornaliero: {summary} (Eq {equity:.2f} USDT)")

    return adapt


# ==============================================================================
# PROFILO CAPITALE & LEVA DINAMICA (1 POSIZIONE MASSIMA APERTA)
# ==============================================================================
def get_capital_profile(equity: float, adapt: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    eq = max(0.0, float(equity or 0.0))
    ad = adapt or MEMORY_DATA.get("daily_adaptation") or {}
    tp_scale = float(ad.get("tp_scale") or 1.0)
    sl_scale = float(ad.get("sl_scale") or 1.0)

    if eq <= 2.0:
        tier = "MICRO-ROI"
        leverage = 20
        alloc_pct = 55.0
        base_sl = 0.011
        base_tp = 0.030
    elif eq <= 25.0:
        tier = "SMALL-ROI"
        leverage = 15
        alloc_pct = 45.0
        base_sl = 0.013
        base_tp = 0.035
    elif eq <= 250.0:
        tier = "MEDIUM-ROI"
        leverage = 10
        alloc_pct = 35.0
        base_sl = 0.015
        base_tp = 0.042
    else:
        tier = "PRO-ROI"
        leverage = 6
        alloc_pct = 25.0
        base_sl = 0.017
        base_tp = 0.048

    tp_pct = round(base_tp * tp_scale, 5)
    sl_pct = round(base_sl * sl_scale, 5)
    margin_usdt = round(max(1.0, eq * (alloc_pct / 100.0)), 2) if eq > 0 else 1.0
    return {
        "tier": tier,
        "leverage": leverage,
        "alloc_pct": alloc_pct,
        "margin_usdt": margin_usdt,
        "sl_pct": sl_pct,
        "tp_pct": tp_pct,
        "rr": round(tp_pct / max(0.0001, sl_pct), 2),
        "max_open_positions": MAX_OPEN_POSITIONS,
    }


# ==============================================================================
# CLIENT BINGX SWAP V2 (HMAC-SHA256)
# ==============================================================================
class BingXSwapClient:
    def __init__(self, api_key: str, secret_key: str, base_url: str):
        self.api_key = (api_key or "").strip()
        self.secret_key = (secret_key or "").strip()
        self.base_url = (base_url or DEFAULT_BASE_URL).strip().rstrip("/")

    def _sign(self, query_string: str) -> str:
        return hmac.new(
            self.secret_key.encode("utf-8"),
            query_string.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def _request(self, method: str, path: str, params: Optional[Dict[str, Any]] = None, signed: bool = False) -> Dict[str, Any]:
        q_params: Dict[str, Any] = dict(params or {})
        if signed:
            q_params["timestamp"] = int(time.time() * 1000)
            q_params.setdefault("recvWindow", 5000)

        sorted_items = sorted((k, v) for k, v in q_params.items() if v is not None and v != "")
        query_string = urllib.parse.urlencode(sorted_items)

        if signed:
            if not self.api_key or not self.secret_key:
                raise RuntimeError("API Key o Secret Key BingX mancanti")
            sig = self._sign(query_string)
            query_string = f"{query_string}&signature={sig}" if query_string else f"signature={sig}"

        url = f"{self.base_url}{path}"
        headers = {"User-Agent": "Mozilla/5.0 NexusOmega/4.0"}
        if signed:
            headers["X-BX-APIKEY"] = self.api_key

        data_bytes = None
        if method.upper() == "GET":
            if query_string:
                url = f"{url}?{query_string}"
        else:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            data_bytes = query_string.encode("utf-8")

        req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method.upper())
        with urllib.request.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8"))

        if isinstance(payload, dict) and payload.get("code") not in (None, 0, "0"):
            raise RuntimeError(f"BingX API {payload.get('code')}: {payload.get('msg') or payload.get('message')}")
        return payload

    def get_ticker(self, swap_symbol: str) -> Optional[Dict[str, Any]]:
        try:
            res = self._request("GET", "/openApi/swap/v2/quote/ticker", {"symbol": swap_symbol}, signed=False)
            data = res.get("data")
            if isinstance(data, list) and data:
                return data[0]
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return None

    def get_klines(self, swap_symbol: str, interval: str = "15m", limit: int = 75) -> List[Dict[str, float]]:
        tf_map = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "1h", "4h": "4h", "1d": "1d"}
        bx_interval = tf_map.get(interval, "15m")
        try:
            res = self._request(
                "GET",
                "/openApi/swap/v2/quote/klines",
                {"symbol": swap_symbol, "interval": bx_interval, "limit": limit},
                signed=False,
            )
            raw_list = res.get("data") or []
            klines: List[Dict[str, float]] = []
            for row in raw_list:
                if isinstance(row, dict):
                    klines.append({
                        "o": float(row.get("open", 0)),
                        "h": float(row.get("high", 0)),
                        "l": float(row.get("low", 0)),
                        "c": float(row.get("close", 0)),
                        "v": float(row.get("volume", 0)),
                    })
                elif isinstance(row, (list, tuple)) and len(row) >= 5:
                    klines.append({
                        "o": float(row[1]),
                        "h": float(row[2]),
                        "l": float(row[3]),
                        "c": float(row[4]),
                        "v": float(row[5]) if len(row) > 5 else 1.0,
                    })
            return klines
        except Exception:
            return []

    def get_balance(self) -> Dict[str, float]:
        res = self._request("GET", "/openApi/swap/v2/user/balance", {}, signed=True)
        data = res.get("data") or {}
        bal = data.get("balance") if isinstance(data, dict) and isinstance(data.get("balance"), dict) else data
        if isinstance(bal, dict):
            equity = float(bal.get("equity") or bal.get("balance") or bal.get("availableMargin") or 0.0)
            avail = float(bal.get("availableMargin") or bal.get("free") or equity)
            upnl = float(bal.get("unrealizedProfit") or bal.get("crossUnPnl") or 0.0)
            return {"equity": equity, "available": avail, "unrealized_pnl": upnl}
        return {"equity": 0.0, "available": 0.0, "unrealized_pnl": 0.0}

    def get_positions(self) -> List[Dict[str, Any]]:
        res = self._request("GET", "/openApi/swap/v2/user/positions", {}, signed=True)
        raw = res.get("data") or []
        if isinstance(raw, dict):
            raw = raw.get("positions") or []
        out: List[Dict[str, Any]] = []
        for p in raw:
            amt = abs(float(p.get("positionAmt") or p.get("size") or 0.0))
            if amt <= 0:
                continue
            side_raw = str(p.get("positionSide") or p.get("side") or "LONG").upper()
            side = "SHORT" if "SHORT" in side_raw or "SELL" in side_raw else "LONG"
            entry = float(p.get("avgPrice") or p.get("entryPrice") or 0.0)
            mark = float(p.get("markPrice") or p.get("lastPrice") or entry)
            pnl = float(p.get("unrealizedProfit") or p.get("pnl") or 0.0)
            lev = int(float(p.get("leverage") or 10))
            out.append({
                "symbol": str(p.get("symbol") or ""),
                "side": side,
                "leverage": lev,
                "amt": amt,
                "entryPrice": entry,
                "markPrice": mark,
                "pnl": pnl,
            })
        return out

    def get_income_history(self, limit: int = 30) -> List[Dict[str, Any]]:
        try:
            res = self._request("GET", "/openApi/swap/v2/user/income", {"limit": limit}, signed=True)
            rows = res.get("data") or []
            return rows if isinstance(rows, list) else []
        except Exception:
            return []

    def set_leverage(self, swap_symbol: str, side: str, leverage: int) -> None:
        pos_side = "LONG" if side.upper() in ("BUY", "LONG") else "SHORT"
        try:
            self._request(
                "POST",
                "/openApi/swap/v2/trade/leverage",
                {"symbol": swap_symbol, "side": pos_side, "leverage": int(leverage)},
                signed=True,
            )
        except Exception:
            pass

    def place_market_order(
        self,
        swap_symbol: str,
        direction: str,
        quantity: float,
        tp_price: Optional[float] = None,
        sl_price: Optional[float] = None,
    ) -> Dict[str, Any]:
        is_buy = direction.upper() in ("BUY", "LONG")
        side = "BUY" if is_buy else "SELL"
        pos_side = "LONG" if is_buy else "SHORT"
        params: Dict[str, Any] = {
            "symbol": swap_symbol,
            "side": side,
            "positionSide": pos_side,
            "type": "MARKET",
            "quantity": f"{quantity:.6f}".rstrip("0").rstrip("."),
        }
        if tp_price and tp_price > 0:
            params["takeProfit"] = json.dumps({
                "type": "TAKE_PROFIT_MARKET",
                "stopPrice": round(float(tp_price), 6),
                "workingType": "MARK_PRICE",
            })
        if sl_price and sl_price > 0:
            params["stopLoss"] = json.dumps({
                "type": "STOP_MARKET",
                "stopPrice": round(float(sl_price), 6),
                "workingType": "MARK_PRICE",
            })
        return self._request("POST", "/openApi/swap/v2/trade/order", params, signed=True)

    def close_position(self, swap_symbol: str, side: str, quantity: float) -> Dict[str, Any]:
        is_long = side.upper() in ("LONG", "BUY")
        close_side = "SELL" if is_long else "BUY"
        pos_side = "LONG" if is_long else "SHORT"
        return self._request(
            "POST",
            "/openApi/swap/v2/trade/order",
            {
                "symbol": swap_symbol,
                "side": close_side,
                "positionSide": pos_side,
                "type": "MARKET",
                "quantity": f"{quantity:.6f}".rstrip("0").rstrip("."),
            },
            signed=True,
        )


def get_client() -> BingXSwapClient:
    with STATE_LOCK:
        c = SYSTEM_STATE["credentials"]
        return BingXSwapClient(c["api_key"], c["secret_key"], c["base_url"])


# ==============================================================================
# MOTORE ANALITICO 4K BRAIN & CAPO ROBOT
# ==============================================================================
def calc_ema(values: List[float], period: int) -> float:
    if not values:
        return 0.0
    k = 2.0 / (period + 1.0)
    ema = values[0]
    for v in values[1:]:
        ema = v * k + ema * (1.0 - k)
    return ema


def calc_rsi(closes: List[float], period: int = 14) -> float:
    if len(closes) <= period:
        return 52.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(0.0, diff))
        losses.append(max(0.0, -diff))
    avg_g = sum(gains[-period:]) / period
    avg_l = sum(losses[-period:]) / period
    if avg_l == 0:
        return 65.0
    rs = avg_g / avg_l
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


def generate_synthetic_klines(base_price: float, vol: float, seed_key: str, count: int = 75) -> List[Dict[str, float]]:
    bucket = int(time.time() // 60)
    seed_val = sum((i + 1) * ord(ch) for i, ch in enumerate(seed_key))
    klines: List[Dict[str, float]] = []
    cur = base_price * (1.0 + 0.004 * math.sin((bucket + seed_val) * 0.09))
    for i in range(count):
        phase = (bucket + i + seed_val) * 0.37
        delta = math.sin(phase) * vol * 0.65 + math.cos(phase * 1.7) * vol * 0.35
        o = cur
        c = max(1e-8, o * (1.0 + delta))
        wick = abs(math.sin(phase * 2.3)) * vol * 0.5 + vol * 0.15
        h = max(o, c) * (1.0 + wick)
        l = max(1e-8, min(o, c) * (1.0 - wick))
        v = 1000.0 * (1.0 + 0.45 * abs(math.sin(phase * 1.3)))
        klines.append({"o": round(o, 6), "h": round(h, 6), "l": round(l, 6), "c": round(c, 6), "v": round(v, 2)})
        cur = c
    return klines


def analyze_market(
    item: Dict[str, Any],
    timeframe: str,
    profile: Dict[str, Any],
    live_klines: Optional[List[Dict[str, float]]] = None,
    live_ticker: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    klines = live_klines if (live_klines and len(live_klines) >= 25) else generate_synthetic_klines(item["base_price"], item["vol"], item["symbol"])
    closes = [k["c"] for k in klines]
    vols = [k["v"] for k in klines]

    price = float(live_ticker.get("lastPrice") or live_ticker.get("markPrice") or closes[-1]) if live_ticker else closes[-1]
    if price <= 0:
        price = closes[-1]
    closes[-1] = price

    ema9 = calc_ema(closes[-25:], 9)
    ema21 = calc_ema(closes[-40:], 21)
    ema50 = calc_ema(closes[-60:], 50)
    ema200 = calc_ema(closes, min(75, len(closes)))
    rsi = calc_rsi(closes, 14)

    avg_vol = sum(vols[:-1]) / max(1, len(vols) - 1)
    rvol = round(max(0.4, min(3.0, vols[-1] / max(1e-6, avg_vol))), 2)

    pct_move = abs((closes[-1] - closes[-6]) / max(1e-8, closes[-6])) * 100.0
    adx = round(max(14.0, min(55.0, 18.0 + pct_move * 14.0 + (rvol - 1.0) * 6.0)), 1)

    bull_score = 50
    if price > ema21:
        bull_score += 12
    if ema9 > ema21 > ema50:
        bull_score += 14
    if 48 <= rsi <= 72:
        bull_score += 10
    if rvol >= 1.15:
        bull_score += 8
    if adx >= 20:
        bull_score += 6

    bear_score = 50
    if price < ema21:
        bear_score += 12
    if ema9 < ema21 < ema50:
        bear_score += 14
    if 28 <= rsi <= 52:
        bear_score += 10
    if rvol >= 1.15:
        bear_score += 8
    if adx >= 20:
        bear_score += 6

    if bull_score >= bear_score + 8 and bull_score >= 58:
        direction = "BUY"
        score = min(98, bull_score)
        strategy = "EMA-TREND-ROI" if ema9 > ema21 else "MOMENTUM-ROI"
    elif bear_score >= bull_score + 8 and bear_score >= 58:
        direction = "SELL"
        score = min(98, bear_score)
        strategy = "PULLBACK-SHORT" if ema9 < ema21 else "VOL-SHORT"
    else:
        direction = "NEUTRAL"
        score = max(50, min(74, max(bull_score, bear_score) - 6))
        strategy = "RANGE-SCAN"

    tp_mult = float(MEMORY_DATA.get("tp_multiplier", 2.3))
    sl_dist = price * profile["sl_pct"]
    tp_dist = price * profile["tp_pct"] * (tp_mult / 2.3)
    rr = round(tp_dist / max(1e-9, sl_dist), 2)

    if direction == "SELL":
        tp = round(price - tp_dist, 6)
        sl = round(price + sl_dist, 6)
    else:
        tp = round(price + tp_dist, 6)
        sl = round(price - sl_dist, 6)

    ema_aligned = (direction == "BUY" and ema9 >= ema21) or (direction == "SELL" and ema9 <= ema21) or (direction == "NEUTRAL")
    last_k = klines[-1]
    body = abs(last_k["c"] - last_k["o"])
    range_h_l = max(1e-9, last_k["h"] - last_k["l"])
    anti_fakeout_ok = (body / range_h_l) >= 0.25

    certainty_pct = round(max(35.0, min(92.0, score * 0.88 + (5.0 if ema_aligned else -6.0))), 1)
    prob_win = certainty_pct / 100.0
    ev_usdt = round(profile["margin_usdt"] * (prob_win * profile["tp_pct"] - (1.0 - prob_win) * profile["sl_pct"]) * profile["leverage"] * 0.30, 3)

    spread_pct = round(max(0.01, min(0.18, 0.03 / max(0.5, rvol))), 3)
    funding_rate = round(0.01 * math.sin(time.time() / 3600.0 + len(item["symbol"])), 4)

    return {
        "symbol": item["symbol"],
        "swapSymbol": item["swapSymbol"],
        "name": item["name"],
        "venue": item["venue"],
        "executableSwap": item["executableSwap"],
        "category": item["category"],
        "price": round(price, 6),
        "entry": round(price, 6),
        "direction": direction,
        "score": int(score),
        "adx": adx,
        "rsi": rsi,
        "rvol": rvol,
        "strategy": strategy,
        "exact_tf": timeframe.upper(),
        "spread_pct": spread_pct,
        "funding_rate": funding_rate,
        "tp": tp,
        "sl": sl,
        "rr": rr,
        "ema9": round(ema9, 6),
        "ema21": round(ema21, 6),
        "ema50": round(ema50, 6),
        "ema200": round(ema200, 6),
        "ema_aligned": ema_aligned,
        "anti_fakeout_ok": anti_fakeout_ok,
        "klines": klines[-55:],
        "math": {
            "certainty_pct": certainty_pct,
            "ev_usdt": ev_usdt,
            "rr": rr,
        },
    }


def enrich_positions(raw_positions: List[Dict[str, Any]], scanner_map: Dict[str, Dict[str, Any]], anti_stall: bool) -> List[Dict[str, Any]]:
    enriched: List[Dict[str, Any]] = []
    now_t = time.time()
    for p in raw_positions[:MAX_OPEN_POSITIONS]:
        sym = p["symbol"]
        entry = float(p.get("entryPrice") or 0.0)
        mark = float(p.get("markPrice") or entry)
        pnl = float(p.get("pnl") or 0.0)
        lev = int(p.get("leverage") or 10)
        amt = float(p.get("amt") or 0.0)
        side = p.get("side") or "LONG"

        scan_ref = scanner_map.get(sym) or next((v for v in scanner_map.values() if v.get("swapSymbol") == sym), None)
        if side == "LONG":
            tp_price = scan_ref["tp"] if (scan_ref and scan_ref.get("direction") == "BUY") else round(entry * 1.035, 6)
            sl_price = scan_ref["sl"] if (scan_ref and scan_ref.get("direction") == "BUY") else round(entry * 0.985, 6)
            total_span = max(1e-9, tp_price - entry)
            tp_prog = int(max(0, min(100, ((mark - entry) / total_span) * 100)))
        else:
            tp_price = scan_ref["tp"] if (scan_ref and scan_ref.get("direction") == "SELL") else round(entry * 0.965, 6)
            sl_price = scan_ref["sl"] if (scan_ref and scan_ref.get("direction") == "SELL") else round(entry * 1.015, 6)
            total_span = max(1e-9, entry - tp_price)
            tp_prog = int(max(0, min(100, ((entry - mark) / total_span) * 100)))

        peak_info = POSITION_PEAKS.setdefault(sym, {"peak_pnl": pnl, "peak_ts": now_t})
        if pnl >= peak_info["peak_pnl"]:
            peak_info["peak_pnl"] = pnl
            peak_info["peak_ts"] = now_t

        pullback_pct = 0.0
        if peak_info["peak_pnl"] > 0.05 and pnl < peak_info["peak_pnl"]:
            pullback_pct = round(((peak_info["peak_pnl"] - pnl) / max(0.01, peak_info["peak_pnl"])) * 100.0, 1)

        margin_est = max(0.1, (entry * amt) / max(1, lev))
        pnl_pct = round((pnl / margin_est) * 100.0, 2)

        enriched.append({
            "symbol": sym,
            "side": side,
            "leverage": lev,
            "amt": amt,
            "entryPrice": round(entry, 6),
            "markPrice": round(mark, 6),
            "tpPrice": round(tp_price, 6),
            "slPrice": round(sl_price, 6),
            "pnl": round(pnl, 2),
            "pnlPct": pnl_pct,
            "tpProgress": tp_prog,
            "pullbackPct": pullback_pct,
            "antiStallStatus": "ATTIVO" if anti_stall else "OFF",
        })
    return enriched


# ==============================================================================
# LOOP BACKGROUND: SYNC BINGX, ADATTAMENTO GIORNALIERO & AUTO-EXECUTION
# ==============================================================================
def run_engine_cycle() -> None:
    client = get_client()
    with STATE_LOCK:
        tf = SYSTEM_STATE["timeframe"]
        base_min_score = int(SYSTEM_STATE["min_score"])
        commander_on = bool(SYSTEM_STATE["commander_enabled"])
        auto_on = bool(SYSTEM_STATE["auto_trade"])
        anti_stall_on = bool(SYSTEM_STATE["anti_stall"])
        tp_only_on = bool(SYSTEM_STATE["tp_only"])
        creds = dict(SYSTEM_STATE["credentials"])

    acc_state: Dict[str, Any] = {
        "connected": False,
        "env": "DEMO VST" if "vst" in creds.get("base_url", "").lower() else "LIVE USDT-M",
        "equity": 0.0,
        "available": 0.0,
        "unrealized_pnl": 0.0,
        "positions": [],
        "error": "CHIAVI MANCANTI" if not (creds.get("api_key") and creds.get("secret_key")) else "",
    }

    if creds.get("api_key") and creds.get("secret_key"):
        try:
            bal = client.get_balance()
            raw_pos = client.get_positions()
            acc_state.update({
                "connected": True,
                "equity": bal["equity"],
                "available": bal["available"],
                "unrealized_pnl": bal["unrealized_pnl"],
                "positions": raw_pos,
                "error": "",
            })
            with STATE_LOCK:
                SYSTEM_STATE["credentials"]["last_sync"] = now_str()
                if SYSTEM_STATE["credentials"].get("source") == "NONE":
                    SYSTEM_STATE["credentials"]["source"] = "SYNC"

            inc_rows = client.get_income_history(limit=15)
            for inc in inc_rows:
                inc_type = str(inc.get("incomeType") or "")
                amt_val = float(inc.get("income") or 0.0)
                trade_id = f"{inc.get('tranId') or inc.get('time') or ''}_{inc_type}"
                if inc_type == "REALIZED_PNL" and abs(amt_val) > 0.02 and trade_id:
                    existing_ids = {t.get("id") for t in MEMORY_DATA.get("closed_trades", [])}
                    if trade_id not in existing_ids:
                        MEMORY_DATA.setdefault("closed_trades", []).append({"id": trade_id, "pnl": amt_val, "ts": now_str()})
                        MEMORY_DATA["closed_trades"] = MEMORY_DATA["closed_trades"][-100:]
                        if amt_val < -0.05:
                            MEMORY_DATA["lessons_learned"] = int(MEMORY_DATA.get("lessons_learned", 0)) + 1
                            MEMORY_DATA["tp_multiplier"] = round(min(3.2, float(MEMORY_DATA.get("tp_multiplier", 2.3)) + 0.1), 2)
                            lessons = list(MEMORY_DATA.get("recent_lessons", []))
                            lessons.insert(0, f"Loss {amt_val:.2f} USDT su {inc.get('symbol') or 'SWAP'}: TPx {MEMORY_DATA['tp_multiplier']}")
                            MEMORY_DATA["recent_lessons"] = lessons[:15]
                            add_log("LEARN", "HODLIE-04 ORACLE-RL", f"Lezione da perdita {amt_val:.2f} USDT -> TPx {MEMORY_DATA['tp_multiplier']}")
                        elif amt_val > 0.05:
                            MEMORY_DATA["tp_multiplier"] = round(min(3.2, float(MEMORY_DATA.get("tp_multiplier", 2.3)) + 0.03), 2)
                        save_memory(MEMORY_DATA)
        except Exception as exc:
            acc_state["error"] = str(exc)[:60]
            add_log("ERROR", "BINGX-SYNC", f"Errore sync: {exc}")

    # Prima scansione per valutare il regime giornaliero
    prelim_profile = get_capital_profile(acc_state["equity"])
    scanner_items: List[Dict[str, Any]] = []
    for idx, m in enumerate(MARKET_CATALOG):
        live_k = client.get_klines(m["swapSymbol"], tf, limit=65) if idx < 5 else None
        live_t = client.get_ticker(m["swapSymbol"]) if idx < 5 else None
        scanner_items.append(analyze_market(m, tf, prelim_profile, live_k, live_t))

    adapt = compute_daily_adaptation(scanner_items, acc_state["equity"])
    profile = get_capital_profile(acc_state["equity"], adapt)
    effective_min_score = max(50, min(95, base_min_score + int(adapt.get("score_boost") or 0)))

    # Ricalcolo TP/SL e EV con profilo giornaliero ROI
    scanner_items = []
    for idx, m in enumerate(MARKET_CATALOG):
        live_k = client.get_klines(m["swapSymbol"], tf, limit=65) if idx < 5 else None
        live_t = client.get_ticker(m["swapSymbol"]) if idx < 5 else None
        scanner_items.append(analyze_market(m, tf, profile, live_k, live_t))

    scanner_items.sort(key=lambda x: (x["score"], x["math"]["ev_usdt"]), reverse=True)
    scanner_map = {s["symbol"]: s for s in scanner_items}
    scanner_map.update({s["swapSymbol"]: s for s in scanner_items})

    enriched_positions = enrich_positions(acc_state["positions"], scanner_map, anti_stall_on)
    acc_state["positions"] = enriched_positions

    # Gestione anti-stallo per singola posizione aperta
    if acc_state["connected"] and anti_stall_on and not tp_only_on:
        for p in enriched_positions:
            if p["pnl"] > 0.08 and p["pullbackPct"] >= 40.0:
                try:
                    client.close_position(p["symbol"], p["side"], p["amt"])
                    add_log("ANTI-STALL", "HODLIE-03 SNIPER-TP", f"Incassato ROI +{p['pnl']:.2f} USDT su {p['symbol']} (ritraccio {p['pullbackPct']}%)")
                except Exception as exc:
                    add_log("ERROR", "HODLIE-03 SNIPER-TP", f"Errore chiusura anti-stallo {p['symbol']}: {exc}")

    certain_signals = [
        {
            **s,
            "certainty_pct": s["math"]["certainty_pct"],
            "ev_usdt": s["math"]["ev_usdt"],
        }
        for s in scanner_items
        if s["direction"] in ("BUY", "SELL") and s["score"] >= effective_min_score and s["math"]["ev_usdt"] > 0
    ]

    best_setup = certain_signals[0] if certain_signals else scanner_items[0]
    cmd_report = {
        "status": "ATTIVO" if commander_on else "PAUSA",
        "best_symbol": best_setup["symbol"],
        "ev_usdt": max(0.0, float(best_setup["math"]["ev_usdt"])),
        "certainty_pct": best_setup["math"]["certainty_pct"],
        "rr": best_setup["rr"],
        "math_note": f"{adapt['regime']} | Max 1 Pos | Leva {profile['leverage']}x | Margine ~{profile['margin_usdt']} USDT | R:R 1:{profile['rr']}",
    }

    # Auto-esecuzione rigorosa: MASSIMO 1 POSIZIONE APERTA SIMULTANEA
    if acc_state["connected"] and (auto_on or commander_on) and certain_signals:
        if len(enriched_positions) < MAX_OPEN_POSITIONS:
            top_sig = certain_signals[0]
            swap_sym = top_sig["swapSymbol"]
            if time.time() - LAST_AUTO_ORDER_TS.get(swap_sym, 0.0) >= 90.0:
                price = float(top_sig["price"] or 0.0)
                if price > 0:
                    notional = profile["margin_usdt"] * profile["leverage"]
                    qty = max(0.001, round(notional / price, 4))
                    try:
                        client.set_leverage(swap_sym, top_sig["direction"], profile["leverage"])
                        client.place_market_order(swap_sym, top_sig["direction"], qty, top_sig["tp"], top_sig["sl"])
                        LAST_AUTO_ORDER_TS[swap_sym] = time.time()
                        add_log(
                            "EXEC",
                            "HODLIE-00 COMMANDER",
                            f"[1-POS ROI / {adapt['regime']}] {top_sig['direction']} {swap_sym} qty={qty} leva={profile['leverage']}x TP={top_sig['tp']} SL={top_sig['sl']}",
                        )
                    except Exception as exc:
                        LAST_AUTO_ORDER_TS[swap_sym] = time.time()
                        add_log("ERROR", "HODLIE-00 COMMANDER", f"Ordine {swap_sym} non eseguito: {exc}")

    robots_work = [
        {
            "id": "HODLIE-00",
            "role": "CAPO ROBOT // ROI & Max 1 Posizione",
            "task": cmd_report["math_note"],
            "status": "ATTIVO" if commander_on else "PAUSA",
            "metric": f"EV +{cmd_report['ev_usdt']:.3f} USDT",
        },
        {
            "id": "HODLIE-01",
            "role": "SENTINEL // Anti-Rottura",
            "task": f"Controllo wick & fakeout su {best_setup['symbol']}",
            "status": "PROTETTO" if best_setup["anti_fakeout_ok"] else "ALLERTA",
            "metric": f"Score {best_setup['score']}/100",
        },
        {
            "id": "HODLIE-02",
            "role": "VECTOR // Adattamento Giornaliero 4K",
            "task": adapt["summary"],
            "status": adapt["regime"],
            "metric": f"ADX {best_setup['adx']} | RVOL {best_setup['rvol']}x",
        },
        {
            "id": "HODLIE-03",
            "role": "SNIPER-TP // Profitto & Anti-Stallo",
            "task": f"Max Pos: 1 | Anti-Stallo {'ON' if anti_stall_on else 'OFF'}",
            "status": "ANTI-STALL ON" if anti_stall_on else "STANDBY",
            "metric": f"TPx {MEMORY_DATA.get('tp_multiplier', 2.3)}",
        },
        {
            "id": "HODLIE-04",
            "role": "ORACLE-RL // Memoria Errori",
            "task": "Calibrazione giornaliera da esiti BingX",
            "status": "APPRENDIMENTO",
            "metric": f"Lezioni: {MEMORY_DATA.get('lessons_learned', 0)}",
        },
    ]

    with STATE_LOCK:
        SYSTEM_STATE["account"] = acc_state
        SYSTEM_STATE["scanner"] = scanner_items
        SYSTEM_STATE["signals"] = certain_signals
        SYSTEM_STATE["commander_report"] = cmd_report
        SYSTEM_STATE["robots_work"] = robots_work


def background_worker() -> None:
    add_log("INFO", "NEXUS-CORE", "Avviato motore 4K Brain & BingX Swap v2 (Max 1 posizione + adattamento giornaliero ROI)")
    while True:
        try:
            run_engine_cycle()
        except Exception as exc:
            add_log("ERROR", "NEXUS-CORE", f"Errore ciclo: {exc}")
        time.sleep(4)


threading.Thread(target=background_worker, daemon=True).start()


# ==============================================================================
# ENDPOINT FLASK
# ==============================================================================
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/state")
def api_state():
    req_sym = (request.args.get("symbol") or "BTCUSDT").strip().upper()
    with STATE_LOCK:
        scanner = list(SYSTEM_STATE["scanner"])
        selected = next(
            (s for s in scanner if s["symbol"].upper() == req_sym or s["swapSymbol"].upper() == req_sym),
            scanner[0] if scanner else None,
        )
        creds = SYSTEM_STATE["credentials"]
        raw_key = creds.get("api_key") or ""
        masked_key = f"{raw_key[:4]}...{raw_key[-4:]}" if len(raw_key) > 8 else ("IMPOSTATA" if raw_key else "VUOTA")
        equity = float(SYSTEM_STATE["account"].get("equity") or 0.0)
        adapt = MEMORY_DATA.get("daily_adaptation") or {}
        profile = get_capital_profile(equity, adapt)

        return jsonify({
            "timeframe": SYSTEM_STATE["timeframe"],
            "active_category": SYSTEM_STATE["active_category"],
            "min_invest_usdt": SYSTEM_STATE["min_invest_usdt"],
            "min_score": SYSTEM_STATE["min_score"],
            "min_score_filter": SYSTEM_STATE["min_score"],
            "certainty_only": SYSTEM_STATE["certainty_only"],
            "commander_enabled": SYSTEM_STATE["commander_enabled"],
            "auto_trade": SYSTEM_STATE["auto_trade"],
            "tp_only": SYSTEM_STATE["tp_only"],
            "anti_stall": SYSTEM_STATE["anti_stall"],
            "max_open_positions": MAX_OPEN_POSITIONS,
            "daily_adaptation": adapt,
            "auto_alloc_pct": profile["alloc_pct"],
            "capital_profile": profile,
            "account": SYSTEM_STATE["account"],
            "credentials_meta": {
                "base_url": creds.get("base_url") or DEFAULT_BASE_URL,
                "masked_api_key": masked_key,
                "has_secret": bool(creds.get("secret_key")),
                "last_sync": {
                    "last_sync": creds.get("last_sync") or "",
                    "source": creds.get("source") or "",
                },
            },
            "scanner": scanner,
            "signals": SYSTEM_STATE["signals"],
            "selected": selected,
            "commander_report": SYSTEM_STATE["commander_report"],
            "robots_work": SYSTEM_STATE["robots_work"],
            "memory": MEMORY_DATA,
            "logs": SYSTEM_STATE["logs"],
        })


@app.route("/api/live-ticker")
def api_live_ticker():
    sym = (request.args.get("symbol") or "BTC-USDT").strip().upper()
    if "-" not in sym and sym.endswith("USDT"):
        sym = f"{sym[:-4]}-USDT"
    t = get_client().get_ticker(sym)
    return jsonify({"ok": True, "symbol": sym, "ticker": t or {}})


@app.route("/api/set-category", methods=["POST"])
def api_set_category():
    data = request.get_json(silent=True) or {}
    cat = (data.get("category") or "ALL").strip().upper()
    if cat not in ("ALL", "CRYPTO", "COMMODITY", "INDEX", "STOCK", "FOREX"):
        cat = "ALL"
    with STATE_LOCK:
        SYSTEM_STATE["active_category"] = cat
    return jsonify({"ok": True, "category": cat})


@app.route("/api/set-timeframe", methods=["POST"])
def api_set_timeframe():
    data = request.get_json(silent=True) or {}
    tf = (data.get("timeframe") or "15m").strip().lower()
    if tf not in ("1m", "5m", "15m", "1h", "4h", "1d"):
        tf = "15m"
    with STATE_LOCK:
        SYSTEM_STATE["timeframe"] = tf
    run_engine_cycle()
    return jsonify({"ok": True, "timeframe": tf})


@app.route("/api/set-min-invest", methods=["POST"])
def api_set_min_invest():
    data = request.get_json(silent=True) or {}
    val = max(1.0, float(data.get("min_invest_usdt") or 1.0))
    with STATE_LOCK:
        SYSTEM_STATE["min_invest_usdt"] = val
    return jsonify({"ok": True, "min_invest_usdt": val})


@app.route("/api/set-signal-filter", methods=["POST"])
def api_set_signal_filter():
    data = request.get_json(silent=True) or {}
    with STATE_LOCK:
        if "min_score" in data:
            SYSTEM_STATE["min_score"] = max(50, min(99, int(data["min_score"])))
        if "certainty_only" in data:
            SYSTEM_STATE["certainty_only"] = bool(data["certainty_only"])
    return jsonify({"ok": True, "min_score": SYSTEM_STATE["min_score"], "certainty_only": SYSTEM_STATE["certainty_only"]})


@app.route("/api/toggle-commander", methods=["POST"])
def api_toggle_commander():
    data = request.get_json(silent=True) or {}
    with STATE_LOCK:
        SYSTEM_STATE["commander_enabled"] = bool(data.get("enabled", not SYSTEM_STATE["commander_enabled"]))
    return jsonify({"ok": True, "enabled": SYSTEM_STATE["commander_enabled"]})


@app.route("/api/toggle-auto", methods=["POST"])
def api_toggle_auto():
    data = request.get_json(silent=True) or {}
    with STATE_LOCK:
        SYSTEM_STATE["auto_trade"] = bool(data.get("enabled", not SYSTEM_STATE["auto_trade"]))
    return jsonify({"ok": True, "enabled": SYSTEM_STATE["auto_trade"]})


@app.route("/api/toggle-tp-only", methods=["POST"])
def api_toggle_tp_only():
    data = request.get_json(silent=True) or {}
    with STATE_LOCK:
        SYSTEM_STATE["tp_only"] = bool(data.get("tp_only", not SYSTEM_STATE["tp_only"]))
    return jsonify({"ok": True, "tp_only": SYSTEM_STATE["tp_only"]})


@app.route("/api/toggle-anti-stall", methods=["POST"])
def api_toggle_anti_stall():
    data = request.get_json(silent=True) or {}
    with STATE_LOCK:
        SYSTEM_STATE["anti_stall"] = bool(data.get("anti_stall", not SYSTEM_STATE["anti_stall"]))
    return jsonify({"ok": True, "anti_stall": SYSTEM_STATE["anti_stall"]})


@app.route("/api/bingx-credentials", methods=["POST"])
def api_bingx_credentials():
    data = request.get_json(silent=True) or {}
    api_key = (data.get("api_key") or "").strip()
    secret_key = (data.get("secret_key") or "").strip()
    base_url = (data.get("base_url") or DEFAULT_BASE_URL).strip().rstrip("/")

    with STATE_LOCK:
        if api_key:
            SYSTEM_STATE["credentials"]["api_key"] = api_key
        if secret_key:
            SYSTEM_STATE["credentials"]["secret_key"] = secret_key
        SYSTEM_STATE["credentials"]["base_url"] = base_url
        SYSTEM_STATE["credentials"]["source"] = "UI"
        SYSTEM_STATE["account"]["env"] = "DEMO VST" if "vst" in base_url.lower() else "LIVE USDT-M"

    run_engine_cycle()
    return jsonify({"ok": True})


@app.route("/api/bingx-sync", methods=["POST"])
def api_bingx_sync():
    run_engine_cycle()
    with STATE_LOCK:
        err = SYSTEM_STATE["account"].get("error")
        ok = bool(SYSTEM_STATE["account"].get("connected")) and not err
    return jsonify({"ok": ok, "error": err or ""})


@app.route("/api/manual-order", methods=["POST"])
def api_manual_order():
    data = request.get_json(silent=True) or {}
    raw_sym = (data.get("symbol") or "BTC-USDT").strip().upper()
    direction = (data.get("direction") or "BUY").strip().upper()
    invest_usdt = float(data.get("invest_usdt") or 1.0)

    swap_sym = raw_sym
    if "-" not in swap_sym and swap_sym.endswith("USDT"):
        swap_sym = f"{swap_sym[:-4]}-USDT"

    with STATE_LOCK:
        equity = float(SYSTEM_STATE["account"].get("equity") or 0.0)
        positions = list(SYSTEM_STATE["account"].get("positions") or [])
        scanner = list(SYSTEM_STATE["scanner"])

    if len(positions) >= MAX_OPEN_POSITIONS:
        return jsonify({"ok": False, "error": "Limite massimo di 1 posizione aperta già raggiunto"})

    profile = get_capital_profile(equity if equity > 0 else invest_usdt, MEMORY_DATA.get("daily_adaptation"))
    ref = next((s for s in scanner if s["swapSymbol"].upper() == swap_sym or s["symbol"].upper() == raw_sym), None)
    ticker = get_client().get_ticker(swap_sym)
    price = float((ticker or {}).get("lastPrice") or (ticker or {}).get("markPrice") or (ref or {}).get("price") or 0.0)
    if price <= 0:
        return jsonify({"ok": False, "error": f"Prezzo non disponibile per {swap_sym}"})

    margin = max(1.0, invest_usdt, profile["margin_usdt"]) if equity > 0 else max(1.0, invest_usdt)
    qty = max(0.001, round((margin * profile["leverage"]) / price, 4))
    tp_price = round(price * (1.0 - profile["tp_pct"] if direction == "SELL" else 1.0 + profile["tp_pct"]), 6)
    sl_price = round(price * (1.0 + profile["sl_pct"] if direction == "SELL" else 1.0 - profile["sl_pct"]), 6)

    try:
        client = get_client()
        client.set_leverage(swap_sym, direction, profile["leverage"])
        order_res = client.place_market_order(swap_sym, direction, qty, tp_price, sl_price)
        add_log("EXEC", "MANUAL-ORDER", f"[1-POS ROI] {direction} {swap_sym} qty={qty} leva={profile['leverage']}x TP={tp_price} SL={sl_price}")
        run_engine_cycle()
        return jsonify({"ok": True, "order": order_res})
    except Exception as exc:
        add_log("ERROR", "MANUAL-ORDER", f"Errore {swap_sym}: {exc}")
        return jsonify({"ok": False, "error": str(exc)})


@app.route("/api/commander-close-winners", methods=["POST"])
def api_close_winners():
    with STATE_LOCK:
        positions = list(SYSTEM_STATE["account"].get("positions") or [])
    winners = [p for p in positions if float(p.get("pnl") or 0.0) > 0]
    client = get_client()
    closed = 0
    for p in winners:
        try:
            client.close_position(p["symbol"], p["side"], float(p["amt"]))
            closed += 1
        except Exception as exc:
            add_log("ERROR", "SNIPER-TP", f"Errore incasso {p['symbol']}: {exc}")
    if closed > 0:
        add_log("TP-GUARD", "SNIPER-TP", f"Incassate {closed} posizioni in profitto")
    run_engine_cycle()
    return jsonify({"ok": True, "closed": closed})


@app.route("/api/close-all", methods=["POST"])
def api_close_all():
    with STATE_LOCK:
        positions = list(SYSTEM_STATE["account"].get("positions") or [])
    client = get_client()
    closed = 0
    for p in positions:
        try:
            client.close_position(p["symbol"], p["side"], float(p["amt"]))
            closed += 1
        except Exception as exc:
            add_log("ERROR", "PANIC-CLOSE", f"Errore chiusura {p['symbol']}: {exc}")
    add_log("EXEC", "PANIC-CLOSE", f"Chiusura totale eseguita ({closed} posizioni)")
    run_engine_cycle()
    return jsonify({"ok": True, "closed": closed})


@app.route("/api/upload-robot-image", methods=["POST"])
def api_upload_robot_image():
    robot_id = (request.form.get("robot_id") or "").strip().upper()
    file = request.files.get("file")
    if not robot_id or not file:
        return jsonify({"ok": False, "error": "Robot ID o file mancante"})
    raw = file.read()
    if len(raw) > 2 * 1024 * 1024:
        return jsonify({"ok": False, "error": "Immagine troppo grande (max 2MB)"})
    mime = file.mimetype or "image/png"
    b64 = base64.b64encode(raw).decode("ascii")
    with STATE_LOCK:
        MEMORY_DATA.setdefault("robot_images", {})[robot_id] = f"data:{mime};base64,{b64}"
        save_memory(MEMORY_DATA)
    return jsonify({"ok": True})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=False)
