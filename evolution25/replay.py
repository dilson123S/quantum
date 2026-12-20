"""Offline incremental A--F comparison of frozen strategies and maturity-gated candidates."""
from collections import Counter
from pathlib import Path
import argparse,json
import numpy as np
import pandas as pd
from capital_lab import statistics as cs
from evolution24.validation import (universe, CORE, KEY, IDS, BOUNDS, DAY, ordered, ResearchBook,
    basic_metrics, paired_metrics, archive, engine, frozen, MONEY)
from strategy_lab.portfolio import GROUPS
from .sizing import historical_reserves,risk_rate,guardian,lot_down
from .opportunities import OUT,ROOT
CAP=ROOT/'capital_lab/results'
CASH=(7980.61,10000.,20000.)

def inputs():
    d=universe().query("cost in [1,1.5,2]").merge(pd.read_csv(CAP/'margin.csv')[KEY+['margin_per_lot']],on=KEY,validate='one_to_one')
    for name,cols in [('entry_labels.pkl',['volatility_r']),('entry_walk.csv',['eligible','training_cutoff_ms','context_expected_net_r','uncertainty_r'])]:
        path=ROOT/'evolution24/results'/name
        data=pd.read_csv(path) if name.endswith('csv') else pd.read_pickle(path)
        d=d.merge(data[KEY+cols],on=KEY,validate='one_to_one')
    d['corrected']=historical_reserves(d)
    more=pd.read_pickle(OUT/'specialist_candidates.pkl')
    more['session']=more.session.fillna('unknown')
    more['corrected']=historical_reserves(more)
    return pd.concat([d,more],ignore_index=True)

class Book(ResearchBook):
    def __init__(self,cash,cost,mode,cap):
        super().__init__(cash,cost)
        self.cash=cash;self.mode=mode;self.cap=cap;self.admissions=Counter();self.contracts=json.loads((CAP/'contracts.json').read_text())['symbols']
    def propose25(self,r,exits):
        day=r.fill_ms//DAY
        if self.admissions[day]>=self.cap:return 'daily_entry_cap'
        if r.symbol in self.open or self.last_close.get(r.symbol,-1)>=r.signal_ms:return 'occupied'
        if self.dd_blocked or self.day_blocked:return 'loss_halt'
        used=sum(i['reserved']+max(0,i['mark']) for i in self.open.values())
        group=sum(i['reserved']+max(0,i['mark']) for s,i in self.open.items() if GROUPS[s]==GROUPS[r.symbol])
        dynamic=self.mode!='C'
        agg=.015 if dynamic else .0075
        rate=risk_rate(r.arm,r.quality,r.volatility_r,r.context_expected_net_r,r.uncertainty_r,
            used/(self.equity*agg),r.eligible) if dynamic else (.0025 if r.arm==CORE[0] else .001)
        rate*=r.factor
        try:
            amount=guardian(self.equity,self.opening,self.peak,used,group,self.losses,rate,agg)
            s=self.contracts[r.symbol];vol=lot_down(amount,r.unit_risk,s['volume_min'],s['volume_max'],s['volume_step'])
        except ValueError as e:return str(e)
        if sum(i['volume']*i['row'].margin_per_lot for i in self.open.values())+vol*r.margin_per_lot>self.equity:return 'margin'
        if r.side*(r.entry_price-r.stop)<=0:return 'invalid_stop'
        ts,b,a=frozen.market_day(r.symbol,day,self.cost);j=ts.searchsorted(r.fill_ms,side='right')-1
        if j<0 or ts[j]<r.signal_ms:return 'quote'
        px=(b if r.side==1 else a)[j]
        reserve=vol*r.unit_risk;assert reserve<=amount+1e-7
        mark=vol*(r.side*(px-r.entry_price)*engine.scale(archive.SPECS[r.symbol],px)-r.fee)
        self.open[r.symbol]=dict(row=r,reserved=reserve,mark=mark,volume=vol)
        self.peak_risk=max(self.peak_risk,(used+reserve)/self.equity)
        self.mark(np.array([self.equity+mark]),day);self.admissions[day]+=1
        if self.mode=='F':
            for cp in exits:
                action=cp.action
                if action=='CLOSE_PARTIAL' and (vol/2<s['volume_min']-1e-9 or abs(vol/2/s['volume_step']-round(vol/2/s['volume_step']))>1e-8):action=cp.action_no_partial
                if action=='HOLD':continue
                path=cp.paths['CLOSE' if action=='CLOSE_PARTIAL' else action]
                assert r.fill_ms<=cp.decision_ms<=path['exit_ms']
                if action=='CLOSE_PARTIAL':
                    if path['exit_ms']>=r.exit_ms:continue
                    self.pending_partial[r.symbol]=path
                else:self.open[r.symbol]['row']=r._replace(**{k:path[k] for k in ['exit_ms','exit_reason','exit_price',*MONEY]})
                break
        return 'accepted'

def prep_f(frame,cost):
    forecast=pd.read_csv(OUT/'profit_entry.csv')
    f=frame.merge(forecast[KEY+['action','context_action']],on=KEY,how='left',validate='one_to_one')
    f['action']=f.action.fillna('IMMEDIATE');f['context_action']=f.context_action.fillna('IMMEDIATE')
    f['factor']=np.where(f.action.eq('REDUCE_RISK')|f.context_action.eq('REDUCE_RISK'),.5,1.)
    rejected=f.action.eq('REJECT')|f.context_action.eq('REJECT')
    f=f.loc[~rejected].copy()
    wait=f.action.isin(['WAIT_CONFIRM','WAIT_PULLBACK','BETTER_PRICE'])
    if wait.any():
        alters=pd.read_pickle(ROOT/'evolution24/results/entry_alternatives.pkl')
        changed=f.loc[wait,KEY+['action']].merge(alters,on=KEY+['action'],validate='one_to_one')
        assert len(changed)==wait.sum()
        changed.index=f.index[wait]
        valid=changed.index[changed.tradable]
        surcharge=(f.corrected-f.unit_risk).loc[valid]
        oldprice=f.loc[valid,'entry_price'].copy()
        for field in ['fill_ms','exit_ms','entry_price','exit_price','exit_reason','stop','target','unit_risk',*MONEY]:
            f.loc[valid,field]=changed.loc[valid,field]
        f.loc[valid,'corrected']=changed.loc[valid,'unit_risk']+surcharge
        f.loc[valid,'margin_per_lot']*=np.maximum(1.,changed.loc[valid,'entry_price']/oldprice)
        f=f.drop(changed.index[~changed.tradable])
    p=pd.read_pickle(OUT/'profit_exit.pkl');p=p[p.cost==cost]
    exit_map={key:list(g.sort_values('decision_ms').itertuples()) for key,g in p.groupby(IDS)}
    return f,exit_map

def run(cost,modes):
    frame=pd.read_pickle(OUT/'research_inputs.pkl')
    frame=frame[frame.cost==cost].copy()
    books=[];ledgers=[];meta=[]
    for mode in modes:
        subset=frame if mode in ('E','F') else frame[frame.arm.isin(CORE)]
        subset=subset.copy();subset['factor']=1.;exits={}
        if mode=='F':subset,exits=prep_f(subset,cost)
        if mode!='R':subset['unit_risk']=subset.corrected
        caps=(2,3,5,7,10,1000000) if mode=='E' else (1000000,)
        # For frequency targets evaluate daily caps on all three portfolios.
        batch=[Book(c,cost,mode,n) for c in CASH for n in caps]
        for fold,g in subset.groupby('fold'):
            for r in ordered(g).itertuples(index=False):
                for b in batch:
                    b.advance(r.fill_ms)
                    why=b.propose25(r,exits.get((r.arm,r.symbol,r.signal_ms),()))
                    if why!='accepted':b.rejects[why]+=1
            for b in batch:b.advance(BOUNDS[fold+1]-1);assert not b.open
        for b in batch:
            df=pd.DataFrame(b.closed)
            assert np.isclose(df.net.sum()+b.cash,b.balance)
            np.testing.assert_allclose(df.net,df.gross-df.spread-df.slip-df.fee+df.swap,atol=1e-6)
            tag=dict(capital=b.cash,cost=cost,mode=mode,cap=b.cap)
            ledgers.append(df.assign(**tag));meta.append(dict(**tag,dd_pct=b.drawdown*100,max_exposure_pct=b.peak_risk*100,reasons=dict(b.rejects)))
        print(cost,mode,flush=True)
    dest=f'{cost:g}_{"".join(modes)}'
    pd.concat(ledgers).to_pickle(OUT/('cash_'+dest+'.pkl'))
    (OUT/('metrics_'+dest+'.json')).write_text(json.dumps(meta))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--prepare',action='store_true');p.add_argument('--cost',type=float);p.add_argument('--modes',default='RCDE');args=p.parse_args()
    if args.prepare:inputs().to_pickle(OUT/'research_inputs.pkl')
    else:run(args.cost,args.modes)
