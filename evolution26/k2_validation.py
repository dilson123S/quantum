"""Attach the economic comparison to a newly sealed menu inside its original transaction."""
import json,sqlite3
import numpy as np
from .scenario_advisory import quotes
from .scenario_study import SPEC,M
from .pricing import settlement

def observe(c,bound):
    from . import quote_microstructure as micro
    before=c.total_changes
    previous=c.execute("select 1 from scenario_menus where bound=? and version like 'precision:micro:%'",(bound,)).fetchone()
    micro.observe(c,bound)
    if previous or c.total_changes==before:return
    row=c.execute("select version,seal,plan,arms from scenario_menus where bound=? and version like 'precision:micro:%'",(bound,)).fetchone()
    if not row:return
    ver,seal,raw,armraw=row;plan=json.loads(raw);arms=json.loads(armraw)
    options=[k for k,p in plan['forecasts'].items() if p['menu']['continuation']]
    cheapest=min(options,key=lambda k:(plan['forecasts'][k]['context']['spread_r'],k)) if options else None
    plan['economic_audit']=dict(primary='K2',candidates=options,cheap=cheapest+'/immediate' if cheapest else None,
        uncertainty='scenario_action_residual',protocol='k2-economic-1')
    for k in options:arms.setdefault(k+'/immediate',{'trigger':seal})
    c.execute('update scenario_menus set plan=?,arms=? where version=? and bound=? and result is null',
              (json.dumps(plan,allow_nan=False),json.dumps(arms),ver,bound))
    from .external_flow import attach
    flow=attach(c,plan,arms,seal)
    if flow:
        version='precision:flow:v1:'+ver
        controls=dict(plan['picks'],cheap=plan['economic_audit']['cheap'])
        picks=dict(controls,**flow['picks'])
        separate=dict(plan,model=version,picks=picks,external_flow=flow,reference_seal=seal)
        legs={key:{'trigger':flow['seal']} for key in picks.values() if key}
        c.execute('insert or ignore into scenario_menus values(?,?,?,?,?,null)',
                  (version,bound,flow['seal'],json.dumps(separate,allow_nan=False),json.dumps(legs)))

        from .opportunity_discovery import seal_menu
        seal_menu(c,bound,separate)
    from .complementary import attach as attach_complements
    c.execute('savepoint optional_complement')
    try:
        attach_complements(c,bound,plan)
    except Exception as exc:
        c.execute('rollback to optional_complement')
        c.execute('create table if not exists complement_errors(bound integer primary key,message text)')
        c.execute('insert or replace into complement_errors values(?,?)',(bound,f'{type(exc).__name__}: {exc}'))
    finally:
        c.execute('release optional_complement')
    from .trajectory import seal as seal_trajectory
    try:
        seal_trajectory(c,bound)
        from .sequence_entry import seal as seal_sequence
        seal_sequence(c,bound)
    except (ValueError,KeyError,OSError,sqlite3.Error) as exc:
        c.execute('create table if not exists trajectory_errors(bound integer primary key,message text)')
        c.execute('insert or replace into trajectory_errors values(?,?)',(bound,f'{type(exc).__name__}: {exc}'))

def daily(c,start,stop):
    totals={};menus=multi=pending=0
    if not c.execute("select 1 from sqlite_master where name='scenario_menus'").fetchone():return {}
    for seal,raw,armraw,res in c.execute("select seal,plan,arms,result from scenario_menus where version like 'precision:micro:%' and seal>=? and seal<? order by seal",(start,stop)):
        p=json.loads(raw);audit=p.get('economic_audit')
        if not audit:continue
        menus+=1;multi+=len(audit['candidates'])>1
        if res is None:pending+=1;continue
        arms=json.loads(armraw);picks=dict(p['picks'],cheap=audit['cheap'])
        base=arms.get(picks['K2'],{'state':'wait','net_r':0})
        for name,key in picks.items():
            v=totals.setdefault(name,dict(legs=[],portfolio=[],stress15=[],stress20=[],dirs=[[],[],[]],q25=[],small=[],pairs=[],gap=0))
            leg=arms.get(key,{'state':'wait','net_r':0})
            if leg.get('state')=='gap':v['gap']+=1;continue
            ret=leg.get('net_r',0)
            if base.get('state')!='gap':v['pairs'].append((ret,base.get('net_r',0)))
            if leg.get('state')!='sampled_direct':continue
            v['legs'].append(ret);sym,side,_=key.split('/');side=int(side);f=p['forecasts'][sym+'/'+str(side)];q=leg['fill'];s=SPEC[sym]
            stamps=quotes(c,sym,q['broker'],seal+30*M+15000)
            t,b,a=np.array([(q['broker'],q['bid'],q['ask']),*stamps]).T
            gaps=np.flatnonzero(np.diff(t)>15000)
            if len(gaps):t,b,a=t[:gaps[0]+1],b[:gaps[0]+1],a[:gaps[0]+1]
            mid=(b+a)/2;entry=q['entry'];sl=f['geometry']['stop'];unit=abs(entry-sl)+2*s['point']+entry*.00015
            v['portfolio'].append(dict(bound=seal,symbol=sym,entry_ms=q['broker'],entry=entry,
                end=leg['outcome']['end'],unit=unit*s['trade_contract_size'],net=leg['outcome']['net']))
            for j,h in enumerate([1,5,15]):
                i=t.searchsorted(t[0]+h*M)
                if i<len(t) and t[i]<=t[0]+h*M+10000:v['dirs'][j].append(side*(mid[i]-mid[0])>0)
            mark=b if side==1 else a;n=t.searchsorted(leg['outcome']['end'],'right')
            rr=(side*(mark[:n]-entry)-s['point']-entry*.00015)/unit
            up=np.flatnonzero(rr>=.25);down=np.flatnonzero(rr<=-.25)
            v['q25'].append(bool(len(up) and (not len(down) or t[up[0]]<t[down[0]])));v['small'].append(not len(up))
            for k,dest in [(1.5,'stress15'),(2.,'stress20')]:
                px=mid[0]+side*((a[0]-b[0])*k/2+k*s['point']);g=dict(f['geometry'],entry=px,mid=mid[0],fee=px*s['trade_contract_size']*.00015*k)
                mark0=mid[0]-side*(a[0]-b[0])*k/2
                if min(side*(mark0-sl),side*(g['target']-mark0))<max(s['point']*s['trade_stops_level'],s['trade_tick_size']):v[dest].append(0);continue
                out=settlement(g,t,b,a,seal+30*M,s,k)
                if out:v[dest].append(out['net']/((abs(px-sl)+2*s['point']*k+px*.00015*k)*s['trade_contract_size']))
    rows=[]
    for name,v in totals.items():
        r=np.asarray(v['legs']);cum=np.r_[0,r.cumsum()];pairs=v['pairs'];mean=lambda x:round(float(np.mean(x)),3) if len(x) else None
        rows.append([name,len(r),int((r>0).sum()),round(r.sum(),3),mean([x for x,_ in pairs]),round(r[r>0].sum()/-r[r<0].sum(),3) if (r<0).any() else None,round(max(np.maximum.accumulate(cum)-cum),3),*[mean(x) for x in v['dirs']],mean(v['q25']),mean(v['small']),sum(x>0 and y==0 for x,y in pairs),sum(x>0>y for x,y in pairs),sum(x>y>0 for x,y in pairs),sum(x<=0<y for x,y in pairs),sum(x<0<=y for x,y in pairs),*[round(sum(v[k]),3) if len(v[k])==len(r) and len(r) else None for k in ('stress15','stress20')],v['gap']])
        from .alpha_fit import book
        import pandas as pd
        portfolio=book(pd.DataFrame(v['portfolio']))
        rows[-1].extend([len(portfolio),round(portfolio.sum(),2)] if not v['gap'] else [None,None])
    return dict(menus=menus,multi=multi,pending=pending,rows=rows)

