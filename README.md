# HODLIE PRO 4K v3 — Bitget Classic / Hedge Mode

Release rebuilt for the **Bitget Classic account API v2**. It does not call UTA `/api/v3/*` endpoints.

## Included
- Flask dashboard and password login.
- Classic Futures REST v2: account, contract specs, candles, positions, closed-position history, market orders, close-position, leverage and position-mode endpoints. Position mode is read from the documented single-account endpoint (the account-list endpoint does not expose it).
- Hedge Mode semantics: `buy + open` opens LONG; `sell + open` opens SHORT. Close endpoint requires `holdSide=long|short`.
- Multi-product scanner for Classic `USDT-FUTURES`, `USDC-FUTURES`, `COIN-FUTURES`.
- EMA 9/21/50/200, RSI, MACD histogram, VWAP, relative volume, candle-body and closed-candle breakout score. EMA200 requires at least 200 completed candles.
- Continuous scan worker, private WebSocket listener for Classic Futures `positions` and `orders`, REST reconciliation endpoints.
- Automatic execution gate, max position count, risk sizing, instrument size-step/minimum validation, attached preset TP/SL.
- Anti-stall manager for giveback from peak PnL or prolonged profitable stagnation.
- Render Blueprint with persistent disk and one Gunicorn worker.

## Important product scope
Classic Futures products available to the scanner are USDT-M, USDC-M and Coin-M perpetuals. This is not a universal scanner for stocks, spot, forex or CFDs. **Automatic execution is restricted to USDT-FUTURES in this release** because USDC-M and Coin-M require separate collateral/equity sizing and contract-specific validation. Those markets can be scanned but not auto-opened.

## Bitget Classic account setup
1. In Bitget Futures settings, set position mode to **Hedge Mode** manually before starting. The application does not change it automatically, because Bitget may reject a mode change while positions or orders exist.
2. Create API key with Read + Trade only. Never grant withdrawal permission.
3. Keep API credentials in Render Environment Variables, not GitHub or browser code.
4. Classic account and API behaviour may differ by region/account permissions. Bitget currently describes Classic as maintenance mode and recommends UTA; this project intentionally targets Classic as requested.

## Render deploy
1. Push this folder to a new GitHub repository.
2. In Render choose **New → Blueprint**, select the repo and apply `render.yaml`.
3. Set `APP_PASSWORD`, `BITGET_API_KEY`, `BITGET_SECRET_KEY`, `BITGET_PASSPHRASE` in Render.
4. Keep these safe defaults: `TRADING_MODE=paper`, `ENABLE_LIVE_TRADING=false`, `AUTO_TRADE_ENABLED=false`, `ANTI_STALL_ENABLED=false`.
5. Deploy and log in. Test API, verify `position_mode` is `hedge_mode`, check instruments and positions.

## Live automation
Only after independent demo testing and verification on the account, an operator may explicitly set:
- `TRADING_MODE=live`
- `ENABLE_LIVE_TRADING=true`
- `AUTO_TRADE_ENABLED=true`

The scanner runs continuously when `AUTO_SCAN_ENABLED=true`. Orders are sent only when all live gates pass, the account reports `hedge_mode`, the alignment score meets `AUTO_MIN_SCORE`, there is no existing same-symbol/same-side position, and max positions/risk sizing permit the order. The bot defaults to one-way-safe? No: it strictly blocks automatic trading unless Bitget reports Hedge Mode.

### Risk controls
- `RISK_PER_TRADE_PCT` default 0.25% of reported USDT equity.
- `MAX_NOTIONAL_PCT` default 10% of reported USDT equity.
- `MAX_OPEN_POSITIONS` default 3.
- Leverage is not changed by default. Manual order may request a leverage update; automatic leverage requires `AUTO_SET_LEVERAGE=true` and uses `AUTO_LEVERAGE` (default 3x).
- `AUTO_MIN_SCORE` default 88. Score is a count of satisfied technical conditions, **not a probability or profit guarantee**.
- `ANTI_STALL_ENABLED` default false. If enabled in live mode, closes a position at market after configured peak-PnL giveback or profitable stagnation. Market close can slip.

### TP/SL note
The opening request includes Classic `presetStopSurplusPrice` and `presetStopLossPrice`. A successful order acknowledgement is not proof of fill or active protective orders. Always reconcile the resulting position/order in Bitget. If exchange/account settings reject attached TP/SL, the application must not be assumed protected.

## WebSocket
Classic private WS subscribes to `USDT-FUTURES` `positions` and `orders`. REST polling is retained as reconciliation/source of truth. Render service must remain a single instance/worker for this in-process background engine; do not scale horizontally. For multi-instance deployment, move workers and locks to a dedicated worker service and shared Postgres/Redis.

## Limitations / release status
This package is a working integration scaffold, not exchange-certified software. It has not been tested with the user's live Bitget account or live credentials. Do not treat it as ready for real-money automation until syntax/unit tests, demo orders, fills, attached TP/SL, WS reconnect, Hedge Mode, minQty/step and position reconciliation have all been validated. No strategy can guarantee profits or prevent liquidation.
