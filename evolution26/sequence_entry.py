"""Single bounded representation experiment; closed bars only. No order API."""
from pathlib import Path
from functools import lru_cache
import hashlib,json
import numpy as np
import pandas as pd
from .trajectory import OUT as PRIOR,COLS
from .feed import ROOT,CRYPTOS

OUT=PRIOR.parent/'market_sequences_20261210'
SOURCE=Path(__file__).read_bytes()
WINDOWS={1:(5,10,20,40),5:(3,6,12,24),15:(4,),30:(4,),60:(4,),240:(3,)}

def describe(segments,side):
    sums={};lags={}
    for tf,bar in segments.items():
        for w in WINDOWS[tf]:
            x=bar[-w:]
            if len(x)!=w or not np.isfinite(x).all() or min(x[:,0])<=0:return None
            o,h,l,c=x.T;direction=side*(c-o)/o*1e3
            span=(h-l)/o*1e3
            z=side*(c/o[0]-1)*1e3
            half=w//2;q=direction[-half:];prev=direction[:-half]
            prefix=f'b{tf}w{w}_'
            peak=np.maximum.accumulate(np.r_[0,z])[1:];dip=peak-z
            up=h if side>0 else -l;lo=l if side>0 else -h
            obs=dict(speed=direction.mean(),change=q.mean()-prev.mean(),persist=(direction>0).mean(),higher=(np.diff(up)>0).mean(),
                lower=(np.diff(lo)>0).mean(),depth=dip.max(),recovery=dip.max()-dip[-1],span=span.mean(),
                expansion=span[-half:].mean()-span[:-half].mean(),eff=abs(direction.sum())/max(1e-9,abs(direction).sum()),
                eff_change=abs(q.sum())/max(1e-9,abs(q).sum())-abs(prev.sum())/max(1e-9,abs(prev).sum()))
            sums.update({prefix+k:float(v) for k,v in obs.items()})
        # Ordered signed body, opposite excursion, favorable excursion for each bar.
        for lag,(o,h,l,c) in enumerate(bar[-max(WINDOWS[tf]):][::-1]):
            for k,v in [('body',side*(c-o)),('fav',h-o if side>0 else o-l),('adv',o-l if side>0 else h-o)]:
                lags[f'l{tf}_{lag}_{k}']=float(1000*v/o)
    return sums|lags

def resample(frame,minutes):
    return frame.resample(f'{minutes}min',closed='left',label='right').agg(dict(open='first',high='max',low='min',close='last')).where(
        frame.close.resample(f'{minutes}min',closed='left',label='right').count().eq(minutes//5),axis=0)

def at_time(frames,bound):
    out={}
    for tf,frame in frames.items():
        end=bound.floor(f'{tf}min')
        part=frame.loc[end-pd.Timedelta(minutes=tf*(max(WINDOWS[tf])-1)):end]
        if len(part)!=max(WINDOWS[tf]) or part.index[-1]!=end:return {}
        out[tf]=part.to_numpy()
    return out

def peers(rows):
    for k,x in rows.items():
        others=[v for j,v in rows.items() if j!=k and j.split('/')[1]==k.split('/')[1]]
        for f in ('b1w10_speed','b5w6_speed','b5w12_change'):
            x['peer_'+f]=x[f]-np.mean([a[f] for a in others]) if others else 0

def mechanisms(v):
    m=v['b5w3_speed'];older=v['b5w12_speed'];early=v['b1w5_change'];run=v['b5w6_persist']
    return dict(displacement_up=v['side']*older>0 and (run>.5 if v['side']>0 else run<.5),
        displacement_down=v['side']*older<0 and (run<.5 if v['side']>0 else run>.5),
        pullback_resume=older>0 and v['b5w6_depth']>0 and v['b5w6_recovery']>0 and early>0,
        early_accel=m>0 and early>0 and v['b5w6_change']>0,fade=older>0 and early<0 and v['b5w6_change']<0,
        accepted_break=v['bos']>0 and run>.5 and v['b1w5_higher']>.5,
        failed_break=v['bos']<=0 and v['b5w6_change']<0 and older>0 and m<0,
        structural_reverse=older<0 and m>0 and v['bos']>0,
        bounce=older<0 and m>0 and v['bos']<=0,range=v['b5w12_eff']<.25 and v['b1w10_expansion']<0)

def score(frame,model):
    x=frame.reindex(columns=model['cols']).to_numpy(dtype=float)
    x=np.clip((np.where(np.isfinite(x),x,model['median'])-model['median'])/model['scale'],-6,6)
    a=np.c_[np.ones(len(x)),x];out={}
    for k,w in model['weights'].items():
        z=a@w
        out[k]=1/(1+np.exp(-np.clip(z,-30,30))) if k in ('tp','dir5','quarter','half','one') else z
    return pd.DataFrame(out,index=frame.index)

@lru_cache(maxsize=1)
def bundle():
    raw=(OUT/'frozen.json').read_bytes();return hashlib.sha256(SOURCE+raw).hexdigest(),json.loads(raw)

def policy(pr,model):
    k=pr.r.idxmax();bucket=np.searchsorted(model['limits'],pr.loc[k,'r'],side='right')
    return k,k if pr.loc[k,'r']>0 and model['lower'][bucket]>0 else None

def direct_context(c,s,side,cut):
    tape=c.execute("""select broker,receipt,bid,ask from alpha_direct where symbol=? and broker between ? and ?
        and receipt<=? and receipt>=broker and receipt-broker<=10000 order by broker,receipt""",
        (s,cut-60000,cut,cut)).fetchall()
    if not tape:return dict(state='sin_ticks',n=0)
    t,receipt,b,a=np.asarray(tape).T;gap=float(np.diff(np.r_[cut-60000,t,cut]).max())
    if gap>15000:return dict(state='censurada',n=len(t),max_gap=gap)
    changes=np.diff((a+b)/2);total=abs(changes).sum()
    return dict(state='directa',n=len(t),last_receipt=int(receipt.max()),max_gap=gap,
                signed_eff=float(side*changes.sum()/total) if total else 0.,spread_change=float((a[-1]-b[-1])-(a[0]-b[0])))

def seal(c,bound):
    from .feed import mt,bars,dt,now
    if not (OUT/'frozen.json').exists():return
    row=c.execute("select plan from scenario_menus where bound=? and version like 'precision:trajectory:%' order by seal desc limit 1",(bound,)).fetchone()
    if not row:return
    plan=json.loads(row[0]);fs=plan['forecasts'];rows={};ts=pd.Timestamp(bound,unit='ms',tz='UTC');native={}
    for s in {f['symbol'] for f in fs.values()}:
        m1=bars(s,mt.TIMEFRAME_M1,dt(bound-45*60000),dt(bound-1));m5=bars(s,mt.TIMEFRAME_M5,dt(bound-17*3600000),dt(bound-1))
        if m1.empty or m5.empty:return
        columns=['open','high','low','close'];m1=m1[columns];m1.index=m1.index+pd.Timedelta(minutes=1)
        frames={1:m1,**{tf:resample(m5[columns],tf) for tf in WINDOWS if tf!=1}}
        native[s]=[]
        for tf,mt_tf in [(15,mt.TIMEFRAME_M15),(30,mt.TIMEFRAME_M30),(60,mt.TIMEFRAME_H1),(240,mt.TIMEFRAME_H4)]:
            end=ts.floor(f'{tf}min');width=pd.Timedelta(minutes=tf)
            required=pd.date_range(end=end,periods=max(WINDOWS[tf]),freq=width)
            if frames[tf].reindex(required).isna().any().any():
                # Use the broker's completed aggregate if a constituent M5 bar is absent.
                raw=bars(s,mt_tf,(required[0]-width).to_pydatetime(),(end-width).to_pydatetime())
                if raw.empty:return
                direct=raw[columns].copy();direct.index+=width
                frames[tf]=frames[tf].reindex(required).combine_first(direct.reindex(required))
                native[s].append(tf)
        segments=at_time(frames,ts)
        if not segments:return
        for sd in (-1,1):
            k=f'{s}/{sd}'
            if k not in fs:continue
            f=fs[k];x=describe(segments,sd)
            if x is None:return
            x.update(f['context'],**f['menu'],room_r=f['room_r'],side=sd)
            rows[k]=x
    peers(rows);digest,models=bundle();basis=models['offset']
    for k,x in rows.items():
        f=fs[k];x['spread_r']=max(0.,f['ask']-f['bid']-basis[f['symbol']])/f['risk']
    frame=pd.DataFrame.from_dict(rows,orient='index').sort_index();pred={};picks={k:plan['picks'][k] for k in ('P0','P1','P4')}
    for name in ('S0','S1','S2'):
        model=models[name];pr=score(frame,model);key,wait=policy(pr,model)
        pred[name]=pr.to_dict('index');picks[name]=key+'/immediate';picks[name+'_wait']=wait+'/immediate' if wait else None
    cut=now()
    context={k:dict(summary={j:v for j,v in x.items() if j.startswith(('b1w','b5w','b15w','b30w','b60w','b240w','peer_'))},
                    ordered={j:v for j,v in x.items() if j.startswith('l') and j[1].isdigit()},
                    mechanisms=mechanisms(x),native_frames=native[fs[k]['symbol']],direct=direct_context(c,fs[k]['symbol'],fs[k]['side'],cut),
                    external=plan.get('discovery',{}).get('options',{}).get(k,{}).get('dynamic')) for k,x in rows.items()}
    stamp=now()
    if any(not 0<=stamp-f['broker']<=10000 for f in fs.values()):return
    ver='precision:sequence:'+digest
    plan.update(model=ver,picks=picks,sequence_predictions=pred,sequence_context=context)
    arms={k+'/immediate':dict(trigger=stamp) for k in rows}
    c.execute('insert or ignore into scenario_menus values(?,?,?,?,?,null)',(ver,bound,stamp,json.dumps(plan,allow_nan=False),json.dumps(arms)))
