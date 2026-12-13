
import os
import ccxt


class BingXClient:

    def __init__(self):
        api_key = os.getenv("BINGX_API_KEY", "").strip()
        api_secret = os.getenv("BINGX_API_SECRET", "").strip()

        config = {
            "enableRateLimit": True,
            "timeout": 20000,
            "options": {
                "defaultType": "swap",
                "adjustForTimeDifference": True
            }
        }

        if api_key and api_secret:
            config["apiKey"] = api_key
            config["secret"] = api_secret

        self.exchange = ccxt.bingx(config)

        # Sandbox solo se esplicitamente richiesto.
        if os.getenv("BINGX_DEMO", "false").lower() == "true":
            self.exchange.set_sandbox_mode(True)

    def connection_test(self):
        try:
            markets = self.exchange.load_markets()

            return {
                "connected": True,
                "exchange": "BingX",
                "swap_markets": sum(
                    1 for market in markets.values()
                    if market.get("swap")
                )
            }

        except Exception as exc:
            return {
                "connected": False,
                "error": str(exc)
            }

    def get_balance(self):
        if not self.exchange.apiKey:
            raise RuntimeError("API Key non configurata")

        balance = self.exchange.fetch_balance({"type": "swap"})

        return {
            "USDT_total": balance.get("total", {}).get("USDT"),
            "USDT_free": balance.get("free", {}).get("USDT"),
            "USDT_used": balance.get("used", {}).get("USDT")
        }

    def get_positions(self):
        if not self.exchange.apiKey:
            raise RuntimeError("API Key non configurata")

        positions = self.exchange.fetch_positions()

        return [
            {
                "symbol": p.get("symbol"),
                "side": p.get("side"),
                "contracts": p.get("contracts"),
                "entry_price": p.get("entryPrice"),
                "mark_price": p.get("markPrice"),
                "unrealized_pnl": p.get("unrealizedPnl"),
                "leverage": p.get("leverage")
            }
            for p in positions
            if float(p.get("contracts") or 0) > 0
        ]

    def get_position_mode(self, symbol):
        if not self.exchange.apiKey:
            raise RuntimeError("API Key non configurata")

        return self.exchange.fetch_position_mode(symbol)

    def close(self):
        return None
