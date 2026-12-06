"""HODLIE PRO 4K — Bitget Classic Futures dashboard/API.

Live orders are possible only when all three server-side flags are explicitly set:
TRADING_MODE=live, ENABLE_LIVE_TRADING=true, AUTO_TRADE_ENABLED=true (auto engine).
Never expose Bitget credentials to the browser.
"""
import logging
import os
import secrets
import threading
import time
from functools import wraps

from dotenv import load_dotenv
from flask import Flask, jsonify, redirect, render_template, request, session, url_for

from anti_stall import monitor_loop
from bitget import BitgetClassic
from bot import AutoEngine
from store import Store
from ws_client import ClassicPrivateWS

load_dotenv()
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("hodlie.app")

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "true").lower() == "true",
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=12 * 60 * 60,
)

client = BitgetClassic()
store = Store(os.getenv("DB_PATH", "/var/data/hodlie.db"))
engine = AutoEngine(client, store)
ws = None
_started = False
_start_lock = threading.Lock()
PRODUCTS = ("USDT-FUTURES", "USDC-FUTURES", "COIN-FUTURES")


def env_bool(name, default="false"):
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


def live_ok():
    return (
        os.getenv("TRADING_MODE", "paper").lower() == "live"
        and env_bool("ENABLE_LIVE_TRADING")
        and client.configured()
    )


def auto_live_ok():
    return live_ok() and env_bool("AUTO_TRADE_ENABLED")


def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("authenticated"):
            return jsonify({"ok": False, "error": "Autenticazione richiesta"}), 401
        return fn(*args, **kwargs)
    return wrapped


def as_float(value, default=0.0):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return default


def configured_products():
    raw = os.getenv("SCAN_PRODUCTS", "USDT-FUTURES,USDC-FUTURES,COIN-FUTURES")
    return [p.strip() for p in raw.split(",") if p.strip() in PRODUCTS]


def normalize_position(p, product):
    row = dict(p)
    row["productType"] = product
    row["posSide"] = p.get("holdSide") or p.get("posSide") or "—"
    row["avgPrice"] = p.get("openPriceAvg") or p.get("averageOpenPrice") or p.get("avgPrice")
    row["unrealisedPnl"] = p.get("unrealizedPL", p.get("unrealisedPnl", p.get("unrealizedPnl", 0)))
    row["markPrice"] = p.get("markPrice") or p.get("marketPrice")
    row["marginSize"] = p.get("marginSize") or p.get("margin", 0)
    margin = as_float(row["marginSize"])
    row["profitRate"] = as_float(row["unrealisedPnl"]) / margin * 100 if margin > 0 else 0
    return row


def get_positions(products=None):
    out = []
    for product in products or configured_products():
        for p in client.positions(product) or []:
            if as_float(p.get("total")) > 0:
                out.append(normalize_position(p, product))
    return out


def flags():
    mode = os.getenv("TRADING_MODE", "paper").lower()
    return {
        "mode": mode,
        "live_enabled": live_ok(),
        "auto_enabled": auto_live_ok(),
        "api_configured": client.configured(),
        "account_type": "BITGET CLASSIC",
        "position_mode": "Hedge Mode richiesto",
        "ws_connected": bool(ws and ws.connected),
        "auto_scan": env_bool("AUTO_SCAN_ENABLED", "true"),
        "anti_stall": env_bool("ANTI_STALL_ENABLED"),
        "auto_products": os.getenv("AUTO_PRODUCTS", "USDT-FUTURES"),
        "min_score": as_float(os.getenv("AUTO_MIN_SCORE", "88")),
        "max_positions": int(os.getenv("MAX_OPEN_POSITIONS", "3")),
    }


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        password = os.getenv("APP_PASSWORD", "")
        supplied = request.form.get("password", "")
        if password and secrets.compare_digest(supplied, password):
            session.clear()
            session["authenticated"] = True
            session.permanent = True
            return redirect(url_for("home"))
        return render_template("login.html", error="Password non valida o APP_PASSWORD non configurata")
    return render_template("login.html", error=None)


@app.get("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.get("/")
def home():
    if not session.get("authenticated"):
        return redirect(url_for("login"))
    return render_template("index.html", config=flags())


@app.get("/health")
def health():
    return jsonify({"ok": True, "service": "hodlie-pro-4k-classic", "time": int(time.time())})


@app.get("/api/status")
@login_required
def status():
    data = flags()
    data.update({
        "connection": "configured" if client.configured() else "missing_credentials",
        "recent_signals": store.recent_signals(20),
        "trades": store.recent_trades(20),
        "bot": {
            "last_cycle": engine.last_cycle,
            "last_error": engine.last_error,
            "scanned_signals": engine.scanned,
            "best_score": max([as_float(s.get("score")) for s in engine.last_signals] or [0]),
        },
    })
    return jsonify(data)


@app.get("/api/dashboard")
@login_required
def dashboard_data():
    try:
        positions = get_positions()
        pnl = sum(as_float(p.get("unrealisedPnl")) for p in positions)
        account_rows = client.account("USDT-FUTURES") if client.configured() else []
        account = account_rows[0] if isinstance(account_rows, list) and account_rows else (account_rows or {})
        available = as_float(account.get("available"))
        equity = as_float(account.get("accountEquity", account.get("equity", account.get("usdtEquity", 0))))
        best = max([as_float(s.get("score")) for s in engine.last_signals] or [0])
        return jsonify({
            "ok": True, "positions": positions, "open_count": len(positions),
            "unrealised_pnl": round(pnl, 8), "equity": equity,
            "available": available, "best_score": best,
            "signals": engine.last_signals[:20], "ws_connected": bool(ws and ws.connected),
            "server_time": int(time.time()),
        })
    except Exception as exc:
        log.exception("Dashboard data error")
        return jsonify({"ok": False, "error": str(exc)}), 502


@app.get("/api/account")
@login_required
def account():
    try:
        product = request.args.get("productType", "USDT-FUTURES")
        if product not in PRODUCTS:
            raise ValueError("Prodotto non valido")
        return jsonify({"ok": True, "data": client.account(product)})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502


@app.get("/api/scan")
@login_required
def scan():
    product = request.args.get("category", "USDT-FUTURES")
    interval = request.args.get("interval", "5m")
    if product not in PRODUCTS:
        return jsonify({"ok": False, "error": "Prodotto non valido"}), 400
    try:
        specs = client.contracts(product)
        valid = [x for x in specs if x.get("symbol") and x.get("symbolStatus", "normal") == "normal" and x.get("symbolType", "perpetual") == "perpetual"]
        limit = max(1, min(250, int(os.getenv("MANUAL_SCAN_LIMIT", "80"))))
        out = []
        for inst in valid[:limit]:
            try:
                signal = __import__("engine").scan_symbol(inst["symbol"], client.candles(product, inst["symbol"], interval, 220), interval)
                if signal:
                    signal["productType"] = product
                    store.save_signal(signal)
                    out.append(signal)
            except Exception:
                log.debug("Manual scan failed for %s", inst.get("symbol"), exc_info=True)
        out.sort(key=lambda x: x.get("score", 0), reverse=True)
        return jsonify({"ok": True, "scanned": min(len(valid), limit), "signals": out[:60]})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502


@app.get("/api/positions")
@login_required
def positions():
    try:
        return jsonify({"ok": True, "positions": get_positions()})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502


@app.get("/api/performance")
@login_required
def performance():
    try:
        history = []
        for product in configured_products():
            history.extend(client.history(product, 100) or [])
        history.sort(key=lambda x: int(x.get("utime", 0) or 0), reverse=True)
        wins = losses = 0
        net_by_coin = {}
        for row in history:
            net = as_float(row.get("netProfit"))
            wins += net > 0
            losses += net < 0
            coin = str(row.get("marginCoin", "USDT")).upper()
            net_by_coin[coin] = net_by_coin.get(coin, 0.0) + net
            row["posSide"] = row.get("holdSide", "—")
            row["openPriceAvg"] = row.get("openAvgPrice")
            row["closePriceAvg"] = row.get("closeAvgPrice")
            row["updatedTime"] = row.get("utime")
        closed = wins + losses
        return jsonify({
            "ok": True, "history": history[:100], "wins": wins, "losses": losses,
            "closed": len(history), "net_by_coin": net_by_coin,
            "net_profit": round(net_by_coin.get("USDT", 0.0), 8),
            "win_rate": round(100 * wins / closed, 2) if closed else 0,
        })
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502


@app.post("/api/trade")
@login_required
def trade():
    if not live_ok():
        return jsonify({"ok": False, "error": "Trading reale non abilitato: controlla TRADING_MODE, ENABLE_LIVE_TRADING e credenziali API."}), 403
    try:
        body = request.get_json(force=True)
        symbol = str(body["symbol"]).upper().strip()
        side = str(body["side"]).lower()
        qty = as_float(body["qty"])
        tp = as_float(body["takeProfit"])
        sl = as_float(body["stopLoss"])
        product = body.get("productType", "USDT-FUTURES")
        hold = body.get("posSide") or ("long" if side == "buy" else "short")
        margin_mode = body.get("marginMode", "isolated")
        if product not in PRODUCTS or side not in ("buy", "sell") or hold not in ("long", "short"):
            raise ValueError("Prodotto, lato o posizione non validi")
        if qty <= 0 or tp <= 0 or sl <= 0:
            raise ValueError("Quantità, TP e SL devono essere maggiori di zero")
        if hold != ("long" if side == "buy" else "short"):
            raise ValueError("Hedge: buy/open apre LONG; sell/open apre SHORT")
        if (hold == "long" and not sl < tp) or (hold == "short" and not tp < sl):
            raise ValueError("TP/SL non coerenti con la direzione")
        if margin_mode not in ("isolated", "cross"):
            raise ValueError("Margin mode non valido")
        if client.position_mode(product) != "hedge_mode":
            raise ValueError(f"Hedge Mode non attivo per {product}; ordine bloccato")
        spec = client.contract_spec(product, symbol)
        if not spec or spec.get("symbolStatus", "normal") != "normal":
            raise ValueError("Contratto non disponibile")
        step = as_float(spec.get("sizeMultiplier"))
        minimum = as_float(spec.get("minTradeNum"))
        maximum = as_float(spec.get("maxMarketOrderQty"))
        if qty < minimum or (step and abs(qty / step - round(qty / step)) > 1e-7) or (maximum and qty > maximum):
            raise ValueError(f"Quantità non valida: min {minimum}, step {step}, max {maximum}")
        supported = spec.get("supportMarginCoins") or []
        default_coin = "USDT" if product == "USDT-FUTURES" else "USDC" if product == "USDC-FUTURES" else (supported[0] if supported else spec.get("baseCoin", "BTC"))
        margin_coin = body.get("marginCoin") or default_coin
        if supported and margin_coin not in supported:
            raise ValueError(f"Margin coin non supportata: {margin_coin}")
        leverage = body.get("leverage")
        if leverage not in (None, ""):
            leverage = as_float(leverage)
            if not 1 <= leverage <= 125:
                raise ValueError("Leva fuori intervallo; Bitget può imporre limiti inferiori")
            client.set_leverage(symbol, product, margin_coin, leverage, hold)
        result = client.place_market(symbol, product, margin_coin, side, "open", qty, tp, sl, margin_mode)
        store.save_trade({"ts": int(time.time()), "symbol": symbol, "productType": product, "side": side, "holdSide": hold, "marginCoin": margin_coin, "qty": qty, "tp": tp, "sl": sl, "order": result, "status": "submitted"})
        return jsonify({"ok": True, "data": result, "warning": "Ordine inviato. Verifica su Bitget che sia stato eseguito e che TP/SL siano presenti."})
    except (KeyError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        log.exception("Trade request failed")
        return jsonify({"ok": False, "error": str(exc)}), 502


@app.post("/api/close-position")
@login_required
def close_position():
    if not live_ok():
        return jsonify({"ok": False, "error": "Trading reale non abilitato"}), 403
    try:
        body = request.get_json(force=True)
        symbol = str(body["symbol"]).upper()
        product = body.get("productType", "USDT-FUTURES")
        hold_side = body["holdSide"]
        if product not in PRODUCTS or hold_side not in ("long", "short"):
            raise ValueError("Parametri chiusura non validi")
        result = client.close_position(symbol, product, hold_side)
        return jsonify({"ok": True, "data": result})
    except (KeyError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502


@app.post("/api/hedge-mode")
@login_required
def hedge_mode():
    try:
        body = request.get_json(silent=True) or {}
        product = body.get("productType", "USDT-FUTURES")
        if product not in PRODUCTS:
            raise ValueError("ProductType non valido")
        result = client.set_position_mode(product, "hedge_mode")
        return jsonify({"ok": True, "data": result, "note": "Richiesta inviata: controlla la modalità effettiva sul conto."})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502


@app.post("/api/connection-test")
@login_required
def connection_test():
    try:
        product = request.args.get("productType", "USDT-FUTURES")
        if product not in PRODUCTS:
            raise ValueError("ProductType non valido")
        account_rows = client.account(product)
        return jsonify({"ok": True, "account": account_rows, "position_mode": client.position_mode(product), "productType": product})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502


@app.post("/api/bot/run-once")
@login_required
def run_once():
    try:
        return jsonify({"ok": True, **engine.cycle()})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502


@app.post("/api/bot/stop")
@login_required
def stop_bot():
    engine.stop()
    return jsonify({"ok": True, "message": "Arresto richiesto. Per riavviare il thread è necessario riavviare il servizio."})


def start_background():
    global _started, ws
    with _start_lock:
        if _started or not env_bool("BACKGROUND_ENABLED", "true"):
            return
        # Keep one Render web worker. Multiple workers would duplicate these loops.
        engine.start()
        threading.Thread(target=monitor_loop, args=(client, store), daemon=True, name="hodlie-anti-stall").start()
        if client.configured():
            ws = ClassicPrivateWS(client.key, client.secret, client.passphrase, store.save_ws_event)
            ws.start()
        _started = True


start_background()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "10000")), debug=False)
