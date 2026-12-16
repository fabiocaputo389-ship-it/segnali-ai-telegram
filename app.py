import base64
import os
import requests
from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

# Sostituisci con il Mint Address (CA) esatto del tuo token FLUO su pump.fun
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


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
