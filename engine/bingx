
import os
import requests

BASE_URL = "https://open-api.bingx.com"

SESSION = requests.Session()
SESSION.headers.update({
    "X-SOURCE-KEY": "BX-AI-SKILL",
    "User-Agent": "HODLIE-AI-PRO"
})


def request_public(path, params=None):
    response = SESSION.get(
        BASE_URL + path,
        params=params or {},
        timeout=15
    )
    response.raise_for_status()

    result = response.json()

    if result.get("code") not in (0, "0", None):
        raise RuntimeError(
            f"BingX error {result.get('code')}: "
            f"{result.get('msg')}"
        )

    return result.get("data", {})


def as_list(data, key=None):
    if isinstance(data, list):
        return data

    if isinstance(data, dict):
        if key and isinstance(data.get(key), list):
            return data[key]

        for value in data.values():
            if isinstance(value, list):
                return value

    return []


def get_spot_symbols():
    data = request_public(
        "/openApi/spot/v1/common/symbols"
    )

    return as_list(data, "symbols")


def get_swap_contracts():
    data = request_public(
        "/openApi/swap/v2/quote/contracts"
    )

    return as_list(data)


def get_spot_tickers():
    data = request_public(
        "/openApi/spot/v1/ticker/24hr"
    )

    return as_list(data)


def get_swap_tickers():
    data = request_public(
        "/openApi/swap/v2/quote/ticker"
    )

    return as_list(data)


def get_klines(symbol, market, interval="15m", limit=250):
    limit = max(60, min(int(limit), 500))

    if market == "SPOT":
        data = request_public(
            "/openApi/spot/v2/market/kline",
            {
                "symbol": symbol,
                "interval": interval,
                "limit": limit
            }
        )
    elif market == "USDT_PERPETUAL":
        data = request_public(
            "/openApi/swap/v3/quote/klines",
            {
                "symbol": symbol,
                "interval": interval,
                "limit": limit
            }
        )
    else:
        raise ValueError("Mercato non supportato")

    rows = as_list(data)

    result = []

    for row in rows:
        try:
            if isinstance(row, list):
                candle = {
                    "time": int(row[0]),
                    "open": float(row[1]),
                    "high": float(row[2]),
                    "low": float(row[3]),
                    "close": float(row[4]),
                    "volume": float(row[5])
                }
            else:
                candle = {
                    "time": int(row.get("time", 0)),
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": float(row["close"]),
                    "volume": float(row.get("volume", 0))
                }

            result.append(candle)

        except (ValueError, TypeError, KeyError):
            continue

    return result


def get_market_universe():
    result = []

    for item in get_spot_symbols():
        if str(item.get("status", "1")) == "1":
            result.append({
                "symbol": item.get("symbol"),
                "market": "SPOT",
                "base": item.get("baseAsset"),
                "quote": item.get("quoteAsset")
            })

    for item in get_swap_contracts():
        if str(item.get("status", "1")) == "1":
            result.append({
                "symbol": item.get("symbol"),
                "market": "USDT_PERPETUAL",
                "base": item.get("asset"),
                "quote": item.get("currency")
            })

    return [
        item for item in result
        if item.get("symbol")
    ]
