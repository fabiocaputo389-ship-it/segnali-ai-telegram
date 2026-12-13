
import ccxt
import pandas as pd


class TradingEngine:

    def __init__(self, timeframe="15m", candle_limit=250):
        self.timeframe = timeframe
        self.candle_limit = candle_limit

    def scan_one(self, exchange, symbol):
        candles = exchange.fetch_ohlcv(
            symbol,
            timeframe=self.timeframe,
            limit=self.candle_limit
        )

        if len(candles) < 200:
            return None

        df = pd.DataFrame(
            candles,
            columns=[
                "time", "open", "high",
                "low", "close", "volume"
            ]
        )

        close = df["close"]

        df["ema9"] = close.ewm(span=9, adjust=False).mean()
        df["ema21"] = close.ewm(span=21, adjust=False).mean()
        df["ema50"] = close.ewm(span=50, adjust=False).mean()
        df["ema200"] = close.ewm(span=200, adjust=False).mean()

        delta = close.diff()
        gain = delta.clip(lower=0).ewm(
            alpha=1/14, adjust=False
        ).mean()
        loss = (-delta.clip(upper=0)).ewm(
            alpha=1/14, adjust=False
        ).mean()

        rs = gain / loss.replace(0, 1e-12)
        df["rsi"] = 100 - (100 / (1 + rs))

        df["volume_avg"] = df["volume"].rolling(20).mean()

        last = df.iloc[-1]

        long_trend = (
            last.ema9 > last.ema21 >
            last.ema50 > last.ema200
        )

        short_trend = (
            last.ema9 < last.ema21 <
            last.ema50 < last.ema200
        )

        direction = "NEUTRAL"

        if long_trend:
            direction = "LONG"
        elif short_trend:
            direction = "SHORT"

        rsi = float(last.rsi)

        if direction == "LONG":
            rsi_confirmed = 50 < rsi < 70
        elif direction == "SHORT":
            rsi_confirmed = 30 < rsi < 50
        else:
            rsi_confirmed = False

        volume_ratio = (
            float(last.volume / last.volume_avg)
            if pd.notna(last.volume_avg) and last.volume_avg > 0
            else 0
        )

        lookback = df.iloc[-21:-1]

        if direction == "LONG":
            breakout = last.close > lookback.high.max()
        elif direction == "SHORT":
            breakout = last.close < lookback.low.min()
        else:
            breakout = False

        return {
            "symbol": symbol,
            "price": float(last.close),
            "direction": direction,
            "ema_aligned": bool(long_trend or short_trend),
            "rsi": round(rsi, 2),
            "rsi_confirmed": bool(rsi_confirmed),
            "volume_ratio": round(volume_ratio, 2),
            "volume_confirmed": bool(volume_ratio >= 1.2),
            "trend_confirmed": bool(long_trend or short_trend),
            "breakout_confirmed": bool(breakout),
            "timeframe": self.timeframe
        }

    def scan(self, exchange, symbols):
        results = []

        for symbol in symbols:
            try:
                result = self.scan_one(exchange, symbol)

                if result is not None:
                    results.append(result)

            except (ccxt.NetworkError, ccxt.ExchangeError) as exc:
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
        return {
            "timeframe": self.timeframe,
            "scanner": "READY",
            "candle_limit": self.candle_limit
        }
