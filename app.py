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

BINGX_BASE_URL = os.environ.get("BINGX_BASE_URL", "https://open-api.bingx.com").rstrip("/")
DEFAULT_HOST = os.environ.get("HOST", "0.0.0.0")
DEFAULT_PORT = int(os.environ.get("PORT", "5000"))
MARKET_CACHE_TTL_SEC = float(os.environ.get("MARKET_CACHE_TTL_SEC", "2.0"))
RECV_WINDOW_MS = int(os.environ.get("BINGX_RECV_WINDOW", "10000"))

_CACHE_LOCK = threading.Lock()
_TICKER_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_KLINES_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}

SYMBOL_ALIASES: Dict[str, str] = {
    "BTC-USDT": "BTC-USDT",
    "ETH-USDT": "ETH-USDT",
    "SOL-USDT": "SOL-USDT",
    "XRP-USDT": "XRP-USDT",
    "AAPL-USDT": "AAPL-USDT",
    "TSLA-USDT": "TSLA-USDT",
    "NVDA-USDT": "NVDA-USDT",
    "XAU-USDT": "XAU-USDT",
    "XAG-USDT": "XAG-USDT",
    "WTI-USDT": "WTI-USDT",
    "SPX-USDT": "SPX-USDT",
    "EUR-USDT": "EUR-USDT",
}


def normalize_symbol(raw_symbol: str) -> str:
    sym = (raw_symbol or "BTC-USDT").strip().upper().replace("_", "-").replace("/", "-")
    if "-" not in sym and sym.endswith("USDT") and len(sym) > 4:
        sym = f"{sym[:-4]}-USDT"
    return SYMBOL_ALIASES.get(sym, sym)


def format_qty_for_price(qty: float) -> str:
    if qty <= 0:
        return "0.001"
    if qty >= 100:
        decimals = 2
    elif qty >= 1:
        decimals = 4
    elif qty >= 0.01:
        decimals = 5
    else:
        decimals = 6
    formatted = f"{qty:.{decimals}f}".rstrip("0").rstrip(".")
    return formatted if formatted else "0.0001"


def format_price_for_value(price: float) -> float:
    if price >= 1000:
        return round(price, 2)
    if price >= 10:
        return round(price, 4)
    if price >= 0.1:
        return round(price, 5)
    return round(price, 6)


def get_credentials() -> Tuple[str, str]:
    api_key = (
        request.headers.get("X-BX-APIKEY")
        or request.args.get("apiKey")
        or os.environ.get("BINGX_API_KEY")
        or ""
    ).strip()
    api_secret = (
        request.headers.get("X-BX-APISECRET")
        or request.args.get("apiSecret")
        or os.environ.get("BINGX_API_SECRET")
        or ""
    ).strip()
    return api_key, api_secret


def sign_query(params: Dict[str, Any], secret: str) -> str:
    clean: Dict[str, str] = {}
    for k, v in params.items():
        if v is not None and v != "":
            clean[str(k)] = str(v)
    clean["recvWindow"] = str(RECV_WINDOW_MS)
    clean["timestamp"] = str(int(time.time() * 1000))
    query_str = urllib.parse.urlencode(sorted(clean.items()))
    signature = hmac.new(
        secret.encode("utf-8"),
        query_str.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{query_str}&signature={signature}"


def http_get_json(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 10,
) -> Tuple[int, Dict[str, Any]]:
    req_headers = {"User-Agent": "HodlieDashboard/9.8"}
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


def http_signed_request(
    method: str,
    path: str,
    params: Optional[Dict[str, Any]],
    api_key: str,
    api_secret: str,
    timeout: int = 12,
) -> Tuple[int, Dict[str, Any]]:
    signed_qs = sign_query(params or {}, api_secret)
    url = f"{BINGX_BASE_URL}{path}?{signed_qs}"
    headers = {
        "X-BX-APIKEY": api_key,
        "Content-Type": "application/json",
        "User-Agent": "HodlieDashboard/9.8",
    }
    req = urllib.request.Request(url, headers=headers, method=method.upper())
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

    encoded_sym = urllib.parse.quote(sym)

    if mkt == "SWAP":
        urls = [
            f"{BINGX_BASE_URL}/openApi/swap/v2/quote/ticker?symbol={encoded_sym}",
            f"{BINGX_BASE_URL}/openApi/spot/v1/ticker/24hr?symbol={encoded_sym}",
        ]
    else:
        urls = [
            f"{BINGX_BASE_URL}/openApi/spot/v1/ticker/24hr?symbol={encoded_sym}",
            f"{BINGX_BASE_URL}/openApi/swap/v2/quote/ticker?symbol={encoded_sym}",
        ]

    last_err = "Simbolo non trovato su BingX"
    for url in urls:
        _, payload = http_get_json(url)
        if str(payload.get("code", "")) == "0":
            raw_data = payload.get("data")
            entry: Dict[str, Any] = {}
            if isinstance(raw_data, list) and raw_data:
                entry = raw_data[0] if isinstance(raw_data[0], dict) else {}
            elif isinstance(raw_data, dict):
                entry = raw_data

            price_val = entry.get("lastPrice") or entry.get("price") or entry.get("close") or 0
            chg_raw = entry.get("priceChangePercent") or entry.get("changePercent") or "0"
            chg_clean = str(chg_raw).replace("%", "").strip()
            try:
                price_num = float(price_val)
            except Exception:
                price_num = 0.0
            try:
                chg_num = float(chg_clean)
            except Exception:
                chg_num = 0.0

            if price_num > 0:
                ts_now = time.time()
                res = {
                    "code": 0,
                    "symbol": sym,
                    "market": mkt,
                    "price": price_num,
                    "priceChangePercent": chg_num,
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
    iv = (interval or "1h").strip()
    lim = max(5, min(200, int(limit or 36)))
    cache_key = f"{mkt}:{sym}:{iv}:{lim}"
    now = time.time()

    if not force and MARKET_CACHE_TTL_SEC > 0:
        with _CACHE_LOCK:
            cached = _KLINES_CACHE.get(cache_key)
            if cached and (now - cached[0]) <= MARKET_CACHE_TTL_SEC:
                return dict(cached[1])

    encoded_sym = urllib.parse.quote(sym)
    encoded_iv = urllib.parse.quote(iv)

    if mkt == "SWAP":
        urls = [
            f"{BINGX_BASE_URL}/openApi/swap/v3/quote/klines?symbol={encoded_sym}&interval={encoded_iv}&limit={lim}",
            f"{BINGX_BASE_URL}/openApi/swap/v2/quote/klines?symbol={encoded_sym}&interval={encoded_iv}&limit={lim}",
            f"{BINGX_BASE_URL}/openApi/spot/v1/market/kline?symbol={encoded_sym}&interval={encoded_iv}&limit={lim}",
        ]
    else:
        urls = [
            f"{BINGX_BASE_URL}/openApi/spot/v1/market/kline?symbol={encoded_sym}&interval={encoded_iv}&limit={lim}",
            f"{BINGX_BASE_URL}/openApi/swap/v3/quote/klines?symbol={encoded_sym}&interval={encoded_iv}&limit={lim}",
        ]

    last_err = "Klines non disponibili"
    for url in urls:
        _, payload = http_get_json(url)
        if str(payload.get("code", "")) == "0" and isinstance(payload.get("data"), list):
            normalized: List[Dict[str, float]] = []
            for item in payload["data"]:
                if isinstance(item, dict):
                    o = float(item.get("open") or 0)
                    c = float(item.get("close") or 0)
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
                    "interval": iv,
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
        "version": "9.8",
        "base_url": BINGX_BASE_URL,
        "cache_ttl_sec": MARKET_CACHE_TTL_SEC,
        "ts": int(time.time() * 1000),
    })


@app.route("/api/bingx/ticker")
def api_ticker():
    symbol = request.args.get("symbol", "BTC-USDT")
    market = request.args.get("market", "SPOT")
    force = str(request.args.get("force", "")).strip().lower() in ("1", "true", "yes")
    res = fetch_ticker_data(symbol, market, force=force)
    code_http = 200 if str(res.get("code")) == "0" else 400
    return jsonify(res), code_http


@app.route("/api/bingx/klines")
def api_klines():
    symbol = request.args.get("symbol", "BTC-USDT")
    interval = request.args.get("interval", "1h")
    market = request.args.get("market", "SPOT")
    limit = request.args.get("limit", "36")
    force = str(request.args.get("force", "")).strip().lower() in ("1", "true", "yes")
    res = fetch_klines_data(symbol, interval, market, int(limit or 36), force=force)
    code_http = 200 if str(res.get("code")) == "0" else 400
    return jsonify(res), code_http


@app.route("/api/bingx/account")
def api_account():
    api_key, api_secret = get_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "msg": "API Key o Secret Key mancante"}), 400

    status, payload = http_signed_request("GET", "/openApi/swap/v2/user/balance", {}, api_key, api_secret)
    if status == 200 and str(payload.get("code", "")) == "0":
        raw_data = payload.get("data")
        if isinstance(raw_data, dict) and isinstance(raw_data.get("balance"), dict):
            payload["data"] = [raw_data["balance"]]
        elif isinstance(raw_data, dict) and "asset" in raw_data:
            payload["data"] = [raw_data]
        return jsonify(payload), 200

    st_std, pay_std = http_signed_request("GET", "/openApi/contract/v1/balance", {}, api_key, api_secret)
    if st_std == 200 and str(pay_std.get("code", "")) == "0":
        return jsonify(pay_std), 200

    return jsonify(payload), (200 if status == 200 else status)


@app.route("/api/bingx/positions")
def api_positions():
    api_key, api_secret = get_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "msg": "API Key o Secret Key mancante"}), 400
    status, payload = http_signed_request("GET", "/openApi/swap/v2/user/positions", {}, api_key, api_secret)
    return jsonify(payload), (200 if status == 200 else status)


@app.route("/api/bingx/spot/balance")
def api_spot_balance():
    api_key, api_secret = get_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "msg": "API Key o Secret Key mancante"}), 400
    status, payload = http_signed_request("GET", "/openApi/spot/v1/account/balance", {}, api_key, api_secret)
    return jsonify(payload), (200 if status == 200 else status)


@app.route("/api/bingx/order", methods=["POST"])
def api_order():
    api_key, api_secret = get_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "msg": "API Key o Secret Key mancante"}), 400

    body = request.get_json(silent=True) or {}
    market = str(body.get("market") or "SPOT").strip().upper()
    symbol = normalize_symbol(str(body.get("symbol") or "BTC-USDT"))
    position_side = str(body.get("positionSide") or "LONG").strip().upper()
    raw_side = str(body.get("side") or "").strip().upper()
    if raw_side in ("BUY", "SELL"):
        side = raw_side
    else:
        side = "SELL" if position_side == "SHORT" else "BUY"

    margin_usdt = float(body.get("marginUsdt") or 10.0)
    leverage = max(1, min(125, int(body.get("leverage") or 1)))
    tp_pct = body.get("tpPct")
    sl_pct = body.get("slPct")

    if margin_usdt <= 0:
        return jsonify({"code": -1, "msg": "Importo USDT non valido"}), 400

    if market == "SPOT":
        order_params: Dict[str, Any] = {
            "symbol": symbol,
            "side": side,
            "type": "MARKET",
        }
        if side == "BUY":
            order_params["quoteOrderQty"] = f"{margin_usdt:.2f}"
        else:
            ticker = fetch_ticker_data(symbol, "SPOT", force=True)
            px = float(ticker.get("price") or 0)
            if px <= 0:
                return jsonify({"code": -1, "msg": f"Prezzo SPOT non disponibile per {symbol}"}), 400
            order_params["quantity"] = format_qty_for_price(margin_usdt / px)

        status, payload = http_signed_request("POST", "/openApi/spot/v1/trade/order", order_params, api_key, api_secret)
        return jsonify(payload), (200 if status == 200 else status)

    http_signed_request(
        "POST",
        "/openApi/swap/v2/trade/leverage",
        {
            "symbol": symbol,
            "side": position_side if position_side in ("LONG", "SHORT") else "BOTH",
            "leverage": leverage,
        },
        api_key,
        api_secret,
    )

    ticker = fetch_ticker_data(symbol, "SWAP", force=True)
    px = float(ticker.get("price") or 0)
    if px <= 0:
        return jsonify({"code": -1, "msg": f"Prezzo SWAP non disponibile per {symbol}"}), 400

    notional_usdt = margin_usdt * leverage
    qty_str = format_qty_for_price(notional_usdt / px)

    swap_params: Dict[str, Any] = {
        "symbol": symbol,
        "side": side,
        "positionSide": position_side if position_side in ("LONG", "SHORT") else ("SHORT" if side == "SELL" else "LONG"),
        "type": "MARKET",
        "quantity": qty_str,
    }

    try:
        tp_f = float(tp_pct) if tp_pct is not None else None
        sl_f = float(sl_pct) if sl_pct is not None else None
    except Exception:
        tp_f, sl_f = None, None

    is_short = swap_params["positionSide"] == "SHORT"
    if tp_f and tp_f > 0:
        tp_price = px * (1.0 - tp_f / 100.0) if is_short else px * (1.0 + tp_f / 100.0)
        swap_params["takeProfit"] = json.dumps({
            "type": "TAKE_PROFIT_MARKET",
            "stopPrice": format_price_for_value(tp_price),
            "workingType": "MARK_PRICE",
        })
    if sl_f and sl_f > 0:
        sl_price = px * (1.0 + sl_f / 100.0) if is_short else px * (1.0 - sl_f / 100.0)
        swap_params["stopLoss"] = json.dumps({
            "type": "STOP_MARKET",
            "stopPrice": format_price_for_value(sl_price),
            "workingType": "MARK_PRICE",
        })

    status, payload = http_signed_request("POST", "/openApi/swap/v2/trade/order", swap_params, api_key, api_secret)
    return jsonify(payload), (200 if status == 200 else status)


@app.route("/api/bingx/close", methods=["POST"])
def api_close():
    api_key, api_secret = get_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "msg": "API Key o Secret Key mancante"}), 400

    body = request.get_json(silent=True) or {}
    symbol = normalize_symbol(str(body.get("symbol") or ""))
    position_side = str(body.get("positionSide") or "LONG").strip().upper()
    quantity = body.get("quantity")

    if not symbol or not quantity:
        return jsonify({"code": -1, "msg": "Simbolo o quantità mancante per la chiusura"}), 400

    close_side = "BUY" if position_side == "SHORT" else "SELL"
    qty_str = str(quantity).strip()

    close_params: Dict[str, Any] = {
        "symbol": symbol,
        "side": close_side,
        "positionSide": position_side if position_side in ("LONG", "SHORT") else "LONG",
        "type": "MARKET",
        "quantity": qty_str,
    }

    status, payload = http_signed_request("POST", "/openApi/swap/v2/trade/order", close_params, api_key, api_secret)
    return jsonify(payload), (200 if status == 200 else status)


if __name__ == "__main__":
    app.run(host=DEFAULT_HOST, port=DEFAULT_PORT, debug=False)
