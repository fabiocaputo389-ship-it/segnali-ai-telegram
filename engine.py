
import ccxt
import pandas as pd

class TradingEngine:
    def __init__(self, timeframe="15m", candle_limit=120):
        self.timeframe = timeframe
        self.candle_limit = candle_limit

    def scan_one(self, exchange, symbol):
        candles = exchange.fetch_ohlcv(
            symbol, timeframe=self.timeframe, limit=self.candle_limit
        )
        if len(candles) < 60:
            return None

        df = pd.DataFrame(
            candles,
            columns=["time", "open", "high", "low", "close", "volume"]
        )
        close = df["close"]
        df["ema9"] = close.ewm(span=9).mean()
        df["ema21"] = close.ewm(span=21).mean()
        df["ema50"] = close.ewm(span=50).mean()
        df["ema200"] = close.ewm(span=200).mean()

        delta = close.diff()
        gain = delta.clip(lower=0).rolling(14).mean()
        loss = (-delta.clip(upper=0)).rolling(14).mean()
        rs = gain / loss.replace(0, 1e-12)
        df["rsi"] = 100 - (100 / (1 + rs))

        df["volume_avg"] = df["volume"].rolling(20).mean()
        last = df.iloc[-1]
        previous = df.iloc[-2]

        long_trend = last.ema9 > last.ema21 > last.ema50
        short_trend = last.ema9 < last.ema21 < last.ema50

        direction = "NEUTRAL"
        if long_trend:
            direction = "LONG"
        elif short_trend:
            direction = "SHORT"

        rsi = float(last.rsi)
        rsi_confirmed = (
            50 < rsi < 70 if direction == "LONG"
            else 30 < rsi < 50 if direction == "SHORT"
            else False
        )

        volume_ratio = (
            float(last.volume / last.volume_avg)
            if last.volume_avg and last.volume_avg > 0 else 0
        )
        volume_confirmed = volume_ratio >= 1.2

        lookback = df.iloc[-21:-1]
        breakout_confirmed = False
        if direction == "LONG":
            breakout_confirmed = last.close > lookback.high.max()
        elif direction == "SHORT":
            breakout_confirmed = last.close < lookback.low.min()

        trend_confirmed = (
            last.close > last.ema200 if direction == "LONG"
            else last.close < last.ema200 if direction == "SHORT"
            else False
        )

        return {
            "symbol": symbol,
            "price": float(last.close),
            "direction": direction,
            "ema_aligned": bool(long_trend or short_trend),
            "rsi": round(rsi, 2),
            "rsi_confirmed": bool(rsi_confirmed),
            "volume_ratio": round(volume_ratio, 2),
            "volume_confirmed": bool(volume_confirmed),
            "trend_confirmed": bool(trend_confirmed),
            "breakout_confirmed": bool(breakout_confirmed),
            "timeframe": self.timeframe
        }

    def scan(self, exchange, symbols):
        results = []
        for symbol in symbols:
            try:
                item = self.scan_one(exchange, symbol)
                if item:
                    results.append(item)
            except (ccxt.NetworkError, ccxt.ExchangeError, ValueError) as exc:
                results.append({
                    "symbol": symbol,
                    "direction": "ERROR",
                    "error": str(exc)
                })
            except Exception as exc:
                results.append({
                    "symbol": symbol,
                    "direction": "ERROR",
                    "error": str(exc)
                })
        return results

    def status(self):
        return {"timeframe": self.timeframe, "scanner": "READY"}
