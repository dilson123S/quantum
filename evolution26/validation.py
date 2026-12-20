"""Frozen chronological selection, independent shared-capital books and paired block resampling."""
from collections import Counter,defaultdict
from functools import lru_cache
import hashlib,math
from .labels import frames,tape,ticks
from .feed import *
from evolution25.sizing import lot_down,guardian
from strategy_lab.portfolio import GROUPS

MS=int(START.timestamp()*1000);STOP=int(END.timestamp()*1000)
SPEC=json.loads((OUT/"valuation.json").read_text())
GRID=300000
@lru_cache(24)
def quotes5(s):
    out={}
    for day in range(MS,STOP,DAY):
        t=tape(s,day)
        if t is None or not len(t[0]):continue
        grid=np.arange(day+GRID,day+DAY+1,GRID)
        ix=t[0].searchsorted(grid,side='right')-1
        mask=(ix>=0)&(grid-t[0][ix]<180000)
        out.update(zip(grid[mask],zip(t[1][ix[mask]],t[2][ix[mask]])))
    return out
def corrmap():
    closes=pd.concat({s:frames(s).close.resample('1h').last() for s in SPEC},axis=1)
    ret=closes.pct_change(fill_method=None)
    return {d:ret.loc[(ret.index<pd.Timestamp(d,unit='ms',tz='UTC'))&(ret.index>=pd.Timestamp(d-7*DAY,unit='ms',tz='UTC'))].corr(min_periods=48) for d in range(MS,STOP,DAY)}
def rank(hist):
    result=[]
    for arm,g in hist.groupby('arm'):
        day_mean=g.groupby(g.ms//DAY).r.mean()
        ctrl=g['protected_control_r'];delta=(g.r-ctrl).dropna();paired=g.control_r.notna().mean()
        lower=day_mean.mean()-1.96*day_mean.std()/math.sqrt(len(day_mean)) if len(day_mean)>1 else -100.
        valid=len(g)>=30 and len(day_mean)>=8 and paired>=.8 and lower>0 and delta.mean()>0 and (g.r-g.control_r).mean()>0
        result.append(dict(arm=arm,symbol=g.symbol.iloc[0],market=g.market.iloc[0],n=len(g),active_days=len(day_mean),lower=float(lower),
            average_r=g.r.mean(),matched_r=delta.mean(),duration_matched_r=(g.r-g.control_r).mean(),qualified=bool(valid)))
    d=pd.DataFrame(result).sort_values(['lower','arm'],ascending=[False,True])
    pick=d[d.qualified].drop_duplicates('symbol').groupby('market').head(2)
    return set(pick.arm),d
def sim(rows,capital,rate,cap,lo,hi,correlations,details=False):
    held={};balance=peak=real_peak=capital;opening=capital
    largest_dd=closed_dd=peak_used=0.;day=None;day_halt=hard=False;streak=max_streak=0;cl=[];rejections=Counter();n_today=0
    rows=rows.assign(traditional_first=rows.market.ne('traditional'))
    paths=list(rows.sort_values(['fill','traditional_first','arm'],kind='stable').itertuples())
    schedule={}
    for r in paths:schedule.setdefault(r.fill,[]).append(r)
    times=sorted(set(schedule)|{r.end for r in paths}|set(range(lo,hi+1,GRID)))
    for at in times:
        if at//DAY!=day:
            day=at//DAY;opening=balance+sum(p[2] for p in held.values());n_today=0;day_halt=False
        for sym,(r,lot,mark,risk,margin) in list(held.items()):
            if r.end<=at:
                pnl=lot*r.net;balance+=pnl;cl.append((r.end,pnl,lot*r.cost,pnl/risk,r.arm,sym,r.fill,lot))
                streak=streak+1 if pnl<0 else 0;max_streak=max(streak,max_streak)
                del held[sym];real_peak=max(real_peak,balance);closed_dd=max(closed_dd,1-balance/real_peak)
            elif at%GRID==0:
                q=quotes5(sym).get(at)
                if q:
                    mid=(q[1]+q[0])*.5;px=mid-r.side*(q[1]-q[0])*.5*r.stress;s=SPEC[sym]
                    scale=s['trade_contract_size']/(px if s['currency_profit']=='JPY' else 1.)
                    fee=r.entry*s['trade_contract_size']*FEE_RATE*r.stress if r.market!='traditional' else 0.
                    pnl=((px-r.entry)*r.side*scale-fee)*lot
                    held[sym]=(r,lot,pnl,risk,margin)
        eq=balance+sum(p[2] for p in held.values());peak=max(eq,peak);largest_dd=max(largest_dd,1-eq/peak)
        hard=hard or eq<=.94*peak;day_halt=day_halt or eq<=.985*opening
        for r in schedule.get(at,[]):
            if r.symbol in held or n_today>=cap:
                rejections['occupied' if r.symbol in held else 'daily_cap']+=1;continue
            market=r.market;group=GROUPS.get(r.symbol,market);s=SPEC[r.symbol]
            used=sum(p[3]+max(0,p[2]) for p in held.values())
            corr=correlations.get(day*DAY)
            exposure=sum(p[3]+max(0,p[2]) for sym,p in held.items() if GROUPS.get(sym,p[0].market)==group or
                (corr is not None and pd.notna(corr.at[sym,r.symbol]) and abs(corr.at[sym,r.symbol])>=.7))
            own=(.0025 if r.arm=="B1-NE/60" else .001) if market=='traditional' else rate
            try:
                amount=guardian(eq,opening,peak,used,exposure,streak,own,.0075,hard or day_halt)
                vol=lot_down(amount,r.unit,s["volume_min"],s["volume_max"],s["volume_step"])
                px=s["ask"] if r.side==1 else s["bid"]
                margin=s['buy_margin_unit' if r.side==1 else 'sell_margin_unit']*vol
                if s["trade_calc_mode"]!=0 and px>0:margin*=r.entry/px
                if margin+sum(p[4] for p in held.values())>eq:raise ValueError('margin')
            except ValueError as exc:rejections[str(exc)]+=1;continue
            held[r.symbol]=(r,vol,0.,vol*r.unit,margin);n_today+=1;peak_used=max(peak_used,(used+vol*r.unit)/eq)
    if held:raise ValueError('unsettled sample')
    days=(hi-lo)/DAY
    c=pd.DataFrame(cl,columns=['end','net','cost','r','arm','symbol','fill','lot'])
    v=c.net.astype(float);wins=v[v>0];loss=v[v<0];dates=c['fill'].astype('int64')//DAY
    actual=(c.end.astype('int64')//DAY-lo//DAY).to_numpy(dtype=int)
    daily=np.bincount(actual,weights=v.to_numpy(float),minlength=int(days))[:int(days)]
    return dict(trades=len(c),wins=len(wins),losses=len(loss),net=float(v.sum()),cost=float(c.cost.sum()),return_pct=float(v.sum()/capital*100),
        pf=float(wins.sum()/-loss.sum()) if len(loss) else None,expectancy_r=float(c.r.mean()) if len(c) else None,
        win_pct=100*len(wins)/len(c) if len(c) else None,mean_win=float(wins.mean()) if len(wins) else None,mean_loss=float(loss.mean()) if len(loss) else None,
        float_dd_pct=largest_dd*100,closed_dd_pct=closed_dd*100,max_exposure_pct=peak_used*100,loss_streak=max_streak,
        trades_day=len(c)/days,wins_day=len(wins)/days,zero_days=int(days)-dates.nunique(),rejected=dict(rejections)),daily,c
def sample(arr,capital,base):
    rng=np.random.default_rng(2606);n=len(arr);block=3
    idx=(rng.integers(n,size=(10000,math.ceil(n/block),1))+np.arange(block))%n
    idx=idx.reshape(10000,-1)[:,:n];paths=capital+np.column_stack((np.zeros(10000),arr[idx].cumsum(axis=1)))
    peaks=np.maximum.accumulate(paths,axis=1)
    net=paths[:,-1]-capital;delta=(arr-base)[idx].sum(axis=1)
    return dict(mc_net_p05=np.quantile(net,.05),mc_net_p95=np.quantile(net,.95),mc_loss_prob=np.mean(net<0),
        mc_delta_p05=np.quantile(delta,.05),mc_dd_p95=np.quantile((1-paths/peaks).max(axis=1)*100,.95))
def fold_close(rows,hi):
    """Preannounced flat time. Keep trades surviving the fold and settle on an executable quote."""
    from evolution.memory import replay
    tflat=hi-300000
    rows=rows[rows['fill']<tflat].copy()
    count=0
    for idx,r in rows[rows.end>=tflat].iterrows():
        data=ticks(r.symbol,tflat,hi-1)
        if data is None:raise ValueError(("missing fold liquidation",r.symbol,hi))
        t,b,a=data;spec=SPEC[r.symbol];mid=(a[0]+b[0])/2
        px=mid-r.side*((a[0]-b[0])*.5+spec["point"])*r.stress
        gross_entry=ticks(r.symbol,r['fill'],r['fill'])
        if gross_entry is None:raise ValueError("missing entry")
        mid0=(gross_entry[1][0]+gross_entry[2][0])*.5
        scale=replay.engine.scale(spec,px);size=spec["trade_contract_size"]
        if r.market=="traditional":
            gold=frames("XAUUSD").close.asof(pd.Timestamp(r.ms-300000,unit="ms",tz="UTC"))
            fee=7*r.entry*replay.engine.scale(spec,r.entry)/(100*gold)*r.stress
            swap=replay.engine.funding(dict(fill_ms=int(r['fill']),entry_price=r.entry,side=r.side,volume=1.),spec,int(t[0]),px)
        else:fee=r.entry*size*FEE_RATE*r.stress;swap=0
        net=(px-r.entry)*r.side*scale-fee+swap
        rows.loc[idx,['end','net','cost','r','reason']]=[int(t[0]),net,(mid-mid0)*r.side*scale-net,net/r.unit,'FOLD_TIME']
        count+=1
    return rows,count

def main():
    files=[OUT/(s+"_labels.pkl") for s in CRYPTOS+SYNTH+TRAD]
    d=pd.concat((pd.read_pickle(p) for p in files),ignore_index=True)
    corr=corrmap();ranks=[];walk=[];bookrows=[];freq=[];ledgers=[];individual=[];segments=[]
    for i,(beg,end) in enumerate([(21,28),(28,42),(42,56)]):
        lo,hi=MS+DAY*beg,MS+DAY*end
        train=d[(d.market!='traditional')&(d.end<lo)&(d.ms<lo-6*3600000)&(d.stress==1.5)]
        picked,ranked=rank(train);ranks.append(ranked.assign(fold=i,selected=ranked.arm.isin(picked)))
        sel=d[(d.ms>=lo)&(d.ms<hi)&(d.arm.isin(picked)|(d.market=='traditional'))]
        # Positions crossing interim fold end are reported separately; final labels include preplanned end liquidation.
        sel,crossing=fold_close(sel,hi)
        walk.append(dict(fold=i,from_utc=dt(lo).isoformat(),until_utc=dt(hi).isoformat(),training_last_label=int(train.end.max()),
            selected=sorted(picked),positions_liquidated_at_predeclared_fold_end=crossing))
        for k in (1.,1.5,2.):
            g=sel[sel.stress==k]
            for cap in (7980.61,10000.,20000.):
                for rate in (.0005,.001):
                    for name,markets in [('B',['traditional']),('Crypto',['crypto']),('Synthetic',['synthetic']),('B+Crypto',['traditional','crypto']),('B+Synthetic',['traditional','synthetic']),('Multi',['traditional','crypto','synthetic'])]:
                        stat,day,cl=sim(g[g.market.isin(markets)],cap,rate,999,lo,hi,corr)
                        if name=='B':base=day;ref=cl
                        key=dict(fold=i,stress=k,capital=cap,rate=rate,book=name)
                        combos=set(zip(cl.arm,cl['fill']));base_ids=set(zip(ref.arm,ref['fill']))
                        record=dict(**key,**stat,delta_vs_B=stat['net']-base.sum(),displaced_B=len(base_ids-combos) if 'traditional' in markets else None)
                        if i==2:record.update(sample(day,cap,base))
                        bookrows.append(record)
                        if len(cl):ledgers.append(cl.assign(**key))
                        if name=='Multi' and i==2 and k==1:
                            for lim in (2,3,5,7,10,15,20):
                                st,_,_=sim(g,cap,rate,lim,lo,hi,corr);freq.append(dict(**key,limit=lim,**st))
        if i==2:
            for (arm,k),g in d[(d.market!='traditional')&(d.ms>=lo)&(d.end<hi)].groupby(['arm','stress']):
                stat,day,cl=sim(g,7980.61,.0005,999,lo,hi,corr)
                individual.append(dict(arm=arm,stress=k,chosen=arm in picked,**stat,
                    matched_control_r=float(g.protected_control_r.mean()),strategy_unit_r=float(g.r.mean())))
                for (weekend,regime),sg in g.groupby(['weekend','regime']):
                    segments.append(dict(arm=arm,stress=k,weekend=weekend,regime=regime,signals=len(sg),mean_unit_r=sg.r.mean(),
                        mean_control_r=sg.protected_control_r.mean(),mean_duration_min=((sg.end-sg['fill'])/60000).mean(),
                        false_break_loss_rate=(sg.reason=='SL').mean(),favorable_unit_r=(sg.favorable/sg.unit).mean(),adverse_unit_r=(sg.adverse/sg.unit).mean()))
        print('fold',i,sorted(picked),flush=True)
    publish('walk.json',walk)
    for name,x in [('rank',pd.concat(ranks)),('portfolio',pd.DataFrame(bookrows)),('frequency',pd.DataFrame(freq)),
                   ('individual',pd.DataFrame(individual)),('segments',pd.DataFrame(segments)),('trades',pd.concat(ledgers))]:
        x.to_csv(OUT/(name+'.csv'),index=False)
def clock_scores(records):
    """Equal clock-block portfolio. Each currency/instrument remains a separate observation."""
    from sklearn.metrics import roc_auc_score
    from .market_intelligence import MARKET_BINARY
    y=np.array([r["y"] for r in records]);v=np.array([r["forecast"] for r in records])
    a=np.array([r["side"] for r in records]);b=np.array([r["baseline_side"] for r in records])
    def net(side):return np.where(side==1,y[:,10],np.where(side==-1,y[:,11],0.))
    actual,base=net(a),net(b)
    dif=actual-base
    def blocks(values):
        t=[r["bound"] for r in records]
        return pd.Series(values,index=t).groupby(level=0).mean()
    curve=blocks(actual).cumsum();loss=blocks(actual).clip(upper=0).sum()
    return dict(rows=len(records),blocks=len(curve),auc=float(roc_auc_score(y[:,0],v[:,0])) if len(set(y[:,0]))>1 else None,
        accuracy=float(np.mean((v[:,0]>=.5)==y[:,0])),brier=float(np.mean((v[:,0]-y[:,0])**2)),
        calibration_bias=float(np.mean(v[:,0]-y[:,0])),mae=np.mean(abs(y-v),axis=0).tolist(),
        brier_by_target={str(k):float(np.mean((v[:,k]-y[:,k])**2)) for k in MARKET_BINARY},
        trades=int(np.count_nonzero(a)),net_atr=float(blocks(actual).sum()),base_atr=float(blocks(base).sum()),
        incremental_atr=float(blocks(dif).sum()),net_per_block=float(curve.iloc[-1]/len(curve)),
        profit_factor=float(-blocks(actual).clip(lower=0).sum()/loss) if loss<0 else None,
        drawdown_atr=float((curve.cummax().clip(lower=0)-curve).max()),
        new_gains_atr=float(blocks(np.where((base==0)&(actual>0),actual,0)).sum()),
        converted=int(np.sum((actual>0)&(base<0))),amplified_atr=float(blocks(np.where(base>0,np.maximum(dif,0),0)).sum()),
        sacrificed_atr=float(blocks(np.maximum(0,np.maximum(base,0)-np.maximum(actual,0))).sum()))

def clock_experiment():
    from .market_intelligence import clock_features,clock_labels,clock_fit,clock_predict,clock_side,MARKET_HORIZONS,MARKET_OUTPUTS,MARKET_CLOCK_VERSION
    from .labels import ticks,STORE
    from .monitoring import historical_vote
    from .router import events
    from .feed import publish
    import hashlib,json
    # Fixed dates, UTC grid and penalties. The last seven days are read only after model selection.
    stop=STOP;start=stop-35*DAY;val=stop-14*DAY;test=stop-7*DAY;embargo=2*3600000
    raw={s:frames(s) for s in CRYPTOS+TRAD}
    models={};advisory_models={};summary={};quality={};oos=[];receiver={};comparison=[]
    for sym,df in raw.items():
        frame,width=clock_features(df,sym,raw)
        spec=SPEC[sym];by={h:[] for h in MARKET_HORIZONS}
        source=hashlib.sha256((STORE/(sym+"_M5.pkl")).read_bytes()).hexdigest()
        selected=frame.loc[(frame.index>=dt(start))&(frame.index<dt(stop))&
                           (frame.index.minute==0)&(frame.index.hour%2==0)]
        hashes={}
        for stamp,r in selected.iterrows():
            t=int(stamp.timestamp()*1000);day=t//DAY*DAY
            if day not in hashes:
                path=STORE/f"{sym}_{day}.npz"
                hashes[day]=hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
            path_ticks=ticks(sym,t+180000,t+63*60000+15000)
            for h in MARKET_HORIZONS:
                end=t+(3+h)*60000
                if end//3600000!=t//3600000 and dt(end).hour in (0,21,22,23):continue
                y=clock_labels(path_ticks,t,h,r.atr,spec["point"],np.sign(r.drift))
                if y is not None:by[h].append((t,r.iloc[:-1].to_numpy(),y))
        quality[sym]=dict(bars=len(df),duplicated=int(df.index.duplicated().sum()),features_at_2h=len(selected),
            planned_slots=(stop-start)//7200000,valid={h:len(rows) for h,rows in by.items()},bars_hash=source,tick_hashes=hashes)
        # Frozen original only has a defined forecast at a technical signal.
        originals={}
        if sym in CRYPTOS:
            ev=events(df.loc[dt(test-3*DAY):dt(stop)],sym,raw["BTCUSD"])
            for f in ev.sort_values("arm").to_dict("records"):
                t=f["ms"]
                if t<test or t%7200000 or t in originals:continue
                vote=historical_vote(f["arm"],f,t)
                if vote.get("expected_r") is not None:originals[t]=(f["side"],vote["expected_r"],f["arm"])
        for h,rows in by.items():
            if not rows:continue
            ts,x,y=map(np.asarray,zip(*rows));key=sym+"/"+str(h);receiver[key]={}
            def fold(lo,hi,limit):
                tr=ts+(h+3)*60000+15000<lo-embargo
                te=(ts>=lo)&(ts+(h+3)*60000+15000<hi)
                if tr.sum()<60 or te.sum()<10:return None,[]
                model=clock_fit(x[tr,:limit],y[tr]);v=clock_predict(model,x[te])
                records=[]
                for i,est in zip(np.flatnonzero(te),v):
                    side,reason=clock_side(x[i],est)
                    records.append(dict(symbol=sym,h=h,bound=int(ts[i]),y=y[i].tolist(),forecast=est.tolist(),side=int(side),
                        thesis=reason,baseline_side=int(np.sign(x[i,0])),mean=model["constant"],training_rows=int(tr.sum())))
                return model,records
            _,own=fold(val,test,width)
            if not own:continue
            external=x.shape[1]>width;use_extra=False
            if external:
                _,shared=fold(val,test,x.shape[1])
                a,b=clock_scores(own),clock_scores(shared)
                use_extra=b["brier"]<a["brier"] and b["net_atr"]>a["net_atr"]
                receiver[key]=dict(validation_blocks=len(own),brier_own=a["brier"],brier_plus_leaders=b["brier"],
                    net_own=a["net_atr"],net_plus_leaders=b["net_atr"],selected=bool(use_extra))
            model,held=fold(test,stop,x.shape[1] if use_extra else width)
            if not held:continue
            models[key]=model
            own_model,own_test=fold(test,stop,width)
            advisory_models[key]=own_model
            if external:
                _,lead_test=fold(test,stop,x.shape[1])
                receiver[key].update(test_own=clock_scores(own_test),test_leaders=clock_scores(lead_test))
                hold=receiver[key]
                confirmed=use_extra and hold["test_leaders"]["brier"]<hold["test_own"]["brier"] and hold["test_leaders"]["net_atr"]>hold["test_own"]["net_atr"]
                hold["transfer_supported"]=bool(confirmed)
                if confirmed:advisory_models[key]=model
            validation=shared if use_extra else own
            summary[key]=dict(validation=clock_scores(validation),final=clock_scores(held))
            for r in held:
                if h==60 and r["bound"] in originals:
                    side,original,arm=originals[r["bound"]]
                    comparison.append(dict(symbol=sym,arm=arm,bound=r["bound"],original=float(original),
                        market=r["forecast"][10 if side==1 else 11],observed=r["y"][10 if side==1 else 11]))
            oos.extend(held)
        print(sym,len(selected),flush=True)
    report={}
    for h in MARKET_HORIZONS:
        obs=[r for r in oos if r["h"]==h]
        if not obs:continue
        constant=[dict(r,forecast=r["mean"],side=0) for r in obs]
        momentum=[dict(r,forecast=[float(r["baseline_side"]==1)]+r["mean"][1:],side=r["baseline_side"]) for r in obs]
        report[h]=dict(model=clock_scores(obs),constant_wait=clock_scores(constant),momentum=clock_scores(momentum))
    version=hashlib.sha256(json.dumps(models,sort_keys=True).encode()).hexdigest()
    bundle=dict(protocol=MARKET_CLOCK_VERSION,version=version,models=models,authority="advisory_only",historical_test_start=test,
                outputs=MARKET_OUTPUTS)
    publish("market_clock_research.json",dict(protocol=MARKET_CLOCK_VERSION,version=version,start=start,validation=val,
        test=test,stop=stop,embargo_ms=embargo,quality=quality,by_receiver=receiver,by_model=summary,aggregate=report,
        original_pairs=comparison,output_names=MARKET_OUTPUTS))
    pd.DataFrame(oos).to_pickle(OUT/"market_clock_oos.pkl")
    publish("market_clock_reference.json",bundle)
    # The final week scores the original frozen choice. A transfer failing that
    # week is withheld from subsequent advisory inference, never rescored as OOS.
    guarded=dict(bundle,models=advisory_models,reference_version=version,
        version=hashlib.sha256(json.dumps(advisory_models,sort_keys=True).encode()).hexdigest())
    publish("market_clock_frozen.json",guarded)

def clock_economics():
    """Matched alternatives on the reserved week. Historical diagnosis only."""
    import json
    from .feed import publish
    from .labels import ticks
    from .market_intelligence import clock_features,clock_alternatives,clock_side,phase_metrics,clock_labels,clock_fit,clock_predict
    from sklearn.metrics import roc_auc_score
    study=json.loads((OUT/"market_clock_research.json").read_text())
    test=study["test"];start=study["start"]
    frame=pd.read_pickle(OUT/"market_clock_oos.pkl")
    raw={s:frames(s) for s in CRYPTOS+TRAD};all_records=[];leads={}
    for sym,group in frame.groupby("symbol"):
        inputs,width=clock_features(raw[sym],sym,raw);point=SPEC[sym]["point"]
        for stamp,one in group.groupby("bound"):
            t=int(stamp);r=inputs.loc[dt(t)];x=r.iloc[:-1].tolist()
            phase=phase_metrics(raw[sym].loc[dt(t-13*3600000):dt(t-1)],t)
            z=ticks(sym,t+180000,t+63*60000+15000)
            for row in one.itertuples():
                side,reason=clock_side(x,row.forecast)
                plan=dict(side=side,break_level=float(phase['close']+(r.distance_high if side==1 else -r.distance_low)*r.atr) if reason=="breakout" else None,
                    obstacle=phase.get("resistance" if side==1 else "support"))
                f=dict(atr=r.atr,point=point)
                legs=clock_alternatives(plan,z,t,row.h,f)
                baseline=row.y[10 if row.baseline_side==1 else 11] if row.baseline_side else 0.
                net=legs.get("immediate",{}).get("net_atr",0.)
                assert np.isclose(net,row.y[10 if side==1 else 11] if side else 0)
                i,j=np.searchsorted(z[0],[t+180000,t+(3+row.h)*60000])
                spread=((z[2][i]-z[1][i])+(z[2][j]-z[1][j]))/2
                midpoint=(z[2][i]+z[1][i])/2
                from .feed import FEE_RATE
                cost_atr=(spread+midpoint*FEE_RATE+2*point)/r.atr
                all_records.append(dict(symbol=sym,bound=t,h=row.h,phase=phase["phase"],thesis=reason,side=side,
                                        baseline=baseline,legs=legs,cost_atr=cost_atr))
        if sym not in ("SOLUSD","XRPUSD"):continue
        # Receiver-specific attribution on frozen folds. Each group uses both current and lagged information.
        obs=inputs.loc[(inputs.index>=dt(start))&(inputs.index<dt(test))&(inputs.index.hour%2==0)&(inputs.index.minute==0)]
        by=defaultdict(list)
        for stamp,r in obs.iterrows():
            t=int(stamp.timestamp()*1000);z=ticks(sym,t+180000,t+63*60000+15000)
            for h in (5,15,30,60):
                e=t+(3+h)*60000
                if e+15000>=test-study["embargo_ms"] or (e//3600000!=t//3600000 and dt(e).hour in (0,21,22,23)):continue
                y=clock_labels(z,t,h,r.atr,point,np.sign(r.drift))
                if y is not None:by[h].append((r.iloc[:-1].to_numpy(),y))
        for h,g in group.groupby("h"):
            train,y=map(np.asarray,zip(*by[h]));held=inputs.loc[[dt(t) for t in g.bound]].iloc[:,:-1].to_numpy()
            for label in ("own","BTCUSD","ETHUSD","both"):
                cols=list(range(width))+[i for i,k in enumerate(inputs.columns[:-1]) if i>=width and (label=="both" or k.startswith(label))]
                pred=clock_predict(clock_fit(train[:,cols],y),held[:,cols])
                records=[]
                for u,e,(_,row) in zip(held,pred,g.iterrows()):
                    v=row.to_dict();v.update(forecast=e.tolist(),side=clock_side(u,e)[0]);records.append(v)
                leads.setdefault(sym+"/"+str(h),{})[label]=clock_scores(records)
    econ={}
    for h in (5,15,30,60):
        subset=[r for r in all_records if r["h"]==h];econ[h]={}
        for k in ("immediate","confirmed","better_price","retest","structural_target"):
            ledger=[]
            for row in subset:
                a=row["legs"].get("immediate",{});leg=row["legs"].get(k)
                # A structural target only replaces the exit if an executable obstacle exists.
                if leg is None and k=="structural_target":leg=a
                ref=a.get("net_atr",0.);v=(leg or {}).get("net_atr",0.)
                ledger.append(dict(t=row["bound"],fill=bool((leg or {}).get("filled")),v=v,ref=ref,
                    converted=int(ref<0<v),amplified=max(0,v-ref) if ref>0 else 0.,
                    sacrificed=max(0,max(0,ref)-max(0,v)),new_gain=v if ref==0 and v>0 else 0.))
            g=pd.DataFrame(ledger);bytime=g.groupby("t")[["v","ref","amplified","sacrificed","new_gain"]].mean()
            econ[h][k]=dict(entries=int(g.fill.sum()),rows=len(g),blocks=len(bytime),net_atr=float(bytime.v.sum()),
                incremental=float((bytime.v-bytime.ref).sum()),converted=int(g.converted.sum()),
                amplified_atr=float(bytime.amplified.sum()),sacrificed_atr=float(bytime.sacrificed.sum()),new_gain_atr=float(bytime.new_gain.sum()))
    pairs=pd.DataFrame(study["original_pairs"]);held=[];original={}
    if len(pairs):
        for row in pairs.itertuples():
            q=frame[(frame.symbol==row.symbol)&(frame.bound==row.bound)&(frame.h==60)].iloc[0]
            if np.isclose(q.y[10],q.y[11]):continue
            side=1 if np.isclose(q.y[10],row.observed) else -1
            assert np.isclose(q.y[10 if side==1 else 11],row.observed)
            new=q.y[10 if q.side==1 else 11] if q.side else 0.
            held.append(dict(bound=row.bound,old=row.observed if row.original>0 else 0.,new=new))
        z=pd.DataFrame(held);bt=z.groupby("bound")[["old","new"]].mean()
        original=dict(pairs=len(pairs),blocks=len(bt),positive=int((pairs.observed>0).sum()),
            original_auc=float(roc_auc_score(pairs.observed>0,pairs.original)),market_auc=float(roc_auc_score(pairs.observed>0,pairs.market)),
            original_positive_ev_atr=float(bt.old.sum()),market_policy_atr=float(bt.new.sum()),
            new_gains=int(((z.old==0)&(z.new>0)).sum()),losses_converted=int(((z.old<0)&(z.new>0)).sum()),
            amplified=int(((z.old>0)&(z.new>z.old)).sum()),wins_sacrificed=int(((z.old>0)&(z.new<=0)).sum()))
    uncertainty={};strata={}
    for h,g in frame.groupby("h"):
        for family,slice_ in g.groupby(g.symbol.isin(CRYPTOS)):
            strata.setdefault(str(h),{})["crypto" if family else "traditional"]=clock_scores(slice_.to_dict("records"))
        rows=[r for r in all_records if r["h"]==h]
        table=pd.DataFrame([dict(t=r["bound"],net=r["legs"].get("immediate",{}).get("net_atr",0.),
                                  cost=r["cost_atr"] if r["side"] else 0.) for r in rows]).groupby("t").mean()
        daily=table.net.groupby(table.index//DAY).sum()
        rng=np.random.default_rng(27)
        ci=np.quantile(rng.choice(daily.to_numpy(),(2000,len(daily))).sum(axis=1),[.025,.975])
        uncertainty[str(h)]=dict(days=len(daily),empirical_daily_bootstrap_95=ci.tolist(),
            net_atr_150_cost=float((table.net-.5*table.cost).sum()),net_atr_200_cost=float((table.net-table.cost).sum()))
    publish("market_clock_economics.json",dict(version=study["version"],alternatives=econ,leaders=leads,original=original,
        uncertainty=uncertainty,strata=strata,
        realized_theses=dict(Counter(r["thesis"] for r in all_records)),phases=dict(Counter(r["phase"] for r in all_records))))

def multi_experiment():
    """Bounded structural lab. October fits never see the November diagnostic week."""
    import hashlib,json
    from sklearn.metrics import roc_auc_score
    from . import market_intelligence as mi
    from .labels import ticks,traditional_signals
    from .router import events
    from evolution.demo_live import CRYPTO_PRIORITY
    raw={s:frames(s) for s in CRYPTOS+TRAD}
    bundle=json.loads((OUT/"market_clock_frozen.json").read_text())
    start=int(pd.Timestamp("2026-10-09",tz="UTC").timestamp()*1000);cut=start+32*DAY;end=cut+6*DAY
    audit=STOP-7*DAY
    models={};evals=defaultdict(list);results=defaultdict(list);samples=[];signals_covered={}
    old=pd.read_pickle(OUT/"market_clock_oos.pkl");old=old.loc[old.h==30].set_index(["symbol","bound"])
    friction=[];timing_cases=[];times_if_hit=[];correlation_cache={}
    for s,d in raw.items():
        frame,_=mi.clock_features(d,s,raw);point=SPEC[s]["point"]
        if s in CRYPTOS:
            ev=events(d.loc[dt(audit-6*DAY):],s,raw["BTCUSD"])
            ev=ev[ev.arm.isin(CRYPTO_PRIORITY[s])].copy();ev["priority"]=ev.arm.map(CRYPTO_PRIORITY[s].index)
        else:
            ev=traditional_signals(s,d,SPEC[s]);ev["priority"]=np.where(ev.arm=="B1-NE/60",0,1)
        tech={int(t):dict(side=int(r.side),arm=r.arm) for t,r in ev.sort_values("priority").drop_duplicates("ms").set_index("ms").iterrows()}
        signals_covered[s]=sum(audit<=t<STOP for t in tech)
        selected=frame.loc[(frame.index.minute==0)&(frame.index.hour%2==0)]
        train=defaultdict(list);models[s]={}
        for stamp,row in selected.iterrows():
            t=int(stamp.timestamp()*1000)
            if not (start<=t<end or audit<=t<STOP):continue
            if t+33*60000+15000>=STOP:continue
            tape=ticks(s,t+3*60000,t+33*60000+15000)
            atr=row.atr
            if mi.clock_labels(tape,t,30,atr,point,np.sign(row.drift)) is None:continue
            past=d.loc[dt(t-6*3600000):dt(t-1)];last=past.iloc[-1];ctx=mi.phase_metrics(past,t)
            structures={str(k):g for k in (1,-1) if (g:=mi.multi_structure(row,float(last.close),float(last.spread)*point,point,k,ctx))}
            paths={k:mi.multi_path(g,tape,t) for k,g in structures.items()}
            for k,path in paths.items():
                y=path["labels"];x=structures[k]["features"]
                if y is None:continue
                if t+33*60000+15000<cut-2*3600000:
                    train[k].append((x,y));continue
                if k not in models[s] and len(train[k])>=60:
                    xx,yy=map(np.asarray,zip(*train[k]));m=mi.clock_fit(xx,yy);m["n"]=len(xx)
                    hit=yy[:,1]==1
                    if hit.sum()>=60:m["time_if_hit"]=mi.clock_fit(xx[hit],yy[hit,4:5])
                    models[s][k]=m
                if cut<=t<end and k in models[s] and t+33*60000+15000<end:
                    m=models[s][k];p=mi.clock_predict(m,x,binary=(0,1,2,3))
                    evals[s].append((t,y,p.tolist(),m["constant"]))
                    if y[1] and "time_if_hit" in m:
                        f=m["time_if_hit"];times_if_hit.append((y[4],float(np.clip(mi.clock_predict(f,x,binary=())[0],0,30)),f["constant"][0]))
            if t<audit:continue
            x=row.iloc[:-1].tolist()
            preds={h:mi.clock_predict(bundle["models"][s+"/"+str(h)],x) for h in mi.MARKET_HORIZONS}
            plan=mi.multi_plan(preds,x,structures,ctx.get("phase"),tech.get(t,dict(side=0)),models[s])
            if t not in correlation_cache:correlation_cache[t]=mi.multi_corr(raw,t)
            plan["correlations"]=correlation_cache[t][s].dropna().to_dict()
            for cost,delay in ((1.,0),(1.5,0),(2.,0),(1.,2000),(1.5,2000)):
                pp=paths if (cost,delay)==(1.,0) else {k:mi.multi_path(g,tape,t,cost_scale=cost,latency_ms=delay) for k,g in structures.items()}
                legs=mi.multi_settle(plan,pp)["policies"]
                results[str((cost,delay))].append((t,s,legs))
                if (cost,delay)==(1.,0):
                    samples.append(dict(bound=t,symbol=s,phase=ctx.get("phase"),technical=plan["technical"],legs=legs))
            # Original unbracketed M30 result: identical fixed-horizon sample and price trigger.
            if (s,t) not in old.index:continue
            original=old.loc[s,t];side=int(original.side)
            sample=dict(symbol=s,bound=t,phase=ctx.get("phase"),side=side)
            for scale,delay in ((1.,0),(1.5,0),(2.,0),(1.,2000),(1.5,2000)):
                vv=[0.,0.];filled=False
                if side:
                    times,bids,asks=tape;anchor=t+3*60000;finish=t+33*60000
                    i,j=np.searchsorted(times,[anchor+delay,finish])
                    mid=(bids+asks)*.5;half=(asks-bids)*.5*scale
                    buy=mid+side*half;sell=mid-side*half
                    reference=np.searchsorted(times,anchor)
                    hit=np.flatnonzero((times>=anchor+delay)&(times<=anchor+3*60000)&(side*(buy-buy[reference])<=-.15*atr))
                    def net(e):return float((side*(sell[j]-buy[e])-(FEE_RATE*mid[e]+2*point)*scale)/atr)
                    vv[0]=net(i)
                    if len(hit):
                        # Add the same decision-to-fill latency after the limit trigger. Refuse a worse price.
                        idx=np.searchsorted(times,times[hit[0]]+delay)
                        if idx<=j and times[idx]<=anchor+3*60000 and side*(buy[idx]-buy[reference])<=-.15*atr:
                            vv[1]=net(idx);filled=True
                    if (scale,delay)==(1.,0):
                        assert np.isclose(vv[0],original.y[10 if side==1 else 11])
                        before=dict(momentum=side*row.mom,acceleration=side*row.accel,
                            distance_equilibrium=side*(row.distance_low-row.distance_high)/2,
                            room_atr=row.distance_high if side==1 else row.distance_low,
                            spread_to_structural_sl=float(last.spread)*point/structures[str(side)]["risk"] if str(side) in structures else None,
                            expected_net=float(original.forecast[10 if side==1 else 11]))
                        timing_cases.append(dict(symbol=s,bound=t,phase=ctx.get("phase"),before=before,filled=filled,
                            immediate=vv[0],better=vv[1]))
                sample[str((scale,delay))]=vv
            friction.append(sample)
        print(s,len(train["1"]),len(train["-1"]),flush=True)
    version=hashlib.sha256(json.dumps(models,sort_keys=True).encode()).hexdigest()
    def scores(rows):
        y,p,base=[np.array([r[i] for r in rows]) for i in (1,2,3)]
        out={}
        for j,name in enumerate(mi.MULTI_TARGETS):
            fn=(lambda a:float(np.mean(a**2))) if j<4 else (lambda a:float(np.mean(abs(a))))
            if j in (3,8):
                accept=p[:,j]>(0 if j==8 else base[:,j])
                ref=base[:,j]>(0 if j==8 else base[:,j])
                gain=y[:,8]
            else:
                accept=p[:,j]<base[:,j] if j==4 else p[:,j]>base[:,j]
                ref=np.ones(len(y),dtype=bool);gain=y[:,7]
            out[name]=dict(model=fn(p[:,j]-y[:,j]),constant=fn(base[:,j]-y[:,j]),
                decision_delta_mean_r=float(np.mean((accept.astype(int)-ref.astype(int))*gain)),
                metric="Brier" if j<4 else "MAE",auc=float(roc_auc_score(y[:,j],p[:,j])) if j<4 and len(set(y[:,j]))==2 else None)
        return out
    flat=[r for rows in evals.values() for r in rows]
    stress={}
    for scenario in results:
        stress[scenario]={}
        for split,group in [("all",friction),("4h",[r for r in friction if r["bound"]%14400000==0])]:
            v=pd.DataFrame([(r["bound"],*r[scenario]) for r in group],columns=["bound","immediate","better"])
            stress[scenario][split]=v.groupby("bound").mean().sum().to_dict()
    publish("market_clock_objectives.json",dict(models=models,version=version,labels=mi.MULTI_TARGETS,train_before=cut-2*3600000))
    publish("multi_horizon_study.json",dict(version=version,market_hash=bundle["version"],fit_start=start,holdout_start=cut,holdout_end=end,
        test_rows=len(flat),test_blocks=len({r[0] for r in flat}),objectives=scores(flat),
        time_if_hit=dict(n=len(times_if_hit),mae_minutes=float(np.mean([abs(y-p) for y,p,_ in times_if_hit])) if times_if_hit else None,
            constant_minutes=float(np.mean([abs(y-p) for y,_,p in times_if_hit])) if times_if_hit else None),
        models_per_symbol={s:len(v) for s,v in models.items()},receivers={s:scores(v) for s,v in evals.items() if v},
        technical_coverage=signals_covered,stress_old_m30=stress,timing_cases=timing_cases,
        comparable={k:mi.multi_metrics(v) for k,v in results.items()},all_price=mi.multi_metrics(results[str((1.,0))],"A30"),
        four_hour=mi.multi_metrics([r for r in results[str((1.,0))] if r[0]%14400000==0]),episodes=samples))

def multi_diagnostics():
    import json
    from . import market_intelligence as mi
    study=json.loads((OUT/"multi_horizon_study.json").read_text())
    raw={s:frames(s) for s in CRYPTOS+TRAD};corr={}
    rows=[]
    for r in study["episodes"]:
        t,s=r["bound"],r["symbol"]
        if t not in corr:corr[t]=mi.multi_corr(raw,t)
        for leg in r["legs"].values():
            leg["correlations"]=corr[t][s].dropna().to_dict()
            leg["no_technical"]=not r["technical"]["side"]
        rows.append((t,s,r["legs"]))
    paired=mi.multi_metrics(rows)
    cases=pd.DataFrame(study["timing_cases"])
    cases["delta"]=cases.better-cases.immediate
    cases["effect"]=np.where(cases.delta>1e-9,"wait_won",np.where(cases.delta<-1e-9,"immediate_won","tie"))
    predictors=pd.json_normalize(cases.before)
    patterns={k:dict(n=len(g),medians=predictors.loc[g.index].median().to_dict(),filled=int(g.filled.sum()),
        profitable_missed=int(((~g.filled)&(g.immediate>0)).sum())) for k,g in cases.groupby("effect")}
    grid=pd.read_pickle(OUT/"market_clock_oos.pkl").query("h==30")[["bound","symbol"]]
    frame=grid.merge(cases.drop(columns=["before"]),how="left",on=["bound","symbol"])
    for k in ("immediate","better","delta"):frame[k]=frame[k].fillna(0.)
    phase={(r["bound"],r["symbol"]):r["phase"] for r in study["episodes"]}
    frame["phase"]=[phase.get((t,s),"unknown") for t,s in zip(frame.bound,frame.symbol)]
    denom=frame.groupby("bound").symbol.transform("size")
    frame["weighted"]=frame.delta/denom
    by_phase=frame.groupby("phase").weighted.sum().to_dict()
    days=frame.groupby(frame.bound//DAY).weighted.sum().to_numpy()
    ci=np.quantile(np.random.default_rng(27).choice(days,(2000,len(days))).sum(1),[.025,.975]).tolist()
    slip=[]
    for r in cases.itertuples():
        df=raw[r.symbol];past=df.loc[df.index<dt(r.bound)].tail(17);cl=past.close.shift()
        atr=pd.concat([past.high-past.low,(past.high-cl).abs(),(past.low-cl).abs()],axis=1).max(axis=1).tail(16).mean()
        cost=2*SPEC[r.symbol]["point"]/atr/int((grid.bound==r.bound).sum())
        slip.append((cost,cost*int(r.filled)))
    old=study["stress_old_m30"]["(1.0, 0)"]["all"]
    slipped={k:float(old[k]-v) for k,v in zip(("immediate","better"),np.sum(slip,axis=0))}
    publish("multi_horizon_diagnostics.json",dict(objectives_version=study["version"],base_policies=paired,
        patterns=patterns,increment_by_phase=by_phase,days=len(days),bootstrap_day_increment_95=ci,
        two_extra_points_roundtrip=slipped))

if __name__=='__main__':
    import sys
    if sys.argv[1:]==["market-clock"]:clock_experiment()
    elif sys.argv[1:]==["clock-economics"]:clock_economics()
    elif sys.argv[1:]==["multi-horizon"]:multi_experiment();multi_diagnostics()
    elif sys.argv[1:]==["multi-diagnostics"]:multi_diagnostics()
    else:main()
