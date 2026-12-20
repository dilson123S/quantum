"""Secondary virtual ledger. Research horizons and bracket paths have separate outcomes."""
import json
from .scenario_study import SPEC, DAY
from .scenario_advisory import quotes
from .alpha_fit import book
import pandas as pd

def follow(c, at):
    c.execute("""create table if not exists complement_paths(version text,bound integer,arm text,
        cursor integer,state text,outcome text, primary key(version,bound,arm))""")
    c.execute("""create table if not exists complement_equity(version text,policy text,payload text,
        primary key(version,policy))""")
    for ver,b,stamp,raw,araw in c.execute("""select version,bound,seal,plan,arms from scenario_menus
        where version like 'precision:complement:%' or version like 'precision:trajectory:%' or version like 'precision:sequence:%' or
        (version like 'precision:discovery:%' and bound=1796952600000) order by bound"""):
        arms=json.loads(araw)
        for arm,leg in arms.items():
            fill=leg.get('fill')
            if not fill:continue
            cursor,state=c.execute('select cursor,state from complement_paths where version=? and bound=? and arm=?',
                (ver,b,arm)).fetchone() or (fill['broker'],'open')
            if state!='open':continue
            sym,side,_=arm.split('/');side=int(side);sp=SPEC[sym]
            geo=json.loads(raw)['forecasts'][f'{sym}/{side}']['geometry'];out={}
            for t,bid,ask in quotes(c,sym,cursor,at):
                if t-cursor>15000:
                    state='gap';out={'last':cursor,'next':t};break
                cursor=t;mark=bid if side>0 else ask
                sl=side*(mark-geo['stop'])<=0;tp=side*(mark-geo['target'])>=0
                if sl or tp:
                    px=mark-2*side*sp['point']*sl;entry=fill['entry']
                    fee_rate=0. if ver.startswith(('precision:trajectory:','precision:sequence:')) and sym!='BTCUSD' else .00015
                    out=dict(price=px,net_per_lot_before_carry=((px-entry)*side-entry*fee_rate)*sp['trade_contract_size'],
                             financing='unverified_rollover' if t//DAY!=fill['broker']//DAY else 'intraday')
                    state='SL' if sl else 'TP';break
            c.execute('insert or replace into complement_paths values(?,?,?,?,?,?)',(ver,b,arm,cursor,state,json.dumps(out)))
    for ver, in c.execute("select distinct version from scenario_menus where version like 'precision:complement:%'"):
        blocked={};rows={};unknown={};origins={};conditional={}
        for b,raw,result in c.execute('select bound,plan,result from scenario_menus where version=? order by bound',(ver,)):
            p=json.loads(raw);out=json.loads(result or '{}')
            for policy,arm in p['picks'].items():
                path=rows.setdefault(policy,[])
                origins[policy,b]=p['picks']['P0' if policy in ('P0','P7') else 'P1']
                if not arm:continue
                leg=out.get(policy,{})
                if not result or leg.get('state')=='gap':
                    unknown.setdefault(policy,[]).append(dict(bound=b,reason='pending' if not result else 'gap'));continue
                if leg.get('state')!='sampled_direct':continue
                sym,side,_=arm.split('/');fill=leg['fill'];px=fill['entry'];sp=SPEC[sym]
                stop=p['forecasts'][sym+'/'+side]['geometry']['stop']
                path.append(dict(bound=b,entry_ms=fill['broker'],symbol=sym,entry=px,end=leg['outcome']['end'],
                     net=leg['outcome']['net'],unit=((abs(px-stop)+2*sp['point']+px*.00015)*sp['trade_contract_size'])))
        for policy,path in rows.items():
            settled=book(pd.DataFrame(path));conditional[policy]=settled
            for event in unknown.get(policy,[]):
                if any(r['bound'] in settled.index and r['entry_ms']<=event['bound'] and r['end']>=event['bound']+270000 for r in path):
                    continue
                blocked[policy]=event;break
        for policy,path in rows.items():
            stop=blocked.get(policy,{}).get('bound',float('inf'))
            settled=conditional[policy];prefix=settled[settled.index<stop]
            base=conditional['P0' if policy in ('P0','P7') else 'P1']
            end=min(stop,blocked.get('P0' if policy in ('P0','P7') else 'P1',{}).get('bound',float('inf')))
            baseline_rows={r['bound']:r for r in rows['P0' if policy in ('P0','P7') else 'P1']}
            displaced={}
            for b,net in base.items():
                if b>=end or b in prefix.index:continue
                entry=baseline_rows[b]['entry_ms']
                if any(r['bound'] in prefix.index and not origins[policy,r['bound']] and r['entry_ms']<=entry<=r['end'] for r in path):
                    displaced[str(b)]=float(net)
            payload=dict(net=float(prefix.sum()),fills=len(prefix),through=at,
                blocked=blocked.get(policy),settlements={str(k):float(v) for k,v in prefix.items()},
                conditional_net_skipping_unknown=float(settled.sum()),unknown=len(unknown.get(policy,[])),
                displaced_by_complement=displaced)
            c.execute('insert or replace into complement_equity values(?,?,?)',(ver,policy,json.dumps(payload)))
