"""Offline risk-budget factorial experiment; no access to order transport."""
from collections import Counter,defaultdict
from functools import lru_cache
from pathlib import Path
import json, math
import numpy as np
import pandas as pd
from evolution24.validation import universe,ordered,CORE,BOUNDS,KEY
from strategy_lab.portfolio import Allocation,GROUPS,GROUP_CAP,engine,archive,frozen,DAY
from evolution23.exit_replay import quotes

OUT=Path(__file__).resolve().parent/'results'
PROFILES={'actual':(.0025,.001,.0075),'moderado':(.0035,.002,.01),'equilibrado':(.005,.0025,.015),'dinamico':(.005,.0025,.015)}

@lru_cache(3000)
def extrema(symbol,fill,exit_ms,side,entry,fee,net,cost):
    prices=[]
    for day in range(fill//DAY,exit_ms//DAY+1):
        ts,b,a=frozen.market_day(symbol,day,cost)
        lo=ts.searchsorted(fill,side='right'); hi=ts.searchsorted(exit_ms,side='left')
        px=(b if side==1 else a)[lo:hi]
        prices.append(side*(px-entry)*engine.scale(archive.SPECS[symbol],px)-fee)
    ts,b,a=frozen.market_day(symbol,fill//DAY,cost);i=ts.searchsorted(fill,side='right')-1
    px=(b if side==1 else a)[i]
    pnl=np.concatenate(([0.,side*(px-entry)*engine.scale(archive.SPECS[symbol],px)-fee],*prices,[net]))
    high=np.maximum.accumulate(pnl)
    splits=np.r_[0,np.flatnonzero(high[1:]!=high[:-1])+1]
    return high[splits],np.minimum.reduceat(pnl,splits)

class Book(Allocation):
    def __init__(self,cash,profile,floor,cost,contracts):
        super().__init__(BOUNDS[0],BOUNDS[-1],cost,initial=cash)
        self.cash=cash; self.profile=profile; self.floor=floor;self.contracts=contracts
        self.segment_exposure=defaultdict(float);self.peak_margin=0
    def admit(self,r):
        if self.dd_blocked or self.day_blocked:return 'loss_halt'
        if r.symbol in self.open:return 'symbol_occupied'
        if self.last_close.get(r.symbol,-1)>=r.signal_ms:return 'occupied_at_signal'
        if not r.side*(r.entry_price-r.stop)>0:return 'invalid_stop'
        used=sum(i['reserved']+max(0,i['mark']) for i in self.open.values())
        group=sum(i['reserved']+max(0,i['mark']) for s,i in self.open.items() if GROUPS[s]==GROUPS[r.symbol])
        b,s,agg=PROFILES[self.profile]; rate=b if r.arm==CORE[0] else s
        if self.profile=='dinamico':
            lower=.0015 if r.arm==CORE[0] else .001
            # Equal predetermined weights. Missing mature context takes the lower bound.
            score=0.
            if r.eligible and math.isfinite(r.uncertainty_r) and math.isfinite(r.volatility_r):
                assert r.training_cutoff_ms<r.signal_ms
                score=np.mean([np.clip(r.quality,0,1),1/(1+r.volatility_r),
                               np.clip(.5+r.context_expected_net_r/2,0,1),1/(1+r.uncertainty_r),
                               np.clip(1-used/(self.equity*agg),0,1)])
            rate=lower+(rate-lower)*score
        own=self.equity*rate*(.75 if self.losses>=2 else 1.)
        limits={'aggregate':self.equity*agg-used,'family':self.equity*GROUP_CAP-group,
                'daily':self.equity-.985*self.opening-used,'drawdown':self.equity-.94*self.peak-used}
        budget=min(own,*limits.values());spec=self.contracts[r.symbol]
        mn=spec['volume_min'];step=spec['volume_step'];floor=max(mn,.02) if self.floor=='operativo' else mn
        if own<floor*r.unit_risk-1e-9:return 'minimum_lot'
        if budget<floor*r.unit_risk-1e-9:return min(limits,key=limits.get)
        raw=min(spec['volume_max'],budget/r.unit_risk)
        volume=round(mn+math.floor((raw-mn)/step+1e-10)*step,8)
        if volume<floor-1e-10:return 'minimum_lot'
        margin=sum(i['margin'] for i in self.open.values())+volume*r.margin_per_lot
        if margin>self.equity:return 'margin'
        ts,b,a=frozen.market_day(r.symbol,r.fill_ms//DAY,self.cost);j=ts.searchsorted(r.fill_ms,side='right')-1
        if j<0 or ts[j]<r.signal_ms:return 'quote'
        px=(b if r.side==1 else a)[j];reserve=volume*r.unit_risk
        assert reserve<=budget+1e-7
        mark=(r.side*(px-r.entry_price)*engine.scale(archive.SPECS[r.symbol],px)-r.fee)*volume
        self.peak_risk=max(self.peak_risk,(used+reserve)/self.equity)
        self.peak_margin=max(self.peak_margin,margin/self.equity)
        key=r.arm,r.symbol
        self.segment_exposure[key]=max(self.segment_exposure[key],reserve/self.equity*100)
        self.open[r.symbol]=dict(row=r,reserved=reserve,mark=mark,volume=volume,margin=volume*r.margin_per_lot)
        self.mark(np.array([self.equity+mark]),r.fill_ms//DAY)
        return 'accepted'

def streak(g):
    n=mx=0
    for v in g.net:n=n+1 if v<0 else 0;mx=max(mx,n)
    return mx

def segment_dd(g,cash):
    bal=peak=cash;dd=0.
    for r in g.itertuples():
        h,l=extrema(r.symbol,r.fill_ms,r.exit_ms,r.side,r.entry_price,r.fee/r.volume,r.net/r.volume,r.cost)
        highs=np.maximum(peak,bal+h*r.volume)
        dd=max(dd,np.max(1-(bal+l*r.volume)/highs));peak=highs[-1];bal+=r.net
    return dd*100

def run():
    co=json.loads((OUT/'contracts.json').read_text(encoding='utf8'))
    d=universe().query('cost in [1,1.5,2]').merge(pd.read_csv(OUT/'margin.csv')[KEY+['margin_per_lot']],on=KEY,validate='one_to_one')
    for file,cols in [('entry_labels.pkl',['volatility_r']),('entry_walk.csv',['eligible','training_cutoff_ms','context_expected_net_r','uncertainty_r'])]:
        p=OUT.parents[1]/'evolution24/results'/file
        a=pd.read_pickle(p) if p.suffix=='.pkl' else pd.read_csv(p)
        d=d.merge(a[KEY+cols],on=KEY,validate='one_to_one')
    baseline=json.loads((OUT.parents[1]/'evolution24/results/validation.json').read_text(encoding='utf8'))
    books=[];trades=[];decisions=[]
    for cost,frame in d.groupby('cost'):
        batch=[Book(c,p,f,cost,co['symbols']) for c in [co['equity'],10000.,20000.] for p in PROFILES for f in ['operativo','broker']]
        for fold,g in frame.groupby('fold'):
            for r in ordered(g).itertuples():
                for book in batch:
                    book.advance(r.fill_ms);reason=book.admit(r)
                    decisions.append((book.cash,book.profile,book.floor,cost,r.arm,r.symbol,r.signal_ms,reason))
            for book in batch:book.advance(BOUNDS[fold+1]-1)
            print(cost,fold,flush=True)
        for book in batch:
            tags=dict(capital=book.cash,profile=book.profile,floor=book.floor,cost=float(cost))
            rows=pd.DataFrame(book.closed)
            assert not book.open and abs(rows.net.sum()+book.cash-book.balance)<1e-5
            if book.profile=='actual' and book.floor=='operativo':
                base=next(s['baseline'] for s in baseline['scenarios'] if s['cost']==cost and s['capital']==book.cash)
                assert len(rows)==base['n'] and abs(base['net_usd']-rows.net.sum())<1e-5 and abs(base['dd_pct']-100*book.drawdown)<1e-6
            segments=[dict(arm=a,symbol=s,dd_pct=segment_dd(v,book.cash),max_exposure_pct=book.segment_exposure[a,s]) for (a,s),v in rows.groupby(['arm','symbol'])]
            books.append(dict(**tags,dd_pct=100*book.drawdown,daily_loss_pct=100*book.daily_loss,max_exposure_pct=100*book.peak_risk,max_margin_pct=100*book.peak_margin,max_loss_streak=streak(rows),segments=segments))
            trades.append(rows.assign(**tags))
    pd.concat(trades).to_csv(OUT/'trades.csv',index=False)
    pd.DataFrame(decisions,columns=['capital','profile','floor','cost','arm','symbol','signal_ms','reason']).to_csv(OUT/'decisions.csv',index=False)
    (OUT/'books.json').write_text(json.dumps(books,allow_nan=False),encoding='utf8')
if __name__=='__main__':run()
