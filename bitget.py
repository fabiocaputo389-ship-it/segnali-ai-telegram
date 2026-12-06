"""Bitget Classic Futures & Spot REST v2 connector. No UTA v3 endpoints."""
import base64
import hashlib
import hmac
import json
import os
import time
from urllib.parse import urlencode

import requests

BASE = os.getenv("BITGET_REST_URL", "https://api.bitget.com")


class BitgetError(RuntimeError):
    pass


class BitgetClassic:
    def __init__(self, store=None):
        self.store = store
        self.timeout = float(os.getenv("HTTP_TIMEOUT", "12"))
        self.http = requests.Session()
        self.http.headers.update({"Content-Type": "application/json", "locale": "en-US"})
        self.reload_credentials()

    def reload_credentials(self):
        env_k = os.getenv("BITGET_API_KEY", "").strip()
        env_s = os.getenv("BITGET_SECRET_KEY", "").strip()
        env_p = os.getenv("BITGET_PASSPHRASE", "").strip()
        db_k = (self.store.get_setting("bitget_api_key", "") if self.store else "") or ""
        db_s = (self.store.get_setting("bitget_secret_key", "") if self.store else "") or ""
        db_p = (self.store.get_setting("bitget_passphrase", "") if self.store else "") or ""
        self.key = env_k or db_k.strip()
        self.secret = env_s or db_s.strip()
        self.passphrase = env_p or db_p.strip()

    def set_credentials(self, api_key, secret_key, passphrase):
        ak = (api_key or "").strip()
        sk = (secret_key or "").strip()
        pp = (passphrase or "").strip()
        if not (ak and sk and pp):
            raise ValueError("Inserisci API Key, Secret Key e Passphrase")
        if self.store:
            self.store.set_setting("bitget_api_key", ak)
            self.store.set_setting("bitget_secret_key", sk)
            self.store.set_setting("bitget_passphrase", pp)
        self.key = ak
        self.secret = sk
        self.passphrase = pp

    def configured(self):
        self.reload_credentials()
        return bool(self.key and self.secret and self.passphrase)

    def _req(self, method, path, params=None, body=None, private=False):
        params = params or {}
        query = urlencode(sorted((k, str(v)) for k, v in params.items() if v is not None))
        request_path = path + (("?" + query) if query else "")
        payload = json.dumps(body, separators=(",", ":")) if body is not None else ""
        headers = {}
        if private:
            if not self.configured():
                raise BitgetError("Credenziali API non configurate")
            ts = str(int(time.time() * 1000))
            prehash = ts + method.upper() + request_path + payload
            sig = base64.b64encode(
                hmac.new(self.secret.encode(), prehash.encode(), hashlib.sha256).digest()
            ).decode()
            headers = {
                "ACCESS-KEY": self.key,
                "ACCESS-SIGN": sig,
                "ACCESS-TIMESTAMP": ts,
                "ACCESS-PASSPHRASE": self.passphrase,
            }
        try:
            r = self.http.request(
                method,
                BASE + request_path,
                data=payload if body is not None else None,
                headers=headers,
                timeout=self.timeout,
            )
            try:
                data = r.json()
            except ValueError:
                data = None
            if r.status_code >= 400:
                detail = (
                    f" ({data.get('code')}: {data.get('msg')})"
                    if isinstance(data, dict)
                    else f" ({r.text[:200]})"
                )
                raise BitgetError(f"Bitget HTTP {r.status_code}{detail}")
            if not isinstance(data, dict):
                raise BitgetError("Risposta Bitget non JSON")
        except BitgetError:
            raise
        except requests.RequestException as e:
            raise BitgetError(f"Errore rete Bitget: {e}") from e
        if data.get("code") != "00000":
            raise BitgetError(f"Bitget {data.get('code')}: {data.get('msg')}")
        return data.get("data")

    def account(self, product="USDT-FUTURES"):
        if product == "SPOT":
            return self._req("GET", "/api/v2/spot/account/assets", private=True) or []
        return self._req("GET", "/api/v2/mix/account/accounts", {"productType": product}, private=True)

    def contracts(self, product="USDT-FUTURES"):
        if product == "SPOT":
            rows = self._req("GET", "/api/v2/spot/public/symbols") or []
            norm = []
            for x in rows:
                if x.get("symbol") and x.get("status", "online") in ("online", "normal"):
                    item = dict(x)
                    item.setdefault("symbolStatus", "normal")
                    item.setdefault("symbolType", "spot")
                    item.setdefault("sizeMultiplier", x.get("minTradeAmount") or "0.0001")
                    item.setdefault("minTradeNum", x.get("minTradeAmount") or "0.0001")
                    item.setdefault("supportMarginCoins", [x.get("quoteCoin", "USDT")])
                    norm.append(item)
            return norm
        return self._req("GET", "/api/v2/mix/market/contracts", {"productType": product}) or []

    def contract_spec(self, product, symbol):
        rows = self.contracts(product)
        return next((x for x in rows if x.get("symbol") == symbol), None)

    def candles(self, product, symbol, interval="5m", limit=220):
        if product == "SPOT":
            gran_map = {
                "1m": "1min",
                "5m": "5min",
                "15m": "15min",
                "1H": "1h",
                "4H": "4h",
                "1D": "1day",
                "1W": "1week",
            }
            gran = gran_map.get(interval, interval)
            return (
                self._req(
                    "GET",
                    "/api/v2/spot/market/candles",
                    {"symbol": symbol, "granularity": gran, "limit": min(1000, int(limit))},
                )
                or []
            )
        return (
            self._req(
                "GET",
                "/api/v2/mix/market/candles",
                {"productType": product, "symbol": symbol, "granularity": interval, "limit": min(1000, int(limit))},
            )
            or []
        )

    def last_price(self, product, symbol):
        if product == "SPOT":
            rows = self._req("GET", "/api/v2/spot/market/tickers", {"symbol": symbol}) or []
            row = rows[0] if isinstance(rows, list) and rows else {}
            return float(row.get("lastPr") or row.get("close") or 0)
        rows = self._req("GET", "/api/v2/mix/market/ticker", {"productType": product, "symbol": symbol})
        row = rows[0] if isinstance(rows, list) and rows else (rows or {})
        return float(row.get("lastPr") or row.get("markPrice") or 0)

    def positions(self, product="USDT-FUTURES"):
        if product == "SPOT":
            return []
        return self._req("GET", "/api/v2/mix/position/all-position", {"productType": product}, private=True) or []

    def history(self, product="USDT-FUTURES", limit=100):
        if product == "SPOT":
            return []
        data = (
            self._req(
                "GET",
                "/api/v2/mix/position/history-position",
                {"productType": product, "limit": min(100, int(limit))},
                private=True,
            )
            or {}
        )
        return data.get("list", []) if isinstance(data, dict) else data

    def account_detail(self, symbol, product, margin_coin):
        return self._req(
            "GET",
            "/api/v2/mix/account/account",
            {"symbol": symbol, "productType": product, "marginCoin": margin_coin},
            private=True,
        )

    def position_mode(self, product="USDT-FUTURES"):
        if product == "SPOT":
            return "spot"
        specs = self.contracts(product)
        if not specs:
            return None
        spec = next(
            (
                x
                for x in specs
                if x.get("symbolStatus", "normal") == "normal" and x.get("symbolType", "perpetual") == "perpetual"
            ),
            specs[0],
        )
        coins = spec.get("supportMarginCoins") or []
        coin = (
            "USDT"
            if product == "USDT-FUTURES"
            else "USDC"
            if product == "USDC-FUTURES"
            else (coins[0] if coins else spec.get("baseCoin", "BTC"))
        )
        detail = self.account_detail(spec["symbol"], product, coin)
        return detail.get("posMode") if isinstance(detail, dict) else None

    def set_position_mode(self, product="USDT-FUTURES", mode="hedge_mode"):
        if product == "SPOT":
            return {"status": "spot_no_position_mode"}
        return self._req(
            "POST",
            "/api/v2/mix/account/set-position-mode",
            body={"productType": product, "posMode": mode},
            private=True,
        )

    def set_leverage(self, symbol, product, margin_coin, leverage, hold_side=None):
        if product == "SPOT":
            return {"status": "spot_no_leverage"}
        body = {"symbol": symbol, "productType": product, "marginCoin": margin_coin, "leverage": str(leverage)}
        if hold_side in ("long", "short"):
            body["holdSide"] = hold_side
        return self._req("POST", "/api/v2/mix/account/set-leverage", body=body, private=True)

    def place_tpsl_order(self, symbol, product, margin_coin, hold_side, tp, sl):
        if product == "SPOT" or hold_side not in ("long", "short"):
            return None
        results = []
        if tp and float(tp) > 0:
            results.append(
                self._req(
                    "POST",
                    "/api/v2/mix/order/place-tpsl-order",
                    body={
                        "symbol": symbol,
                        "productType": product,
                        "marginCoin": margin_coin,
                        "holdSide": hold_side,
                        "planType": "pos_profit",
                        "triggerPrice": str(tp),
                        "executePrice": "0",
                    },
                    private=True,
                )
            )
        if sl and float(sl) > 0:
            results.append(
                self._req(
                    "POST",
                    "/api/v2/mix/order/place-tpsl-order",
                    body={
                        "symbol": symbol,
                        "productType": product,
                        "marginCoin": margin_coin,
                        "holdSide": hold_side,
                        "planType": "pos_loss",
                        "triggerPrice": str(sl),
                        "executePrice": "0",
                    },
                    private=True,
                )
            )
        return results

    def place_market(self, symbol, product, margin_coin, side, trade_side, size, tp, sl, margin_mode="isolated"):
        if side not in ("buy", "sell"):
            raise ValueError("Lato ordine non valido")
        if product == "SPOT":
            body = {"symbol": symbol, "side": side, "orderType": "market", "force": "gtc", "size": str(size)}
            return self._req("POST", "/api/v2/spot/trade/place-order", body=body, private=True)
        if trade_side != "open":
            raise ValueError("Apertura Hedge non valida")
        if side == "buy" and not (sl < tp):
            raise ValueError("LONG: SL deve essere sotto TP")
        if side == "sell" and not (tp < sl):
            raise ValueError("SHORT: TP deve essere sotto SL")
        hold_side = "long" if side == "buy" else "short"
        body = {
            "symbol": symbol,
            "productType": product,
            "marginMode": margin_mode,
            "marginCoin": margin_coin,
            "size": str(size),
            "side": side,
            "tradeSide": "open",
            "orderType": "market",
            "clientOid": "hodlie-" + str(int(time.time() * 1000)),
            "presetStopSurplusPrice": str(tp),
            "presetStopLossPrice": str(sl),
        }
        order_res = self._req("POST", "/api/v2/mix/order/place-order", body=body, private=True)
        tpsl_res = None
        try:
            tpsl_res = self.place_tpsl_order(symbol, product, margin_coin, hold_side, tp, sl)
        except Exception:
            tpsl_res = {"warning": "Ordine aperto; verifica TP/SL su Bitget"}
        return {"order": order_res, "tpsl": tpsl_res}

    def close_position(self, symbol, product, hold_side):
        if hold_side not in ("long", "short"):
            raise ValueError("holdSide obbligatorio in Hedge Mode")
        return self._req(
            "POST",
            "/api/v2/mix/order/close-positions",
            body={"symbol": symbol, "productType": product, "holdSide": hold_side},
            private=True,
        )
