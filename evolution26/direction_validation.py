"""Read-only market inference inside the existing observer. Writes advisory records only."""
import hashlib
import json
from functools import lru_cache
from pathlib import Path
import numpy as np
import pandas as pd
from .feed import ROOT, CRYPTOS, mt, bars, dt, now, DAY
from .entry_direction import feature_frames, pressure, path_labels, HORIZONS, VERSION

OUT=ROOT/'evolution23/results/reports/reingenieria_20261210'
M=60000


def setup(c):
    c.execute("""create table if not exists directional_forecasts(
        version text,symbol text,bound integer,h integer,seal integer,inputs text,forecast text,
        available integer,result text,state text default 'pending',
        primary key(version,symbol,bound,h))""")
    c.execute('create index if not exists direction_due on directional_forecasts(state,bound)')
    c.execute("""create table if not exists directional_choices(version text,bound integer,seal integer,
        plan text,available integer,result text,primary key(version,bound))""")


@lru_cache(maxsize=1)
def load_artifacts(digest):
    import joblib
    path=OUT/'manifest.json'
    if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
        raise ValueError('direction_manifest_mismatch')
    manifest=json.loads(path.read_text())
    paths=[OUT/n for n in ('direction.joblib','rank.joblib','risk_path.joblib')]
    for path in paths:
        if hashlib.sha256(path.read_bytes()).hexdigest()!=manifest['files'][path.name]:
            raise ValueError('direction_research_hash_mismatch')
    return tuple(joblib.load(p) for p in paths)


def seal(c,version,symbol,bound,at,inputs,forecast):
    if not bound<=at<bound+3*M:return False
    rows=[(version,symbol,bound,h,at,json.dumps(inputs,allow_nan=False),json.dumps(forecast[h],allow_nan=False)) for h in HORIZONS]
    c.executemany('insert or ignore into directional_forecasts(version,symbol,bound,h,seal,inputs,forecast) values(?,?,?,?,?,?,?)',rows)
    return True


def settle(c,version,at,fetch):
    for s,b,h,config in c.execute("""select symbol,bound,h,inputs from directional_forecasts where version=? and
        state='pending' and bound+(3+h)*60000+15000<=? order by bound,h limit 48""",(version,at)).fetchall():
        inp=json.loads(config);anchor=b+3*M
        tape=fetch(s,anchor,anchor+h*M+10000)
        y=path_labels(tape,anchor,h,inp['atr'],inp['point']) if tape is not None else None
        if y is None and at<anchor+h*M+5*M:continue
        clean={k:float(v) if np.isfinite(v) else None for k,v in y.items()} if y else None
        c.execute("""update directional_forecasts set state=?,available=?,result=? where
            version=? and symbol=? and bound=? and h=? and state='pending'""",
            ('mature' if y else 'coverage_gap',at,json.dumps(clean,allow_nan=False),version,s,b,h))


def fetch(sym,a,b):
    from .direction_study import quote_tuple
    return quote_tuple(mt.copy_ticks_range(sym,dt(a),dt(b),mt.COPY_TICKS_ALL))


def choices(c,version,bound):
    from .direction_portfolio import PRIORITY
    from .market_intelligence import STRATEGIC_SPEC
    from .pricing import bracket,settlement,session_ok
    at=now()
    if session_ok(bound) and bound%(120*M)==0 and bound<=at<bound+3*M:
        rows=c.execute("select symbol,forecast from directional_forecasts where version=? and bound=? and h=30",(version,bound)).fetchall()
        if len(rows)==4 and not c.execute("select 1 from directional_choices where version=? and bound=?",(version,bound)).fetchone():
            menu=[];specs={};ref_known=True
            for sym,body in rows:
                p=json.loads(body);sp=mt.symbol_info(sym)
                if sp is None:return
                specs[sym]={k:getattr(sp,k) for k in STRATEGIC_SPEC}
                ref_known &= p['technical_reference'] in ('signal','no_signal')
                menu.extend(dict(v,symbol=sym) for v in p['candidates'])
            def best(items,key):
                return max(items,key=key,default=None)
            natural=[x for x in menu if x['arm'] in PRIORITY]
            baseline=min(natural,key=lambda u:PRIORITY[u['arm']],default=None)
            cblock=c.execute("select plan from strategic_entry_blocks where bound=? and seal<=?",(bound,at)).fetchone()
            c_arm=json.loads(cblock[0])['picks']['C'] if cblock else None
            cfg=dict(technical_complete=ref_known,selector_c_available=bool(cblock),specs=specs,budget_usd=40,
                capital_usd=8000,picks=dict(A=baseline if ref_known else None,
                B=next((u for u in sorted(menu,key=lambda u:u['symbol']) if '/pb_structure/' in u['arm']),None),
                C_dynamic=next((u for u in sorted(menu,key=lambda u:u['symbol']) if '/pb_dynamics/' in u['arm']),None),
                C_existing=next((u for u in natural if u['arm']==c_arm),None),
                D=best([u for u in menu if u['direction_leads'] and u['direction_ev']>0],lambda u:u['direction_ev']),
                E=best([u for u in menu if u['expected_net_r']>0],lambda u:u['expected_net_r'])))
            seal_ms=now()
            if seal_ms<bound+3*M:
                c.execute('insert or ignore into directional_choices(version,bound,seal,plan) values(?,?,?,?)',
                          (version,bound,seal_ms,json.dumps(cfg,allow_nan=False)))
    for b,body in c.execute('select bound,plan from directional_choices where version=? and available is null and bound+?<? order by bound limit 3',
                            (version,123*M+15000,at)).fetchall():
        cfg=json.loads(body);start=b+3*M;end=start+120*M;out={};paths={}
        for key,u in cfg['picks'].items():
            if u is None:
                unknown=(key=='A' and not cfg['technical_complete']) or (key=='C_existing' and not cfg['selector_c_available'])
                out[key]=dict(state='unknown' if unknown else 'no_entry',net_usd=None if unknown else 0.)
                continue
            s=u['symbol'];sp=cfg['specs'][s]
            if s not in paths:paths[s]=fetch(s,start,end+10000)
            t,bid,ask=paths[s];j=np.searchsorted(t,end)
            if j>=len(t) or not j or t[0]-start>10000 or t[j]-end>10000 or np.diff(t[:j+1]).max()>M:
                out[key]=dict(state='gap',net_usd=None);continue
            g=bracket(u,bid[0],ask[0],sp,1.)
            qty=0
            if g:
                limit=min(cfg['budget_usd']/g['unit'],sp['volume_max'],cfg['capital_usd']/(g['entry']*u['margin_ratio']))
                qty=sp['volume_min']+np.floor((limit-sp['volume_min'])/sp['volume_step']+1e-10)*sp['volume_step']
            if not g or qty<sp['volume_min']:
                out[key]=dict(state='geometry_or_size',net_usd=0.);continue
            leg=settlement(g,t[:j+1],bid[:j+1],ask[:j+1],end,sp,1.)
            out[key]=dict(state='virtual',arm=u['arm'],volume=qty,net_usd=qty*leg['net'],exit_ms=leg['end'],reason=leg['reason'])
        c.execute("update directional_choices set available=?,result=? where version=? and bound=? and available is null",
                  (now(),json.dumps(out,allow_nan=False),version,b))


def cycle(c,bound):
    if not (OUT/'validated_manifest.json').is_file():return
    digest=(OUT/'validated_manifest.json').read_text().strip()
    bundle,rank,paths=load_artifacts(digest)
    version=VERSION+'-'+digest[:12];at=now()
    setup(c)
    if bound%(15*M)==0 and bound<=at<bound+145000 and c.execute(
        'select count(*) from directional_forecasts where version=? and bound=?',(version,bound)).fetchone()[0]<4*len(HORIZONS):
        from .direction_models import transform
        from .direction_portfolio import ranking_inputs,triggers
        from threadpoolctl import threadpool_limits
        raw={s:bars(s,mt.TIMEFRAME_M5,dt(bound-12*DAY),dt(bound-1)) for s in CRYPTOS}
        if all(not r.empty for r in raw.values()):
            frames=feature_frames(raw)
            for s in CRYPTOS:
                if dt(bound) not in frames[s].index:continue
                if c.execute('select 1 from directional_forecasts where version=? and bound=? and symbol=?',(version,bound,s)).fetchone():continue
                row=frames[s].loc[dt(bound)].to_dict()
                m1=bars(s,mt.TIMEFRAME_M1,dt(bound-6*M),dt(bound-1))
                row['t1_v3']=m1.close.diff(3).iloc[-1]/(3*row['atr']) if len(m1)>=4 and m1.index[-1]==dt(bound-M) else np.nan
                pr=pressure(fetch(s,bound-M,bound),bound);row.update(pr)
                spec=mt.symbol_info(s)
                if not row['atr']>0 or spec is None:continue
                X=pd.DataFrame([row]).reindex(columns=bundle['columns'])
                forecasts={}
                with threadpool_limits(limits=2):
                    for h,(name,model,temp) in bundle['models'].items():
                        p=transform(model.predict_proba(X),temp)[0]
                        forecasts[h]=dict(p_down=float(p[0]),p_neutral=float(p[1]),p_up=float(p[2]),model=name)
                    aux={}
                    for name,model in bundle['aux'].items():
                        if hasattr(model,'predict_proba'):
                            aux[name]={str(k):float(v) for k,v in zip(model.classes_,model.predict_proba(X)[0])}
                        else:aux[name]=float(model.predict(X)[0])
                    forecasts[30]['trajectory']=aux
                    candidates=[json.loads(f) for f, in c.execute("select features from signals where symbol=? and ms=? and reason='natural' and seal<=?",(s,bound,now()))]
                    ref=c.execute('select prediction from market_clock where symbol=? and bound=? and h=30',(s,bound)).fetchone()
                    state=json.loads(ref[0]).get('technical_reference',{}).get('state','unknown') if ref else 'unknown'
                    hypotheses=[(r['arm'],r['strategy'],r['side'],r['minutes'],r['dist']) for r in candidates]
                    recent=raw[s].tail(4)
                    for family,side in zip(('pb_structure','pb_dynamics'),triggers(row)):
                        if side:
                            price=recent.close.iloc[-1]
                            dist=max(1.25*row['atr'],price-recent.low.min() if side>0 else recent.high.max()-price)
                            hypotheses.append((s+'/'+family+'/M5',family,side,5,dist))
                    menu=[]
                    q=mt.symbol_info_tick(s)
                    margin=mt.order_calc_margin(mt.ORDER_TYPE_BUY,s,spec.volume_min,q.ask) if q and 0<q.ask and 0<=now()-q.time_msc<15000 else None
                    for arm,group,side,mins,dist in hypotheses:
                        if not margin or margin<=0:continue
                        inputs=ranking_inputs(pd.DataFrame([dict(row,symbol=s,family=group,side=side,minutes=mins)]),rank['columns'])
                        value=float(rank['model'].predict(inputs)[0]+rank['bias'])
                        f30=forecasts[30];vec=[f30[k] for k in ('p_down','p_neutral','p_up')]
                        direct=sum(v*rank['means'][(side,k)] for k,v in zip((-1,0,1),vec))
                        path_x=inputs.reindex(columns=paths['columns'],fill_value=0)
                        risk_path={}
                        for target,(estimator,calibrator) in paths['models'].items():
                            if calibrator is None:
                                risk_path[target]=float(estimator.predict(path_x)[0])
                            else:
                                value_x=estimator.decision_function(path_x).reshape(-1,1)
                                risk_path[target]=float(calibrator.predict_proba(value_x)[0,1])
                        menu.append(dict(arm=arm,side=side,dist=dist,expected_net_r=value,direction_ev=direct,
                                         direction_leads=bool(np.argmax(vec)==side+1),margin_ratio=margin/(spec.volume_min*q.ask),
                                         risk_path_30m=risk_path))
                    forecasts[30].update(technical_reference=state,candidates=menu,phase=row['phase'])
                inp=dict(atr=float(row['atr']),point=spec.point,source='prospective_archived_quote_market_target',
                         micro_covered=bool(pr),economic_clock=bound%(120*M)==0)
                seal(c,version,s,bound,now(),inp,forecasts)
    settle(c,version,now(),fetch)
    choices(c,version,bound)

