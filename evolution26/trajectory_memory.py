"""One prospectively sealed comparison per market episode. Only nonoverlapping mature blocks enter review."""
import json
import numpy as np
import pandas as pd
from types import SimpleNamespace
from .scenario_advisory import quotes
from .trajectory_study import labels as score_path
from .alpha_fit import book
from .scenario_study import M,SPEC
from evolution23.experience import record,dump

def sync(db,src,at):
    if not src.execute("select 1 from sqlite_master where name='complement_paths'").fetchone():return
    db.execute('create table if not exists trajectory_targets(version text,bound integer,arm text,body text,primary key(version,bound,arm))')
    for (ver,) in src.execute("select distinct version from scenario_menus where version like 'precision:trajectory:%' or version like 'precision:sequence:%'"):
        sequence=ver.startswith('precision:sequence:')
        source='sequence_bracket' if sequence else 'trajectory_bracket'
        last_end=0;samples=[];paths={};blocked={}
        for b,seal,raw,araw,res in src.execute('select bound,seal,plan,arms,result from scenario_menus where version=? order by bound',(ver,)):
            plan=json.loads(raw);arms=json.loads(araw);results={};ends=[]
            labels={arm:(st,cur,json.loads(out)) for arm,st,cur,out in src.execute('select arm,state,cursor,outcome from complement_paths where version=? and bound=?',(ver,b))}
            for arm,(st,cur,_) in labels.items():
                fill=arms[arm].get('fill')
                if not fill or st=='open' or at<fill['broker']+61*M:continue
                if db.execute('select 1 from trajectory_targets where version=? and bound=? and arm=?',(ver,b,arm)).fetchone():continue
                symbol,side,_=arm.split('/');side=int(side);start=fill['broker']
                tape=[(start,fill['bid'],fill['ask']),*quotes(src,symbol,start,max(start+61*M,cur+16000))]
                t,bid,ask=np.array(tape).T
                body=score_path(SimpleNamespace(side=side,symbol=symbol),None,t,bid,ask,0,plan['forecasts'][arm.rsplit('/',1)[0]]['geometry'],SPEC[symbol],1,(0,0),15000)
                body['provenance']='direct_sampled'
                db.execute('insert into trajectory_targets values(?,?,?,?)',(ver,b,arm,dump(body)))
            for policy,arm in plan['picks'].items():
                path=paths.setdefault(policy,[])
                if not arm:results[policy]=dict(state='wait',r=0.);continue
                s,side,_=arm.split('/');fill=arms[arm].get('fill')
                st,end,out=labels.get(arm,('unfilled' if arms[arm].get('state')=='unfilled' else 'gap' if arms[arm].get('state')=='gap' and not fill else 'open',None,{}))
                results[policy]=dict(state=st)
                if st=='unfilled':results[policy]['r']=0.;continue
                if st not in ('TP','SL') or out.get('financing')!='intraday':
                    blocked.setdefault(policy,b);continue
                px=fill['entry'];sp=SPEC[s];stop=plan['forecasts'][arm.rsplit('/',1)[0]]['geometry']['stop']
                unit=(abs(px-stop)+2*sp['point']+px*(.00015 if s=='BTCUSD' else 0))*sp['trade_contract_size']
                net=out['net_per_lot_before_carry'];results[policy].update(r=net/unit,end=end);ends.append(end)
                path.append(dict(bound=b,entry_ms=fill['broker'],entry=px,unit=unit,symbol=s,net=net,end=end))
            mature=all('r' in r for r in results.values());inc=any(r['state']=='gap' or r['state'] in ('TP','SL') and 'r' not in r for r in results.values())
            eligible=mature and bool(ends) and b%7200000==0 and seal>last_end
            if eligible:last_end=max(ends);samples.append([seal,last_end,{k:v['r'] for k,v in results.items()}])
            record(db,source=source,key=f'{ver}:{b}',origin='prospective_virtual',symbol='CRYPTO',strategy='sequence' if sequence else 'trajectory',signal=b,seal=seal,entry=None,end=max(ends) if mature and ends else None,state='MATURE' if mature else 'INCOMPLETE' if inc else 'PENDING',accepted=False,eligible=eligible,reason='bloque_independiente' if eligible else 'cobertura_o_dependencia',version=ver,decision='consultative',features={k:f['context'] for k,f in plan['forecasts'].items()} if not sequence else plan['sequence_context'],pred=dict(forecasts=plan['sequence_predictions'] if sequence else plan['trajectory'],picks=plan['picks']),cost=dict(source='direct_bid_ask',fee_btc=.00015,fee_other_assumed=0),out=dict(bracket=results,all_paths=labels))
        # Publish verified portfolio prefix separately from censored episodes.
        db.execute('create table if not exists trajectory_portfolios(version text,policy text,body text,primary key(version,policy))')
        for name,path in paths.items():
            prefix=[r for r in path if r['bound']<blocked.get(name,float('inf'))];v=book(pd.DataFrame(prefix))
            db.execute('insert or replace into trajectory_portfolios values(?,?,?)',(ver,name,dump(dict(net=float(v.sum()),fills=len(v),blocked=blocked.get(name)))))
        n=len(samples);old=db.execute('select max(n) from impulse_reviews where source=? and version=?',(source,ver)).fetchone()[0] or 0
        if n<max(60,old+30):continue
        keys=['S0','S1','S2','S0_wait','S1_wait','S2_wait'] if sequence else ['T1','T2','T3'];a=np.array([[s[2][k]-s[2]['P0' if sequence else 'P1'] for k in keys] for s in samples]);cut=n*3//4
        best=int(np.argmax(a[:cut].mean(axis=0)))
        db.execute('insert or ignore into impulse_reviews values(?,?,?,?,?)',(source,ver,n,at,dump(dict(train=cut,holdout=n-cut,choice=keys[best],incremental_holdout_r=float(a[cut:,best].mean()),authority='consultative'))))
