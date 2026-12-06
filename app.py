import os
import json
import time
import hmac
import hashlib
import base64
from decimal import Decimal, ROUND_DOWN
from urllib.parse import urlencode

import requests
from flask import Flask, jsonify, request, render_template

app = Flask(__name__)

BITGET_BASE_URL = "https://api.bitget.com"


def get_creds():
    api_key = (request.headers.get("X-Bitget-Key") or os.getenv("BITGET_API_KEY") or "").strip()
    api_secret = (request.headers.get("X-Bitget-Secret") or os.getenv("BITGET_API_SECRET") or "").strip()
    passphrase = (request.headers.get("X-Bitget-Passphrase") or os.getenv("BITGET_PASSPHRASE") or "").strip()
    return api_key, api_secret, passphrase


def sign_bitget(timestamp_ms: str, method: str, request_path: str, query_string: str, body_str: str, secret: str) -> str:
    full_path = f"{request_path}?{query_string}" if query_string else request_path
    prehash = f"{timestamp_ms}{method.upper()}{full_path}{body_str}"
    digest = hmac.new(secret.encode("utf-8"), prehash.encode("utf-8"), hashlib.sha256).digest()
    return base64.b64encode(digest).decode("utf-8")


def bitget_request(method: str, path: str, query: dict = None, body: dict = None, auth: bool = True):
    query = query or {}
    query_string = urlencode(query) if query else ""
    body_str = json.dumps(body, separators=(",", ":")) if body is not None else ""
    url = f"{BITGET_BASE_URL}{path}" + (f"?{query_string}" if query_string else "")

    headers = {
        "Content-Type": "application/json",
        "locale": "en-US",
    }

    if auth:
        api_key, api_secret, passphrase = get_creds()
        if not api_key or not api_secret or not passphrase:
            return {"code": "40001", "msg": "Credenziali API Bitget mancanti (Key, Secret o Passphrase).", "data": None}
        ts = str(int(time.time() * 1000))
        headers.update({
            "ACCESS-KEY": api_key,
            "ACCESS-SIGN": sign_bitget(ts, method, path, query_string, body_str, api_secret),
            "ACCESS-TIMESTAMP": ts,
            "ACCESS-PASSPHRASE": passphrase,
        })

    try:
        m = method.upper()
        if m == "GET":
            resp = requests.get(url, headers=headers, timeout=15)
        elif m == "POST":
            resp = requests.post(url, headers=headers, data=body_str if body is not None else None, timeout=15)
        else:
            return {"code": "40005", "msg": f"Metodo HTTP non supportato: {method}", "data": None}

        data = resp.json()
        if not isinstance(data, dict):
            return {"code": "50000", "msg": "Risposta Bitget non valida", "raw": resp.text, "data": None}
        return data
    except Exception as exc:
        return {"code": "50001", "msg": f"Errore di rete verso Bitget: {exc}", "data": None}


def round_down_decimal(value: float, decimals: int) -> Decimal:
    d = Decimal(str(value))
    if not d.is_finite() or d <= 0:
        return Decimal("0")
    if decimals <= 0:
        return d.quantize(Decimal("1"), rounding=ROUND_DOWN)
    fmt = "0." + ("0" * decimals)
    return d.quantize(Decimal(fmt), rounding=ROUND_DOWN)


def format_num_str(val: Decimal) -> str:
    s = format(val, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def get_contract_meta(symbol: str, product_type: str = "USDT-FUTURES") -> dict:
    res = bitget_request("GET", "/api/v2/mix/market/contracts", query={"productType": product_type, "symbol": symbol}, auth=False)
    if res.get("code") == "00000" and isinstance(res.get("data"), list) and res["data"]:
        row = res["data"][0]
        try:
            price_place = int(row.get("pricePlace", 4))
        except Exception:
            price_place = 4
        try:
            volume_place = int(row.get("volumePlace", 2))
        except Exception:
            volume_place = 2
        try:
            size_mult = Decimal(str(row.get("sizeMultiplier", "1")))
            if size_mult <= 0:
                size_mult = Decimal("1")
        except Exception:
            size_mult = Decimal("1")
        try:
            min_trade_usdt = float(row.get("minTradeUSDT", 5) or 5)
        except Exception:
            min_trade_usdt = 5.0
        return {
            "pricePlace": max(0, min(10, price_place)),
            "volumePlace": max(0, min(8, volume_place)),
            "sizeMultiplier": size_mult,
            "minTradeUSDT": max(5.0, min_trade_usdt),
        }
    return {
        "pricePlace": 4,
        "volumePlace": 2,
        "sizeMultiplier": Decimal("1"),
        "minTradeUSDT": 5.0,
    }


def get_ticker_price(symbol: str, product_type: str = "USDT-FUTURES") -> float:
    res = bitget_request("GET", "/api/v2/mix/market/ticker", query={"productType": product_type, "symbol": symbol}, auth=False)
    if res.get("code") == "00000":
        data = res.get("data")
        item = data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else {})
        for k in ("lastPr", "markPr", "indexPr", "close"):
            try:
                v = float(item.get(k) or 0)
                if v > 0:
                    return v
            except Exception:
                pass
    return 0.0


def set_leverage_one_way(symbol: str, leverage: int, product_type: str = "USDT-FUTURES", margin_coin: str = "USDT"):
    lev = max(1, min(125, int(leverage or 1)))
    # Modalità One-way: nessun holdSide
    payload = {
        "symbol": symbol,
        "productType": product_type,
        "marginCoin": margin_coin,
        "leverage": str(lev),
    }
    return bitget_request("POST", "/api/v2/mix/account/set-leverage", body=payload, auth=True)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/health", methods=["GET"])
def health():
    return jsonify({"ok": True, "mode": "one-way", "timestamp": int(time.time() * 1000)})


@app.route("/api/bitget/contracts", methods=["GET"])
def api_contracts():
    product_type = (request.args.get("productType") or "USDT-FUTURES").strip()
    res = bitget_request("GET", "/api/v2/mix/market/contracts", query={"productType": product_type}, auth=False)
    return jsonify(res)


@app.route("/api/bitget/tickers", methods=["GET"])
def api_tickers():
    product_type = (request.args.get("productType") or "USDT-FUTURES").strip()
    res = bitget_request("GET", "/api/v2/mix/market/tickers", query={"productType": product_type}, auth=False)
    return jsonify(res)


@app.route("/api/bitget/klines", methods=["GET"])
def api_klines():
    symbol = (request.args.get("symbol") or "BTCUSDT").strip().upper()
    granularity = (request.args.get("granularity") or "5m").strip()
    product_type = (request.args.get("productType") or "USDT-FUTURES").strip()
    limit = str(request.args.get("limit") or "100")
    res = bitget_request(
        "GET",
        "/api/v2/mix/market/candles",
        query={"symbol": symbol, "productType": product_type, "granularity": granularity, "limit": limit},
        auth=False,
    )
    return jsonify(res)


@app.route("/api/bitget/account", methods=["GET"])
def api_account():
    product_type = (request.args.get("productType") or "USDT-FUTURES").strip()
    margin_coin = (request.args.get("marginCoin") or "USDT").strip()
    res = bitget_request(
        "GET",
        "/api/v2/mix/account/account",
        query={"symbol": f"BTC{margin_coin}" if margin_coin == "USDT" else "", "productType": product_type, "marginCoin": margin_coin},
        auth=True,
    )
    if res.get("code") != "00000":
        res = bitget_request("GET", "/api/v2/mix/account/accounts", query={"productType": product_type}, auth=True)
    return jsonify(res)


@app.route("/api/bitget/positions", methods=["GET"])
def api_positions():
    product_type = (request.args.get("productType") or "USDT-FUTURES").strip()
    margin_coin = (request.args.get("marginCoin") or "USDT").strip()
    res = bitget_request(
        "GET",
        "/api/v2/mix/position/all-position",
        query={"productType": product_type, "marginCoin": margin_coin},
        auth=True,
    )
    return jsonify(res)


@app.route("/api/bitget/account/set-leverage", methods=["POST"])
def api_set_leverage():
    data = request.get_json(silent=True) or {}
    symbol = (data.get("symbol") or "").strip().upper()
    product_type = (data.get("productType") or "USDT-FUTURES").strip()
    margin_coin = (data.get("marginCoin") or "USDT").strip()
    leverage = int(data.get("leverage") or 1)

    if not symbol:
        return jsonify({"code": "40002", "msg": "Simbolo mancante per set-leverage", "data": None})

    res = set_leverage_one_way(symbol, leverage, product_type=product_type, margin_coin=margin_coin)
    return jsonify(res)


@app.route("/api/bitget/sync-leverage", methods=["POST"])
def api_sync_leverage():
    data = request.get_json(silent=True) or {}
    product_type = (data.get("productType") or "USDT-FUTURES").strip()
    margin_coin = (data.get("marginCoin") or "USDT").strip()
    leverage = max(1, min(125, int(data.get("leverage") or 1)))
    symbols = data.get("symbols") or []
    if not isinstance(symbols, list) or not symbols:
        symbols = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "KASUSDT", "JUPUSDT"]

    results = {}
    for raw_sym in symbols[:25]:
        sym = str(raw_sym or "").strip().upper()
        if not sym:
            continue
        r = set_leverage_one_way(sym, leverage, product_type=product_type, margin_coin=margin_coin)
        results[sym] = {"code": r.get("code"), "msg": r.get("msg")}

    return jsonify({
        "code": "00000",
        "msg": "success",
        "data": {"leverage": leverage, "synced": results},
    })


@app.route("/api/bitget/order", methods=["POST"])
def api_order():
    data = request.get_json(silent=True) or {}
    symbol = (data.get("symbol") or "").strip().upper()
    side = (data.get("side") or "buy").strip().lower()
    if side not in ("buy", "sell"):
        side = "buy"

    product_type = (data.get("productType") or "USDT-FUTURES").strip()
    margin_coin = (data.get("marginCoin") or "USDT").strip()
    margin_mode = (data.get("marginMode") or "crossed").strip().lower()
    if margin_mode not in ("crossed", "isolated"):
        margin_mode = "crossed"

    leverage = max(1, min(125, int(data.get("leverage") or 1)))
    try:
        margin_usdt = float(data.get("marginUsdt") or 6.0)
    except Exception:
        margin_usdt = 6.0

    if not symbol:
        return jsonify({"code": "40002", "msg": "Simbolo mancante", "data": None})

    meta = get_contract_meta(symbol, product_type=product_type)
    min_notional = max(6.0, float(meta.get("minTradeUSDT") or 5.0) + 1.0)

    # Allinea la leva sul contratto in modalità One-way
    lev_res = set_leverage_one_way(symbol, leverage, product_type=product_type, margin_coin=margin_coin)

    # Garantisce controvalore >= 6 USDT anche dopo riduzioni del margine
    notional_usdt = margin_usdt * leverage
    if notional_usdt < min_notional:
        margin_usdt = round(min_notional / max(1, leverage), 4)
        notional_usdt = margin_usdt * leverage

    px = get_ticker_price(symbol, product_type=product_type)
    if px <= 0:
        try:
            px = float(data.get("price") or 0)
        except Exception:
            px = 0.0
    if px <= 0:
        return jsonify({"code": "40003", "msg": f"Prezzo non disponibile per {symbol}", "data": None})

    raw_qty = (Decimal(str(notional_usdt)) / Decimal(str(px))) * meta["sizeMultiplier"]
    step = Decimal("1") if meta["volumePlace"] <= 0 else Decimal("0." + ("0" * (meta["volumePlace"] - 1)) + "1")
    if meta["sizeMultiplier"] > 1:
        step = meta["sizeMultiplier"]

    qty_dec = (raw_qty / step).to_integral_value(rounding=ROUND_DOWN) * step
    if qty_dec <= 0:
        qty_dec = step

    # Se l'arrotondamento per difetto porta il controvalore sotto il minimo, aggiunge uno step
    while (qty_dec * Decimal(str(px))) < Decimal(str(min_notional)):
        qty_dec += step

    size_str = format_num_str(qty_dec)
    order_body = {
        "symbol": symbol,
        "productType": product_type,
        "marginMode": margin_mode,
        "marginCoin": margin_coin,
        "size": size_str,
        "side": side,
        "orderType": "market",
        "force": "gtc",
    }

    order_res = bitget_request("POST", "/api/v2/mix/order/place-order", body=order_body, auth=True)
    if order_res.get("code") == "00000":
        order_res["meta"] = {
            "symbol": symbol,
            "side": side,
            "leverage": leverage,
            "marginUsdt": margin_usdt,
            "notionalUsdt": float(qty_dec * Decimal(str(px))),
            "size": size_str,
            "price": px,
            "leverageSync": lev_res.get("code"),
        }
    return jsonify(order_res)


@app.route("/api/bitget/close", methods=["POST"])
def api_close():
    data = request.get_json(silent=True) or {}
    symbol = (data.get("symbol") or "").strip().upper()
    product_type = (data.get("productType") or "USDT-FUTURES").strip()
    margin_coin = (data.get("marginCoin") or "USDT").strip()

    if not symbol:
        return jsonify({"code": "40002", "msg": "Simbolo mancante per chiusura posizione", "data": None})

    # In modalità One-way non inviamo holdSide
    close_body = {
        "symbol": symbol,
        "productType": product_type,
        "marginCoin": margin_coin,
    }
    res = bitget_request("POST", "/api/v2/mix/order/close-positions", body=close_body, auth=True)

    # Fallback: se Bitget richiede ordine di chiusura a mercato inverso in One-way
    if res.get("code") != "00000":
        pos_res = bitget_request("GET", "/api/v2/mix/position/single-position", query={
            "symbol": symbol,
            "productType": product_type,
            "marginCoin": margin_coin,
        }, auth=True)
        pos_data = pos_res.get("data")
        rows = pos_data if isinstance(pos_data, list) else ([pos_data] if isinstance(pos_data, dict) else [])
        for p in rows:
            try:
                total = abs(float(p.get("total") or p.get("available") or 0))
            except Exception:
                total = 0.0
            if total > 0:
                hold = (p.get("holdSide") or "").lower()
                close_side = "sell" if hold == "long" else "buy"
                meta = get_contract_meta(symbol, product_type=product_type)
                qty_dec = round_down_decimal(total, meta["volumePlace"])
                if qty_dec > 0:
                    fallback_res = bitget_request("POST", "/api/v2/mix/order/place-order", body={
                        "symbol": symbol,
                        "productType": product_type,
                        "marginMode": (p.get("marginMode") or "crossed").lower(),
                        "marginCoin": margin_coin,
                        "size": format_num_str(qty_dec),
                        "side": close_side,
                        "orderType": "market",
                        "reduceOnly": "YES",
                        "force": "gtc",
                    }, auth=True)
                    if fallback_res.get("code") == "00000":
                        return jsonify(fallback_res)

    return jsonify(res)


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=False)
