
import json
import logging
import threading
import websocket

log = logging.getLogger("HODLIE.WS")

class MarketWebSocket:
    def __init__(self, url, on_message=None):
        self.url = url
        self.on_message = on_message
        self.client = None
        self.thread = None
        self.running = False

    def _message(self, ws, message):
        try:
            data = json.loads(message)
            if self.on_message:
                self.on_message(data)
        except Exception:
            log.exception("Errore elaborazione WebSocket")

    def _error(self, ws, error):
        log.warning("WebSocket error: %s", error)

    def _closed(self, ws, code, message):
        log.info("WebSocket chiuso: %s %s", code, message)

    def start(self):
        if self.running:
            return
        self.running = True
        self.client = websocket.WebSocketApp(
            self.url,
            on_message=self._message,
            on_error=self._error,
            on_close=self._closed
        )
        self.thread = threading.Thread(
            target=self.client.run_forever,
            daemon=True
        )
        self.thread.start()

    def stop(self):
        self.running = False
        if self.client:
            self.client.close()
