
class AntiStall:
    def __init__(self, pullback_percent=0.5, max_stall_minutes=30):
        self.pullback_percent = pullback_percent
        self.max_stall_minutes = max_stall_minutes

    def evaluate(self, side, entry_price, current_price, peak_price,
                 minutes_without_progress=0):
        if min(entry_price, current_price, peak_price) <= 0:
            return {"close_signal": False, "reason": "Prezzi non validi"}

        side = side.upper()
        if side == "LONG":
            pullback = (peak_price - current_price) / peak_price * 100
        elif side == "SHORT":
            pullback = (current_price - peak_price) / peak_price * 100
        else:
            return {"close_signal": False, "reason": "Lato non valido"}

        if pullback >= self.pullback_percent:
            return {
                "close_signal": True,
                "reason": "Pullback dal massimo/minimo favorevole"
            }

        if minutes_without_progress >= self.max_stall_minutes:
            return {
                "close_signal": True,
                "reason": "Posizione in stallo"
            }

        return {"close_signal": False, "reason": "Nessuna condizione"}
