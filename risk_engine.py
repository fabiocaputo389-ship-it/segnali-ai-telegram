
import os
from dataclasses import dataclass

@dataclass
class RiskConfig:
    risk_percent: float = 0.5
    max_daily_loss_percent: float = 2.0
    max_open_positions: int = 3
    max_leverage: int = 3
    stop_percent: float = 1.0
    reward_ratio: float = 2.0
    min_score: int = 75


class RiskEngine:

    def __init__(self, config=None):
        self.config = config or RiskConfig()

    def assess(
        self,
        equity,
        price,
        direction,
        score,
        open_positions=0,
        daily_pnl=0
    ):
        c = self.config

        equity = float(equity)
        price = float(price)

        if equity <= 0 or price <= 0:
            return {"allowed": False, "reason": "Capitale o prezzo non valido"}

        if direction not in ("LONG", "SHORT"):
            return {"allowed": False, "reason": "Direzione non valida"}

        if score < c.min_score:
            return {"allowed": False, "reason": "Score insufficiente"}

        if open_positions >= c.max_open_positions:
            return {"allowed": False, "reason": "Limite posizioni raggiunto"}

        if daily_pnl <= -(equity * c.max_daily_loss_percent / 100):
            return {"allowed": False, "reason": "Limite perdita giornaliera raggiunto"}

        risk_amount = equity * c.risk_percent / 100

        stop_distance = price * c.stop_percent / 100

        if stop_distance <= 0:
            return {"allowed": False, "reason": "Stop non valido"}

        # Quantità teorica in unità base.
        quantity = risk_amount / stop_distance

        # Limite nominale prudenziale.
        max_notional = equity * c.max_leverage
        quantity = min(quantity, max_notional / price)

        if quantity <= 0:
            return {"allowed": False, "reason": "Quantità nulla"}

        if direction == "LONG":
            stop_loss = price - stop_distance
            take_profit = price + stop_distance * c.reward_ratio
        else:
            stop_loss = price + stop_distance
            take_profit = price - stop_distance * c.reward_ratio

        return {
            "allowed": True,
            "direction": direction,
            "entry_reference": price,
            "quantity_theoretical": quantity,
            "risk_amount": risk_amount,
            "notional": quantity * price,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "risk_reward": c.reward_ratio,
            "leverage_cap": c.max_leverage,
            "message": "Piano teorico: verificare regole contratto e margine"
        }
