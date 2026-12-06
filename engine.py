import statistics

STOCK_BASES = {'AAPL','AMZN','GOOGL','GOOG','META','MSFT','NVDA','TSLA','COIN','MSTR','AMD','INTC','NFLX','PLTR','BABA','ARM','SMCI','HOOD'}
COMMODITY_BASES = {'XAU','GOLD','PAXG','XAG','SILVER','WTI','BRENT','OIL','CL','NATGAS','XNG','COPPER','XCU'}
FOREX_INDEX_BASES = {'EUR','GBP','JPY','CHF','AUD','CAD','NZD','DXY','SPX','US30','NAS100','NDX','GER40','UK100','JPN225'}

def classify_asset(symbol):
    s = str(symbol or '').upper()
    base = s.replace('USDT','').replace('USDC','').replace('USD','').replace('PERP','')
    if base in STOCK_BASES:
        return 'STOCKS'
    if base in COMMODITY_BASES:
        return 'COMMODITIES'
    if base in FOREX_INDEX_BASES:
        return 'FOREX/INDICES'
    return 'CRYPTO'

def ema(values, period):
    k=2/(period+1); out=[values[0]]
    for x in values[1:]: out.append(x*k+out[-1]*(1-k))
    return out

def rsi(values, period=14):
    if len(values)<=period:return 50.0
    ds=[values[i]-values[i-1] for i in range(1,len(values))]
    gains=[max(x,0) for x in ds[-period:]]; losses=[max(-x,0) for x in ds[-period:]]
    ag=sum(gains)/period; al=sum(losses)/period
    return 100 if al==0 else 100-100/(1+ag/al)

def macd_hist(values):
    a,b=ema(values,12),ema(values,26); m=[x-y for x,y in zip(a,b)]; s=ema(m,9)
    return m[-1]-s[-1],m[-2]-s[-2]

def build_levels(entry,atr,direction,sl_atr=1.5,tp_r=2.0):
    if direction=='LONG': sl=entry-atr*sl_atr; tp=entry+(entry-sl)*tp_r
    else: sl=entry+atr*sl_atr; tp=entry-(sl-entry)*tp_r
    return round(tp,10),round(sl,10)

def scan_symbol(symbol,raw,interval):
    rows=sorted(raw,key=lambda x:int(x[0]))
    if len(rows)<205:return None
    o=[float(x[1]) for x in rows]; h=[float(x[2]) for x in rows]; l=[float(x[3]) for x in rows]; c=[float(x[4]) for x in rows]; v=[float(x[5]) for x in rows]
    o,h,l,c,v=[z[:-1] for z in (o,h,l,c,v)]
    if len(c)<200:return None
    e9,e21,e50,e200=[ema(c,p) for p in (9,21,50,200)]
    rr=rsi(c); mh,mp=macd_hist(c); vw=sum(((h[i]+l[i]+c[i])/3)*v[i] for i in range(-20,0))/max(sum(v[-20:]),1e-12)
    trs=[max(h[i]-l[i],abs(h[i]-c[i-1]),abs(l[i]-c[i-1])) for i in range(1,len(c))]; atr=sum(trs[-14:])/14
    volbase=statistics.mean(v[-21:-1]); vr=v[-1]/volbase if volbase else 0
    ph=max(h[-21:-1]); pl=min(l[-21:-1]); rng=max(h[-1]-l[-1],1e-12); body=abs(c[-1]-o[-1])/rng
    lc={'ema9>21':e9[-1]>e21[-1],'ema21>50':e21[-1]>e50[-1],'ema50>200':e50[-1]>e200[-1],'rsi':52<=rr<=72,'macd':mh>0 and mh>=mp,'vwap':c[-1]>vw,'volume':vr>=1.25,'body':body>=.45,'breakout':c[-1]>ph}
    sc={'ema9<21':e9[-1]<e21[-1],'ema21<50':e21[-1]<e50[-1],'ema50<200':e50[-1]<e200[-1],'rsi':28<=rr<=48,'macd':mh<0 and mh<=mp,'vwap':c[-1]<vw,'volume':vr>=1.25,'body':body>=.45,'breakout':c[-1]<pl}
    ls=round(100*sum(lc.values())/len(lc),1); ss=round(100*sum(sc.values())/len(sc),1)
    direction='LONG' if ls>=78 else 'SHORT' if ss>=78 else None
    if not direction:return None
    checks=lc if direction=='LONG' else sc
    if not all(checks[k] for k in ('volume','body','breakout')):return None
    tp,sl=build_levels(c[-1],atr,direction)
    return {'symbol':symbol,'assetClass':classify_asset(symbol),'direction':direction,'entry':c[-1],'atr':atr,'rsi':round(rr,2),'macd_hist':mh,'vwap':vw,'ema9':e9[-1],'ema21':e21[-1],'ema50':e50[-1],'ema200':e200[-1],'volume_ratio':round(vr,2),'body_ratio':round(body,2),'score':max(ls,ss),'alignment':checks,'take_profit':tp,'stop_loss':sl,'timeframe':interval,'productType':None}

def risk_quantity(equity,risk_pct,entry,stop,max_notional_pct=15):
    dist=abs(entry-stop)
    if equity<=0 or dist<=0:raise ValueError('Equity o distanza SL non valida')
    return min(equity*risk_pct/100/dist,equity*max_notional_pct/100/entry)
