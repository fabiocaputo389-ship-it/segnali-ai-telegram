import os,time,logging
log=logging.getLogger('hodlie.antistall')
def _f(x,d=0):
    try:return float(x)
    except (TypeError,ValueError):return d

def evaluate(pos,store,client,product,now=None):
    now=now or int(time.time()); symbol=pos.get('symbol'); side=pos.get('holdSide'); qty=_f(pos.get('total')); pnl=_f(pos.get('unrealizedPL')); mark=_f(pos.get('markPrice'))
    if not symbol or side not in ('long','short') or qty<=0 or mark<=0:return {'action':'skip'}
    key=f'{product}:{symbol}:{side}'; st=store.watch_get(key) or {'peak_pnl':pnl,'peak_price':mark,'last_progress_ts':now,'last_seen_ts':now,'close_requested':False}
    if st.get('close_requested'):
        if now-int(st.get('last_seen_ts',now))<60:return {'action':'already_requested'}
        st['close_requested']=False
    fav=mark>=st['peak_price'] if side=='long' else mark<=st['peak_price']; progress=abs(mark-st['peak_price'])/max(st['peak_price'],1e-12)*100
    if fav and progress>=_f(os.getenv('ANTI_STALL_MIN_PROGRESS_PCT','0.08')):st['peak_price']=mark;st['last_progress_ts']=now
    st['peak_pnl']=max(st['peak_pnl'],pnl);st['last_seen_ts']=now
    minimum=_f(os.getenv('ANTI_STALL_MIN_PROFIT_USDT','1')); giveback=_f(os.getenv('ANTI_STALL_GIVEBACK_PCT','35'))
    retrace=(st['peak_pnl']-pnl)/st['peak_pnl']*100 if st['peak_pnl']>0 else 0
    elapsed=(now-st['last_progress_ts'])/60
    reason=''
    if st['peak_pnl']>=minimum and pnl>=minimum and retrace>=giveback:reason='profit_giveback_from_peak'
    elif pnl>=minimum and elapsed>=_f(os.getenv('ANTI_STALL_MAX_MINUTES','45')):reason='profitable_position_stalled'
    if reason:
        st['close_requested']=True;store.watch_put(key,st)
        try:result=client.close_position(symbol,product,side);return {'action':'close_requested','reason':reason,'exchange':result}
        except Exception:st['close_requested']=False;store.watch_put(key,st);raise
    store.watch_put(key,st);return {'action':'hold','pnl':pnl,'peak_pnl':st['peak_pnl'],'stall_minutes':round(elapsed,1)}

def monitor_loop(client,store):
    while True:
        try:
            if os.getenv('TRADING_MODE','paper').lower()=='live' and os.getenv('ENABLE_LIVE_TRADING','false').lower()=='true' and os.getenv('ANTI_STALL_ENABLED','false').lower()=='true' and client.configured():
                products=[x.strip() for x in os.getenv('AUTO_PRODUCTS','USDT-FUTURES').split(',') if x.strip()]
                for product in products:
                    rows=client.positions(product);active_keys=[f"{product}:{p.get('symbol')}:{p.get('holdSide')}" for p in rows if _f(p.get('total'))>0]
                    store.watch_prune(active_keys)
                    for p in rows:
                        if _f(p.get('total'))>0:
                            try:evaluate(p,store,client,product)
                            except Exception:log.exception('Anti-stall failed %s',p.get('symbol'))
            time.sleep(max(5,int(os.getenv('ANTI_STALL_POLL_SECONDS','15'))))
        except Exception:log.exception('Anti-stall loop failed');time.sleep(15)
