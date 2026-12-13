
import os
import logging
from datetime import datetime, timezone
from functools import wraps

import ccxt
from flask import Flask, jsonify, render_template, request, session, redirect

from humanoid import brain
from engine import TradingEngine
from risk_engine import RiskEngine
from store import EventStore

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("HODLIE")

app = Flask(__name__)
app.secret_key = os.getenv("APP_SECRET", "CHANGE_THIS_SECRET_BEFORE_DEPLOY")

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "true").lower() == "true"
)

store = EventStore()
risk = RiskEngine()
engine = TradingEngine()

def get_exchange():
    key = os.getenv("BINGX_API_KEY", "")
    secret = os.getenv("BINGX_API_SECRET", "")
    if not key or not secret:
        return None

    exchange = ccxt.bingx({
        "apiKey": key,
        "secret": secret,
        "enableRateLimit": True,
        "options": {"defaultType": "swap"}
    })
    return exchange

def require_login(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("authenticated"):
            return jsonify({"error": "Autenticazione richiesta"}), 401
        return fn(*args, **kwargs)
    return wrapper

@app.route("/")
def index():
    if not session.get("authenticated"):
        return render_template("login.html")
    return render_template("index.html")

@app.route("/api/login", methods=["POST"])
def login():
    password = os.getenv("DASHBOARD_PASSWORD")
    supplied = request.json.get("password", "") if request.is_json else ""
    if not password:
        return jsonify({"error": "Configura DASHBOARD_PASSWORD su Render"}), 503
    if supplied != password:
        return jsonify({"error": "Password non valida"}), 401
    session["authenticated"] = True
    return jsonify({"success": True})

@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"success": True})

@app.route("/health")
def health():
    return jsonify({
        "status": "ok",
        "app": "HODLIE PRO 4K",
        "time": datetime.now(timezone.utc).isoformat()
    })

@app.route("/api/status")
@require_login
def status():
    configured = bool(
        os.getenv("BINGX_API_KEY") and os.getenv("BINGX_API_SECRET")
    )
    return jsonify({
        "exchange": "BingX",
        "api_configured": configured,
        "live_trading": False,
        "execution_status": "DISABLED_PENDING_SAFETY_VALIDATION",
        "engine": engine.status(),
        "humanoid": brain.snapshot()
    })

@app.route("/api/humanoid")
@require_login
def humanoid_status():
    return jsonify(brain.snapshot())

@app.route("/api/humanoid/control", methods=["POST"])
@require_login
def humanoid_control():
    data = request.get_json(silent=True) or {}
    action = data.get("action")
    if action == "start":
        brain.active = True
    elif action == "stop":
        brain.active = False
    else:
        return jsonify({"error": "Azione non valida"}), 400
    store.add("HUMANOID", f"Comando: {action}")
    return jsonify(brain.snapshot())

@app.route("/api/markets")
@require_login
def markets():
    exchange = get_exchange()
    if exchange is None:
        return jsonify({"error": "API BingX non configurate"}), 503
    try:
        exchange.load_markets()
        items = []
        for symbol, market in exchange.markets.items():
            if market.get("swap") and market.get("quote") == "USDT":
                items.append({
                    "symbol": symbol,
                    "base": market.get("base"),
                    "quote": market.get("quote")
                })
        return jsonify({"count": len(items), "markets": items})
    except Exception as exc:
        log.exception("Errore mercati")
        return jsonify({"error": str(exc)}), 502

@app.route("/api/scan")
@require_login
def scan():
    exchange = get_exchange()
    if exchange is None:
        return jsonify({"error": "API BingX non configurate"}), 503
    try:
        exchange.load_markets()
        symbols = [
            s for s, m in exchange.markets.items()
            if m.get("swap") and m.get("quote") == "USDT"
        ]
        limit = min(max(request.args.get("limit", 30, type=int), 1), 100)
        results = engine.scan(exchange, symbols[:limit])
        enriched = brain.process_scan(results)
        store.add("SCANNER", f"Scansione completata: {len(enriched)} mercati")
        return jsonify({"count": len(enriched), "results": enriched})
    except Exception as exc:
        log.exception("Errore scanner")
        return jsonify({"error": str(exc)}), 502

@app.route("/api/account")
@require_login
def account():
    exchange = get_exchange()
    if exchange is None:
        return jsonify({"error": "API BingX non configurate"}), 503
    try:
        balance = exchange.fetch_balance({"type": "swap"})
        usdt = balance.get("USDT", {})
        positions = exchange.fetch_positions()
        return jsonify({
            "usdt": {
                "free": usdt.get("free"),
                "used": usdt.get("used"),
                "total": usdt.get("total")
            },
            "positions": [
                {
                    "symbol": p.get("symbol"),
                    "side": p.get("side"),
                    "contracts": p.get("contracts"),
                    "entryPrice": p.get("entryPrice"),
                    "unrealizedPnl": p.get("unrealizedPnl")
                } for p in positions
            ]
        })
    except Exception as exc:
        log.exception("Errore account")
        return jsonify({"error": str(exc)}), 502

@app.route("/api/risk/assess", methods=["POST"])
@require_login
def risk_assess():
    data = request.get_json(silent=True) or {}
    result = risk.assess(data)
    return jsonify(result)

@app.route("/api/order", methods=["POST"])
@require_login
def order():
    return jsonify({
        "success": False,
        "execution": "disabled",
        "message": (
            "Ordini reali disabilitati. Prima servono test verificati "
            "su Hedge Mode, precisione quantità, TP/SL exchange-side, "
            "idempotenza e protezioni contro ordini duplicati."
        )
    }), 503

@app.route("/api/logs")
@require_login
def logs():
    return jsonify({"events": store.latest(100)})

@app.errorhandler(404)
def not_found(_):
    return jsonify({"error": "Endpoint non trovato"}), 404

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)))
