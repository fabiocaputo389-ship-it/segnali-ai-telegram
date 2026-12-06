import base64
from decimal import Decimal, InvalidOperation, ROUND_DOWN
import hashlib
import hmac
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from flask import Flask, jsonify, render_template, request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "templates"),
    static_folder=os.path.join(BASE_DIR, "static"),
)

BITGET_BASE_URL = os.environ.get("BITGET_BASE_URL", "https://api.bitget.com").rstrip("/")
DEFAULT_HOST = os.environ.get("HOST", "0.0.0.0")
DEFAULT_PORT = int(os.environ.get("PORT", "5000"))
MARKET_CACHE_TTL_SEC = float(os.environ.get("MARKET_CACHE_TTL_SEC", "2.0"))
CONTRACT_CACHE_TTL_SEC = float(os.environ.get("CONTRACT_CACHE_TTL_SEC", "300.0"))
DEFAULT_PRODUCT_TYPE = os.environ.get("BITGET_PRODUCT_TYPE", "USDT-FUTURES").strip().upper()
DEFAULT_MARGIN_COIN = os.environ.get("BITGET_MARGIN_COIN", "USDT").strip().upper()

_CACHE_LOCK = threading.Lock()
_TICKER_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_KLINES_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_CONTRACT_SPEC_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}

GRANULARITY_MAP: Dict[str, str] = {
    "1m": "1m",
    "5m": "5m",
    "15m": "15m",
    "30m": "30m",
    "1h": "1H",
    "4h": "4H",
    "1d": "1D",
}


def normalize_symbol(raw_symbol: str) -> str:
    sym = (raw_symbol or "BTCUSDT").strip().upper().replace("-", "").replace("_", "").replace("/", "")
    if not sym.endswith("USDT") and len(sym) >= 2:
        sym = f"{sym}USDT"
    return sym


def map_granularity(raw_interval: str) -> str:
    iv = (raw_interval or "1h").strip()
    return GRANULARITY_MAP.get(iv.lower(), iv)


def _to_decimal(val: Any, default: str = "0") -> Decimal:
    if val is None:
        return Decimal(default)
    s = str(val).strip()
    if not s:
        return Decimal(default)
    try:
        d = Decimal(s)
        if d.is_nan() or d.is_infinite():
            return Decimal(default)
        return d
    except InvalidOperation:
        return Decimal(default)


def format_decimal_step(value: float, decimals: int, step_multiplier: int = 1) -> str:
    dec_places = max(0, min(12, int(decimals)))
    step_mult = max(1, int(step_multiplier))
    val_dec = _to_decimal(value, "0")
    if val_dec <= 0:
        return "0"

    quantum = Decimal("1") if dec_places == 0 else Decimal(f"1e-{dec_places}")
    step_size = quantum * Decimal(step_mult)
    floored = (val_dec / step_size).to_integral_value(rounding=ROUND_DOWN) * step_size
    if floored <= 0:
        floored = step_size

    if dec_places == 0:
        return str(int(floored))
    text = f"{floored:.{dec_places}f}"
    return text


def format_qty_for_price(qty: float, decimals: Optional[int] = None, step_multiplier: int = 1) -> str:
    if qty <= 0:
        return "0.001"
    if decimals is not None:
        formatted = format_decimal_step(qty, decimals, step_multiplier).rstrip("0").rstrip(".")
        return formatted if formatted else "0.0001"
    if qty >= 100:
        dec = 2
    elif qty >= 1:
        dec = 4
    elif qty >= 0.01:
        dec = 5
    else:
        dec = 6
    formatted = f"{qty:.{dec}f}".rstrip("0").rstrip(".")
    return formatted if formatted else "0.0001"


def format_price_for_value(price: float, decimals: Optional[int] = None, step_multiplier: int = 1) -> str:
    if decimals is not None:
        return format_decimal_step(price, decimals, step_multiplier)
    if price >= 1000:
        return f"{price:.2f}"
    if price >= 10:
        return f"{price:.4f}"
    if price >= 0.1:
        return f"{price:.5f}"
    return f"{price:.6f}"


def get_contract_spec(symbol: str, market: str = "SWAP") -> Dict[str, Any]:
    sym = normalize_symbol(symbol)
    mkt = (market or "SWAP").strip().upper()
    cache_key = f"{mkt}:{sym}"
    now = time.time()

    with _CACHE_LOCK:
        cached = _CONTRACT_SPEC_CACHE.get(cache_key)
        if cached and (now - cached[0]) <= CONTRACT_CACHE_TTL_SEC:
            return dict(cached[1])

    spec: Dict[str, Any] = {
        "pricePlace": None,
        "priceEndStep": 1,
        "volumePlace": None,
        "sizeMultiplier": 1,
        "quotePrecision": 2,
    }

    q_sym = urllib.parse.quote(sym)
    if mkt == "SWAP":
        url = f"{BITGET_BASE_URL}/api/v2/mix/market/contracts?productType={DEFAULT_PRODUCT_TYPE}&symbol={q_sym}"
        _, payload = http_get_json(url)
        if str(payload.get("code", "")) in ("00000", "0"):
            raw_list = payload.get("data") if isinstance(payload.get("data"), list) else []
            for item in raw_list:
                if not isinstance(item, dict):
                    continue
                if str(item.get("symbol") or "").upper() == sym or len(raw_list) == 1:
                    if item.get("pricePlace") is not None and str(item.get("pricePlace")).strip() != "":
                        try:
                            spec["pricePlace"] = int(item["pricePlace"])
                        except Exception:
                            pass
                    if item.get("priceEndStep") is not None and str(item.get("priceEndStep")).strip() != "":
                        try:
                            spec["priceEndStep"] = max(1, int(item["priceEndStep"]))
                        except Exception:
                            pass
                    if item.get("volumePlace") is not None and str(item.get("volumePlace")).strip() != "":
                        try:
                            spec["volumePlace"] = int(item["volumePlace"])
                        except Exception:
                            pass
                    if item.get("sizeMultiplier") is not None and str(item.get("sizeMultiplier")).strip() != "":
                        try:
                            sm = _to_decimal(item["sizeMultiplier"], "1")
                            if sm > 0:
                                spec["sizeMultiplier"] = float(sm)
                        except Exception:
                            pass
                    break
    else:
        url = f"{BITGET_BASE_URL}/api/v2/spot/public/symbols?symbol={q_sym}"
        _, payload = http_get_json(url)
        if str(payload.get("code", "")) in ("00000", "0"):
            raw_list = payload.get("data") if isinstance(payload.get("data"), list) else []
            for item in raw_list:
                if not isinstance(item, dict):
                    continue
                if str(item.get("symbol") or "").upper() == sym or len(raw_list) == 1:
                    if item.get("pricePrecision") is not None and str(item.get("pricePrecision")).strip() != "":
                        try:
                            spec["pricePlace"] = int(item["pricePrecision"])
                        except Exception:
                            pass
                    if item.get("quantityPrecision") is not None and str(item.get("quantityPrecision")).strip() != "":
                        try:
                            spec["volumePlace"] = int(item["quantityPrecision"])
                        except Exception:
                            pass
                    if item.get("quotePrecision") is not None and str(item.get("quotePrecision")).strip() != "":
                        try:
                            spec["quotePrecision"] = max(0, int(item["quotePrecision"]))
                        except Exception:
                            pass
                    break

    with _CACHE_LOCK:
        _CONTRACT_SPEC_CACHE[cache_key] = (now, spec)
    return dict(spec)


def get_credentials() -> Tuple[str, str, str]:
    api_key = (
        request.headers.get("X-BX-APIKEY")
        or request.headers.get("ACCESS-KEY")
        or request.args.get("apiKey")
        or os.environ.get("BITGET_API_KEY")
        or ""
    ).strip()
    api_secret = (
        request.headers.get("X-BX-APISECRET")
        or request.args.get("apiSecret")
        or os.environ.get("BITGET_API_SECRET")
        or ""
    ).strip()
    passphrase = (
        request.headers.get("X-BX-PASSPHRASE")
        or request.headers.get("ACCESS-PASSPHRASE")
        or request.args.get("passphrase")
        or os.environ.get("BITGET_PASSPHRASE")
        or ""
    ).strip()
    return api_key, api_secret, passphrase


def sign_bitget(timestamp_ms: str, method: str, request_path: str, query_string: str, body_str: str, secret: str) -> str:
    clean_secret = (secret or "").strip()
    q_part = f"?{query_string}" if query_string else ""
    b_part = body_str or ""
    pre_hash = f"{timestamp_ms}{method.upper()}{request_path}{q_part}{b_part}"
    digest = hmac.new(
        clean_secret.encode("utf-8"),
        pre_hash.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.b64encode(digest).decode("utf-8")


def http_get_json(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 10,
) -> Tuple[int, Dict[str, Any]]:
    req_headers = {"User-Agent": "HodlieBitgetDashboard/10.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            body = resp.read().decode("utf-8", errors="replace")
            return status, json.loads(body) if body else {}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        try:
            parsed = json.loads(body) if body else {}
        except Exception:
            parsed = {"msg": body or str(e)}
        return e.code, {
            "code": parsed.get("code", -1),
            "msg": parsed.get("msg") or str(e),
            "data": parsed.get("data"),
        }
    except Exception as e:
        return 502, {"code": -1, "msg": str(e), "error": str(e)}


def bitget_signed_request(
    method: str,
    request_path: str,
    query_params: Optional[Dict[str, Any]],
    body_params: Optional[Dict[str, Any]],
    api_key: str,
    api_secret: str,
    passphrase: str,
    timeout: int = 12,
) -> Tuple[int, Dict[str, Any]]:
    clean_key = (api_key or "").strip()
    clean_secret = (api_secret or "").strip()
    clean_pass = (passphrase or "").strip()
    m = method.upper()
    ts_ms = str(int(time.time() * 1000))

    clean_q: Dict[str, str] = {}
    for k, v in (query_params or {}).items():
        if v is not None and str(v) != "":
            clean_q[str(k)] = str(v)
    query_string = urllib.parse.urlencode(sorted(clean_q.items()))

    body_str = ""
    if m == "POST":
        clean_b: Dict[str, Any] = {}
        for k, v in (body_params or {}).items():
            if v is not None and str(v) != "":
                clean_b[str(k)] = v
        body_str = json.dumps(clean_b, separators=(",", ":")) if clean_b else "{}"

    sign_b64 = sign_bitget(ts_ms, m, request_path, query_string, body_str, clean_secret)
    url = f"{BITGET_BASE_URL}{request_path}" + (f"?{query_string}" if query_string else "")

    headers = {
        "ACCESS-KEY": clean_key,
        "ACCESS-SIGN": sign_b64,
        "ACCESS-TIMESTAMP": ts_ms,
        "ACCESS-PASSPHRASE": clean_pass,
        "Content-Type": "application/json",
        "locale": "en-US",
        "User-Agent": "HodlieBitgetDashboard/10.0",
    }
    data_bytes = body_str.encode("utf-8") if m == "POST" else None
    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=m)

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            body = resp.read().decode("utf-8", errors="replace")
            return status, json.loads(body) if body else {}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        try:
            parsed = json.loads(body) if body else {}
        except Exception:
            parsed = {"msg": body or str(e)}
        return e.code, {
            "code": parsed.get("code", -1),
            "msg": parsed.get("msg") or parsed.get("message") or str(e),
            "data": parsed.get("data"),
        }
    except Exception as e:
        return 502, {"code": -1, "msg": str(e), "error": str(e)}


def fetch_ticker_data(symbol: str, market: str, force: bool = False) -> Dict[str, Any]:
    sym = normalize_symbol(symbol)
    mkt = (market or "SPOT").strip().upper()
    cache_key = f"{mkt}:{sym}"
    now = time.time()

    if not force and MARKET_CACHE_TTL_SEC > 0:
        with _CACHE_LOCK:
            cached = _TICKER_CACHE.get(cache_key)
            if cached and (now - cached[0]) <= MARKET_CACHE_TTL_SEC:
                return dict(cached[1])

    q_sym = urllib.parse.quote(sym)
    if mkt == "SWAP":
        urls = [
            f"{BITGET_BASE_URL}/api/v2/mix/market/ticker?symbol={q_sym}&productType={DEFAULT_PRODUCT_TYPE}",
            f"{BITGET_BASE_URL}/api/v2/spot/market/tickers?symbol={q_sym}",
        ]
    else:
        urls = [
            f"{BITGET_BASE_URL}/api/v2/spot/market/tickers?symbol={q_sym}",
            f"{BITGET_BASE_URL}/api/v2/mix/market/ticker?symbol={q_sym}&productType={DEFAULT_PRODUCT_TYPE}",
        ]

    last_err = "Simbolo non trovato su Bitget"
    for url in urls:
        _, payload = http_get_json(url)
        if str(payload.get("code", "")) == "00000" or str(payload.get("code", "")) == "0":
            raw_data = payload.get("data")
            entry: Dict[str, Any] = {}
            if isinstance(raw_data, list) and raw_data:
                entry = raw_data[0] if isinstance(raw_data[0], dict) else {}
            elif isinstance(raw_data, dict):
                entry = raw_data

            price_val = entry.get("lastPr") or entry.get("lastPrice") or entry.get("close") or 0
            chg_raw = entry.get("change24h") or entry.get("priceChangePercent") or "0"
            chg_clean = str(chg_raw).replace("%", "").strip()
            try:
                price_num = float(price_val)
            except Exception:
                price_num = 0.0
            try:
                chg_num = float(chg_clean)
                if -1.0 <= chg_num <= 1.0 and "%" not in str(chg_raw):
                    chg_num = chg_num * 100.0
            except Exception:
                chg_num = 0.0

            if price_num > 0:
                ts_now = time.time()
                res = {
                    "code": 0,
                    "symbol": sym,
                    "market": mkt,
                    "price": price_num,
                    "priceChangePercent": round(chg_num, 4),
                    "ts": int(ts_now * 1000),
                }
                with _CACHE_LOCK:
                    _TICKER_CACHE[cache_key] = (ts_now, res)
                return dict(res)
        elif payload.get("msg"):
            last_err = str(payload.get("msg"))

    return {"code": -1, "msg": last_err, "error": last_err, "symbol": sym, "market": mkt}


def fetch_klines_data(
    symbol: str,
    interval: str,
    market: str,
    limit: int = 36,
    force: bool = False,
) -> Dict[str, Any]:
    sym = normalize_symbol(symbol)
    mkt = (market or "SPOT").strip().upper()
    gran = map_granularity(interval or "1h")
    lim = max(5, min(200, int(limit or 36)))
    cache_key = f"{mkt}:{sym}:{gran}:{lim}"
    now = time.time()

    if not force and MARKET_CACHE_TTL_SEC > 0:
        with _CACHE_LOCK:
            cached = _KLINES_CACHE.get(cache_key)
            if cached and (now - cached[0]) <= MARKET_CACHE_TTL_SEC:
                return dict(cached[1])

    q_sym = urllib.parse.quote(sym)
    q_gran = urllib.parse.quote(gran)
    if mkt == "SWAP":
        urls = [
            f"{BITGET_BASE_URL}/api/v2/mix/market/candles?symbol={q_sym}&productType={DEFAULT_PRODUCT_TYPE}&granularity={q_gran}&limit={lim}",
            f"{BITGET_BASE_URL}/api/v2/spot/market/candles?symbol={q_sym}&granularity={q_gran}&limit={lim}",
        ]
    else:
        urls = [
            f"{BITGET_BASE_URL}/api/v2/spot/market/candles?symbol={q_sym}&granularity={q_gran}&limit={lim}",
            f"{BITGET_BASE_URL}/api/v2/mix/market/candles?symbol={q_sym}&productType={DEFAULT_PRODUCT_TYPE}&granularity={q_gran}&limit={lim}",
        ]

    last_err = "Klines non disponibili su Bitget"
    for url in urls:
        _, payload = http_get_json(url)
        if (str(payload.get("code", "")) == "00000" or str(payload.get("code", "")) == "0") and isinstance(payload.get("data"), list):
            normalized: List[Dict[str, float]] = []
            for item in payload["data"]:
                if isinstance(item, dict):
                    o = float(item.get("open") or item.get("openPrice") or 0)
                    c = float(item.get("close") or item.get("closePrice") or 0)
                elif isinstance(item, (list, tuple)) and len(item) >= 5:
                    o = float(item[1] or 0)
                    c = float(item[4] or 0)
                else:
                    continue
                if c > 0:
                    normalized.append({"open": o, "close": c})
            if normalized:
                latest_tick = fetch_ticker_data(sym, mkt, force=force)
                live_px = float(latest_tick.get("price") or 0)
                if live_px > 0:
                    normalized[-1]["close"] = live_px
                ts_now = time.time()
                res = {
                    "code": 0,
                    "symbol": sym,
                    "market": mkt,
                    "interval": interval,
                    "ts": int(ts_now * 1000),
                    "data": normalized,
                }
                with _CACHE_LOCK:
                    _KLINES_CACHE[cache_key] = (ts_now, res)
                return dict(res)
        elif payload.get("msg"):
            last_err = str(payload.get("msg"))

    return {"code": -1, "msg": last_err, "error": last_err, "data": []}


@app.after_request
def set_no_cache_headers(resp):
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        resp.headers["Pragma"] = "no-cache"
    return resp


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/health")
def health():
    return jsonify({
        "status": "ok",
        "exchange": "bitget",
        "version": "10.0",
        "base_url": BITGET_BASE_URL,
        "ts": int(time.time() * 1000),
    })


@app.route("/api/bitget/ticker")
@app.route("/api/bingx/ticker")
def api_ticker():
    symbol = request.args.get("symbol", "BTCUSDT")
    market = request.args.get("market", "SPOT")
    force = str(request.args.get("force", "")).strip().lower() in ("1", "true", "yes")
    res = fetch_ticker_data(symbol, market, force=force)
    code_http = 200 if str(res.get("code")) == "0" else 400
    return jsonify(res), code_http


@app.route("/api/bitget/klines")
@app.route("/api/bingx/klines")
def api_klines():
    symbol = request.args.get("symbol", "BTCUSDT")
    interval = request.args.get("interval", "1h")
    market = request.args.get("market", "SPOT")
    limit = request.args.get("limit", "36")
    force = str(request.args.get("force", "")).strip().lower() in ("1", "true", "yes")
    res = fetch_klines_data(symbol, interval, market, int(limit or 36), force=force)
    code_http = 200 if str(res.get("code")) == "0" else 400
    return jsonify(res), code_http


@app.route("/api/bitget/account")
@app.route("/api/bingx/account")
def api_account():
    api_key, api_secret, passphrase = get_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "msg": "API Key o Secret Key Bitget mancante"}), 400

    status, payload = bitget_signed_request(
        "GET",
        "/api/v2/mix/account/accounts",
        {"productType": DEFAULT_PRODUCT_TYPE},
        None,
        api_key,
        api_secret,
        passphrase,
    )
    if status == 200 and str(payload.get("code", "")) == "00000":
        raw_list = payload.get("data") if isinstance(payload.get("data"), list) else []
        mapped = []
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            coin = str(item.get("marginCoin") or "USDT").upper()
            eq = float(item.get("accountEquity") or item.get("usdtEquity") or item.get("available") or 0)
            avail = float(item.get("available") or item.get("crossedMaxAvailable") or eq)
            used = float(item.get("locked") or item.get("isolatedMargin") or 0)
            upnl = float(item.get("unrealizedPL") or 0)
            mapped.append({
                "asset": coin,
                "balance": eq,
                "availableMargin": avail,
                "usedMargin": used,
                "unrealizedProfit": upnl,
            })
        return jsonify({"code": 0, "msg": "success", "data": mapped}), 200

    return jsonify({"code": -1, "msg": payload.get("msg") or "Errore account Bitget", "data": payload.get("data")}), (200 if status == 200 else status)


@app.route("/api/bitget/positions")
@app.route("/api/bingx/positions")
def api_positions():
    api_key, api_secret, passphrase = get_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "msg": "API Key o Secret Key Bitget mancante"}), 400

    status, payload = bitget_signed_request(
        "GET",
        "/api/v2/mix/position/all-position",
        {"productType": DEFAULT_PRODUCT_TYPE, "marginCoin": DEFAULT_MARGIN_COIN},
        None,
        api_key,
        api_secret,
        passphrase,
    )
    if status == 200 and str(payload.get("code", "")) == "00000":
        raw_list = payload.get("data") if isinstance(payload.get("data"), list) else []
        mapped = []
        for p in raw_list:
            if not isinstance(p, dict):
                continue
            total = float(p.get("total") or p.get("available") or 0)
            if total <= 0:
                continue
            hold_side = str(p.get("holdSide") or "long").upper()
            mapped.append({
                "symbol": str(p.get("symbol") or "").upper(),
                "positionSide": "SHORT" if hold_side == "SHORT" else "LONG",
                "positionAmt": total if hold_side != "SHORT" else -total,
                "avgPrice": float(p.get("openPriceAvg") or 0),
                "unrealizedProfit": float(p.get("unrealizedPL") or 0),
            })
        return jsonify({"code": 0, "msg": "success", "data": mapped}), 200

    return jsonify({"code": -1, "msg": payload.get("msg") or "Errore posizioni Bitget", "data": payload.get("data")}), (200 if status == 200 else status)


@app.route("/api/bitget/spot/balance")
@app.route("/api/bingx/spot/balance")
def api_spot_balance():
    api_key, api_secret, passphrase = get_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "msg": "API Key o Secret Key Bitget mancante"}), 400

    status, payload = bitget_signed_request(
        "GET",
        "/api/v2/spot/account/assets",
        {},
        None,
        api_key,
        api_secret,
        passphrase,
    )
    if status == 200 and str(payload.get("code", "")) == "00000":
        raw_list = payload.get("data") if isinstance(payload.get("data"), list) else []
        balances = []
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            balances.append({
                "asset": str(item.get("coin") or "").upper(),
                "free": float(item.get("available") or 0),
                "locked": float(item.get("locked") or 0),
            })
        return jsonify({"code": 0, "msg": "success", "data": {"balances": balances}}), 200

    return jsonify({"code": -1, "msg": payload.get("msg") or "Errore saldo SPOT Bitget", "data": payload.get("data")}), (200 if status == 200 else status)


@app.route("/api/bitget/order", methods=["POST"])
@app.route("/api/bingx/order", methods=["POST"])
def api_order():
    api_key, api_secret, passphrase = get_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "msg": "API Key o Secret Key Bitget mancante"}), 400

    body = request.get_json(silent=True) or {}
    market = str(body.get("market") or "SPOT").strip().upper()
    symbol = normalize_symbol(str(body.get("symbol") or "BTCUSDT"))
    position_side = str(body.get("positionSide") or "LONG").strip().upper()
    raw_side = str(body.get("side") or "").strip().upper()
    side = (raw_side if raw_side in ("BUY", "SELL") else ("SELL" if position_side == "SHORT" else "BUY")).lower()

    margin_usdt = float(body.get("marginUsdt") or 10.0)
    leverage = max(1, min(125, int(body.get("leverage") or 1)))
    tp_pct = body.get("tpPct")
    sl_pct = body.get("slPct")

    if margin_usdt <= 0:
        return jsonify({"code": -1, "msg": "Importo USDT non valido"}), 400

    if market == "SPOT":
        spot_spec = get_contract_spec(symbol, "SPOT")
        q_prec = int(spot_spec.get("quotePrecision") if spot_spec.get("quotePrecision") is not None else 2)
        v_place = spot_spec.get("volumePlace")
        spot_body: Dict[str, Any] = {
            "symbol": symbol,
            "side": side,
            "orderType": "market",
            "force": "gtc",
        }
        if side == "buy":
            spot_body["size"] = format_decimal_step(margin_usdt, q_prec, 1).rstrip("0").rstrip(".") or f"{margin_usdt:.2f}"
        else:
            ticker = fetch_ticker_data(symbol, "SPOT", force=True)
            px = float(ticker.get("price") or 0)
            if px <= 0:
                return jsonify({"code": -1, "msg": f"Prezzo SPOT non disponibile per {symbol}"}), 400
            spot_body["size"] = format_qty_for_price(margin_usdt / px, decimals=v_place)

        status, payload = bitget_signed_request("POST", "/api/v2/spot/trade/place-order", None, spot_body, api_key, api_secret, passphrase)
        if status == 200 and str(payload.get("code", "")) == "00000":
            return jsonify({"code": 0, "msg": "success", "data": payload.get("data")}), 200
        return jsonify({"code": -1, "msg": payload.get("msg") or "Ordine SPOT rifiutato", "data": payload.get("data")}), (200 if status == 200 else status)

    bitget_signed_request(
        "POST",
        "/api/v2/mix/account/set-leverage",
        None,
        {
            "symbol": symbol,
            "productType": DEFAULT_PRODUCT_TYPE,
            "marginCoin": DEFAULT_MARGIN_COIN,
            "leverage": str(leverage),
            "holdSide": "short" if position_side == "SHORT" else "long",
        },
        api_key,
        api_secret,
        passphrase,
    )

    ticker = fetch_ticker_data(symbol, "SWAP", force=True)
    px = float(ticker.get("price") or 0)
    if px <= 0:
        return jsonify({"code": -1, "msg": f"Prezzo SWAP non disponibile per {symbol}"}), 400

    spec = get_contract_spec(symbol, "SWAP")
    price_place = spec.get("pricePlace")
    price_step = int(spec.get("priceEndStep") or 1)
    vol_place = spec.get("volumePlace")
    size_mult = float(spec.get("sizeMultiplier") or 1)

    notional_usdt = margin_usdt * leverage
    raw_qty = (notional_usdt / px) * size_mult
    qty_str = format_qty_for_price(raw_qty, decimals=vol_place)

    mix_body: Dict[str, Any] = {
        "symbol": symbol,
        "productType": DEFAULT_PRODUCT_TYPE,
        "marginMode": "crossed",
        "marginCoin": DEFAULT_MARGIN_COIN,
        "side": side,
        "orderType": "market",
        "size": qty_str,
        "force": "gtc",
    }

    try:
        tp_f = float(tp_pct) if tp_pct is not None else None
        sl_f = float(sl_pct) if sl_pct is not None else None
    except Exception:
        tp_f, sl_f = None, None

    is_short = position_side == "SHORT" or side == "sell"
    if tp_f and tp_f > 0:
        tp_price = px * (1.0 - tp_f / 100.0) if is_short else px * (1.0 + tp_f / 100.0)
        mix_body["presetStopSurplusPrice"] = format_price_for_value(tp_price, decimals=price_place, step_multiplier=price_step)
    if sl_f and sl_f > 0:
        sl_price = px * (1.0 + sl_f / 100.0) if is_short else px * (1.0 - sl_f / 100.0)
        mix_body["presetStopLossPrice"] = format_price_for_value(sl_price, decimals=price_place, step_multiplier=price_step)

    status, payload = bitget_signed_request("POST", "/api/v2/mix/order/place-order", None, mix_body, api_key, api_secret, passphrase)
    if status == 200 and str(payload.get("code", "")) == "00000":
        return jsonify({"code": 0, "msg": "success", "data": payload.get("data")}), 200
    return jsonify({"code": -1, "msg": payload.get("msg") or "Ordine SWAP rifiutato", "data": payload.get("data")}), (200 if status == 200 else status)


@app.route("/api/bitget/close", methods=["POST"])
@app.route("/api/bingx/close", methods=["POST"])
def api_close():
    api_key, api_secret, passphrase = get_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "msg": "API Key o Secret Key Bitget mancante"}), 400

    body = request.get_json(silent=True) or {}
    symbol = normalize_symbol(str(body.get("symbol") or ""))
    position_side = str(body.get("positionSide") or "LONG").strip().upper()
    quantity = body.get("quantity")

    if not symbol:
        return jsonify({"code": -1, "msg": "Simbolo mancante per la chiusura"}), 400

    close_body: Dict[str, Any] = {
        "symbol": symbol,
        "productType": DEFAULT_PRODUCT_TYPE,
        "marginCoin": DEFAULT_MARGIN_COIN,
        "holdSide": "short" if position_side == "SHORT" else "long",
    }
    if quantity:
        close_body["size"] = str(quantity).strip()

    status, payload = bitget_signed_request("POST", "/api/v2/mix/order/close-positions", None, close_body, api_key, api_secret, passphrase)
    if status == 200 and str(payload.get("code", "")) == "00000":
        return jsonify({"code": 0, "msg": "success", "data": payload.get("data")}), 200
    return jsonify({"code": -1, "msg": payload.get("msg") or "Chiusura posizione Bitget rifiutata", "data": payload.get("data")}), (200 if status == 200 else status)


if __name__ == "__main__":
    app.run(host=DEFAULT_HOST, port=DEFAULT_PORT, debug=False)
