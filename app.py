import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

BINGX_BASE_URL = os.environ.get("BINGX_BASE_URL", "https://open-api.bingx.com").rstrip("/")
DEFAULT_HOST = os.environ.get("HOST", "0.0.0.0")
DEFAULT_PORT = int(os.environ.get("PORT", "5000"))

# Alias e nomi ufficiali TradFi / Commodities / Stocks / Indices / Forex su BingX
SYMBOL_ALIASES: Dict[str, str] = {
    # Crypto Majors
    "BTC-USDT": "BTC-USDT",
    "ETH-USDT": "ETH-USDT",
    "SOL-USDT": "SOL-USDT",
    "XRP-USDT": "XRP-USDT",
    # Materie Prime (Commodities)
    "GOLD-USDT": "XAU-USDT",
    "XAU-USDT": "XAU-USDT",
    "XAUUSD-USDT": "XAU-USDT",
    "SILVER-USDT": "XAG-USDT",
    "XAG-USDT": "XAG-USDT",
    "XAGUSD-USDT": "XAG-USDT",
    "WTI-USDT": "WTI-USDT",
    "OILWTI-USDT": "WTI-USDT",
    "USOIL-USDT": "WTI-USDT",
    "BRENT-USDT": "BRENT-USDT",
    "OILBRENT-USDT": "BRENT-USDT",
    "UKOIL-USDT": "BRENT-USDT",
    "NATGAS-USDT": "NATGAS-USDT",
    "NG-USDT": "NATGAS-USDT",
    "XPD-USDT": "XPD-USDT",
    "XNI-USDT": "XNI-USDT",
    "XAL-USDT": "XAL-USDT",
    # Azioni (Stocks)
    "AAPL-USDT": "AAPL-USDT",
    "TSLA-USDT": "TSLA-USDT",
    "NVDA-USDT": "NVDA-USDT",
    "MSFT-USDT": "MSFT-USDT",
    "AMZN-USDT": "AMZN-USDT",
    "GOOGL-USDT": "GOOGL-USDT",
    "META-USDT": "META-USDT",
    "JPM-USDT": "JPM-USDT",
    # Indici (Indices)
    "SP500-USDT": "SP500-USDT",
    "SPX-USDT": "SP500-USDT",
    "SPX500-USDT": "SP500-USDT",
    "NASDAQ100-USDT": "NASDAQ100-USDT",
    "NDX-USDT": "NASDAQ100-USDT",
    "DOWJONES-USDT": "DOWJONES-USDT",
    "DJI-USDT": "DOWJONES-USDT",
    # Forex
    "EURUSD-USDT": "EURUSD-USDT",
    "EUR-USDT": "EURUSD-USDT",
    "GBPUSD-USDT": "GBPUSD-USDT",
    "USDJPY-USDT": "USDJPY-USDT",
    "AUDUSD-USDT": "AUDUSD-USDT",
}

SCHOLAR_BRAIN_FILE = os.environ.get(
    "SCHOLAR_BRAIN_FILE",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "hodlie_scholar_15_state.json"),
)

_CONTRACTS_CACHE: Dict[str, Any] = {"ts": 0.0, "symbols": set()}


def _default_scholar_state() -> Dict[str, Any]:
    return {
        "robot_id": 15,
        "name": "Hodlie-Scholar",
        "level": 1,
        "xp": 0,
        "qi": 112.0,
        "studied_cycles": 0,
        "filtered_false_signals": 0,
        "filtered_false_breakouts": 0,
        "profit_wins": 0,
        "profit_losses": 0,
        "best_params": {
            "ema_fast": 9,
            "ema_slow": 21,
            "ema_trend": 50,
            "min_score": 68.0,
            "tp_pct": 1.8,
            "sl_pct": 0.9,
            "breakout_atr_mult": 0.35,
        },
        "shared_intel": {
            "symbol": "BTC-USDT",
            "market": "SPOT",
            "verdict": "ATTESA STUDIO",
            "side": "NEUTRAL",
            "score": 0.0,
            "ema_fast_val": 0.0,
            "ema_slow_val": 0.0,
            "atr_pct": 0.0,
            "false_breakout_risk": 0.0,
            "note": "In attesa di serie klines per calcolo matematico EMA/Score/Rotture.",
        },
        "outcome_history": [],
        "updated_at": None,
    }


def _load_scholar_state() -> Dict[str, Any]:
    base = _default_scholar_state()
    try:
        if os.path.exists(SCHOLAR_BRAIN_FILE):
            with open(SCHOLAR_BRAIN_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                merged = {**base, **data}
                merged["best_params"] = {**base["best_params"], **(data.get("best_params") or {})}
                merged["shared_intel"] = {**base["shared_intel"], **(data.get("shared_intel") or {})}
                return merged
    except Exception:
        pass
    return base


def _save_scholar_state(state_obj: Dict[str, Any]) -> None:
    try:
        state_obj["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(SCHOLAR_BRAIN_FILE, "w", encoding="utf-8") as f:
            json.dump(state_obj, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


SCHOLAR_STATE: Dict[str, Any] = _load_scholar_state()


def _compute_ema_series(values: List[float], period: int) -> List[float]:
    if not values:
        return []
    p = max(1, int(period))
    k = 2.0 / (p + 1.0)
    out: List[float] = [float(values[0])]
    for v in values[1:]:
        prev = out[-1]
        out.append((float(v) * k) + (prev * (1.0 - k)))
    return out


def _compute_atr(candles: List[Dict[str, float]], period: int = 14) -> float:
    if len(candles) < 2:
        return 0.0
    trs: List[float] = []
    for i in range(1, len(candles)):
        cur = candles[i]
        prev = candles[i - 1]
        h = float(cur.get("high") or cur.get("close") or 0.0)
        l = float(cur.get("low") or cur.get("close") or 0.0)
        pc = float(prev.get("close") or cur.get("close") or 0.0)
        tr = max(h - l, abs(h - pc), abs(l - pc))
        trs.append(max(0.0, tr))
    if not trs:
        return 0.0
    slice_trs = trs[-max(1, min(len(trs), period)) :]
    return sum(slice_trs) / len(slice_trs)


def analyze_and_study_klines(
    symbol: str,
    market: str,
    candles: List[Dict[str, float]],
    current_tp_pct: Optional[float] = None,
    current_sl_pct: Optional[float] = None,
) -> Dict[str, Any]:
    sym = normalize_symbol(symbol)
    mkt = (market or "SPOT").strip().upper()
    bp = SCHOLAR_STATE["best_params"]

    closes = [float(c.get("close") or 0.0) for c in candles if float(c.get("close") or 0.0) > 0]
    if len(closes) < 8:
        intel = {
            **SCHOLAR_STATE["shared_intel"],
            "symbol": sym,
            "market": mkt,
            "verdict": "DATI INSUFFICIENTI",
            "side": "NEUTRAL",
            "score": 0.0,
            "note": f"Servono almeno 8 candele su {sym} ({mkt}) per calcolo EMA/Score millimetrico.",
        }
        SCHOLAR_STATE["shared_intel"] = intel
        _save_scholar_state(SCHOLAR_STATE)
        return {"scholar": SCHOLAR_STATE, "intel": intel}

    ema_fast_p = int(bp.get("ema_fast", 9))
    ema_slow_p = int(bp.get("ema_slow", 21))
    ema_trend_p = int(bp.get("ema_trend", 50))

    ema_f = _compute_ema_series(closes, ema_fast_p)
    ema_s = _compute_ema_series(closes, ema_slow_p)
    ema_t = _compute_ema_series(closes, ema_trend_p)

    last_c = closes[-1]
    prev_c = closes[-2]
    f_now, f_prev = ema_f[-1], ema_f[-2]
    s_now, s_prev = ema_s[-1], ema_s[-2]
    t_now = ema_t[-1]

    atr_abs = _compute_atr(candles, period=14)
    atr_pct = (atr_abs / last_c * 100.0) if last_c > 0 else 0.0

    recent_window = closes[-12:-1] if len(closes) > 12 else closes[:-1]
    range_high = max(recent_window) if recent_window else last_c
    range_low = min(recent_window) if recent_window else last_c

    breakout_buffer = max(atr_abs * float(bp.get("breakout_atr_mult", 0.35)), last_c * 0.0012)
    broke_up = last_c > (range_high + breakout_buffer)
    broke_down = last_c < (range_low - breakout_buffer)

    prev_broke_up = prev_c > range_high
    prev_broke_down = prev_c < range_low
    false_breakout_up = prev_broke_up and (last_c <= range_high)
    false_breakout_down = prev_broke_down and (last_c >= range_low)

    ema_spread_pct = ((f_now - s_now) / s_now * 100.0) if s_now > 0 else 0.0
    slope_fast = ((f_now - f_prev) / f_prev * 100.0) if f_prev > 0 else 0.0
    slope_slow = ((s_now - s_prev) / s_prev * 100.0) if s_prev > 0 else 0.0

    bull_alignment = (last_c >= f_now) and (f_now >= s_now) and (last_c >= t_now * 0.995)
    bear_alignment = (last_c <= f_now) and (f_now <= s_now) and (last_c <= t_now * 1.005)

    raw_score = 50.0
    if bull_alignment or bear_alignment:
        raw_score += 18.0

    spread_ratio = abs(ema_spread_pct) / max(0.05, atr_pct)
    raw_score += min(18.0, spread_ratio * 9.0)

    slope_align = (slope_fast * slope_slow) > 0
    if slope_align:
        raw_score += min(8.0, (abs(slope_fast) + abs(slope_slow)) * 25.0)
    else:
        raw_score -= 10.0

    false_breakout_risk = 15.0
    if false_breakout_up or false_breakout_down:
        raw_score -= 28.0
        false_breakout_risk = 88.0
        SCHOLAR_STATE["filtered_false_breakouts"] += 1
    elif (broke_up and not bull_alignment) or (broke_down and not bear_alignment):
        raw_score -= 18.0
        false_breakout_risk = 66.0
        SCHOLAR_STATE["filtered_false_signals"] += 1
    elif broke_up or broke_down:
        raw_score += 8.0
        false_breakout_risk = 24.0
    else:
        false_breakout_risk = 38.0

    last_move_pct = abs(last_c - prev_c) / prev_c * 100.0 if prev_c > 0 else 0.0
    if atr_pct > 0 and last_move_pct > atr_pct * 2.4:
        raw_score -= 12.0
        false_breakout_risk = min(95.0, false_breakout_risk + 20.0)
        SCHOLAR_STATE["filtered_false_signals"] += 1

    final_score = round(max(0.0, min(100.0, round(raw_score, 2))), 2)
    min_score_req = float(bp.get("min_score", 68.0))

    opt_tp = round(max(0.8, min(6.0, atr_pct * 1.45 if atr_pct > 0 else float(current_tp_pct or 1.8))), 2)
    opt_sl = round(max(0.4, min(3.0, opt_tp * 0.5)), 2)

    if final_score >= min_score_req and false_breakout_risk < 50.0:
        if f_now >= s_now and last_c >= f_now:
            side = "LONG"
            verdict = "SEGNALE VALIDATO LONG"
        elif f_now <= s_now and last_c <= f_now:
            side = "SHORT" if mkt == "SWAP" else "NEUTRAL"
            verdict = "SEGNALE VALIDATO SHORT" if mkt == "SWAP" else "FILTRATO (SPOT SOLO LONG)"
        else:
            side = "NEUTRAL"
            verdict = "FALSO SEGNALE BLOCCATO"
            SCHOLAR_STATE["filtered_false_signals"] += 1
    else:
        side = "NEUTRAL"
        if false_breakout_risk >= 60.0:
            verdict = "FALSA ROTTURA ELIMINATA"
        elif final_score < min_score_req:
            verdict = "FALSO SEGNALE BLOCCATO"
            SCHOLAR_STATE["filtered_false_signals"] += 1
        else:
            verdict = "ATTESA CONFERMA EMA/SCORE"

    SCHOLAR_STATE["studied_cycles"] += 1
    SCHOLAR_STATE["xp"] += 14
    while SCHOLAR_STATE["xp"] >= 100:
        SCHOLAR_STATE["xp"] -= 100
        SCHOLAR_STATE["level"] += 1

    qi_gain = 0.35 if "VALIDATO" in verdict else 0.55
    SCHOLAR_STATE["qi"] = round(min(210.0, float(SCHOLAR_STATE.get("qi", 112.0)) + qi_gain), 2)

    tot_trades = SCHOLAR_STATE["profit_wins"] + SCHOLAR_STATE["profit_losses"]
    if tot_trades > 0:
        win_rate = SCHOLAR_STATE["profit_wins"] / tot_trades
        if win_rate < 0.52 and tot_trades >= 2:
            bp["min_score"] = round(min(86.0, float(bp.get("min_score", 68.0)) + 1.2), 1)
        elif win_rate >= 0.65 and tot_trades >= 3:
            bp["min_score"] = round(max(60.0, float(bp.get("min_score", 68.0)) - 0.6), 1)

    bp["tp_pct"] = opt_tp
    bp["sl_pct"] = opt_sl
    SCHOLAR_STATE["best_params"] = bp

    note = (
        f"Score {final_score}/100 (soglia {bp['min_score']}) | EMA({ema_fast_p})={round(f_now, 4)} vs "
        f"EMA({ema_slow_p})={round(s_now, 4)} | Rischio falsa rottura {round(false_breakout_risk, 1)}% | "
        f"Target studio TP +{opt_tp}% / SL -{opt_sl}%"
    )

    intel = {
        "symbol": sym,
        "market": mkt,
        "verdict": verdict,
        "side": side,
        "score": final_score,
        "min_score": bp["min_score"],
        "ema_fast_val": round(f_now, 6),
        "ema_slow_val": round(s_now, 6),
        "ema_trend_val": round(t_now, 6),
        "atr_pct": round(atr_pct, 4),
        "false_breakout_risk": round(false_breakout_risk, 1),
        "recommended_tp_pct": opt_tp,
        "recommended_sl_pct": opt_sl,
        "note": note,
    }
    SCHOLAR_STATE["shared_intel"] = intel
    _save_scholar_state(SCHOLAR_STATE)
    return {"scholar": SCHOLAR_STATE, "intel": intel}


def record_scholar_profit_outcome(
    symbol: str,
    market: str,
    pnl_usdt: float,
    score_used: Optional[float] = None,
    tp_pct: Optional[float] = None,
    sl_pct: Optional[float] = None,
) -> Dict[str, Any]:
    pnl = float(pnl_usdt or 0.0)
    bp = SCHOLAR_STATE["best_params"]
    if pnl >= 0:
        SCHOLAR_STATE["profit_wins"] += 1
        SCHOLAR_STATE["xp"] += 25
        SCHOLAR_STATE["qi"] = round(min(210.0, float(SCHOLAR_STATE.get("qi", 112.0)) + 1.1), 2)
        if score_used is not None and float(score_used) > 0:
            cur_min = float(bp.get("min_score", 68.0))
            bp["min_score"] = round(max(58.0, min(85.0, cur_min * 0.85 + float(score_used) * 0.15)), 1)
    else:
        SCHOLAR_STATE["profit_losses"] += 1
        SCHOLAR_STATE["xp"] += 20
        SCHOLAR_STATE["qi"] = round(min(210.0, float(SCHOLAR_STATE.get("qi", 112.0)) + 0.9), 2)
        bp["min_score"] = round(min(88.0, float(bp.get("min_score", 68.0)) + 1.8), 1)
        bp["sl_pct"] = round(max(0.35, float(sl_pct or bp.get("sl_pct", 0.9)) * 0.85), 2)

    if tp_pct is not None and float(tp_pct) > 0:
        bp["tp_pct"] = round(float(tp_pct), 2)

    while SCHOLAR_STATE["xp"] >= 100:
        SCHOLAR_STATE["xp"] -= 100
        SCHOLAR_STATE["level"] += 1

    SCHOLAR_STATE["best_params"] = bp
    SCHOLAR_STATE["outcome_history"] = ([
        {
            "ts": time.strftime("%H:%M:%S"),
            "symbol": normalize_symbol(symbol),
            "market": (market or "SPOT").upper(),
            "pnl": round(pnl, 4),
            "min_score": bp["min_score"],
            "tp_pct": bp["tp_pct"],
            "sl_pct": bp["sl_pct"],
        }
    ] + (SCHOLAR_STATE.get("outcome_history") or []))[:40]
    _save_scholar_state(SCHOLAR_STATE)
    return SCHOLAR_STATE


def normalize_symbol(raw_symbol: str) -> str:
    sym = (raw_symbol or "BTC-USDT").strip().upper().replace("_", "-").replace("/", "-")
    if "-" not in sym and sym.endswith("USDT") and len(sym) > 4:
        sym = f"{sym[:-4]}-USDT"
    return SYMBOL_ALIASES.get(sym, sym)


def get_credentials() -> Tuple[str, str]:
    api_key = (
        request.headers.get("X-BX-APIKEY")
        or request.args.get("apiKey")
        or os.environ.get("BINGX_API_KEY")
        or ""
    ).strip()
    api_secret = (
        request.headers.get("X-BX-APISECRET")
        or request.args.get("apiSecret")
        or os.environ.get("BINGX_API_SECRET")
        or ""
    ).strip()
    return api_key, api_secret


def sign_query(params: Dict[str, Any], secret: str) -> str:
    clean: Dict[str, str] = {}
    for k, v in params.items():
        if v is not None and v != "":
            clean[str(k)] = str(v)
    clean["timestamp"] = str(int(time.time() * 1000))
    query_str = urllib.parse.urlencode(sorted(clean.items()))
    signature = hmac.new(
        secret.encode("utf-8"),
        query_str.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{query_str}&signature={signature}"


def http_get_json(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 12,
) -> Tuple[int, Dict[str, Any]]:
    req_headers = {"User-Agent": "HodlieDashboard/9.8"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            body = resp.read().decode("utf-8", errors="replace")
            return status, json.loads(body) if body else {}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        try:
            parsed = json.loads(body) if body else {}
        except Exception:
            parsed = {"msg": body or str(e)}
        return e.code, {
            "code": parsed.get("code", -1),
            "msg": parsed.get("msg") or str(e),
            "data": parsed.get("data"),
        }
    except Exception as e:
        return 502, {"code": -1, "msg": str(e), "error": str(e)}


def http_signed_request(
    method: str,
    path: str,
    params: Optional[Dict[str, Any]],
    api_key: str,
    api_secret: str,
    timeout: int = 15,
) -> Tuple[int, Dict[str, Any]]:
    signed_qs = sign_query(params or {}, api_secret)
    url = f"{BINGX_BASE_URL}{path}?{signed_qs}"
    headers = {
        "X-BX-APIKEY": api_key,
        "Content-Type": "application/json",
        "User-Agent": "HodlieDashboard/9.8",
    }
    req = urllib.request.Request(url, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            body = resp.read().decode("utf-8", errors="replace")
            return status, json.loads(body) if body else {}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        try:
            parsed = json.loads(body) if body else {}
        except Exception:
            parsed = {"msg": body or str(e)}
        return e.code, {
            "code": parsed.get("code", -1),
            "msg": parsed.get("msg") or parsed.get("message") or str(e),
            "data": parsed.get("data"),
        }
    except Exception as e:
        return 502, {"code": -1, "msg": str(e), "error": str(e)}


def fetch_bingx_swap_contracts() -> List[Dict[str, Any]]:
    url = f"{BINGX_BASE_URL}/openApi/swap/v2/quote/contracts"
    _, payload = http_get_json(url, timeout=12)
    raw = payload.get("data")
    contracts = raw if isinstance(raw, list) else []
    syms = set()
    for c in contracts:
        if isinstance(c, dict) and c.get("symbol"):
            syms.add(str(c["symbol"]).strip().upper())
    if syms:
        _CONTRACTS_CACHE["ts"] = time.time()
        _CONTRACTS_CACHE["symbols"] = syms
    return contracts


def resolve_candidate_symbols(raw_symbol: str) -> List[str]:
    base_sym = normalize_symbol(raw_symbol)
    prefix = base_sym.split("-")[0] if "-" in base_sym else base_sym
    candidates: List[str] = [base_sym]

    extra_map: Dict[str, List[str]] = {
        "XAU": ["XAU-USDT", "GOLD-USDT", "XAUUSD-USDT"],
        "XAG": ["XAG-USDT", "SILVER-USDT", "XAGUSD-USDT"],
        "WTI": ["WTI-USDT", "USOIL-USDT", "OILWTI-USDT", "CL-USDT"],
        "BRENT": ["BRENT-USDT", "UKOIL-USDT", "OILBRENT-USDT"],
        "NATGAS": ["NATGAS-USDT", "NG-USDT"],
        "SP500": ["SP500-USDT", "SPX-USDT", "SPX500-USDT", "US500-USDT"],
        "NASDAQ100": ["NASDAQ100-USDT", "NDX-USDT", "NAS100-USDT", "US100-USDT"],
        "DOWJONES": ["DOWJONES-USDT", "DJI-USDT", "US30-USDT"],
        "EURUSD": ["EURUSD-USDT", "EUR-USDT"],
        "GBPUSD": ["GBPUSD-USDT", "GBP-USDT"],
        "USDJPY": ["USDJPY-USDT", "JPY-USDT"],
        "AUDUSD": ["AUDUSD-USDT", "AUD-USDT"],
    }
    for alt in extra_map.get(prefix, []):
        if alt not in candidates:
            candidates.append(alt)

    # Cerca anche corrispondenze esatte nella lista contratti Swap di BingX
    if (time.time() - float(_CONTRACTS_CACHE.get("ts") or 0.0)) > 600:
        fetch_bingx_swap_contracts()
    live_syms = _CONTRACTS_CACHE.get("symbols") or set()
    for s in live_syms:
        if s == prefix or s.startswith(f"{prefix}-") or s.startswith(f"{prefix}USDT"):
            if s not in candidates:
                candidates.insert(0, s)

    return candidates


def fetch_ticker_data(symbol: str, market: str) -> Dict[str, Any]:
    mkt = (market or "SPOT").strip().upper()
    candidates = resolve_candidate_symbols(symbol)
    last_err = f"Simbolo non trovato su BingX ({symbol})"

    for sym in candidates:
        encoded_sym = urllib.parse.quote(sym)
        if mkt == "SWAP":
            urls = [
                f"{BINGX_BASE_URL}/openApi/swap/v2/quote/ticker?symbol={encoded_sym}",
                f"{BINGX_BASE_URL}/openApi/spot/v1/ticker/24hr?symbol={encoded_sym}",
            ]
        else:
            urls = [
                f"{BINGX_BASE_URL}/openApi/spot/v1/ticker/24hr?symbol={encoded_sym}",
                f"{BINGX_BASE_URL}/openApi/swap/v2/quote/ticker?symbol={encoded_sym}",
            ]

        for url in urls:
            _, payload = http_get_json(url)
            if str(payload.get("code", "")) == "0":
                raw_data = payload.get("data")
                entry: Dict[str, Any] = {}
                if isinstance(raw_data, list) and raw_data:
                    entry = raw_data[0] if isinstance(raw_data[0], dict) else {}
                elif isinstance(raw_data, dict):
                    entry = raw_data

                price_val = entry.get("lastPrice") or entry.get("price") or entry.get("close") or 0
                chg_raw = entry.get("priceChangePercent") or entry.get("changePercent") or "0"
                chg_clean = str(chg_raw).replace("%", "").strip()
                try:
                    price_num = float(price_val)
                except Exception:
                    price_num = 0.0
                try:
                    chg_num = float(chg_clean)
                except Exception:
                    chg_num = 0.0

                if price_num > 0:
                    return {
                        "code": 0,
                        "symbol": sym,
                        "requestedSymbol": normalize_symbol(symbol),
                        "market": mkt,
                        "price": price_num,
                        "priceChangePercent": chg_num,
                    }
            elif payload.get("msg"):
                last_err = str(payload.get("msg"))

    return {"code": -1, "msg": last_err, "error": last_err, "symbol": normalize_symbol(symbol), "market": mkt}


def fetch_klines_data(symbol: str, interval: str, market: str, limit: int = 36) -> Dict[str, Any]:
    mkt = (market or "SPOT").strip().upper()
    iv = (interval or "1h").strip()
    lim = max(8, min(200, int(limit or 60)))
    encoded_iv = urllib.parse.quote(iv)
    candidates = resolve_candidate_symbols(symbol)
    last_err = f"Klines non disponibili per {symbol}"

    for sym in candidates:
        encoded_sym = urllib.parse.quote(sym)
        if mkt == "SWAP":
            urls = [
                f"{BINGX_BASE_URL}/openApi/swap/v3/quote/klines?symbol={encoded_sym}&interval={encoded_iv}&limit={lim}",
                f"{BINGX_BASE_URL}/openApi/swap/v2/quote/klines?symbol={encoded_sym}&interval={encoded_iv}&limit={lim}",
                f"{BINGX_BASE_URL}/openApi/spot/v1/market/kline?symbol={encoded_sym}&interval={encoded_iv}&limit={lim}",
            ]
        else:
            urls = [
                f"{BINGX_BASE_URL}/openApi/spot/v1/market/kline?symbol={encoded_sym}&interval={encoded_iv}&limit={lim}",
                f"{BINGX_BASE_URL}/openApi/swap/v3/quote/klines?symbol={encoded_sym}&interval={encoded_iv}&limit={lim}",
            ]

        for url in urls:
            _, payload = http_get_json(url)
            if str(payload.get("code", "")) == "0" and isinstance(payload.get("data"), list):
                normalized: List[Dict[str, float]] = []
                for item in payload["data"]:
                    if isinstance(item, dict):
                        o = float(item.get("open") or 0)
                        h = float(item.get("high") or item.get("close") or 0)
                        l = float(item.get("low") or item.get("close") or 0)
                        c = float(item.get("close") or 0)
                    elif isinstance(item, (list, tuple)) and len(item) >= 5:
                        o = float(item[1] or 0)
                        h = float(item[2] or item[4] or 0)
                        l = float(item[3] or item[4] or 0)
                        c = float(item[4] or 0)
                    else:
                        continue
                    if c > 0:
                        normalized.append({
                            "open": o,
                            "high": max(h, o, c),
                            "low": min(l, o, c) if l > 0 else min(o, c),
                            "close": c,
                        })
                if normalized:
                    return {"code": 0, "symbol": sym, "market": mkt, "interval": iv, "data": normalized}
            elif payload.get("msg"):
                last_err = str(payload.get("msg"))

    return {"code": -1, "msg": last_err, "error": last_err, "data": []}


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/health")
def health():
    return jsonify({"status": "ok", "version": "9.8-scholar15-tradfi", "base_url": BINGX_BASE_URL})


@app.route("/api/bingx/contracts")
def api_bingx_contracts():
    contracts = fetch_bingx_swap_contracts()
    return jsonify({"code": 0, "count": len(contracts), "symbols": sorted(list(_CONTRACTS_CACHE.get("symbols") or []))}), 200


@app.route("/api/scholar/state")
def api_scholar_state():
    return jsonify({"code": 0, "scholar": SCHOLAR_STATE, "intel": SCHOLAR_STATE.get("shared_intel")}), 200


@app.route("/api/scholar/analyze", methods=["POST"])
def api_scholar_analyze():
    body = request.get_json(silent=True) or {}
    symbol = str(body.get("symbol") or "BTC-USDT")
    market = str(body.get("market") or "SPOT")
    interval = str(body.get("interval") or "1h")
    tp_pct = body.get("tpPct")
    sl_pct = body.get("slPct")
    kl = fetch_klines_data(symbol, interval, market, limit=60)
    candles = kl.get("data") if isinstance(kl.get("data"), list) else []
    res = analyze_and_study_klines(
        symbol=symbol,
        market=market,
        candles=candles,
        current_tp_pct=float(tp_pct) if tp_pct is not None else None,
        current_sl_pct=float(sl_pct) if sl_pct is not None else None,
    )
    return jsonify({"code": 0, **res}), 200


@app.route("/api/scholar/outcome", methods=["POST"])
def api_scholar_outcome():
    body = request.get_json(silent=True) or {}
    symbol = str(body.get("symbol") or "BTC-USDT")
    market = str(body.get("market") or "SPOT")
    pnl = float(body.get("pnlUsdt") or 0.0)
    score_used = body.get("score")
    tp_pct = body.get("tpPct")
    sl_pct = body.get("slPct")
    updated = record_scholar_profit_outcome(
        symbol=symbol,
        market=market,
        pnl_usdt=pnl,
        score_used=float(score_used) if score_used is not None else None,
        tp_pct=float(tp_pct) if tp_pct is not None else None,
        sl_pct=float(sl_pct) if sl_pct is not None else None,
    )
    return jsonify({"code": 0, "scholar": updated}), 200


@app.route("/api/bingx/ticker")
def api_ticker():
    symbol = request.args.get("symbol", "BTC-USDT")
    market = request.args.get("market", "SPOT")
    res = fetch_ticker_data(symbol, market)
    code_http = 200 if str(res.get("code")) == "0" else 400
    return jsonify(res), code_http


@app.route("/api/bingx/klines")
def api_klines():
    symbol = request.args.get("symbol", "BTC-USDT")
    interval = request.args.get("interval", "1h")
    market = request.args.get("market", "SPOT")
    limit = request.args.get("limit", "60")
    res = fetch_klines_data(symbol, interval, market, int(limit or 60))
    code_http = 200 if str(res.get("code")) == "0" else 400
    return jsonify(res), code_http


@app.route("/api/bingx/account")
def api_account():
    api_key, api_secret = get_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "msg": "API Key o Secret Key mancante"}), 400

    status, payload = http_signed_request("GET", "/openApi/swap/v2/user/balance", {}, api_key, api_secret)
    if status == 200 and str(payload.get("code", "")) == "0":
        raw_data = payload.get("data")
        if isinstance(raw_data, dict) and isinstance(raw_data.get("balance"), dict):
            payload["data"] = [raw_data["balance"]]
        elif isinstance(raw_data, dict) and "asset" in raw_data:
            payload["data"] = [raw_data]
        return jsonify(payload), 200

    st_std, pay_std = http_signed_request("GET", "/openApi/contract/v1/balance", {}, api_key, api_secret)
    if st_std == 200 and str(pay_std.get("code", "")) == "0":
        return jsonify(pay_std), 200

    return jsonify(payload), (200 if status == 200 else status)


@app.route("/api/bingx/positions")
def api_positions():
    api_key, api_secret = get_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "msg": "API Key o Secret Key mancante"}), 400
    status, payload = http_signed_request("GET", "/openApi/swap/v2/user/positions", {}, api_key, api_secret)
    return jsonify(payload), (200 if status == 200 else status)


@app.route("/api/bingx/spot/balance")
def api_spot_balance():
    api_key, api_secret = get_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "msg": "API Key o Secret Key mancante"}), 400
    status, payload = http_signed_request("GET", "/openApi/spot/v1/account/balance", {}, api_key, api_secret)
    return jsonify(payload), (200 if status == 200 else status)


@app.route("/api/bingx/order", methods=["POST"])
def api_order():
    api_key, api_secret = get_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "msg": "API Key o Secret Key mancante"}), 400

    body = request.get_json(silent=True) or {}
    market = str(body.get("market") or "SPOT").strip().upper()
    symbol = normalize_symbol(str(body.get("symbol") or "BTC-USDT"))
    position_side = str(body.get("positionSide") or "LONG").strip().upper()
    raw_side = str(body.get("side") or "").strip().upper()
    if raw_side in ("BUY", "SELL"):
        side = raw_side
    else:
        side = "SELL" if position_side == "SHORT" else "BUY"

    margin_usdt = float(body.get("marginUsdt") or 10.0)
    leverage = max(1, min(125, int(body.get("leverage") or 1)))
    tp_pct = body.get("tpPct")
    sl_pct = body.get("slPct")

    if margin_usdt <= 0:
        return jsonify({"code": -1, "msg": "Importo USDT non valido"}), 400

    if market == "SPOT":
        order_params: Dict[str, Any] = {
            "symbol": symbol,
            "side": side,
            "type": "MARKET",
        }
        if side == "BUY":
            order_params["quoteOrderQty"] = f"{margin_usdt:.2f}"
        else:
            ticker = fetch_ticker_data(symbol, "SPOT")
            px = float(ticker.get("price") or 0)
            if px <= 0:
                return jsonify({"code": -1, "msg": f"Prezzo SPOT non disponibile per {symbol}"}), 400
            qty = margin_usdt / px
            order_params["quantity"] = f"{qty:.6f}".rstrip("0").rstrip(".")

        status, payload = http_signed_request("POST", "/openApi/spot/v1/trade/order", order_params, api_key, api_secret)
        return jsonify(payload), (200 if status == 200 else status)

    resolved_swap_sym = resolve_candidate_symbols(symbol)[0]

    http_signed_request(
        "POST",
        "/openApi/swap/v2/trade/leverage",
        {
            "symbol": resolved_swap_sym,
            "side": position_side if position_side in ("LONG", "SHORT") else "BOTH",
            "leverage": leverage,
        },
        api_key,
        api_secret,
    )

    ticker = fetch_ticker_data(resolved_swap_sym, "SWAP")
    px = float(ticker.get("price") or 0)
    if px <= 0:
        return jsonify({"code": -1, "msg": f"Prezzo SWAP non disponibile per {resolved_swap_sym}"}), 400

    notional_usdt = margin_usdt * leverage
    quantity = notional_usdt / px
    qty_str = f"{quantity:.4f}".rstrip("0").rstrip(".") or "0.001"

    swap_params: Dict[str, Any] = {
        "symbol": resolved_swap_sym,
        "side": side,
        "positionSide": position_side if position_side in ("LONG", "SHORT") else ("SHORT" if side == "SELL" else "LONG"),
        "type": "MARKET",
        "quantity": qty_str,
    }

    try:
        tp_f = float(tp_pct) if tp_pct is not None else None
        sl_f = float(sl_pct) if sl_pct is not None else None
    except Exception:
        tp_f, sl_f = None, None

    is_short = swap_params["positionSide"] == "SHORT"
    if tp_f and tp_f > 0:
        tp_price = px * (1.0 - tp_f / 100.0) if is_short else px * (1.0 + tp_f / 100.0)
        swap_params["takeProfit"] = json.dumps({
            "type": "TAKE_PROFIT_MARKET",
            "stopPrice": round(tp_price, 6),
            "workingType": "MARK_PRICE",
        })
    if sl_f and sl_f > 0:
        sl_price = px * (1.0 + sl_f / 100.0) if is_short else px * (1.0 - sl_f / 100.0)
        swap_params["stopLoss"] = json.dumps({
            "type": "STOP_MARKET",
            "stopPrice": round(sl_price, 6),
            "workingType": "MARK_PRICE",
        })

    status, payload = http_signed_request("POST", "/openApi/swap/v2/trade/order", swap_params, api_key, api_secret)
    return jsonify(payload), (200 if status == 200 else status)


@app.route("/api/bingx/close", methods=["POST"])
def api_close():
    api_key, api_secret = get_credentials()
    if not api_key or not api_secret:
        return jsonify({"code": -1, "msg": "API Key o Secret Key mancante"}), 400

    body = request.get_json(silent=True) or {}
    symbol = normalize_symbol(str(body.get("symbol") or ""))
    position_side = str(body.get("positionSide") or "LONG").strip().upper()
    quantity = body.get("quantity")

    if not symbol or not quantity:
        return jsonify({"code": -1, "msg": "Simbolo o quantità mancante per la chiusura"}), 400

    close_side = "BUY" if position_side == "SHORT" else "SELL"
    qty_str = str(quantity).strip()

    close_params: Dict[str, Any] = {
        "symbol": symbol,
        "side": close_side,
        "positionSide": position_side if position_side in ("LONG", "SHORT") else "LONG",
        "type": "MARKET",
        "quantity": qty_str,
    }

    status, payload = http_signed_request("POST", "/openApi/swap/v2/trade/order", close_params, api_key, api_secret)
    return jsonify(payload), (200 if status == 200 else status)


if __name__ == "__main__":
    app.run(host=DEFAULT_HOST, port=DEFAULT_PORT, debug=False)
