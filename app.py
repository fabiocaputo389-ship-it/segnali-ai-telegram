import os
import requests
from flask import Flask, send_from_directory, jsonify, request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder=BASE_DIR, static_url_path="")

BITGET_BASE_URL = "https://api.bitget.com"
HTTP_TIMEOUT = 10


@app.get("/")
def index():
    return send_from_directory(BASE_DIR, "nexus_scanner.html")


@app.get("/healthz")
def healthz():
    return jsonify({
        "status": "ok",
        "service": "nexus-bitget-quant-terminal",
        "version": "16.0"
    }), 200


@app.get("/api/bitget/tickers")
def bitget_tickers():
    market = request.args.get("market", "spot").strip().lower()
    product_type = request.args.get("productType", "USDT-FUTURES").strip().upper()

    try:
        if market == "spot":
            url = f"{BITGET_BASE_URL}/api/v2/spot/market/tickers"
            resp = requests.get(url, timeout=HTTP_TIMEOUT)
        else:
            url = f"{BITGET_BASE_URL}/api/v2/mix/market/tickers"
            resp = requests.get(url, params={"productType": product_type}, timeout=HTTP_TIMEOUT)

        resp.raise_for_status()
        payload = resp.json()
        return jsonify({
            "ok": payload.get("code") == "00000",
            "source": "bitget-v2",
            "market": market,
            "productType": product_type if market != "spot" else "SPOT",
            "data": payload.get("data", [])
        }), 200
    except requests.RequestException as exc:
        return jsonify({
            "ok": False,
            "source": "fallback",
            "error": str(exc),
            "data": []
        }), 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
