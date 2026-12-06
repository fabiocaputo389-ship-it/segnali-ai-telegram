import sqlite3,json,os,threading,time
class Store:
    def __init__(self,path):
        self.path=path;os.makedirs(os.path.dirname(path) or '.',exist_ok=True);self.lock=threading.Lock()
        with self.db() as c:
            c.execute('CREATE TABLE IF NOT EXISTS signals(id INTEGER PRIMARY KEY,ts INTEGER,payload TEXT)')
            c.execute('CREATE TABLE IF NOT EXISTS trades(id INTEGER PRIMARY KEY,ts INTEGER,payload TEXT)')
            c.execute('CREATE TABLE IF NOT EXISTS position_watch(key TEXT PRIMARY KEY,peak_pnl REAL,peak_price REAL,last_progress_ts INTEGER,last_seen_ts INTEGER,close_requested INTEGER DEFAULT 0)')
            c.execute('CREATE TABLE IF NOT EXISTS ws_events(id INTEGER PRIMARY KEY,ts INTEGER,payload TEXT)')
    def db(self):return sqlite3.connect(self.path,timeout=20)
    def _save(self,table,item):
        with self.lock,self.db() as c:c.execute(f'INSERT INTO {table}(ts,payload) VALUES(?,?)',(int(time.time()),json.dumps(item,default=str)))
    def save_signal(self,x):self._save('signals',x)
    def save_trade(self,x):self._save('trades',x)
    def save_ws_event(self,x):self._save('ws_events',x)
    def _recent(self,table,n):
        with self.db() as c:r=c.execute(f'SELECT payload FROM {table} ORDER BY id DESC LIMIT ?',(n,)).fetchall()
        return [json.loads(x[0]) for x in r]
    def recent_signals(self,n=20):return self._recent('signals',n)
    def recent_trades(self,n=20):return self._recent('trades',n)
    def watch_get(self,key):
        with self.db() as c:r=c.execute('SELECT peak_pnl,peak_price,last_progress_ts,last_seen_ts,close_requested FROM position_watch WHERE key=?',(key,)).fetchone()
        return None if not r else {'peak_pnl':r[0],'peak_price':r[1],'last_progress_ts':r[2],'last_seen_ts':r[3],'close_requested':bool(r[4])}
    def watch_put(self,key,s):
        with self.lock,self.db() as c:c.execute('''INSERT INTO position_watch VALUES(?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET peak_pnl=excluded.peak_pnl,peak_price=excluded.peak_price,last_progress_ts=excluded.last_progress_ts,last_seen_ts=excluded.last_seen_ts,close_requested=excluded.close_requested''',(key,s['peak_pnl'],s['peak_price'],s['last_progress_ts'],s['last_seen_ts'],int(s.get('close_requested',False))))

    def watch_prune(self,active_keys):
        active=set(active_keys)
        with self.lock,self.db() as c:
            if not active:c.execute('DELETE FROM position_watch');return
            placeholders=','.join('?' for _ in active)
            c.execute(f'DELETE FROM position_watch WHERE key NOT IN ({placeholders})',tuple(active))
