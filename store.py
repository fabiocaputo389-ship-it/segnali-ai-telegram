
from collections import deque
from datetime import datetime, timezone
from threading import RLock

class EventStore:
    def __init__(self, max_events=500):
        self.events = deque(maxlen=max_events)
        self.lock = RLock()

    def add(self, category, message):
        with self.lock:
            self.events.appendleft({
                "time": datetime.now(timezone.utc).isoformat(),
                "category": str(category),
                "message": str(message)
            })

    def latest(self, limit=100):
        with self.lock:
            return list(self.events)[:max(1, min(int(limit), 500))]
