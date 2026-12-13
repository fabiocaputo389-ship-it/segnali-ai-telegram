
import os
import time
import threading
import logging
from functools import wraps

import ccxt
import requests
from flask import Flask, render_template, jsonify, request, session

app = Flask(__name__)
app.secret_key = os.getenv("APP_SECRET", "CHANGE_THIS_SECRET")

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("HODLIE")

FLUO_MINT = os.getenv(
    "FLUO_MINT",
    "3R4Zb1aSDmZtPsdL4beUfM5ZiC37d3pUxspfJxiipump"
)

LIVE_ENABLED = os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true"

# Stato condiviso del motore
BOT_STATE = {
    "running": False,
    "mode": "PAPER",
    "last_scan": None,
    "signals": [],
    "errors": [],
    "started": False
}

BOT_LOCK = threading.Lock()


def authenticated(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("authenticated"):
            return jsonify({"error": "Accesso non autorizzato"}), 401
        return fn(*args, **kwargs)
    return wrapper


def get_exchange():
    key = os.getenv("BINGX_API_KEY", "")
    secret = os.getenv("BINGX_API_SECRET", "")

    config = {
        "enableRateLimit": True,
        "timeout": 20000,
        "options": {
            "defaultType": "swap"
        }
    }

    if key and secret:
        config["apiKey"] = key
        config["secret"] = secret

    return ccxt.bingx(config)


def get_public_exchange():
    return ccxt.bingx({
        "enableRateLimit": True,
        "timeout": 20000,
        "options": {"defaultType": "swap"}
    })


def safe_float(value, default=0.0):
    try:
        return float(value)
    except (ValueError, TypeError):
        return default


def ema(values, period):
    if len(values) < period:
        return None

    multiplier = 2 / (period + 1)
    result = sum(values[:period]) / period

    for value in values[period:]:
        result = (value - result) * multiplier + result

    return result


def calculate_rsi(values, period=14):
    if len(values) < period + 1:
        return None

    changes = [
        values[i] - values[i - 1]
        for i in range(1, len(values))
    ]

    gains = [max(x, 0) for x in changes[-period:]]
    losses = [abs(min(x, 0)) for x in changes[-period:]]

    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period

    if avg_loss == 0:
        return 100

    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def analyze_market(symbol):
    exchange = get_public_exchange()

    candles = exchange.fetch_ohlcv(
        symbol,
        timeframe="15m",
        limit=100
    )

    if len(candles) < 40:
        return None

    closes = [float(c[4]) for c in candles]
    volumes = [float(c[5]) for c in candles]

    fast = ema(closes, 9)
    slow = ema(closes, 21)
    trend = ema(closes, 50)
    rsi = calculate_rsi(closes)

    if None in (fast, slow, trend, rsi):
        return None

    score = 50
    direction = "NEUTRAL"

    if fast > slow:
        score += 15
    else:
        score -= 15

    if closes[-1] > trend:
        score += 15
    else:
        score -= 15

    if 50 < rsi < 68:
        score += 15
    elif 32 < rsi < 50:
        score -= 15

    avg_volume = sum(volumes[-20:]) / 20
    volume_ratio = (
        volumes[-1] / avg_volume if avg_volume else 0
    )

    if volume_ratio > 1.5:
        score += 5

    score = max(0, min(100, score))

    if score >= 70:
        direction = "LONG"
    elif score <= 30:
        direction = "SHORT"

    return {
        "symbol": symbol,
        "price": closes[-1],
        "ema9": round(fast, 8),
        "ema21": round(slow, 8),
        "ema50": round(trend, 8),
        "rsi": round(rsi, 2),
        "volume_ratio": round(volume_ratio, 2),
        "score": score,
        "signal": direction,
        "time": int(time.time())
    }


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/health")
def health():
    return jsonify({"status": "online", "service": "HODLIE"})


@app.route("/api/login", methods=["POST"])
def login():
    password = request.json.get("password", "")
    expected = os.getenv("DASHBOARD_PASSWORD", "")

    if not expected:
        return jsonify({"error": "Configura DASHBOARD_PASSWORD"}), 503

    if password != expected:
        return jsonify({"error": "Password errata"}), 401

    session["authenticated"] = True
    return jsonify({"success": True})


@app.route("/api/logout", methods=["POST"])
@authenticated
def logout():
    session.clear()
    return jsonify({"success": True})


@app.route("/api/status")
@authenticated
def status():
    return jsonify({
        "online": True,
        "bot": BOT_STATE,
        "live_enabled": LIVE_ENABLED,
        "api_configured": bool(
            os.getenv("BINGX_API_KEY")
            and os.getenv("BINGX_API_SECRET")
        )
    })


@app.route("/api/markets")
@authenticated
def markets():
    try:
        exchange = get_public_exchange()
        all_markets = exchange.load_markets()

        result = []

        for symbol, market in all_markets.items():
            if (
                market.get("swap")
                and market.get("active")
                and market.get("quote") == "USDT"
            ):
                result.append({
                    "symbol": symbol,
                    "base": market.get("base"),
                    "quote": market.get("quote")
                })

        return jsonify({
            "count": len(result),
            "markets": result
        })

    except Exception as e:
        log.exception("Market loading error")
        return jsonify({"error": str(e)}), 502


@app.route("/api/scan")
@authenticated
def scan():
    try:
        exchange = get_public_exchange()
        tickers = exchange.fetch_tickers()

        candidates = []

        for symbol, ticker in tickers.items():
            market = exchange.markets.get(symbol)

            if not market:
                continue

            if (
                market.get("swap")
                and market.get("active")
                and market.get("quote") == "USDT"
            ):
                candidates.append((
                    safe_float(ticker.get("quoteVolume")),
                    symbol
                ))

        # Limita il carico API. I mercati vengono ordinati
        # per volume prima di calcolare gli indicatori.
        candidates.sort(reverse=True)
        selected = [s for _, s in candidates[:12]]

        results = []

        for symbol in selected:
            try:
                result = analyze_market(symbol)
                if result:
                    results.append(result)
            except Exception as e:
                log.warning("Scan %s: %s", symbol, e)

        results.sort(key=lambda x: x["score"], reverse=True)

        with BOT_LOCK:
            BOT_STATE["signals"] = results
            BOT_STATE["last_scan"] = int(time.time())

        return jsonify({
            "count": len(results),
            "signals": results
        })

    except Exception as e:
        log.exception("Scanner error")
        return jsonify({"error": str(e)}), 502


@app.route("/api/account")
@authenticated
def account():
    key = os.getenv("BINGX_API_KEY")
    secret = os.getenv("BINGX_API_SECRET")

    if not key or not secret:
        return jsonify({
            "connected": False,
            "message": "Inserisci le API su Render"
        })

    try:
        exchange = get_exchange()
        balance = exchange.fetch_balance({"type": "swap"})

        usdt = balance.get("USDT", {})

        positions = []
        try:
            positions = exchange.fetch_positions()
        except Exception as e:
            log.warning("Positions: %s", e)

        return jsonify({
            "connected": True,
            "balance": usdt,
            "positions": positions
        })

    except Exception as e:
        log.exception("Account error")
        return jsonify({
            "connected": False,
            "error": str(e)
        }), 502


@app.route("/api/order", methods=["POST"])
@authenticated
def place_order():
    data = request.get_json(silent=True) or {}

    if not LIVE_ENABLED:
        return jsonify({
            "error": "Ordini reali disabilitati. LIVE_TRADING_ENABLED è false."
        }), 403

    key = os.getenv("BINGX_API_KEY")
    secret = os.getenv("BINGX_API_SECRET")

    if not key or not secret:
        return jsonify({"error": "API non configurate"}), 400

    symbol = str(data.get("symbol", ""))
    side = str(data.get("side", "")).lower()
    position_side = str(data.get("positionSide", "")).upper()
    amount = safe_float(data.get("amount"))

    if side not in ("buy", "sell"):
        return jsonify({"error": "Side non valido"}), 400

    if position_side not in ("LONG", "SHORT"):
        return jsonify({"error": "Position side non valido"}), 400

    if amount <= 0 or amount > 100000:
        return jsonify({"error": "Quantità non valida"}), 400

    try:
        exchange = get_exchange()
        exchange.load_markets()

        market = exchange.market(symbol)

        if not market.get("swap") or not market.get("active"):
            return jsonify({"error": "Contratto non attivo"}), 400

        amount = float(exchange.amount_to_precision(symbol, amount))

        if amount <= 0:
            return jsonify({"error": "Quantità arrotondata a zero"}), 400

        # Richiede conferma esplicita dalla dashboard.
        # Non apre ordini automaticamente.
        params = {
            "positionSide": position_side
        }

        order = exchange.create_order(
            symbol,
            "market",
            side,
            amount,
            None,
            params
        )

        return jsonify({
            "success": True,
            "order": order
        })

    except Exception as e:
        log.exception("Order error")
        return jsonify({"error": str(e)}), 502


@app.route("/api/fluo")
@authenticated
def fluo():
    try:
        url = (
            "https://api.dexscreener.com/latest/dex/tokens/"
            + FLUO_MINT
        )

        response = requests.get(url, timeout=15)
        response.raise_for_status()

        data = response.json()
        pairs = data.get("pairs") or []

        sol_pairs = [
            p for p in pairs
            if p.get("chainId") == "solana"
        ]

        if not sol_pairs:
            return jsonify({
                "found": False,
                "mint": FLUO_MINT,
                "message": "Nessuna coppia indicizzata trovata"
            })

        pair = max(
            sol_pairs,
            key=lambda p: safe_float(
                (p.get("liquidity") or {}).get("usd")
            )
        )

        return jsonify({
            "found": True,
            "mint": FLUO_MINT,
            "price_usd": pair.get("priceUsd"),
            "liquidity": pair.get("liquidity"),
            "volume": pair.get("volume"),
            "change": pair.get("priceChange"),
            "pair_url": pair.get("url"),
            "dex": pair.get("dexId")
        })

    except Exception as e:
        log.exception("FLUO error")
        return jsonify({"error": str(e)}), 502


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", 10000))
    )
