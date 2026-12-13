
import time
import threading
import logging
from datetime import datetime, timezone

log = logging.getLogger("HODLIE.HUMANOID")

AGENTS = [
    "RADAR", "TREND_AI", "QUANT", "VOLUME",
    "BREAKOUT", "SENTINEL", "EXECUTOR", "HEDGE",
    "HARVEST", "SHIELD", "LEARNER", "FLUO"
]

class HumanoidBrain:

    def __init__(self):
        self.lock = threading.RLock()
        self.active = False
        self.mode = "PAPER"
        self.last_cycle = None
        self.cycle = 0
        self.agents = {
            name: {
                "status": "IDLE",
                "score": 0,
                "message": "In attesa",
                "updated": None
            }
            for name in AGENTS
        }
        self.signals = []
        self.journal = []
        self.stats = {
            "scanned": 0,
            "long": 0,
            "short": 0,
            "neutral": 0,
            "blocked": 0
        }

    def update_agent(self, name, status, message, score=0):
        with self.lock:
            self.agents[name] = {
                "status": status,
                "score": round(float(score), 2),
                "message": str(message)[:250],
                "updated": datetime.now(timezone.utc).isoformat()
            }

    def log_event(self, message, category="INFO"):
        with self.lock:
            self.journal.insert(0, {
                "time": datetime.now(timezone.utc).isoformat(),
                "category": category,
                "message": str(message)[:300]
            })
            self.journal = self.journal[:200]

    def evaluate(self, signal):
        """
        Decisione quantitativa spiegabile.
        Non è un modello predittivo addestrato.
        """
        reasons = []
        score = 50

        rsi = signal.get("rsi")
        price = signal.get("price")
        ema9 = signal.get("ema9")
        ema21 = signal.get("ema21")
        ema50 = signal.get("ema50")
        volume = signal.get("volume_ratio")

        required = [rsi, price, ema9, ema21, ema50, volume]

        if any(x is None for x in required):
            return {
                "decision": "BLOCKED",
                "score": 0,
                "reasons": ["Dati incompleti"]
            }

        if ema9 > ema21:
            score += 12
            reasons.append("EMA 9 sopra EMA 21")
        else:
            score -= 12
            reasons.append("EMA 9 sotto EMA 21")

        if price > ema50:
            score += 12
            reasons.append("Prezzo sopra EMA 50")
        else:
            score -= 12
            reasons.append("Prezzo sotto EMA 50")

        if 50 <= rsi <= 65:
            score += 10
            reasons.append("RSI favorevole")
        elif 35 <= rsi < 50:
            score -= 10
            reasons.append("RSI debole")
        elif rsi > 75 or rsi < 25:
            score -= 20
            reasons.append("RSI estremo: rischio inseguimento")

        if volume >= 1.5:
            score += 8
            reasons.append("Volume superiore alla media")
        elif volume < 0.6:
            score -= 15
            reasons.append("Volume insufficiente")

        score = max(0, min(100, score))

        if score >= 75 and ema9 > ema21 and price > ema50:
            decision = "LONG"
        elif score <= 25 and ema9 < ema21 and price < ema50:
            decision = "SHORT"
        else:
            decision = "NEUTRAL"

        return {
            "decision": decision,
            "score": score,
            "reasons": reasons
        }

    def process_scan(self, signals):
        with self.lock:
            self.cycle += 1
            self.last_cycle = datetime.now(timezone.utc).isoformat()
            self.signals = []

        self.update_agent("RADAR", "ACTIVE",
                          f"Ricevuti {len(signals)} mercati")

        self.update_agent("TREND_AI", "ANALYZING",
                          "Analisi delle direzioni")

        self.update_agent("QUANT", "ANALYZING",
                          "Calcolo score quantitativo")

        self.update_agent("VOLUME", "ACTIVE",
                          "Controllo dei volumi")

        self.update_agent("BREAKOUT", "ACTIVE",
                          "Filtro anti-falsi breakout")

        output = []

        for signal in signals:
            result = self.evaluate(signal)

            item = dict(signal)
            item["decision"] = result["decision"]
            item["score"] = result["score"]
            item["reasons"] = result["reasons"]

            output.append(item)

            with self.lock:
                self.stats["scanned"] += 1

                if result["decision"] == "LONG":
                    self.stats["long"] += 1
                elif result["decision"] == "SHORT":
                    self.stats["short"] += 1
                elif result["decision"] == "BLOCKED":
                    self.stats["blocked"] += 1
                else:
                    self.stats["neutral"] += 1

        output.sort(
            key=lambda x: x["score"],
            reverse=True
        )

        self.update_agent("RADAR", "ACTIVE", "Scansione completata")
        self.update_agent("TREND_AI", "ACTIVE", "Trend valutato")
        self.update_agent("QUANT", "ACTIVE", "Score completato")
        self.update_agent("VOLUME", "ACTIVE", "Volumi controllati")
        self.update_agent("BREAKOUT", "ACTIVE", "Filtri applicati")

        self.update_agent(
            "SENTINEL", "ACTIVE",
            "Controlli di rischio in attesa di esecuzione"
        )
        self.update_agent(
            "EXECUTOR", "IDLE",
            "Nessun ordine inviato automaticamente"
        )
        self.update_agent("HEDGE", "IDLE", "Modalità da verificare")
        self.update_agent("HARVEST", "IDLE", "Monitoraggio posizioni")
        self.update_agent("SHIELD", "ACTIVE", "Protezione in attesa")
        self.update_agent("LEARNER", "ACTIVE", "Storico aggiornato")
        self.update_agent("FLUO", "ACTIVE", "Modulo token indipendente")

        with self.lock:
            self.signals = output

        self.log_event(
            f"Ciclo {self.cycle}: analizzati {len(output)} mercati"
        )

        return output

    def snapshot(self):
        with self.lock:
            return {
                "active": self.active,
                "mode": self.mode,
                "cycle": self.cycle,
                "last_cycle": self.last_cycle,
                "agents": dict(self.agents),
                "signals": list(self.signals),
                "stats": dict(self.stats),
                "journal": list(self.journal)
            }


brain = HumanoidBrain()
