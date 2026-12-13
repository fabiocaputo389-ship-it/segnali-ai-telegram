
import os
import time
import logging
import threading
from functools import wraps
from datetime import datetime, timezone

import ccxt
import requests

from flask import (
    Flask, render_template, jsonify,
    request, session
)

from humanoid import brain
from risk_engine import RiskEngine


# =====================================================
# HODLIE HUMANOID AI - BINGX ULTIMATE 4K
# =====================================================

app = Flask(__name__)

app.secret_key = os.getenv(
    "APP_SECRET",
    "CHANGE_THIS_TO_A_LONG_RANDOM_SECRET"
)

logging.basicConfig(level=logging.INFO)

log = logging.getLogger("HODLIE")

FLUO_MINT = os.getenv(
    "FLUO_MINT",
    "3R4Zb1aSDmZtPsdL4beUfM5ZiC37d3pUxspfJxiipump"
)

LIVE_ENABLED = (
    os.getenv("LIVE_TRADING_ENABLED", "false").lower()
    == "true"
)

risk_engine = RiskEngine()

BOT_LOCK = threading.RLock()

BOT_STATE = {
    "running": False,
    "mode": "PAPER",
    "last_scan": None,
    "signals": [],
    "errors": [],
    "started": False
}


# =====================================================
# AUTENTICAZIONE
# =====================================================

def authenticated(fn):

    @wraps(fn)
    def wrapper(*args, **kwargs):

        if not session.get("authenticated"):
            return jsonify({
                "error": "Accesso non autorizzato"
            }), 401

        return fn(*args, **kwargs)

    return wrapper


@app.after_request
def security_headers(response):

    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Cache-Control"] = "no-store"

    return response


# =====================================================
# EXCHANGE BINGX
# =====================================================

def get_exchange(authenticated_api=False):

    config = {
        "enableRateLimit": True,
        "timeout": 20000,
        "options": {
            "defaultType": "swap"
        }
    }

    if authenticated_api:

        key = os.getenv("BINGX_API_KEY", "")
        secret = os.getenv("BINGX_API_SECRET", "")

        if not key or not secret:
            raise RuntimeError(
                "Chiavi API BingX non configurate"
            )

        config["apiKey"] = key
        config["secret"] = secret

    return ccxt.bingx(config)


def get_public_exchange():
    return get_exchange(False)


# =====================================================
# UTILITA
# =====================================================

def safe_float(value, default=0.0):

    try:
        return float(value)
    except (ValueError, TypeError):
        return default


def utc_now():

    return datetime.now(
        timezone.utc
    ).isoformat()


def record_error(message):

    with BOT_LOCK:

        BOT_STATE["errors"].insert(0, {
            "time": utc_now(),
            "message": str(message)[:300]
        })

        BOT_STATE["errors"] = BOT_STATE["errors"][:50]

    log.error(message)


# =====================================================
# INDICATORI MATEMATICI
# =====================================================

def ema(values, period):

    if len(values) < period:
        return None

    multiplier = 2 / (period + 1)

    result = sum(values[:period]) / period

    for value in values[period:]:

        result = (
            (value - result) * multiplier
            + result
        )

    return result


def calculate_rsi(values, period=14):

    if len(values) < period + 1:
        return None

    changes = [
        values[i] - values[i - 1]
        for i in range(1, len(values))
    ]

    gains = [
        max(change, 0)
        for change in changes[-period:]
    ]

    losses = [
        abs(min(change, 0))
        for change in changes[-period:]
    ]

    average_gain = sum(gains) / period
    average_loss = sum(losses) / period

    if average_loss == 0:
        return 100.0

    rs = average_gain / average_loss

    return 100 - (100 / (1 + rs))


# =====================================================
# ANALISI MERCATO
# =====================================================

def analyze_market(exchange, symbol):

    candles = exchange.fetch_ohlcv(
        symbol,
        timeframe="15m",
        limit=100
    )

    if len(candles) < 60:
        return None

    closes = [
        float(candle[4])
        for candle in candles
    ]

    volumes = [
        float(candle[5])
        for candle in candles
    ]

    fast = ema(closes, 9)
    medium = ema(closes, 21)
    slow = ema(closes, 50)

    rsi = calculate_rsi(closes)

    if any(
        value is None
        for value in (fast, medium, slow, rsi)
    ):
        return None

    average_volume = sum(volumes[-20:]) / 20

    volume_ratio = (
        volumes[-1] / average_volume
        if average_volume > 0
        else 0
    )

    score = 50

    if fast > medium:
        score += 15
    else:
        score -= 15

    if closes[-1] > slow:
        score += 15
    else:
        score -= 15

    if 50 <= rsi <= 68:
        score += 10

    elif 32 <= rsi < 50:
        score -= 10

    if volume_ratio >= 1.5:
        score += 10

    elif volume_ratio < 0.6:
        score -= 10

    score = max(0, min(100, score))

    return {
        "symbol": symbol,
        "price": closes[-1],
        "ema9": fast,
        "ema21": medium,
        "ema50": slow,
        "rsi": rsi,
        "volume_ratio": volume_ratio,
        "score": score,
        "time": int(time.time())
    }


# =====================================================
# FLASK HOME
# =====================================================

@app.route("/")
def index():

    return render_template("index.html")


@app.route("/health")
def health():

    return jsonify({
        "status": "online",
        "service": "HODLIE HUMANOID AI",
        "time": utc_now()
    })


# =====================================================
# LOGIN
# =====================================================

@app.route("/api/login", methods=["POST"])
def login():

    data = request.get_json(silent=True) or {}

    password = data.get("password", "")

    expected = os.getenv(
        "DASHBOARD_PASSWORD",
        ""
    )

    if not expected:

        return jsonify({
            "error": "Configura DASHBOARD_PASSWORD su Render"
        }), 503

    if not password or password != expected:

        return jsonify({
            "error": "Password errata"
        }), 401

    session.clear()
    session["authenticated"] = True

    return jsonify({
        "success": True
    })


@app.route("/api/logout", methods=["POST"])
@authenticated
def logout():

    session.clear()

    return jsonify({
        "success": True
    })


# =====================================================
# STATO SISTEMA
# =====================================================

@app.route("/api/status")
@authenticated
def status():

    with BOT_LOCK:

        bot_data = dict(BOT_STATE)

    return jsonify({
        "online": True,
        "bot": bot_data,
        "live_enabled": LIVE_ENABLED,
        "api_configured": bool(
            os.getenv("BINGX_API_KEY")
            and os.getenv("BINGX_API_SECRET")
        ),
        "humanoid": brain.snapshot()
    })


# =====================================================
# STATO 12 UMANOIDI
# =====================================================

@app.route("/api/humanoid")
@authenticated
def humanoid_status():

    return jsonify(
        brain.snapshot()
    )


@app.route(
    "/api/humanoid/control",
    methods=["POST"]
)
@authenticated
def humanoid_control():

    data = request.get_json(silent=True) or {}

    command = data.get("command")

    if command == "start":

        brain.active = True

        brain.log_event(
            "Umanoide attivato",
            "SYSTEM"
        )

        return jsonify({
            "success": True,
            "active": True
        })

    if command == "stop":

        brain.active = False

        brain.log_event(
            "Umanoide fermato",
            "SYSTEM"
        )

        return jsonify({
            "success": True,
            "active": False
        })

    return jsonify({
        "error": "Comando non valido"
    }), 400


# =====================================================
# MERCATI BINGX
# =====================================================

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

    except Exception as error:

        record_error(error)

        return jsonify({
            "error": str(error)
        }), 502


# =====================================================
# SCANNER AI
# =====================================================

@app.route("/api/scan")
@authenticated
def scan():

    try:

        exchange = get_public_exchange()

        all_markets = exchange.load_markets()

        tickers = exchange.fetch_tickers()

        candidates = []

        for symbol, ticker in tickers.items():

            market = all_markets.get(symbol)

            if not market:
                continue

            if (
                market.get("swap")
                and market.get("active")
                and market.get("quote") == "USDT"
            ):

                volume = safe_float(
                    ticker.get("quoteVolume")
                )

                candidates.append(
                    (volume, symbol)
                )

        candidates.sort(reverse=True)

        selected = [
            symbol
            for _, symbol in candidates[:12]
        ]

        results = []

        for symbol in selected:

            try:

                result = analyze_market(
                    exchange,
                    symbol
                )

                if result:
                    results.append(result)

            except Exception as error:

                log.warning(
                    "Errore scanner %s: %s",
                    symbol,
                    error
                )

        # Coordinamento dei 12 umanoidi
        results = brain.process_scan(results)

        with BOT_LOCK:

            BOT_STATE["signals"] = results

            BOT_STATE["last_scan"] = utc_now()

        return jsonify({
            "count": len(results),
            "signals": results,
            "humanoid": brain.snapshot()
        })

    except Exception as error:

        record_error(error)

        return jsonify({
            "error": str(error)
        }), 502


# =====================================================
# ACCOUNT BINGX
# =====================================================

@app.route("/api/account")
@authenticated
def account():

    try:

        exchange = get_exchange(True)

        balance = exchange.fetch_balance({
            "type": "swap"
        })

        usdt = balance.get("USDT", {})

        positions = exchange.fetch_positions()

        active_positions = []

        for position in positions:

            contracts = safe_float(
                position.get("contracts")
            )

            if contracts != 0:

                active_positions.append({
                    "symbol": position.get("symbol"),
                    "side": position.get("side"),
                    "contracts": contracts,
                    "entryPrice": position.get("entryPrice"),
                    "markPrice": position.get("markPrice"),
                    "unrealizedPnl": position.get("unrealizedPnl"),
                    "leverage": position.get("leverage")
                })

        return jsonify({
            "connected": True,
            "balance": usdt,
            "positions": active_positions,
            "position_count": len(active_positions)
        })

    except Exception as error:

        record_error(error)

        return jsonify({
            "connected": False,
            "error": str(error)
        }), 502


# =====================================================
# MOTORE DI RISCHIO
# =====================================================

@app.route(
    "/api/risk/assess",
    methods=["POST"]
)
@authenticated
def risk_assess():

    data = request.get_json(silent=True) or {}

    try:

        result = risk_engine.assess(
            equity=safe_float(data.get("equity")),
            price=safe_float(data.get("price")),
            direction=data.get("direction"),
            score=int(
                safe_float(data.get("score"))
            ),
            open_positions=int(
                safe_float(data.get("open_positions"))
            ),
            daily_pnl=safe_float(
                data.get("daily_pnl")
            )
        )

        return jsonify(result)

    except Exception as error:

        return jsonify({
            "allowed": False,
            "reason": str(error)
        }), 400


# =====================================================
# ESECUZIONE MANUALE
# =====================================================

@app.route(
    "/api/order",
    methods=["POST"]
)
@authenticated
def place_order():

    # L'esecuzione reale resta disabilitata
    # finché non vengono completati i test VST,
    # la verifica Hedge e le protezioni SL/TP.

    if not LIVE_ENABLED:

        return jsonify({
            "success": False,
            "error": (
                "Trading reale disabilitato. "
                "Completare prima i collaudi VST."
            )
        }), 403

    return jsonify({
        "success": False,
        "error": (
            "Esecutore reale non ancora abilitato: "
            "mancano le verifiche di SL/TP, "
            "idempotenza e modalità Hedge."
        )
    }), 503


# =====================================================
# FLUO SOLANA MONITOR
# =====================================================

@app.route("/api/fluo")
@authenticated
def fluo():

    try:

        url = (
            "https://api.dexscreener.com/latest/dex/tokens/"
            + FLUO_MINT
        )

        response = requests.get(
            url,
            timeout=15
        )

        response.raise_for_status()

        data = response.json()

        pairs = data.get("pairs") or []

        solana_pairs = [
            pair
            for pair in pairs
            if pair.get("chainId") == "solana"
        ]

        if not solana_pairs:

            return jsonify({
                "found": False,
                "mint": FLUO_MINT,
                "message": "Nessuna coppia indicizzata"
            })

        pair = max(
            solana_pairs,
            key=lambda item: safe_float(
                (item.get("liquidity") or {}).get("usd")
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

    except Exception as error:

        record_error(error)

        return jsonify({
            "error": str(error)
        }), 502


# =====================================================
# LOG SISTEMA
# =====================================================

@app.route("/api/logs")
@authenticated
def logs():

    return jsonify({
        "errors": BOT_STATE["errors"],
        "journal": brain.snapshot()["journal"]
    })


# =====================================================
# AVVIO
# =====================================================

if __name__ == "__main__":

    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", 10000)),
        debug=False
    )
