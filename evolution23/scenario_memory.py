"""Index and review new virtual scenario episodes in the existing Experience Engine."""
import json
import numpy as np
from .experience import record,dump
from evolution26.market_intelligence import clock_fit,clock_predict

def sync(db,src,at):
    if not src.execute("select 1 from sqlite_master where name='scenario_menus'").fetchone():return
    low=db.execute("""select coalesce(min(case when state='PENDING' then signal_ms end),max(signal_ms),0)
        from experiences where source in ('scenario_selection','continuation_precision','quote_microstructure','external_flow','market_discovery')""").fetchone()[0]
    for ver,b,seal,raw,araw,result in src.execute("select * from scenario_menus where bound>=? and seal<=? order by bound",(low,at)):
        if ver.startswith(('precision:trajectory:','precision:sequence:')):continue
        p=json.loads(raw);out=json.loads(result or '{}')
        forecasts=p['forecasts'];ys={k:v.get('net_r',0.) for k,v in out.items() if v['state']!='gap'}
        diff={k:val-ys['A'] for k,val in ys.items()} if 'A' in ys else {}
        labels={h:json.loads(v) for h,v in src.execute('select h,evidence from scenario_outlooks where version=? and bound=? and available<=?',(ver,b,at))}
        complete=bool(out) and len(ys)==len(out)
        state='PENDING' if result is None or len(labels)<4 else 'MATURE' if complete else 'INCOMPLETE'
        precision=p.get('precision');policies=('A','B','F','K1','K2','K3') if precision else ('A','D','H','I','J')
        if 'microstructure' in p:policies=('A','B','D','F','K2','M1')
        if 'discovery' in p:
            policies=('A','B','C','D','E','F','joint','K2');diff={k:v-ys['K2'] for k,v in ys.items()} if 'K2' in ys else {}
        if p.get('complementary'):
            policies=tuple(f'P{i}' for i in range(9))
            diff={k:v-ys['P1'] for k,v in ys.items()} if 'P1' in ys else {}
        eligible=state=='MATURE' and b%7200000==0 and any(v.get('state')=='sampled_direct' for v in out.values()) and all(k in ys for k in policies)
        record(db,source='market_discovery' if 'discovery' in p else 'external_flow' if 'external_flow' in p else 'quote_microstructure' if 'microstructure' in p else 'continuation_precision' if precision else 'scenario_selection',key=f'{ver}:{b}',origin='prospective_virtual',symbol='CRYPTO',strategy='scenario_entry',
            signal=b,seal=seal,entry=None,end=None if state=='PENDING' else seal+3600000,state=state,accepted=False,eligible=eligible,
            reason='ancla_2h' if b%7200000==0 else 'observacion_solapable',version=ver,decision='consultative',
            features={'market':{k:v['context'] for k,v in forecasts.items()},'unpriced':p['contract_rejections']},
            pred={'picks':p['picks'],**({'discovery':p['discovery']} if 'discovery' in p else {}),**({'external_flow':p['external_flow']} if 'external_flow' in p else {}),**({'economic_audit':p['economic_audit']} if 'economic_audit' in p else {}),**({'microstructure':p['microstructure']} if 'microstructure' in p else {}),**({'precision':precision} if precision else {}),'models':{k:v['prediction'] for k,v in forecasts.items()}},cost={'quote':{k:[v['bid'],v['ask']] for k,v in forecasts.items()},'fee_assumed':.00015},
            out=dict(virtual_arms=json.loads(araw),results=out,delta_r=diff,general_market_labels=labels))
    for source,ver in db.execute("select distinct source,version from experiences where source in ('scenario_selection','continuation_precision','quote_microstructure','external_flow','market_discovery') and eligible=1"):
        policies=('A','B','F','K1','K2','K3') if source=='continuation_precision' else ('A','D','H','I','J')
        if source=='quote_microstructure':policies=('A','B','D','F','K2','M1')
        if source=='external_flow':policies=('K2','M2_flujo','M3_flujo','K2_contexto','K2_direccion','K2_recorrido')
        if source=='market_discovery':policies=('A','B','C','D','E','F','joint','K2')
        if ver.startswith('precision:complement:'):policies=tuple(f'P{i}' for i in range(9))
        sample=[]
        for features,outcome in db.execute("""select features,outcome from experiences where source=?
            and version=? and eligible=1 and end_ms<? order by signal_ms""",(source,ver,at)):
            market=list(json.loads(features)['market'].values());d=json.loads(outcome)['delta_r']
            sample.append(([len(market),np.mean([v['stage']==2 for v in market]),np.mean([v['spread_r'] for v in market]),np.mean([v['early'] for v in market])],[d[k] for k in policies]))
        n=len(sample);last=db.execute("select max(n) from impulse_reviews where source=? and version=?",(source,ver)).fetchone()[0]
        if n<60 or last and n-last<30:continue
        x,y=map(np.array,zip(*sample));cut=n*3//4;model=clock_fit(x[:cut],y[:cut]);pr=clock_predict(model,x[cut:],binary=())
        model.update(authority='consultative',train=cut,holdout=n-cut,delta_holdout_r=float(y[cut:][np.arange(n-cut),np.argmax(pr,axis=1)].sum()))
        db.execute("insert or ignore into impulse_reviews values(?,?,?,?,?)",(source,ver,n,at,dump(model)))


    from evolution26.trajectory_memory import sync as sync_trajectory
    sync_trajectory(db,src,at)
    review_external(db,src,at)
    review_external(db,src,at,anchor='K2')
    from evolution26.external_flow import review_flow_targets
    review_flow_targets(db,src,at)

def review_external(db,src,at,anchor='A'):
    """One preselected A leg per nonoverlapping block; every ablation sees the same rows."""
    source_id="micro_external_ablation" if anchor=="A" else "k2_external_ablation"
    versions=db.execute("select version,count(*) from experiences where source='quote_microstructure' and eligible=1 and end_ms<? group by version having count(*)>=60",(at,)).fetchall()
    for version,total in versions:
        last=db.execute("select max(n) from impulse_reviews where source=? and version=?",(source_id,version)).fetchone()[0] or 0
        if total<max(60,last+30):continue
        rows=[]
        for seal,signal,raw,fr,pr,ou in db.execute("select sealed_ms,signal_ms,cost,features,prediction,outcome from experiences where source='quote_microstructure' and version=? and eligible=1 and end_ms<? order by signal_ms",(version,at)):
            pred=json.loads(pr);out=json.loads(ou);leg=pred['picks'].get(anchor)
            if not leg or out['results'][anchor]['state']!='sampled_direct':continue
            key=leg.rsplit('/',1)[0];symbol,side=key.split('/');side=int(side)
            label=out['general_market_labels'].get('5',{}).get(key,{})
            if label.get('state')!='market_label':continue
            micro=pred['microstructure'];receipts=micro['external_receipts'].get(symbol,{})
            ext={}
            for source in ('depth','trades','perp','oi','funding'):
                receipt=receipts.get(source)
                if not receipt or not 0<=seal-receipt<=90000:break
                obs=src.execute('select value,event from micro_external where symbol=? and source=? and received=? and status=?',(symbol,source,receipt,'ok')).fetchone()
                if not obs or not 0<=seal-obs[1]<=(180000 if source in ('oi','funding') else 90000):break
                ext[source]=json.loads(obs[0])
            if len(ext)!=5:continue
            depth=ext['depth'];tr=ext['trades'];perp=ext['perp']
            mid=np.mean(json.loads(raw)['quote'][key]);spot=(depth['ask']+depth['bid'])/2
            bid=depth['bid_size10'];ask=depth['ask_size10'];buy=tr['aggressive_buy'];sell=tr['aggressive_sell']
            external=[side*(spot/mid-1)*10000,side*(bid-ask)/max(bid+ask,1e-12),side*(buy-sell)/max(buy+sell,1e-12),
                      side*((float(perp['bidPx'])+float(perp['askPx']))/(2*spot)-1)*10000,float(ext['funding']['fundingRate']),np.log1p(float(ext['oi']['oiUsd']))]
            ctx=json.loads(fr)['market'][key];base=[ctx.get(k) for k in ('v','acc','eff','room','spread_r')]
            if anchor=='K2':
                k2=pred.get('precision',{}).get('forecasts',{}).get(key,{}).get('predictions',{}).get('K2',{})
                if not all(k in k2 for k in ('dir5','q25','net_r')):continue
                base.extend([k2['q25'],k2['dir5'],k2['net_r']])
            tick=[micro['features'][key].get('q60_'+k) for k in ('move','rv','rate','persist')]
            if any(x is None for x in base+tick) or not np.isfinite(base+tick+external).all():continue
            rows.append((signal,base,tick,external,[label['direction'],out['results'][anchor]['net_r']]))
        n=len(rows)
        if n<max(60,last+30):continue
        cut=n*3//4;models={}
        for name,groups in {'base':[1],'M1':[1,2],'M2':[1,3],'M3':[1,2,3]}.items():
            x=np.array([sum((r[i] for i in groups),[]) for r in rows]);y=np.array([r[4] for r in rows]);fit=clock_fit(x[:cut],y[:cut])
            predicted=clock_predict(fit,x[cut:],binary=(0,))
            models[name]=dict(fit=fit,brier=float(np.mean((predicted[:,0]-y[cut:,0])**2)),net_r_mae=float(np.mean(abs(predicted[:,1]-y[cut:,1]))))
        if anchor=='K2':
            truth=np.array([r[4] for r in rows[cut:]]);original=np.array([r[1][-2:] for r in rows[cut:]])
            models['K2_frozen']=dict(brier=float(np.mean((original[:,0]-truth[:,0])**2)),net_r_mae=float(np.mean(abs(original[:,1]-truth[:,1]))))
        review=dict(authority='consultative',train=cut,holdout=n-cut,anchor=anchor,first=rows[0][0],last=rows[-1][0],models=models)
        db.execute("insert or ignore into impulse_reviews values(?,?,?,?,?)",(source_id,version,n,at,dump(review)))






