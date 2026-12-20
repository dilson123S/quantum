"""Read-only audit; recovered MT5 paths remain separate from prospectively sampled labels."""
from datetime import datetime,timezone,timedelta
import json
import numpy as np
import pandas as pd
from evolution22.status import readonly
from .scenario_study import ROOT,SPEC,OUT,M,DAY,CRYPTOS,sequence
from .feed import connected,mt,bars,now,dt
from .early_impulse import states
from .pricing import settlement
BOG=timezone(timedelta(hours=-5))
def local(ms):return datetime.fromtimestamp(ms/1000,BOG).isoformat(timespec='milliseconds')
def xrp(c):
    ver,b,seal,_,raw=c.execute('select * from momentum_menus order by seal limit 1').fetchone()
    f=json.loads(raw)['XRPUSD'];row=c.execute("select broker,bid,ask from alpha_direct where symbol='XRPUSD' and broker<=? order by broker desc limit 1",(seal,)).fetchone()
    src=c.execute("select broker,seal,plan from alpha_seals where bound=? and symbol='XRPUSD' and side=-1",(b,)).fetchone();pr=json.loads(src[2])
    start=f['broker'];end=start+30*M;s='XRPUSD'
    tape=mt.copy_ticks_range(s,dt(start),dt(end+15000),mt.COPY_TICKS_ALL);t=np.unique(tape['time_msc'])
    gap=np.diff(t).argmax();lo,hi=map(int,t[gap:gap+2])
    repeat=mt.copy_ticks_range(s,dt(lo-2000),dt(hi+2000),mt.COPY_TICKS_ALL)
    other=mt.copy_ticks_from(s,dt(lo-2000),200,mt.COPY_TICKS_ALL)
    numbers=lambda v:int(np.sum((v['time_msc']>lo)&(v['time_msc']<hi)))
    count=c.execute('select symbol,count(*),max(receipt-broker) from alpha_direct where receipt between ? and ? group by symbol',(lo,hi)).fetchall()
    vs=SPEC[s];fee=f['entry']*.00015;pt=vs['point']
    return dict(gap_from=local(lo),gap_to=local(hi),seconds=(hi-lo)/1000,ticks_inside_range=numbers(repeat),
        ticks_inside_from=numbers(other),local_receipts=[list(v) for v in count],
        signal_quote=dict(broker=src[0],seal=src[1],bid=pr['bid'],ask=pr['ask']),last_sample_before_menu=list(row) if row else None,menu_seal=seal,
        fill=f,spread_signal=pr['ask']-pr['bid'],spread_fill=f['ask']-f['bid'],spread_stop_ratio=(f['ask']-f['bid'])/(f['sl']-f['entry']),
        point=pt,fee_per_unit=fee,breakeven_ask=f['entry']-fee-pt,move_from_initial_ask=f['ask']-f['entry']+fee+pt,
        sl_budget_per_1000=(f['sl']-f['entry']+2*pt+fee)*1000,contract=vs['trade_contract_size'])
def eth(c):
    s='ETHUSD';b,stamp,body,araw,completed=c.execute("select bound,seal,plan,arms,completed from early_episodes where symbol=? order by bound limit 1",(s,)).fetchone()
    p=json.loads(body);arms=json.loads(araw);g=p['reference']['geometry'];sp=SPEC[s];f=arms['early']['fill'];end=p['deadline']
    ctx={};frames={}
    for sym in CRYPTOS:
        raw=bars(sym,mt.TIMEFRAME_M5,dt(b-2*DAY),dt(min(now(),end+M)));fr=sequence(raw);r=fr.loc[dt(b)]
        ctx[sym]=dict(v3_atr=float(3*r.v3),v12_atr=float(12*r.v12),rejection=float(r.rejection),bos=float(r.bos),room_atr=float(r.pivot_hi))
        if sym==s:frames=states(raw)
    tape=mt.copy_ticks_range(s,dt(f['broker']-1000),dt(min(now(),end+60000)),mt.COPY_TICKS_ALL)
    t=tape['time_msc'];ok=(t>f['broker'])&(tape['bid']>0)&(tape['ask']>=tape['bid'])
    t=t[ok];bid=tape['bid'][ok];ask=tape['ask'][ok]
    geo=dict(g,entry=f['entry'],mid=f['mid'],fee=f['entry']*sp['trade_contract_size']*.00015)
    leg=settlement(geo,t,bid,ask,end,sp,1);n=np.searchsorted(t,leg['end'],'right') if leg else len(t)
    closed=frames.loc[dt(b):dt(min(now(),end))];marks=(bid[:n]-f['entry']-sp['point'])*sp['trade_contract_size']-geo['fee']
    pair={}
    stored=arms['early'].get('outcome',{})
    if stored:
        ex=stored['end']
        direct=c.execute('select bid,ask,receipt from alpha_direct where symbol=? and broker=?',(s,ex)).fetchone()
        exact=tape[tape['time_msc']==ex]
        pair=dict(at=local(ex),direct=list(direct) if direct else None,archive=[[float(v['bid']),float(v['ask'])] for v in exact])
    return dict(exit_quote_pair=pair,snapshot=local(now()),seal=local(stamp),deadline=local(end),fill=f,prior=p['prior'],context=p['context'],peers=ctx,
        geometry=g,arms=arms,completed=completed,outcome_tick_replay=leg,exit=local(leg['end']) if leg else None,
        execution_mfe_per_lot=max(0,float(marks.max())),execution_mae_per_lot=min(0,float(marks.min())),
        max_gap_seconds=float(np.diff(np.r_[f['broker'],t[:n]]).max()/1000),contract=sp['trade_contract_size'],
        later_closed_bars=[dict(time=str(ix),phase=r.phase,side=int(r.side),continuation=bool(r.continuation),breakout=int(r.breakout)) for ix,r in closed.iterrows()])
def run():
    with readonly(ROOT/'evolution26/results/shadow.sqlite3') as c,connected():
        data=dict(xrp=xrp(c),eth=eth(c))
    (OUT/'case_audits.json').write_text(json.dumps(data,indent=2))
    print(data['eth']['snapshot'],data['eth']['outcome_tick_replay'],data['xrp']['seconds'])
if __name__=='__main__':run()
