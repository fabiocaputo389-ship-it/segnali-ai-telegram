
from datetime import datetime, timezone
from threading import RLock

AGENTS = [
    "RADAR", "TREND_AI", "QUANT", "VOLUME",
    "BREAKOUT", "SENTINEL", "EXECUTOR", "HEDGE",
    "HARVEST", "SHIELD", "LEARNER", "FLUO"
]

class HumanoidBrain:
    def __init__(self):
        self.lock = RLock()
        self.active = False
        self.agents = {
            name: {"status": "IDLE", "last_event": "In attesa"}
            for name in AGENTS
        }
        self.events = []

    def update_agent(self, name, status, event):
        with self.lock:
            if name in self.agents:
                self.agents[name] = {
                    "status": status,
                    "last_event": event
                }

    def log_event(self, message):
        with self.lock:
            self.events.insert(0, {
                "time": datetime.now(timezone.utc).isoformat(),
                "message": str(message)
            })
            self.events = self.events[:100]

    def evaluate(self, signal):
        score = 0
        direction = signal.get("direction", "NEUTRAL")
        if direction == "LONG":
            score += 15
        elif direction == "SHORT":
            score += 15

        if signal.get("ema_aligned"):
            score += 25
        if signal.get("rsi_confirmed"):
            score += 15
        if signal.get("volume_confirmed"):
            score += 15
        if signal.get("trend_confirmed"):
            score += 15
        if signal.get("breakout_confirmed"):
            score += 15

        score = min(score, 100)
        decision = direction if score >= 75 else "WAIT"
        return score, decision

    def process_scan(self, signals):
        output = []
        for signal in signals:
            score, decision = self.evaluate(signal)
            item = dict(signal)
            item["score"] = score
            item["decision"] = decision
            output.append(item)

        self.update_agent("RADAR", "ACTIVE", "Mercati analizzati")
        self.update_agent("QUANT", "ACTIVE", f"{len(output)} segnali valutati")
        self.update_agent("SENTINEL", "ACTIVE", "Controllo segnali completato")
        self.log_event(f"Scanner: {len(output)} mercati analizzati")
        return output

    def snapshot(self):
        with self.lock:
            return {
                "active": self.active,
                "agents": self.agents,
                "events": self.events[:30]
            }

brain = HumanoidBrain()
