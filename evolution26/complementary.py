"""Frozen, reference-first virtual decisions. One slot is shared across time."""
import hashlib
import json
from pathlib import Path

SOURCE_HASH=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def portfolios(k2, technical, extras):
    return dict(P0=technical, P1=k2, P2=k2 or extras['A'], P3=k2 or extras['C'],
                P4=k2 or extras['D'], P5=k2 or extras['B'], P6=k2 or extras['F'],
                P7=technical or extras['joint'], P8=k2 or extras['joint'])


def attach(c, bound, reference):
    from .feed import now
    from .opportunity_discovery import assess,bundle
    row=c.execute("select version, plan from scenario_menus where bound=? and version like 'precision:discovery:%'",(bound,)).fetchone()
    if row:
        parent,p=row[0],json.loads(row[1])
    else:
        cut=now()
        if not reference['forecasts'] or any(f.get('broker') is None or not 0<=cut-f['broker']<=10000 for f in reference['forecasts'].values()):
            return
        from .precision_advisory import causal_frame
        from .opportunity_discovery import dynamic
        import numpy as np
        digest,model=bundle();parent='precision:discovery:'+digest
        p=dict(reference);frames=causal_frame(bound);rows={};cut=now()
        for key,f in p['forecasts'].items():
            st=frames[f['symbol']][0];side=f['side']
            rows[key]=dict({k:(np.nan if v is None else v) for k,v in f['context'].items()},**f['menu'],
                symbol=f['symbol'],side=side,failed_against=bool(side*st.failed<0),h4=float(side*st.t240_state) if np.isfinite(st.t240_state) else None)
        flows={k:dynamic(c,x['symbol'],x['side'],cut) for k,x in rows.items()}
        options,choices=assess(rows,model,flows)
        extras={k:v+'/immediate' if v else None for k,v in choices.items()}
        rng=np.random.default_rng(bound//300000)
        extras['random']=sorted(rows)[rng.integers(len(rows))]+'/immediate'
        p.update(discovery=dict(options=options,cut=cut),picks=dict(extras,K2=reference['picks']['K2']))
    technical=min((k+'/immediate' for k,f in p['forecasts'].items() if f['menu']['continuation']),default=None)
    picks=portfolios(p['picks']['K2'],technical,p['picks'])
    # Random comparison only at the same times the joint complement actually proposes an entry.
    picks['matched_random']=p['picks']['K2'] or (p['picks']['random'] if p['picks']['joint'] else None)
    seal=now()
    if any(not 0<=seal-f['broker']<=10000 for f in p['forecasts'].values()):return
    version='precision:complement:'+hashlib.sha256((SOURCE_HASH+parent).encode()).hexdigest()
    arms={v:{'trigger':seal} for v in picks.values() if v}
    p.update(model=version,picks=picks,complementary=True)
    c.execute('insert or ignore into scenario_menus values(?,?,?,?,?,null)',
              (version,bound,seal,json.dumps(p,allow_nan=False),json.dumps(arms)))
