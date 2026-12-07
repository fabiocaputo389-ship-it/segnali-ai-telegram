
from engine.indicators import (
    ema, rsi, atr, macd, bollinger
)


def analyze_market(symbol, market, candles):
    if len(candles) < 200:
        raise ValueError(
            "Servono almeno 200 candele"
        )

    closes = [x["close"] for x in candles]

    last = closes[-1]

    indicators = {
        "ema9": ema(closes, 9),
        "ema21": ema(closes, 21),
        "ema50": ema(closes, 50),
        "ema100": ema(closes, 100),
        "ema200": ema(closes, 200),
        "rsi": rsi(closes),
        "macd": macd(closes),
        "atr": atr(candles),
        "bollinger": bollinger(closes)
    }

    score = 50

    if indicators["ema9"] > indicators["ema21"]:
        score += 10
    else:
        score -= 10

    if indicators["ema21"] > indicators["ema50"]:
        score += 12
    else:
        score -= 12

    if indicators["ema50"] > indicators["ema100"]:
        score += 8
    else:
        score -= 8

    if indicators["ema100"] > indicators["ema200"]:
        score += 8
    else:
        score -= 8

    rv = indicators["rsi"]

    if rv is not None:
        if 52 <= rv <= 68:
            score += 10
        elif 32 <= rv < 48:
            score -= 10
        elif rv > 75 or rv < 25:
            score -= 5

    if indicators["macd"] is not None:
        score += 5 if indicators["macd"] > 0 else -5

    score = max(0, min(100, score))

    if score >= 70:
        signal = "LONG"
    elif score <= 30:
        signal = "SHORT"
    else:
        signal = "WAIT"

    return {
        "symbol": symbol,
        "market": market,
        "price": last,
        "score": score,
        "signal": signal,
        "indicators": indicators,
        "candles": candles[-100:]
    }
