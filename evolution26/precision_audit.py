"""Evidence for the 606 birth episodes, closed eligible demo trades and the quote outage."""
import json
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits
from .continuation_precision import OUT,PREV,ROOT,DAY,M,SPEC,CRYPTOS,epoch,structure,feature_frames,features,tape_day,pipeline
from .feed import connected,now,mt,dt,bars
from .scenario_cases import local
from evolution22.status import readonly
from evolution.market_status import session_calendar

def price_flags(side,mid,liq,pre,cost,risk):
    if not len(mid):return {}
    favorable=side*(mid-mid[0])/risk
    return dict(no_room=bool(favorable.max()<.25),initial_wrong=bool(favorable[min(len(mid)-1,1)]<0),cost_consumed=bool(favorable.max()>0 and liq.max()<=0),
                poor_price=bool(favorable[-1]>0 and liq[-1]<0),bounce_setup=bool(pre.get('counter',False)),
                failed_break_path=bool(pre.get('breakout',0)>0 and favorable[-1]<-.25))

def audit_birth():
    z=pd.read_csv(PREV/'birth606.csv');cols=['compression','breakout','acc','eff','persistence','rejection','room','correlation','relative','spread_r','cost_reserve_r','age_continuation']
    u=z[z.group.isin(['new_win','new_loss'])].copy();u['y']=u.group.eq('new_win').astype(int)
    stats=[];abl=[];rng=np.random.default_rng(2710)
    for col in cols:
        for fold,g in u.groupby('fold'):
            g=g.dropna(subset=[col]);days=g.bound//DAY;keys=days.unique()
            boot=[]
            for _ in range(150):
                pick=rng.choice(keys,len(keys));idx=np.concatenate([np.flatnonzero(days==k) for k in pick]);sample=g.iloc[idx]
                if sample.y.nunique()>1:boot.append(roc_auc_score(sample.y,sample[col]))
            r=dict(feature=col,fold=fold,n=len(g),auc_high_value=roc_auc_score(g.y,g[col]),lo=np.quantile(boot,.025),hi=np.quantile(boot,.975))
            for y,n in [(0,'loss'),(1,'win')]:
                for q in (.25,.5,.75):r[n+str(q)]=g.loc[g.y==y,col].quantile(q)
            stats.append(r)
    tr=u[u.fold==0];te=u[u.fold==1]
    for drop in [None]+cols:
        X=[k for k in cols if k!=drop];mod=pipeline(LogisticRegression(C=.1)).fit(tr[X],tr.y)
        p=mod.predict_proba(te[X])[:,1];passed=p>=tr.y.mean()
        abl.append(dict(omitted=drop or 'none',auc=roc_auc_score(te.y,p),episodes=int(passed.sum()),selected_net_r=te.loc[passed,'early'].sum(),net_all_r=te.early.sum()))
    pd.DataFrame(stats).to_csv(OUT/'birth_feature_distributions.csv',index=False);pd.DataFrame(abl).to_csv(OUT/'birth_ablations.csv',index=False)
    raw={s:pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl') for s in CRYPTOS}
    fr=feature_frames(raw);fm=features(raw);tags=[]
    for s,g in z.groupby('symbol'):
        for r in g.itertuples():
            t,b,a=tape_day(s,r.bound//DAY*DAY);i,j=np.searchsorted(t,[r.bound+15000,r.bound+30*M+15000])
            if i>=j or j>=len(t):continue
            ix=pd.to_datetime(r.bound,unit='ms',utc=True);bar=fr[s].loc[ix];side=r.side
            risk=(a[i]-b[i])/r.spread_r if r.spread_r>0 else np.nan
            mid=(a[i:j+1]+b[i:j+1])/2;px=(a[i] if side==1 else b[i])+side*SPEC[s]['point']
            liq=side*((b[i:j+1] if side==1 else a[i:j+1])-px)-SPEC[s]['point']-px*.00015
            flags=price_flags(side,mid,liq,dict(counter=side*bar.v12<0 and side*bar.v3>0,breakout=r.breakout),r.cost_reserve_r,risk)
            flags['no_room']=bool(r.never_quarter)
            k=np.searchsorted(t,t[i]+M);flags['initial_wrong']=bool(side*((a[k]+b[k])/2-mid[0])<0)
            flags.update(premature_proxy=bool(r.early<0<r.original),late_setup=bool(abs(fm[s].loc[ix].distance)>2),
                         early_net_r=r.early,group=r.group,fold=r.fold,symbol=s,bound=r.bound)
            tags.append(flags)
    pd.DataFrame(tags).to_csv(OUT/'birth_diagnostics.csv',index=False)

def audit_account():
    evidence={};diagnoses=[]
    with readonly(ROOT/'evolution23/results/experience.sqlite3') as c:
        records=c.execute("select id,symbol,entry_ms,end_ms,features,outcome from experiences where eligible=1 and origin='mt5_demo_fill' order by entry_ms").fetchall()
    with connected():
        at=now();term=mt.terminal_info();evidence.update(connected=term.connected,server=mt.account_info().server,asof=local(at),quotes={})
        cal=session_calendar();center=int(pd.Timestamp('2026-12-10T22:10:00Z').timestamp()*1000)
        with readonly(ROOT/'evolution26/results/shadow.sqlite3') as c:
            for s in CRYPTOS:
                q=mt.symbol_info_tick(s);sp=mt.symbol_info(s);t=mt.copy_ticks_range(s,dt(center-7*M),dt(min(center+10*M,at)),mt.COPY_TICKS_ALL)
                times=np.unique(t['time_msc']);prior=times[times<center];after=times[times>center];lo=int(prior[-1]) if len(prior) else None;hi=int(after[0]) if len(after) else None
                direct=c.execute('select max(broker) from alpha_direct where symbol=? and broker<?',(s,center)).fetchone()[0];resume=c.execute('select min(broker) from alpha_direct where symbol=? and broker>?',(s,center)).fetchone()[0]
                evidence['quotes'][s]=dict(bid=q.bid,ask=q.ask,age_ms=now()-q.time_msc,tick=local(q.time_msc),visible=sp.visible,trade_mode=sp.trade_mode,archived_previous=local(lo) if lo else None,archived_next=local(hi) if hi else None,
                    sampled_previous=local(direct) if direct else None,sampled_next=local(resume) if resume else None,contract_calendar=cal.get('symbols',{}).get(s))
        for r in records:
            key,s,entry,end,f,o=r;f,o=json.loads(f),json.loads(o);side=f.get('side');rep=o.get('broker_report',{});px=rep.get('diagnostics',{}).get('executed_price')
            result=dict(id=key,symbol=s,entry=entry,end=end,net=o.get('net'),risk=o.get('risk'),direction=side,mfe_usd=o.get('mfe_usd'),mae_usd=o.get('mae_usd'))
            diagnoses.append(result)
            if not(entry and end and px and side in (-1,1) and s in SPEC):continue
            start=bars(s,mt.TIMEFRAME_M5,dt(entry-2*DAY),dt(entry-1))
            t=mt.copy_ticks_range(s,dt(entry-10000),dt(min(end,entry+30*M)),mt.COPY_TICKS_ALL)
            if t is None or not len(t) or len(start)<48:continue
            before=t[t['time_msc']<=entry];path=t[t['time_msc']>entry]
            if not len(before) or not len(path):continue
            from .router import resample
            b=structure(resample(start,5));b=b[b.index<=dt(entry)]
            if b.empty:continue
            bar=b.iloc[-1];mid0=(before[-1]['bid']+before[-1]['ask'])/2;mid=(path['bid']+path['ask'])/2;mark=path['bid'] if side==1 else path['ask']
            packet=rep.get('packet',{});sl=packet.get('stop_loss');risk=abs(px-sl) if sl else np.nan
            result.update(archive_gap_s=np.diff(np.r_[entry,path['time_msc']]).max()/1000,bounce_setup=side*bar.v12<0<side*bar.v3,failed_break_setup=side*bar.failed>0,
                late_setup=side*bar.v12*12>2,mid_positive_net_negative=side*(mid[-1]-mid0)>0 and (o.get('net') or 0)<0 and end<=entry+30*M)
            ix=np.searchsorted(path['time_msc'],entry+M)
            if ix<len(mid) and path['time_msc'][ix]-entry-M<10000:result['wrong_at_1m']=side*(mid[ix]-mid0)<0
            if np.isfinite(risk) and risk>0:result['no_quarter_observed']=max(side*(mid-mid0))/risk<.25
    pd.DataFrame(diagnoses).to_csv(OUT/'eligible_demo.csv',index=False);(OUT/'quote_check.json').write_text(json.dumps(evidence,indent=2))
if __name__=='__main__':
    with threadpool_limits(limits=1):audit_account();audit_birth()
