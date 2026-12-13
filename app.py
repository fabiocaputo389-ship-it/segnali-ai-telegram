
import os
import logging
from datetime import datetime, timezone
from functools import wraps

from flask import (
    Flask, jsonify, render_template,
    request, session
)

from humanoid import brain
from engine import TradingEngine
from risk_engine import RiskEngine
from store import EventStore
from bingx import BingXClient


logging.basicConfig(level=logging.INFO)
log = logging.getLogger("HODLIE")

app = Flask(__name__)

app_secret = os.getenv("APP_SECRET")
if not app_secret:
    raise RuntimeError("APP_SECRET non configurato su Render")

app.secret_key = app_secret

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=(
        os.getenv("COOKIE_SECURE", "true").lower() == "true"
    )
)

store = EventStore()
risk = RiskEngine()
engine = TradingEngine()


def get_client():
    return BingXClient()


def require_login(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("authenticated"):
            return jsonify({
                "error": "Autenticazione richiesta"
            }), 401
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
    data = request.get_json(silent=True) or {}
    supplied = data.get("password", "")

    if not password:
        return jsonify({
            "error": "Configura DASHBOARD_PASSWORD su Render"
        }), 503

    if supplied != password:
        return jsonify({
            "error": "Password non valida"
        }), 401

    session.clear()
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
        os.getenv("BINGX_API_KEY")
        and os.getenv("BINGX_API_SECRET")
    )

    return jsonify({
        "exchange": "BingX",
        "api_configured": configured,
        "live_trading": true,
        "execution_status": "DISABLED_PENDING_SAFETY_VALIDATION",
        "engine": engine.status(),
        "humanoid": brain.snapshot()
    })


@app.route("/api/exchange/check")
@require_login
def exchange_check():
    try:
        client = get_client()
        result = client.connection_test()
        return jsonify(result), 200 if result.get("connected") else 502

    except Exception as exc:
        log.exception("Errore verifica BingX")
        return jsonify({
            "connected": False,
            "error": str(exc)
        }), 502


@app.route("/api/exchange/hedge")
@require_login
def exchange_hedge():
    symbol = request.args.get("symbol", "").strip()

    if not symbol:
        return jsonify({
            "error": "Indicare un simbolo, ad esempio BTC/USDT:USDT"
        }), 400

    try:
        client = get_client()
        mode = client.get_position_mode(symbol)

        return jsonify({
            "symbol": symbol,
            "position_mode": mode,
            "verified": True
        })

    except Exception as exc:
        log.exception("Errore verifica Hedge")
        return jsonify({
            "verified": False,
            "error": str(exc)
        }), 502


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
        return jsonify({
            "error": "Azione non valida"
        }), 400

    store.add("HUMANOID", f"Comando: {action}")

    return jsonify(brain.snapshot())


@app.route("/api/markets")
@require_login
def markets():
    try:
        client = get_client()
        exchange = client.exchange

        exchange.load_markets()

        items = []

        for symbol, market in exchange.markets.items():
            if market.get("swap") and market.get("quote") == "USDT":
                items.append({
                    "symbol": symbol,
                    "base": market.get("base"),
                    "quote": market.get("quote")
                })

        return jsonify({
            "count": len(items),
            "markets": items
        })

    except Exception as exc:
        log.exception("Errore mercati")
        return jsonify({"error": str(exc)}), 502


@app.route("/api/scan")
@require_login
def scan():
    try:
        client = get_client()
        exchange = client.exchange

        exchange.load_markets()

        symbols = [
            symbol
            for symbol, market in exchange.markets.items()
            if market.get("swap") and market.get("quote") == "USDT"
        ]

        limit = min(
            max(request.args.get("limit", 30, type=int), 1),
            100
        )

        results = engine.scan(exchange, symbols[:limit])
        enriched = brain.process_scan(results)

        store.add(
            "SCANNER",
            f"Scansione completata: {len(enriched)} mercati"
        )

        return jsonify({
            "count": len(enriched),
            "results": enriched
        })

    except Exception as exc:
        log.exception("Errore scanner")
        return jsonify({"error": str(exc)}), 502


@app.route("/api/account")
@require_login
def account():
    try:
        client = get_client()

        balance = client.get_balance()
        positions = client.get_positions()

        return jsonify({
            "usdt": {
                "free": balance.get("USDT_free"),
                "used": balance.get("USDT_used"),
                "total": balance.get("USDT_total")
            },
            "positions": positions
        })

    except Exception as exc:
        log.exception("Errore account")
        return jsonify({"error": str(exc)}), 502


@app.route("/api/risk/assess", methods=["POST"])
@require_login
def risk_assess():
    data = request.get_json(silent=True) or {}

    try:
        result = risk.assess(
            equity=float(data.get("equity", 0)),
            price=float(data.get("price", 0)),
            direction=data.get("direction", ""),
            score=int(data.get("score", 0)),
            open_positions=int(data.get("open_positions", 0)),
            daily_pnl=float(data.get("daily_pnl", 0))
        )

        return jsonify(result)

    except (TypeError, ValueError):
        return jsonify({
            "allowed": False,
            "reason": "Parametri di rischio non validi"
        }), 400

    except Exception as exc:
        log.exception("Errore risk engine")
        return jsonify({
            "allowed": False,
            "reason": str(exc)
        }), 500


@app.route("/api/order", methods=["POST"])
@require_login
def order():
    # Blocco intenzionale: non vengono inviati ordini
    # fino al completamento e alla verifica delle protezioni.
    return jsonify({
        "success": False,
        "execution": "disabled",
        "live_trading": False,
        "message": (
            "Esecuzione reale non abilitata. "
            "Sono necessari test di quantità, margine, "
            "Hedge Mode, TP/SL exchange-side, "
            "idempotenza e protezioni di rischio."
        )
    }), 503


@app.route("/api/logs")
@require_login
def logs():
    return jsonify({
        "events": store.latest(100)
    })


@app.errorhandler(404)
def not_found(_):
    return jsonify({
        "error": "Endpoint non trovato"
    }), 404


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", 5000))
    )
