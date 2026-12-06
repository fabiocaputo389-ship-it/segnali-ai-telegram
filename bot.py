import os,time,threading,logging
from decimal import Decimal, ROUND_DOWN
from engine import scan_symbol,risk_quantity
log=logging.getLogger('hodlie.bot')

def _f(x,d=0):
    try:return float(x)
    except (ValueError,TypeError):return d

def _floor_step(value,step):
    v,s=Decimal(str(value)),Decimal(str(step or '0.00000001'))
    if s<=0:return float(v)
    return float((v/s).to_integral_value(rounding=ROUND_DOWN)*s)

class AutoEngine:
    def __init__(self,client,store):self.client=client;self.store=store;self.stop_event=threading.Event();self.thread=None;self.last_cycle=0;self.last_error='';self.scanned=0;self.last_signals=[]
    def enabled(self):return os.getenv('AUTO_TRADE_ENABLED','true').lower()=='true' and os.getenv('TRADING_MODE','live').lower()=='live' and os.getenv('ENABLE_LIVE_TRADING','true').lower()=='true'
    def cycle(self):
        products=[x.strip() for x in os.getenv('SCAN_PRODUCTS','USDT-FUTURES,USDC-FUTURES,COIN-FUTURES,SPOT').split(',') if x.strip()]
        interval=os.getenv('SCAN_INTERVAL','5m'); max_symbols=max(1,int(os.getenv('MAX_SCAN_SYMBOLS_PER_PRODUCT','120'))); min_score=float(os.getenv('AUTO_MIN_SCORE','88'))
        found=[]
        for product in products:
            contracts=self.client.contracts(product)
            valid=[x for x in contracts if x.get('symbol') and x.get('symbolStatus','normal')=='normal']
            for inst in valid[:max_symbols]:
                try:
                    raw=self.client.candles(product,inst['symbol'],interval,220)
                    sig=scan_symbol(inst['symbol'],raw,interval)
                    if sig:
                        sig['productType']=product; self.store.save_signal(sig); found.append(sig)
                except Exception as e:log.debug('scan %s %s: %s',product,inst.get('symbol'),e)
        found.sort(key=lambda x:x['score'],reverse=True); self.last_signals=found[:40]; self.scanned=sum(1 for _ in found)
        if self.enabled():self._execute_candidates([s for s in found if s['score']>=min_score])
        self.last_cycle=int(time.time()); self.last_error=''
        return {'signals':found[:40],'last_cycle':self.last_cycle}
    def _execute_candidates(self,candidates):
        auto_prods=[x.strip() for x in os.getenv('AUTO_PRODUCTS','USDT-FUTURES,USDC-FUTURES,COIN-FUTURES').split(',') if x.strip()]
        risk_pct=float(os.getenv('RISK_PER_TRADE_PCT','0.25')); max_positions=int(os.getenv('MAX_OPEN_POSITIONS','5'))
        recent=self.store.recent_trades(150); cooldown=int(os.getenv('AUTO_SYMBOL_COOLDOWN_MINUTES','15'))
        total_open=0
        prod_cache={}
        for p in auto_prods:
            if p == 'SPOT': continue
            mode=self.client.position_mode(p)
            if mode!='hedge_mode':
                log.warning('Auto trading skip %s: posMode=%s (richiesto hedge_mode)',p,mode); continue
            pos_rows=self.client.positions(p)
            active={(x.get('symbol'),x.get('holdSide')) for x in pos_rows if _f(x.get('total'))>0}
            total_open += len(active)
            acct_rows=self.client.account(p)
            coin='USDT' if p=='USDT-FUTURES' else ('USDC' if p=='USDC-FUTURES' else 'BTC')
            acct=next((x for x in acct_rows if x.get('marginCoin')==coin), acct_rows[0] if isinstance(acct_rows,list) and acct_rows else {})
            eq=_f(acct.get('accountEquity',acct.get('equity',acct.get('available',0))))
            specs={x['symbol']:x for x in self.client.contracts(p)}
            prod_cache[p]={'active':active,'equity':eq,'coin':coin,'specs':specs}
        for sig in candidates:
            if total_open>=max_positions:break
            product=sig.get('productType') or 'USDT-FUTURES'
            if product not in auto_prods or product=='SPOT' or product not in prod_cache:continue
            ctx=prod_cache[product]
            if ctx['equity']<=0:continue
            side='buy' if sig['direction']=='LONG' else 'sell'; hold='long' if side=='buy' else 'short'
            if (sig['symbol'],hold) in ctx['active']:continue
            recent_duplicate=any(t.get('symbol')==sig['symbol'] and t.get('holdSide')==hold and int(time.time())-int(t.get('ts',0) or 0)<cooldown*60 for t in recent)
            if recent_duplicate:continue
            spec=ctx['specs'].get(sig['symbol'])
            if not spec:continue
            raw_qty=risk_quantity(ctx['equity'],risk_pct,sig['entry'],sig['stop_loss'],float(os.getenv('MAX_NOTIONAL_PCT','10')))
            qty=_floor_step(raw_qty,spec.get('sizeMultiplier','0.001'))
            if qty<_f(spec.get('minTradeNum'),0) or qty<=0:continue
            try:
                if os.getenv('AUTO_SET_LEVERAGE','false').lower()=='true':
                    leverage=float(os.getenv('AUTO_LEVERAGE','3'))
                    if 1<=leverage<=125:
                        self.client.set_leverage(sig['symbol'],product,ctx['coin'],leverage,hold)
                result=self.client.place_market(sig['symbol'],product,ctx['coin'],side,'open',qty,sig['take_profit'],sig['stop_loss'],os.getenv('MARGIN_MODE','isolated'))
                self.store.save_trade({'ts':int(time.time()),'symbol':sig['symbol'],'productType':product,'side':side,'holdSide':hold,'qty':qty,'tp':sig['take_profit'],'sl':sig['stop_loss'],'score':sig['score'],'order':result,'status':'submitted'})
                ctx['active'].add((sig['symbol'],hold)); total_open+=1
            except Exception:log.exception('Auto order rejected: %s %s',sig['symbol'],hold)
    def run(self):
        while not self.stop_event.is_set():
            try:
                if os.getenv('AUTO_SCAN_ENABLED','true').lower()=='true':self.cycle()
            except Exception as e:self.last_error=str(e);log.exception('Auto engine cycle failed')
            self.stop_event.wait(max(20,int(os.getenv('BOT_CYCLE_SECONDS','90'))))
    def start(self):
        if not self.thread or not self.thread.is_alive():self.thread=threading.Thread(target=self.run,daemon=True,name='hodlie-auto-engine');self.thread.start()
    def stop(self):self.stop_event.set()
