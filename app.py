import os
import time
import hmac
import hashlib
import base64
import requests
from flask import Flask, render_template, request, jsonify
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

FLUO_MINT = "3R4Zb1aSDmZtPsdL4beUfM5ZiC37d3pUxspfJxiipump"
FLUO_DESTINATION_ADDRESS = "AEfzvmRSWMS2buceVKdQYpxd2o7j3utXkU3LMswL7dtw"
SOLANA_RPC_URL = os.getenv("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
BINGX_LIVE_URL = "https://open-api.bingx.com"
BINGX_VST_URL = "https://open-api-vst.bingx.com"


def sign_bingx(params: dict, secret_key: str) -> str:
    query = "&".join(f"{k}={params[k]}" for k in sorted(params.keys()))
    signature = hmac.new(
        secret_key.encode("utf-8"),
        query.encode("utf-8"),
        hashlib.sha256
    ).hexdigest()
    return f"{query}&signature={signature}"


def get_bingx_base(env_mode: str) -> str:
    return BINGX_LIVE_URL if env_mode == "live" else BINGX_VST_URL


@app.route("/")
def index():
    return render_template(
        "index.html",
        fluo_mint=FLUO_MINT,
        fluo_dest=FLUO_DESTINATION_ADDRESS
    )


# ==========================================
# 1. LIVE ON-CHAIN DATA: TOKEN FLUO (SOLANA)
# ==========================================
@app.route("/api/fluo/live", methods=["GET"])
def fluo_live_data():
    result = {
        "mint": FLUO_MINT,
        "destination": FLUO_DESTINATION_ADDRESS,
        "symbol": "FLUO",
        "name": "FLUO",
        "priceUsd": 0.0,
        "priceNative": 0.0,
        "marketCap": 0.0,
        "fdv": 0.0,
        "liquidityUsd": 0.0,
        "volume24h": 0.0,
        "priceChange24h": 0.0,
        "txns24h": {"buys": 0, "sells": 0},
        "dexId": "pumpfun",
        "pairAddress": "",
        "pumpUrl": f"https://pump.fun/coin/{FLUO_MINT}",
        "dexUrl": f"https://dexscreener.com/solana/{FLUO_MINT}",
        "source": "offline"
    }

    try:
        ds_url = f"https://api.dexscreener.com/tokens/v1/solana/{FLUO_MINT}"
        r = requests.get(ds_url, timeout=6)
        if r.status_code == 200:
            pairs = r.json()
            if isinstance(pairs, list) and len(pairs) > 0:
                best = max(pairs, key=lambda p: float((p.get("liquidity") or {}).get("usd", 0) or 0))
                base_token = best.get("baseToken") or {}
                txns = (best.get("txns") or {}).get("h24") or {}
                result.update({
                    "symbol": base_token.get("symbol", "FLUO"),
                    "name": base_token.get("name", "FLUO"),
                    "priceUsd": float(best.get("priceUsd") or 0),
                    "priceNative": float(best.get("priceNative") or 0),
                    "marketCap": float(best.get("marketCap") or best.get("fdv") or 0),
                    "fdv": float(best.get("fdv") or 0),
                    "liquidityUsd": float((best.get("liquidity") or {}).get("usd") or 0),
                    "volume24h": float((best.get("volume") or {}).get("h24") or 0),
                    "priceChange24h": float((best.get("priceChange") or {}).get("h24") or 0),
                    "txns24h": {
                        "buys": int(txns.get("buys") or 0),
                        "sells": int(txns.get("sells") or 0)
                    },
                    "dexId": best.get("dexId", "pumpfun"),
                    "pairAddress": best.get("pairAddress", ""),
                    "source": "dexscreener-live"
                })
                return jsonify(result)
    except Exception as e:
        result["ds_error"] = str(e)

    try:
        jup = requests.get(f"https://api.jup.ag/price/v2?ids={FLUO_MINT}", timeout=5)
        if jup.status_code == 200:
            data = (jup.json().get("data") or {}).get(FLUO_MINT)
            if data and data.get("price"):
                price = float(data["price"])
                result["priceUsd"] = price
                result["marketCap"] = price * 1_000_000_000
                result["source"] = "jupiter-live"
    except Exception as e:
        result["jup_error"] = str(e)

    return jsonify(result)


# =========================================================
# 2. BUILD REAL SOLANA TX VIA PUMPPORTAL LOCAL API
# =========================================================
@app.route("/api/fluo/build-tx", methods=["POST"])
def fluo_build_tx():
    body = request.get_json(force=True)
    public_key = body.get("publicKey", "").strip()
    action = body.get("action", "buy")
    amount = body.get("amount", 0.05)
    denominated_in_sol = body.get("denominatedInSol", "true")
    slippage = int(body.get("slippage", 15))
    priority_fee = float(body.get("priorityFee", 0.0005))
    pool = body.get("pool", "auto")

    if not public_key:
        return jsonify({"error": "Collega prima il wallet Solana (Phantom / Solflare)."}), 400

    payload = {
        "publicKey": public_key,
        "action": action,
        "mint": FLUO_MINT,
        "amount": amount,
        "denominatedInSol": str(denominated_in_sol).lower(),
        "slippage": slippage,
        "priorityFee": priority_fee,
        "pool": pool
    }

    try:
        resp = requests.post(
            "https://pumpportal.fun/api/trade-local",
            json=payload,
            timeout=10
        )
        if resp.status_code == 200:
            tx_b64 = base64.b64encode(resp.content).decode("utf-8")
            return jsonify({"status": "ok", "txBase64": tx_b64})
        return jsonify({"error": f"PumpPortal risposta {resp.status_code}: {resp.text}"}), 400
    except Exception as e:
        return jsonify({"error": f"Errore generazione transazione: {str(e)}"}), 500


# =========================================================
# 2B. DIRECT SPL TOKEN TRANSFER FOR FLUO TO DESTINATION
# =========================================================
@app.route("/api/fluo/transfer-tx", methods=["POST"])
def fluo_transfer_tx():
    """
    Recupera decimali e blockhash recente su Solana per consentire al frontend
    di firmare e inviare realmente il trasferimento SPL di FLUO verso destination.
    """
    body = request.get_json(force=True)
    sender = body.get("sender", "").strip()
    destination = (body.get("destination") or FLUO_DESTINATION_ADDRESS).strip()
    amount = float(body.get("amount", 0))

    if not sender:
        return jsonify({"error": "Collega prima il wallet mittente Solana."}), 400
    if not destination:
        return jsonify({"error": "Indirizzo di destinazione mancante."}), 400
    if amount <= 0:
        return jsonify({"error": "Inserisci un importo valido maggiore di 0."}), 400

    try:
        supply_resp = requests.post(
            SOLANA_RPC_URL,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "getTokenSupply",
                "params": [FLUO_MINT]
            },
            timeout=8
        ).json()
        decimals = int((((supply_resp.get("result") or {}).get("value") or {}).get("decimals")) or 6)

        bh_resp = requests.post(
            SOLANA_RPC_URL,
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "getLatestBlockhash",
                "params": [{"commitment": "confirmed"}]
            },
            timeout=8
        ).json()
        blockhash = (((bh_resp.get("result") or {}).get("value") or {}).get("blockhash"))
        if not blockhash:
            return jsonify({"error": "Impossibile ottenere il blockhash recente da Solana RPC."}), 502

        raw_amount = int(round(amount * (10 ** decimals)))
        return jsonify({
            "status": "ok",
            "mint": FLUO_MINT,
            "sender": sender,
            "destination": destination,
            "amountUi": amount,
            "decimals": decimals,
            "rawAmount": str(raw_amount),
            "blockhash": blockhash
        })
    except Exception as e:
        return jsonify({"error": f"Errore preparazione trasferimento FLUO: {str(e)}"}), 500


# =========================================================
# 3. BINGX LIVE ACCOUNT, TRANSFER, WITHDRAW & FUTURES
# =========================================================
@app.route("/api/bingx/ticker", methods=["GET"])
def bingx_ticker():
    symbol = request.args.get("symbol", "BTC-USDT")
    try:
        r = requests.get(
            f"{BINGX_LIVE_URL}/openApi/swap/v2/quote/ticker",
            params={"symbol": symbol},
            timeout=5
        )
        return jsonify(r.json())
    except Exception as e:
        return jsonify({"code": -1, "msg": str(e)}), 500


@app.route("/api/bingx/balance", methods=["POST"])
def bingx_balance():
    body = request.get_json(force=True)
    api_key = body.get("apiKey") or os.getenv("BINGX_API_KEY", "")
    secret_key = body.get("secretKey") or os.getenv("BINGX_SECRET_KEY", "")
    env_mode = body.get("envMode", "live")

    if not api_key or not secret_key:
        return jsonify({"code": -1, "msg": "Inserisci API Key e Secret Key BingX."}), 400

    params = {"timestamp": int(time.time() * 1000)}
    signed = sign_bingx(params, secret_key)
    url = f"{get_bingx_base(env_mode)}/openApi/swap/v2/user/balance?{signed}"

    try:
        r = requests.get(url, headers={"X-BX-APIKEY": api_key}, timeout=8)
        return jsonify(r.json())
    except Exception as e:
        return jsonify({"code": -1, "msg": str(e)}), 500


@app.route("/api/bingx/transfer", methods=["POST"])
def bingx_transfer():
    body = request.get_json(force=True)
    api_key = body.get("apiKey") or os.getenv("BINGX_API_KEY", "")
    secret_key = body.get("secretKey") or os.getenv("BINGX_SECRET_KEY", "")
    env_mode = body.get("envMode", "live")

    asset = body.get("asset", "USDT").strip().upper()
    amount = float(body.get("amount", 0))
    from_account = body.get("fromAccount", "SPOT_ACCOUNT")
    to_account = body.get("toAccount", "FUND_ACCOUNT")

    if not api_key or not secret_key:
        return jsonify({"code": -1, "msg": "Inserisci API Key e Secret Key BingX."}), 400
    if amount <= 0:
        return jsonify({"code": -1, "msg": "Inserisci un importo valido maggiore di 0."}), 400

    params = {
        "asset": asset,
        "amount": amount,
        "fromAccount": from_account,
        "toAccount": to_account,
        "timestamp": int(time.time() * 1000)
    }
    signed = sign_bingx(params, secret_key)
    url = f"{get_bingx_base(env_mode)}/openApi/wallets/v1/capital/innerTransfer?{signed}"

    try:
        r = requests.post(url, headers={"X-BX-APIKEY": api_key}, timeout=8)
        return jsonify(r.json())
    except Exception as e:
        return jsonify({"code": -1, "msg": str(e)}), 500


@app.route("/api/bingx/withdraw", methods=["POST"])
def bingx_withdraw():
    body = request.get_json(force=True)
    api_key = body.get("apiKey") or os.getenv("BINGX_API_KEY", "")
    secret_key = body.get("secretKey") or os.getenv("BINGX_SECRET_KEY", "")
    env_mode = body.get("envMode", "live")

    coin = body.get("coin", "USDT").strip().upper()
    address = (body.get("address") or FLUO_DESTINATION_ADDRESS).strip()
    amount = float(body.get("amount", 0))
    network = body.get("network", "SOL").strip().upper()

    if not api_key or not secret_key:
        return jsonify({"code": -1, "msg": "Inserisci API Key e Secret Key BingX."}), 400
    if not address or amount <= 0:
        return jsonify({"code": -1, "msg": "Inserisci indirizzo di destinazione valido e importo > 0."}), 400

    params = {
        "coin": coin,
        "address": address,
        "amount": amount,
        "network": network,
        "timestamp": int(time.time() * 1000)
    }
    signed = sign_bingx(params, secret_key)
    url = f"{get_bingx_base(env_mode)}/openApi/wallets/v1/capital/withdraw/apply?{signed}"

    try:
        r = requests.post(url, headers={"X-BX-APIKEY": api_key}, timeout=10)
        return jsonify(r.json())
    except Exception as e:
        return jsonify({"code": -1, "msg": str(e)}), 500


@app.route("/api/bingx/order", methods=["POST"])
def bingx_order():
    body = request.get_json(force=True)
    api_key = body.get("apiKey") or os.getenv("BINGX_API_KEY", "")
    secret_key = body.get("secretKey") or os.getenv("BINGX_SECRET_KEY", "")
    env_mode = body.get("envMode", "live")

    symbol = body.get("symbol", "BTC-USDT")
    side = body.get("side", "BUY")
    position_side = "LONG" if side == "BUY" else "SHORT"
    quantity = float(body.get("quantity", 0.001))
    leverage = int(body.get("leverage", 20))

    if not api_key or not secret_key:
        return jsonify({"code": -1, "msg": "Inserisci le chiavi API BingX per inviare ordini reali."}), 400

    base_url = get_bingx_base(env_mode)
    headers = {"X-BX-APIKEY": api_key}

    lev_params = {
        "symbol": symbol,
        "side": position_side,
        "leverage": leverage,
        "timestamp": int(time.time() * 1000)
    }
    requests.post(
        f"{base_url}/openApi/swap/v2/trade/leverage?{sign_bingx(lev_params, secret_key)}",
        headers=headers,
        timeout=6
    )

    order_params = {
        "symbol": symbol,
        "side": side,
        "positionSide": position_side,
        "type": "MARKET",
        "quantity": quantity,
        "timestamp": int(time.time() * 1000)
    }
    try:
        r = requests.post(
            f"{base_url}/openApi/swap/v2/trade/order?{sign_bingx(order_params, secret_key)}",
            headers=headers,
            timeout=8
        )
        return jsonify(r.json())
    except Exception as e:
        return jsonify({"code": -1, "msg": str(e)}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
