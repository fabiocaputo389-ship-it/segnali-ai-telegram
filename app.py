import hashlib
import hmac
import os
import time
from urllib.parse import urlencode
import requests
from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

BINGX_BASE_URL = os.getenv("BINGX_BASE_URL", "https://open-api.bingx.com").rstrip("/")


def resolve_credentials():
    api_key = (request.headers.get("X-BX-APIKEY") or os.getenv("BINGX_API_KEY") or "").strip()
    api_secret = (request.headers.get("X-BX-APISECRET") or os.getenv("BINGX_API_SECRET") or "").strip()
    return api_key, api_secret


def sign_query(params: dict, api_secret: str) -> str:
    clean = {k: str(v) for k, v in (params or {}).items() if v is not None and str(v) != ""}
    clean["timestamp"] = str(int(time.time() * 1000))
    clean.setdefault("recvWindow", "5000")
    query = urlencode(clean)
    signature = hmac.new(
        api_secret.encode("utf-8"),
        query.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{query}&signature={signature}"


def forward_bingx_response(resp: requests.Response):
    try:
        payload = resp.json()
    except ValueError:
        payload = {"code": -1, "msg": resp.text or "Risposta non JSON da BingX"}
    status_code = resp.status_code if resp.ok else (resp.status_code if resp.status_code >= 400 else 502)
    return jsonify(payload), status_code


@app.route("/")
def home():
    return render_template("index.html")


@app.get("/api/bingx/health")
def bingx_health():
    return jsonify({
        "ok": True,
        "service": "hodlie-bingx-python-bridge",
        "timestamp": int(time.time() * 1000),
    })


@app.get("/api/bingx/ticker")
def bingx_ticker():
    symbol = request.args.get("symbol", "BTC-USDT").strip().upper()
    market = request.args.get("market", "SWAP").strip().upper()
    try:
        if market == "SPOT":
            url = f"{BINGX_BASE_URL}/openApi/spot/v1/ticker/24hr"
        else:
            url = f"{BINGX_BASE_URL}/openApi/swap/v2/quote/ticker"

        resp = requests.get(url, params={"symbol": symbol}, timeout=8)
        data = resp.json()
        if str(data.get("code", "0")) != "0":
            return jsonify({
                "code": data.get("code", -1),
                "error": data.get("msg") or "Errore ticker BingX",
                "raw": data,
            }), 400

        raw_item = data.get("data")
        item = raw_item[0] if isinstance(raw_item, list) and raw_item else (raw_item or {})
        price_val = item.get("lastPrice") or item.get("close") or item.get("price") or 0
        chg_val = item.get("priceChangePercent") or item.get("change24h") or 0

        return jsonify({
            "code": 0,
            "symbol": symbol,
            "market": market,
            "price": float(price_val or 0),
            "priceChangePercent": float(chg_val or 0),
            "raw": data,
        })
    except Exception as exc:
        return jsonify({"code": -1, "error": str(exc)}), 502


@app.get("/api/bingx/klines")
def bingx_klines():
    symbol = request.args.get("symbol", "BTC-USDT").strip().upper()
    interval = request.args.get("interval", "1h").strip()
    market = request.args.get("market", "SWAP").strip().upper()
    limit = min(200, max(2, int(request.args.get("limit", 36))))
    try:
        if market == "SPOT":
            url = f"{BINGX_BASE_URL}/openApi/spot/v1/market/kline"
        else:
            url = f"{BINGX_BASE_URL}/openApi/swap/v3/quote/klines"
        resp = requests.get(
            url,
            params={"symbol": symbol, "interval": interval, "limit": limit},
            timeout=8,
        )
        return forward_bingx_response(resp)
    except Exception as exc:
        return jsonify({"code": -1, "error": str(exc)}), 502


@app.get("/api/bingx/account")
def bingx_account():
    api_key, api_secret = resolve_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "error": "API Key o Chiave Segreta mancante"}), 401
    try:
        qs = sign_query({}, api_secret)
        url = f"{BINGX_BASE_URL}/openApi/swap/v2/user/balance?{qs}"
        resp = requests.get(url, headers={"X-BX-APIKEY": api_key}, timeout=8)
        return forward_bingx_response(resp)
    except Exception as exc:
        return jsonify({"code": -1, "error": str(exc)}), 502


@app.get("/api/bingx/spot/balance")
def bingx_spot_balance():
    api_key, api_secret = resolve_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "error": "API Key o Chiave Segreta mancante"}), 401
    try:
        qs = sign_query({}, api_secret)
        url = f"{BINGX_BASE_URL}/openApi/spot/v1/account/balance?{qs}"
        resp = requests.get(url, headers={"X-BX-APIKEY": api_key}, timeout=8)
        return forward_bingx_response(resp)
    except Exception as exc:
        return jsonify({"code": -1, "error": str(exc)}), 502


@app.get("/api/bingx/positions")
def bingx_positions():
    api_key, api_secret = resolve_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "error": "API Key o Chiave Segreta mancante"}), 401
    try:
        qs = sign_query({}, api_secret)
        url = f"{BINGX_BASE_URL}/openApi/swap/v2/user/positions?{qs}"
        resp = requests.get(url, headers={"X-BX-APIKEY": api_key}, timeout=8)
        return forward_bingx_response(resp)
    except Exception as exc:
        return jsonify({"code": -1, "error": str(exc)}), 502


@app.post("/api/bingx/order")
def bingx_order():
    api_key, api_secret = resolve_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "error": "API Key o Chiave Segreta mancante"}), 401
    try:
        body = request.get_json(silent=True) or {}
        market = str(body.get("market", "SWAP")).strip().upper()
        symbol = str(body.get("symbol", "BTC-USDT")).strip().upper()
        side = str(body.get("side", "BUY")).strip().upper()
        pos_side = str(body.get("positionSide", "LONG")).strip().upper()
        leverage = max(1, min(15, int(round(float(body.get("leverage", 1) or 1)))))
        margin_usdt = float(body.get("marginUsdt", 0) or 0)
        quantity_param = float(body.get("quantity", 0) or 0)

        if margin_usdt <= 0 and quantity_param <= 0:
            return jsonify({"code": -1, "error": "Importo o quantità ordine non valida"}), 400

        if market == "SPOT":
            order_params = {
                "symbol": symbol,
                "type": "MARKET",
                "side": "BUY" if side == "BUY" else "SELL",
            }
            if quantity_param > 0:
                order_params["quantity"] = round(quantity_param, 6)
            else:
                order_params["quoteOrderQty"] = round(margin_usdt, 4)

            qs = sign_query(order_params, api_secret)
            url = f"{BINGX_BASE_URL}/openApi/spot/v1/trade/order?{qs}"
            resp = requests.post(url, headers={"X-BX-APIKEY": api_key}, timeout=8)
            return forward_bingx_response(resp)

        lev_qs = sign_query({
            "symbol": symbol,
            "side": pos_side,
            "leverage": leverage,
        }, api_secret)
        requests.post(
            f"{BINGX_BASE_URL}/openApi/swap/v2/trade/leverage?{lev_qs}",
            headers={"X-BX-APIKEY": api_key},
            timeout=8,
        )

        order_params = {
            "symbol": symbol,
            "type": "MARKET",
            "side": side,
            "positionSide": pos_side,
        }
        if quantity_param > 0:
            order_params["quantity"] = round(quantity_param, 6)
        else:
            order_params["quoteOrderQty"] = round(margin_usdt * leverage, 4)

        qs = sign_query(order_params, api_secret)
        url = f"{BINGX_BASE_URL}/openApi/swap/v2/trade/order?{qs}"
        resp = requests.post(url, headers={"X-BX-APIKEY": api_key}, timeout=8)
        return forward_bingx_response(resp)
    except Exception as exc:
        return jsonify({"code": -1, "error": str(exc)}), 502


@app.post("/api/bingx/close")
def bingx_close():
    api_key, api_secret = resolve_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "error": "API Key o Chiave Segreta mancante"}), 401
    try:
        body = request.get_json(silent=True) or {}
        symbol = str(body.get("symbol", "BTC-USDT")).strip().upper()
        pos_side = "SHORT" if str(body.get("positionSide", "LONG")).strip().upper() == "SHORT" else "LONG"
        close_side = "BUY" if pos_side == "SHORT" else "SELL"
        quantity = abs(float(body.get("quantity", 0) or 0))
        if quantity <= 0:
            return jsonify({"code": -1, "error": "Quantità di chiusura non valida"}), 400

        qs = sign_query({
            "symbol": symbol,
            "type": "MARKET",
            "side": close_side,
            "positionSide": pos_side,
            "quantity": round(quantity, 6),
        }, api_secret)
        url = f"{BINGX_BASE_URL}/openApi/swap/v2/trade/order?{qs}"
        resp = requests.post(url, headers={"X-BX-APIKEY": api_key}, timeout=8)
        return forward_bingx_response(resp)
    except Exception as exc:
        return jsonify({"code": -1, "error": str(exc)}), 502


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=False)
