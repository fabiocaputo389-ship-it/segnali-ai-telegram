
import os
import json
import sqlite3
import threading
from datetime import datetime, timezone

from flask import (
    Flask, jsonify, request, render_template
)
from dotenv import load_dotenv

from engine.bingx import (
    get_market_universe,
    get_spot_tickers,
    get_swap_tickers,
    get_klines
)

from engine.scanner import analyze_market
from engine.risk_manager import validate_order

load_dotenv()

app = Flask(__name__)

DB_PATH = os.getenv(
    "DATABASE_PATH",
    "/tmp/hodlie.db"
)

lock = threading.Lock()

runtime = {
    "mode": "MANUAL",
    "auto_armed": False,
    "last_error": None,
    "last_scan": None
}


def connect_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with connect_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT,
                event TEXT,
                symbol TEXT,
                status TEXT,
                details TEXT
            )
        """)


def log_event(event, symbol="", status="INFO", details=""):
    with connect_db() as conn:
        conn.execute("""
            INSERT INTO events (
                timestamp, event, symbol, status, details
            ) VALUES (?, ?, ?, ?, ?)
        """, (
            datetime.now(timezone.utc).isoformat(),
            event,
            symbol,
            status,
            str(details)[:2000]
        ))


def get_tickers():
    result = []

    for item in get_spot_tickers():
        result.append({
            "symbol": item.get("symbol"),
            "market": "SPOT",
            "price": item.get("lastPrice"),
            "change": item.get("priceChangePercent"),
            "volume": item.get("quoteVolume")
        })

    for item in get_swap_tickers():
        result.append({
            "symbol": item.get("symbol"),
            "market": "USDT_PERPETUAL",
            "price": item.get("lastPrice"),
            "change": item.get("priceChangePercent"),
            "volume": item.get("volume"),
            "funding": item.get("lastFundingRate")
        })

    return result


@app.route("/")
def home():
    return render_template("index.html")


@app.get("/health")
def health():
    return jsonify({
        "status": "ok",
        "application": "HODLIE AI PRO"
    })


@app.get("/api/status")
def status():
    return jsonify({
        "exchange": "BingX",
        "mode": runtime["mode"],
        "auto_armed": runtime["auto_armed"],
        "live_trading": False,
        "last_error": runtime["last_error"],
        "last_scan": runtime["last_scan"]
    })


@app.get("/api/markets")
def markets():
    try:
        symbols = get_market_universe()

        return jsonify({
            "count": len(symbols),
            "symbols": symbols
        })

    except Exception as exc:
        runtime["last_error"] = str(exc)

        return jsonify({
            "error": str(exc)
        }), 502


@app.get("/api/tickers")
def tickers():
    try:
        return jsonify({
            "tickers": get_tickers()
        })

    except Exception as exc:
        runtime["last_error"] = str(exc)

        return jsonify({
            "error": str(exc)
        }), 502


@app.get("/api/analyze")
def analyze():
    symbol = request.args.get(
        "symbol", "BTC-USDT"
    ).upper()

    market = request.args.get(
        "market", "USDT_PERPETUAL"
    ).upper()

    interval = request.args.get(
        "interval", "15m"
    )

    if market not in (
        "SPOT",
        "USDT_PERPETUAL"
    ):
        return jsonify({
            "error": "Mercato non supportato"
        }), 400

    try:
        candles = get_klines(
            symbol,
            market,
            interval,
            250
        )

        result = analyze_market(
            symbol,
            market,
            candles
        )

        result["updated_at"] = (
            datetime.now(timezone.utc).isoformat()
        )

        runtime["last_scan"] = result["updated_at"]

        log_event(
            "MARKET_ANALYSIS",
            symbol,
            "OK",
            f"Score: {result['score']}"
        )

        return jsonify(result)

    except Exception as exc:
        runtime["last_error"] = str(exc)

        return jsonify({
            "error": str(exc)
        }), 502


@app.post("/api/mode")
def set_mode():
    body = request.get_json(force=True)

    mode = str(
        body.get("mode", "MANUAL")
    ).upper()

    if mode not in ("AUTO", "MANUAL"):
        return jsonify({
            "error": "Modalità non valida"
        }), 400

    with lock:
        runtime["mode"] = mode
        runtime["auto_armed"] = False

    log_event(
        "MODE_CHANGE",
        status="OK",
        details=mode
    )

    return jsonify({
        "mode": mode,
        "auto_armed": False,
        "live_trading": False
    })


@app.post("/api/arm-auto")
def arm_auto():
    body = request.get_json(force=True)

    if body.get("confirm") != "ARM AUTO":
        return jsonify({
            "error": "Conferma non valida"
        }), 400

    if runtime["mode"] != "AUTO":
        return jsonify({
            "error": "Seleziona prima AUTO"
        }), 400

    with lock:
        runtime["auto_armed"] = True

    log_event(
        "AUTO_ARMED",
        status="REVIEW_ONLY",
        details="Nessun ordine reale autorizzato"
    )

    return jsonify({
        "auto_armed": True,
        "live_trading": False,
        "message": "AUTO attivato in modalità di revisione"
    })


@app.post("/api/order")
def create_order_ticket():
    body = request.get_json(force=True)

    try:
        symbol = str(body["symbol"]).upper()
        side = str(body["side"]).upper()

        if side not in ("BUY", "SELL"):
            raise ValueError("Side non valido")

        quantity = float(body["quantity"])
        price = float(body["referencePrice"])

        sl = body.get("stopLoss")
        tp = body.get("takeProfit")

        risk = validate_order(
            quantity,
            price,
            sl,
            tp,
            side
        )

        ticket = {
            "symbol": symbol,
            "market": body.get("market"),
            "side": side,
            "quantity": quantity,
            "referencePrice": price,
            "stopLoss": sl,
            "takeProfit": tp,
            "notional": risk["notional"],
            "execution": "REVIEW_ONLY"
        }

        log_event(
            "ORDER_TICKET",
            symbol,
            "PENDING_REVIEW",
            json.dumps(ticket)
        )

        return jsonify({
            "ticket": ticket,
            "message": "Ticket creato. Nessun ordine inviato."
        })

    except Exception as exc:
        return jsonify({
            "error": str(exc)
        }), 400


@app.get("/api/events")
def events():
    with connect_db() as conn:
        rows = conn.execute("""
            SELECT * FROM events
            ORDER BY id DESC LIMIT 50
        """).fetchall()

    return jsonify({
        "events": [dict(row) for row in rows]
    })


init_db()

if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", 5000)),
        debug=False
    )
