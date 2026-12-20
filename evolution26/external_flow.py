"""Read-only public market observations available at the given local receipt cutoff."""
import json
from statistics import median
import numpy as np

HORIZONS=(5,15,30,60,180,300,900)

def snapshot(c,symbol,cutoff):
    records=c.execute("""select source,received,event,value from micro_external where symbol=? and
        received between ? and ? and event<=received and status='ok' order by received""",
        (symbol,cutoff-240000,cutoff)).fetchall()
    sources={}
    for kind,seen,event,raw in records:
        sources.setdefault(kind,[]).append((seen,event,json.loads(raw)))
    required=('trades','depth','perp','oi','funding')
    if any(not sources.get(k) or cutoff-sources[k][-1][1]>(180000 if k in ('oi','funding') else 90000) for k in required):return None
    seen,_,batch=sources['trades'][-1]
    trades={v[0]:v for v in batch['trades'] if seen-60000<=int(v[1])<=seen}
    if not trades:return None
    tr=list(trades.values());buy=sum(float(x[3]) for x in tr if x[2]=='buy');sell=sum(float(x[3]) for x in tr if x[2]=='sell')
    if buy+sell<=0:return None
    t=[int(x[1]) for x in tr];span=(max(t)-min(t))/1000
    def pressure(x):
        return (x['bid_size10']-x['ask_size10'])/max(1e-12,x['bid_size10']+x['ask_size10'])
    depth=sources['depth'][-1][2];mid=(depth['ask']+depth['bid'])/2
    prev=next((x[2] for x in reversed(sources['depth'][:-1]) if x[1]<sources['depth'][-1][1]),None)
    oi=sources['oi'][-1][2];prior=next((x[2] for x in reversed(sources['oi'][:-1]) if x[1]<sources['oi'][-1][1]),None)
    perp=sources['perp'][-1][2];flow=(buy-sell)/(buy+sell)
    sizes=[float(x[3]) for x in tr]
    return dict(pressure=flow,book=pressure(depth),buy=buy,sell=sell,n=len(tr),span_s=span,
        sampled_rate=len(tr)/span if span else None,largest_relative=max(sizes)/max(1e-12,median(sizes)),
        concentration5=sum(float(x[3]) for x in tr if int(x[1])>=max(t)-5000)/(buy+sell),
        depth_change=pressure(depth)-pressure(prev) if prev else None,
        spot_change=mid/((prev['ask']+prev['bid'])/2)-1 if prev else None,
        oi_change=float(oi['oiUsd'])/float(prior['oiUsd'])-1 if prior and float(prior['oiUsd'])>0 else None,
        funding=float(sources['funding'][-1][2]['fundingRate']),basis=((float(perp['bidPx'])+float(perp['askPx']))/(2*mid)-1),
        receipts={k:sources[k][-1][0] for k in required},events={k:sources[k][-1][1] for k in required})

def hypotheses(p,flow):
    side=p['side'];ctx=p['context'];menu=p['menu'];signed=side*flow['pressure'];book=side*flow['book']
    aligned=signed>0 and book>0;contra=signed<0 and book<0
    change=flow['depth_change'];strengthening=change is not None and side*change>0
    return {'A_inicio_comprador' if side>0 else 'B_inicio_vendedor':aligned and strengthening and menu['impulse'],
            'C_continuacion_alcista' if side>0 else 'D_continuacion_bajista':aligned and menu['continuation'],
            'E_agotamiento_comprador' if side<0 else 'F_agotamiento_vendedor':aligned and menu['reversal'] and ctx['rejection']>0,
            'G_retroceso':contra and menu['resumption'],'H_ruptura':aligned and menu['breakout'],
            'I_ruptura_fallida':aligned and menu['reversal'] and ctx['rejection']>0 and strengthening,
            'J_sin_direccion':not aligned and not contra and not menu['continuation'] and not menu['breakout']}

def decisions(p,flows):
    options={};ranks={k:{} for k in ('M2_flujo','M3_flujo','K2_contexto','K2_direccion','K2_recorrido')}
    for key,f in p['forecasts'].items():
        symbol=f['symbol'];x=flows.get(symbol)
        if x is None:continue
        arm=key+'/immediate';side=f['side'];sc=hypotheses(f,x)
        eligible=any(v for k,v in sc.items() if not k.startswith(('G_','J_')))
        signed=side*x['pressure'];q=p['precision']['forecasts'][arm]['predictions']['K2']
        internal=p['microstructure']['features'][key].get('q60_move')
        options[key]=dict(scenarios=sc,eligible=eligible,peer_pressure=signed-side*np.mean([y['pressure'] for y in flows.values() if y is not None]),domain=bool(f['menu']['continuation']))
        if eligible:
            ranks['M2_flujo'][arm]=signed
            if internal is not None and internal>0:ranks['M3_flujo'][arm]=signed
        if f['menu']['continuation'] and signed>0:
            ranks['K2_direccion'][arm]=q['q25']
            if side*x['book']>0:
                ranks['K2_contexto'][arm]=q['q25']
                ranks['K2_recorrido'][arm]=q['net_r']
    return options,{k:max(sorted(v),key=v.get) if v else None for k,v in ranks.items()}

def attach(c,p,arms,seal):
    from .feed import now
    if 'microstructure' not in p:return
    flows={s:snapshot(c,s,seal) for s in {f['symbol'] for f in p['forecasts'].values()}}
    options,picks=decisions(p,flows)
    ready=now()
    if any(not 0<=ready-f['broker']<=10000 for f in p['forecasts'].values()):return
    # Independent timestamp. Enforce a later executable tick for each flow choice.
    # Existing arms belong to the earlier seal; separate comparison on a sibling menu.
    return dict(protocol='flow-receipt-v1',cutoff=seal,seal=ready,flows=flows,options=options,picks=picks)

def review_flow_targets(db,src,at):
    """Train conditional targets on one causally selected, covered arm per eligible block."""
    import json
    from evolution26.scenario_advisory import quotes
    from evolution26.scenario_study import SPEC,M
    from evolution26.market_intelligence import clock_fit,clock_predict
    from evolution23.experience import dump
    for ver,total in db.execute("select version,count(*) from experiences where source='external_flow' and eligible=1 and end_ms<? group by version having count(*)>=60",(at,)):
        source='flow_trajectory';last=db.execute('select max(n) from impulse_reviews where source=? and version=?',(source,ver)).fetchone()[0] or 0
        if total<max(60,last+30):continue
        rows=[]
        for bound,pred,out in db.execute("select signal_ms,prediction,outcome from experiences where source='external_flow' and version=? and eligible=1 and end_ms<? order by signal_ms",(ver,at)):
            p=json.loads(pred);o=json.loads(out);arm=p['picks'].get('M2_flujo') or p['picks'].get('K2')
            if not arm:continue
            key=arm.rsplit('/',1)[0];sym,sign=key.split('/');side=int(sign)
            leg=o['virtual_arms'].get(arm,{});flow=p['external_flow']['flows'].get(sym)
            if not flow or leg.get('state')!='sampled_direct':continue
            lab=o['general_market_labels'].get('5',{}).get(key,{})
            if lab.get('state')!='market_label':continue
            # Use original immutable geometry, never infer R from a rounded return.
            row=src.execute('select json_extract(plan,?) from scenario_menus where version=? and bound=?',('$.forecasts."'+key+'".geometry.stop',ver,bound)).fetchone()
            q=leg['fill'];spec=SPEC[sym];end=leg['outcome']['end'];entry=q['entry']
            if not row or row[0] is None:continue
            t,b,a=np.array([(q['broker'],q['bid'],q['ask']),*quotes(src,sym,q['broker'],end)]).T
            unit=abs(entry-row[0])+2*spec['point']+entry*.00015
            rr=(side*((b if side>0 else a)-entry)-spec['point']-entry*.00015)/unit
            up=np.flatnonzero(rr>=.25);dn=np.flatnonzero(rr<=-.25);hi=max(0,rr.max())
            positive=rr>0;beg=np.flatnonzero(positive&~np.r_[False,positive[:-1]]);fin=np.flatnonzero(positive&~np.r_[positive[1:],False])
            ys=[lab['direction'],hi>0,bool(len(up) and (not len(dn) or t[up[0]]<t[dn[0]])),hi>=.5,hi>=1,hi>=1.5,hi,min(0,rr.min()),max((t[fin]-t[beg])/1000,default=0),leg['net_r']]
            ext=[side*flow['pressure'],side*flow['book'],flow['concentration5'],flow['oi_change'],side*flow['basis'],flow['largest_relative']]
            base=p['precision']['forecasts'][arm]['predictions']['K2'];internal=p['microstructure']['features'][key].get('q60_move')
            if internal is None or any(v is None for v in ext):continue
            rows.append(([base['dir5'],base['q25'],base['net_r']],ext,[internal],ys))
        n=len(rows)
        if n<max(60,last+30):continue
        cut=n*3//4;y=np.asarray([r[-1] for r in rows]);models={}
        for name,groups in {'K2_inputs':[0],'M2':[1],'K2_M2':[0,1],'K2_M3':[0,1,2]}.items():
            x=np.array([sum((r[i] for i in groups),[]) for r in rows]);fit=clock_fit(x[:cut],y[:cut]);pr=clock_predict(fit,x[cut:],binary=tuple(range(6)))
            models[name]=dict(model=fit,brier=np.mean((pr[:,:6]-y[cut:,:6])**2,axis=0).tolist(),mae=np.mean(abs(pr[:,6:]-y[cut:,6:]),axis=0).tolist())
        outcome=dict(authority='consultative',train=cut,test=n-cut,targets=['dir5','recover','first25','reach50','reach1','reach15','mfe','mae','longest_positive_seconds','net_r'],models=models)
        db.execute('insert or ignore into impulse_reviews values(?,?,?,?,?)',(source,ver,n,at,dump(outcome)))
