"""Audit the ETH seal using direct quotes and a separately labelled archive reconstruction."""
import json
import numpy as np
import pandas as pd
from .feed import mt,dt,now,DAY
from .direction_study import quote_tuple
from .scenario_advisory import quotes
from .scenario_study import SPEC,M
from .pricing import settlement
from .opportunity_discovery import OUT as PRIOR

OUT=PRIOR.parent/'complementary_20261210'
def audit(c,at):
    destination=OUT/'ETH_2030.json'
    if destination.exists() and json.loads(destination.read_text())['finished']:return
    row=c.execute("select seal,plan,arms from scenario_menus where version like 'precision:discovery:%' and bound=1796952600000").fetchone()
    if not row:return
    seal,raw,araw=row;p=json.loads(raw);arms=json.loads(araw);sp=SPEC['ETHUSD'];s='ETHUSD'
    archive=mt.copy_ticks_range(s,dt(seal-1000),dt(at),mt.COPY_TICKS_ALL)
    if archive is None or not len(archive):return
    xt,xb,xa=quote_tuple(archive);details=[];done=True
    for name in ['joint','better','confirm','retest']:
        key=p['picks'][name];arm=arms.get(key,{})
        fill=arm.get('fill')
        if not fill:
            details.append(dict(policy=name,fill=None,state=arm.get('state','sin_entrada_registrada')));continue
        start=fill['broker'];entry=fill['entry'];g=p['forecasts']['ETHUSD/-1']['geometry']
        geo=dict(g,entry=entry,mid=fill['mid'],fee=entry*sp['trade_contract_size']*.00015)
        unit=(abs(entry-g['stop'])+2*sp['point']+entry*.00015)*sp['trade_contract_size']
        dr=quotes(c,s,start,at);t,b,a=np.asarray([(start,fill['bid'],fill['ask']),*dr]).T
        ii=xt.searchsorted(start)
        tapes=[('directa',t,b,a,15000)]
        if ii<len(xt) and xt[ii]==start:
            tapes.append(('archivo_ajustado',xt[ii:],xb[ii:]+fill['bid']-xb[ii],xa[ii:]+fill['ask']-xa[ii],60000))
        for src,tt,bb,aa,limit in tapes:
            gaps=np.flatnonzero(np.diff(tt)>limit);cut=gaps[0]+1 if len(gaps) else len(tt)
            for horizon in [1,5,15,30,60,'SLTP']:
                end=seal+horizon*M if horizon!='SLTP' else at+1
                if end<start:continue
                leg=settlement(geo,tt[:cut],bb[:cut],aa[:cut],end,sp,1)
                state=leg['reason'] if leg else 'gap' if len(gaps) else 'pendiente'
                if horizon=='SLTP' and state=='pendiente':done=False
                result=dict(policy=name,source=src,horizon=horizon,state=state,entry=entry,start=int(start),latency_ingest_ms=fill['receipt']-start)
                if horizon!='SLTP':
                    j=tt[:cut].searchsorted(end)
                    if j<cut:
                        result['fixed_mark_r']=((entry-aa[j]-sp['point'])*sp['trade_contract_size']-geo['fee'])/unit
                if leg:
                    result.update(end=leg['end'],net_per_lot=leg['net'],r=leg['net']/unit,mfe_r=leg['favorable']/unit,mae_r=leg['adverse']/unit)
                details.append(result)
    OUT.mkdir(exist_ok=True);tmp=destination.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(seal=seal,asof=at,finished=done and at>=seal+60*M+15000,rows=details),indent=2))
    tmp.replace(destination)

if __name__=='__main__':
    import sqlite3
    from .feed import ROOT,connected
    with connected(),sqlite3.connect((ROOT/'evolution26/results/shadow.sqlite3').as_uri()+'?mode=ro',uri=True) as c:audit(c,now())
