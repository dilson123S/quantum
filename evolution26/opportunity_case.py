import json,sqlite3
import numpy as np
import pandas as pd
from .feed import connected,mt,dt,ROOT
from .scenario_study import SPEC,M
from .pricing import settlement
from .scenario_advisory import quotes
from .opportunity_discovery import OUT
from .direction_study import quote_tuple

def case():
    c=sqlite3.connect((ROOT/'evolution26/results/shadow.sqlite3').as_uri()+'?mode=ro',uri=True)
    seal,raw,arms=c.execute("select seal,plan,arms from scenario_menus where version like 'precision:flow:%' order by seal limit 1").fetchone()
    p=json.loads(raw);arms=json.loads(arms);rows=[]
    with connected():
        for key,v in arms.items():
            f=p['forecasts'][key.rsplit('/',1)[0]];s=f['symbol'];side=f['side'];sp=SPEC[s];x=p['external_flow']['flows'][s];ctx=f['context'];q=v['fill'];g=f['geometry'];start=q['broker'];end=seal+30*M
            direct=quotes(c,s,start,end+15000);t0=np.array([start,*[r[0] for r in direct]])
            gaps=np.flatnonzero(np.diff(t0)>15000)
            tape=mt.copy_ticks_range(s,dt(start-1000),dt(end+15000),mt.COPY_TICKS_ALL);t,b,a=quote_tuple(tape)
            idx=np.flatnonzero(t==start)
            if not len(idx):raise ValueError('No coincide el tick sellado '+s)
            t,b,a=t[idx[0]:],b[idx[0]:],a[idx[0]:]
            b_offset=q['bid']-b[0];a_offset=q['ask']-a[0]
            ts0,bd,ak=np.array(direct).T;ii=t.searchsorted(ts0);valid=(ii<len(t));ii=ii[valid];ts0,bd,ak=ts0[valid],bd[valid],ak[valid];match=t[ii]==ts0;ii=ii[match];residual=max(np.max(abs(b[ii]+b_offset-bd[match])),np.max(abs(a[ii]+a_offset-ak[match]))) if len(ii) else np.nan
            b=b+b_offset;a=a+a_offset
            j=t.searchsorted(end)
            geo=dict(g,entry=q['entry'],mid=q['mid'],fee=q['entry']*sp['trade_contract_size']*.00015)
            leg=settlement(geo,t,b,a,end,sp,1);unit=(abs(q['entry']-g['stop'])+2*sp['point']+q['entry']*.00015)*sp['trade_contract_size']
            rr=(side*((b if side==1 else a)-q['entry'])-sp['point']-q['entry']*.00015)*sp['trade_contract_size']/unit
            stop=t.searchsorted(leg['end'],'right') if leg else 0
            rows.append(dict(symbol=s,bid_offset=b_offset,ask_offset=a_offset,matched=len(ii),max_offset_residual=residual,selected_by=','.join(k for k,i in p['picks'].items() if i==key),entry=q['entry'],stop=g['stop'],target=g['target'],spread=f['ask']-f['bid'],spread_r=ctx['spread_r'],corr=ctx['correlation'],age=ctx['age'],distance=ctx['distance'],momentum=ctx['v'],acc=ctx['acc'],room_r=f['room_r'],phase=p['microstructure']['predictions'][key.rsplit('/',1)[0]]['scenario'],pressure=x['pressure'],book=x['book'],k2=p['precision']['forecasts'][key]['predictions']['K2']['q25'],state=v.get('state'),direct_first_gap_s=(t0[gaps[0]+1]-t0[gaps[0]])/1000 if len(gaps) else None,archive_gap_s=np.diff(t[:stop]).max(initial=0)/1000,exit=leg['reason'] if leg else None,time=pd.to_datetime(leg['end'],unit='ms',utc=True).tz_convert('America/Bogota').isoformat() if leg else None,net_r=leg['net']/unit if leg else None,net_usd_per_lot=leg['net'] if leg else None,mfe=max(0,rr[:stop].max()) if stop else None,mae=min(0,rr[:stop].min()) if stop else None,price=leg['px'] if leg else None))
    pd.DataFrame(rows).to_csv(OUT/'episodio.csv',index=False);print(pd.DataFrame(rows)[['symbol','pressure','book','k2','direct_first_gap_s','archive_gap_s','exit','time','net_r','mfe','mae']].round(4).to_string(index=False))
if __name__=='__main__':case()


