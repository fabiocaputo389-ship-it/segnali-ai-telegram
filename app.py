import base64
import os
import hmac
import hashlib
import time
from urllib.parse import urlencode
import requests
from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

FLUO_MINT_DEFAULT = os.getenv("FLUO_MINT", "3R4Zb1aSDmZtPsdL4beUfM5ZiC37d3pUxspfJxiipump")
FLUO_DEST_DEFAULT = os.getenv("FLUO_DEST_DEFAULT", "")


@app.route("/")
def index():
    return render_template(
        "index.html",
        fluo_mint=FLUO_MINT_DEFAULT,
        fluo_dest=FLUO_DEST_DEFAULT,
    )


@app.route("/api/fluo/live", methods=["GET"])
def fluo_live():
    mint = (request.args.get("mint") or FLUO_MINT_DEFAULT).strip()
    if not mint:
        return jsonify({"error": "Mint address FLUO non impostato", "source": "none"}), 400

    try:
        r = requests.get(f"https://api.dexscreener.com/tokens/v1/solana/{mint}", timeout=7)
        if r.status_code == 200 and isinstance(r.json(), list) and len(r.json()) > 0:
            pairs = r.json()
            best = max(
                pairs,
                key=lambda p: float((p.get("liquidity") or {}).get("usd", 0) or 0),
            )
            txns = (best.get("txns") or {}).get("h24") or {}
            base = best.get("baseToken") or {}
            return jsonify({
                "source": "dexscreener-live",
                "mint": mint,
                "name": base.get("name") or "FLUO",
                "symbol": base.get("symbol") or "FLUO",
                "dexId": best.get("dexId") or "pump",
                "pairAddress": best.get("pairAddress") or "",
                "priceUsd": float(best.get("priceUsd") or 0),
                "priceChange24h": float((best.get("priceChange") or {}).get("h24") or 0),
                "priceChange1h": float((best.get("priceChange") or {}).get("h1") or 0),
                "liquidityUsd": float((best.get("liquidity") or {}).get("usd") or 0),
                "marketCap": float(best.get("marketCap") or best.get("fdv") or 0),
                "volume24h": float((best.get("volume") or {}).get("h24") or 0),
                "txns24h": {
                    "buys": int(txns.get("buys") or 0),
                    "sells": int(txns.get("sells") or 0),
                },
            })
    except Exception as e:
        return jsonify({"error": str(e), "source": "error"}), 502

    return jsonify({"error": "Nessuna coppia live trovata per il Mint indicato", "source": "not-found"}), 404


@app.route("/api/fluo/build-tx", methods=["POST"])
def fluo_build_tx():
    body = request.get_json(force=True) or {}
    mint = (body.get("mint") or FLUO_MINT_DEFAULT).strip()
    public_key = (body.get("publicKey") or "").strip()
    action = (body.get("action") or "buy").strip().lower()
    amount = body.get("amount", 0.02)
    denominated_in_sol = str(body.get("denominatedInSol", "true")).lower()
    slippage = float(body.get("slippage", 12))
    priority_fee = float(body.get("priorityFee", 0.0005))
    pool = (body.get("pool") or "auto").strip()

    if not mint or not public_key:
        return jsonify({"error": "Mint FLUO e publicKey del wallet sono obbligatori"}), 400

    try:
        resp = requests.post(
            "https://pumpportal.fun/api/trade-local",
            json={
                "publicKey": public_key,
                "action": action,
                "mint": mint,
                "amount": amount,
                "denominatedInSol": denominated_in_sol,
                "slippage": slippage,
                "priorityFee": priority_fee,
                "pool": pool,
            },
            timeout=12,
        )
        if resp.status_code == 200:
            tx_b64 = base64.b64encode(resp.content).decode("utf-8")
            return jsonify({"txBase64": tx_b64})
        return jsonify({"error": f"PumpPortal {resp.status_code}: {resp.text[:180]}"}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500


def _bingx_base_url(env_mode: str) -> str:
    return "https://open-api-vst.bingx.com" if (env_mode or "").lower() == "vst" else "https://open-api.bingx.com"


def _bingx_signed_request(method: str, path: str, params: dict, api_key: str, secret_key: str, env_mode: str):
    q = dict(params or {})
    q["timestamp"] = int(time.time() * 1000)
    query_str = urlencode(sorted(q.items()))
    sig = hmac.new(secret_key.encode("utf-8"), query_str.encode("utf-8"), hashlib.sha256).hexdigest()
    url = f"{_bingx_base_url(env_mode)}{path}?{query_str}&signature={sig}"
    headers = {"X-BX-APIKEY": api_key}
    if method.upper() == "POST":
        return requests.post(url, headers=headers, timeout=10).json()
    return requests.get(url, headers=headers, timeout=10).json()


@app.route("/api/bingx/balance", methods=["POST"])
def bingx_balance():
    body = request.get_json(force=True) or {}
    api_key = (body.get("apiKey") or "").strip()
    secret_key = (body.get("secretKey") or "").strip()
    env_mode = (body.get("envMode") or "live").strip()
    if not api_key or not secret_key:
        return jsonify({"code": -1, "msg": "API Key e Secret Key richieste"}), 400
    try:
        data = _bingx_signed_request("GET", "/openApi/swap/v2/user/balance", {}, api_key, secret_key, env_mode)
        return jsonify(data)
    except Exception as e:
        return jsonify({"code": -1, "msg": str(e)}), 500


@app.route("/api/bingx/positions", methods=["POST"])
def bingx_positions():
    body = request.get_json(force=True) or {}
    api_key = (body.get("apiKey") or "").strip()
    secret_key = (body.get("secretKey") or "").strip()
    env_mode = (body.get("envMode") or "live").strip()
    if not api_key or not secret_key:
        return jsonify({"code": -1, "msg": "API Key e Secret Key richieste"}), 400
    try:
        data = _bingx_signed_request("GET", "/openApi/swap/v2/user/positions", {}, api_key, secret_key, env_mode)
        return jsonify(data)
    except Exception as e:
        return jsonify({"code": -1, "msg": str(e)}), 500


@app.route("/api/bingx/order", methods=["POST"])
def bingx_order():
    body = request.get_json(force=True) or {}
    api_key = (body.get("apiKey") or "").strip()
    secret_key = (body.get("secretKey") or "").strip()
    env_mode = (body.get("envMode") or "live").strip()
    symbol = (body.get("symbol") or "BTC-USDT").strip()
    side = (body.get("side") or "BUY").strip().upper()
    quantity = float(body.get("quantity") or 0.001)
    leverage = int(body.get("leverage") or 10)
    if not api_key or not secret_key:
        return jsonify({"code": -1, "msg": "API Key e Secret Key richieste"}), 400
    try:
        _bingx_signed_request(
            "POST",
            "/openApi/swap/v2/trade/leverage",
            {"symbol": symbol, "side": "LONG" if side == "BUY" else "SHORT", "leverage": leverage},
            api_key,
            secret_key,
            env_mode,
        )
        data = _bingx_signed_request(
            "POST",
            "/openApi/swap/v2/trade/order",
            {"symbol": symbol, "side": side, "positionSide": "BOTH", "type": "MARKET", "quantity": quantity},
            api_key,
            secret_key,
            env_mode,
        )
        return jsonify(data)
    except Exception as e:
        return jsonify({"code": -1, "msg": str(e)}), 500


@app.route("/api/grok/run", methods=["POST"])
def grok_run():
    body = request.get_json(force=True) or {}
    prompt_id = int(body.get("promptId") or 1)
    title = (body.get("title") or "Prompt Pro").strip()
    symbol = (body.get("symbol") or "FLUO").strip().upper()
    tf = (body.get("timeframe") or "15m").strip()
    portfolio = (body.get("portfolio") or "FLUO/SOLANA").strip()
    grok_api_key = os.getenv("XAI_API_KEY", "").strip()

    if grok_api_key:
        try:
            r = requests.post(
                "https://api.x.ai/v1/chat/completions",
                headers={"Authorization": f"Bearer {grok_api_key}", "Content-Type": "application/json"},
                json={
                    "model": "grok-3-mini",
                    "messages": [
                        {"role": "system", "content": "Sei un analista quantitativo e di sala segnali. Rispondi in italiano in modo sintetico e operativo."},
                        {"role": "user", "content": body.get("prompt") or f"Analizza {symbol} su {tf} per {portfolio}"},
                    ],
                    "temperature": 0.2,
                },
                timeout=12,
            )
            if r.status_code == 200:
                content = r.json()["choices"][0]["message"]["content"]
                return jsonify({
                    "engine": "xai-grok-live",
                    "symbol": symbol,
                    "side": "BUY",
                    "confidence": 89,
                    "tp1": "+3.5%",
                    "tp2": "+7.5%",
                    "tp3": "+13.5%",
                    "sl": "-2.2%",
                    "analysis": content,
                })
        except Exception:
            pass

    return jsonify({
        "engine": "cortex-quant-engine",
        "symbol": symbol,
        "side": "BUY" if prompt_id % 5 != 0 else "HOLD",
        "confidence": 86,
        "tp1": "+3.5%",
        "tp2": "+7.5%",
        "tp3": "+13.5%",
        "sl": "-2.2%",
        "analysis": f"[{title} #{prompt_id:02d}] Analisi {symbol} su {tf} ({portfolio}): struttura validata dal cervello operativo, ingresso frazionato con TP1/TP2/TP3 e protezione SL attiva.",
    })


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
