"""Classic private WebSocket listener. REST remains the reconciliation source of truth."""
import os,time,json,hmac,base64,threading,logging
from websocket import WebSocketApp
log=logging.getLogger('hodlie.ws')
class ClassicPrivateWS:
    URL='wss://ws.bitget.com/v2/ws/private'
    def __init__(self,key,secret,passphrase,on_event=None):
        self.key,self.secret,self.passphrase=key,secret,passphrase; self.on_event=on_event or (lambda x:None)
        self.thread=None; self.ws=None; self.stop_event=threading.Event(); self.connected=False
    def _signature(self,ts):
        msg=ts+'GET'+'/user/verify'; raw=hmac.new(self.secret.encode(),msg.encode(),digestmod='sha256').digest()
        return base64.b64encode(raw).decode()
    def _on_open(self,ws):
        ts=str(int(time.time())); ws.send(json.dumps({'op':'login','args':[{'apiKey':self.key,'passphrase':self.passphrase,'timestamp':ts,'sign':self._signature(ts)}]}))
    def _on_message(self,ws,msg):
        try:
            d=json.loads(msg)
            if d.get('event')=='login' and d.get('code')=='0':
                self.connected=True
                ws.send(json.dumps({'op':'subscribe','args':[{'instType':'USDT-FUTURES','channel':'positions','instId':'default'},{'instType':'USDT-FUTURES','channel':'orders','instId':'default'}]}))
            elif d.get('arg',{}).get('channel') in ('positions','orders'):
                self.on_event(d)
        except Exception:log.exception('Errore parsing WS')
    def _on_error(self,ws,err):log.warning('WS error: %s',err)
    def _on_close(self,ws,*args):self.connected=False
    def run(self):
        while not self.stop_event.is_set():
            try:
                self.ws=WebSocketApp(self.URL,on_open=self._on_open,on_message=self._on_message,on_error=self._on_error,on_close=self._on_close)
                self.ws.run_forever(ping_interval=25,ping_timeout=10)
            except Exception:log.exception('WS disconnected')
            self.connected=False; self.stop_event.wait(5)
    def start(self):
        if not self.thread or not self.thread.is_alive():self.thread=threading.Thread(target=self.run,daemon=True,name='bitget-classic-ws');self.thread.start()
    def stop(self):
        self.stop_event.set()
        if self.ws:self.ws.close()
