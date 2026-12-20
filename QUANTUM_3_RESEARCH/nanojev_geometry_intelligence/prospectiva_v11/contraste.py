"""Comprobación aritmética aislada. Ninguna escritura en bases y ninguna señal simulada en la competición."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from competir import *
def replay(api):
    cfg=read(F)
    assert cfg['pins']==pins()
    with ro(R/'demo.sqlite') as d:
        old=d.execute('select r.ticket,r.terms,z.info,z.charges,z.net from reviews r join deals z using(ticket) where r.ticket in (700018,700019) order by r.ticket').fetchall()
    cases=[]
    assert len(old)==2
    for tk,raw,body,charges,net in old:
        rec=api.history(position=tk)
        x=json.loads(raw); arch=json.loads(body)
        assert rec and len(rec)==len(arch)==2
        for deal,saved in zip(rec,arch):
            assert deal.ticket==saved['deal'] and deal.position_id==tk and deal.time_msc==saved['ms']
            assert all(getattr(deal,k)==saved[k] for k in ('price','profit','commission','swap','fee','reason'))
        assert abs(sum(x.profit+x.swap+x.fee+x.commission for x in rec)-net)<1e-7
        assert x['side']==-1 and x['strategy']=='Z_NEURAL' and x['expert']=='V1'
        v=D(x['reference_lots']);px=D(x['executed_quote'])/100;sl=D(x['sl'])/100;fill=D(str(rec[0].price));close=D(str(rec[1].price))
        hist=dict(ticket=tk,symbol=x['symbol'],lots=float(v),sl=float(sl),tp=x['tp']/100,requested=float(px),fill=float(fill),closed=float(close),
            open_bogota=iso(rec[0].time_msc),close_bogota=iso(rec[1].time_msc),held_ms=rec[1].time_msc-rec[0].time_msc,reason=rec[1].reason,net=round(net,2),charges=charges)
        if tk==700018:
            assert rec[1].reason==4 and close>=sl and round(net,2)==-24.98
            hist.update(category='SL económico con fricción',risk_to_sl_at_quote=float((sl-px)*v),
                 adverse_entry=float((px-fill)*v),adverse_stop=float((close-sl)*v))
            assert round(sum(hist[k] for k in ('risk_to_sl_at_quote','adverse_entry','adverse_stop')),2)==-net
        else:
            with ro(R/'demo.sqlite') as db:assert db.execute('select reason from liquidar where ticket=?',(tk,)).fetchone()==('protection',)
            plan=size(api,x['symbol'],-1,x['quote'],dict(sl=x['sl'],tp=x['tp']),D(str(x['cap'])),D('9975.02'))
            assert D(plan['reference_lots'])==D('2.50') and D(plan['reserved_risk'])==D('24.330')
            risk_at_fill=(sl-fill+D('.02'))*D(plan['reference_lots']);assert risk_at_fill==D('24.050')
            hist.update(category='custodia por incidencia de ejecución',counterfactual_s4=plan,stress_effective=str(risk_at_fill))
        cases.append(hist)
    return cases
def contract(api):
    a=api.identity();cfg=read(F);start=cfg['seed']
    cap=s4.allowance(NS(balance=start['balance'],equity=start['balance']),start,[],SY[0],start['streak'])
    assert cap==D('18.70018125')
    checks=[]
    for sym in SY:
        api.spec(sym);c=TERMS[sym];deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            x=api.tick(sym)
            if x and 0<=now()-x.time_msc<2000 and 0<x.bid<x.ask:break
            time.sleep(.10)
        else:raise ValueError(('sin cotización vigente para el cálculo',sym))
        q=dict(source=x.time_msc,bid=round(x.bid*100),ask=round(x.ask*100));spread=q['ask']-q['bid']
        for side in (1,-1):
            px=q['ask'] if side==1 else q['bid'];kind=0 if side>0 else 1
            # Specimen dimensions, never used for scoring or trading.
            atr=max(800,2*(spread+c['level']))
            context0=dict(levels=[[px-side*atr*1.2,x.time_msc-1]],p90=spread)
            for m in MODES:
                g=geometry(m,px,side,atr,context0);sol=size(api,sym,side,q,g,cap,D(str(start['balance'])))
                sidequote=px+side*spread;stop=g['sl'];step=D(str(c['step']))
                vol=D(sol['reference_lots']);assert vol%step==0
                assert D(sol['s4']['adverse_entry'])*100==sidequote
                assert g['tp']==sol['tp']==px+side*((3*atr+1)//2) and stop==sol['sl']
                def cost(v):
                    raw=D(abs(sidequote-stop))*v*c['contract']/100
                    broker=-D(str(api.order_calc_profit(kind,sym,float(v),sidequote/100,stop/100)))
                    return max(raw,broker)+D(c['fee_ticks'])*v*c['contract']/100
                assert cost(vol)==D(sol['reserved_risk'])<=cap
                assert vol+step>D(str(c['max'])) or cost(vol+step)>cap
                mm=api.order_calc_margin(kind,sym,float(vol),sidequote/100)
                assert 0<mm<=float(sol['s4']['margin_required'])<=start['balance']
                checks.append(dict(symbol=sym,side=side,geometry=m,quote=q,volume=str(vol),reserved=str(cost(vol)),
                  cap=str(cap),stop=stop,target=g['tp'],margin=mm,spread=spread))
    assert len(checks)==40 and api.identity().server=='Deriv-Demo'
    return checks
if __name__=='__main__':
    sys.addaudithook(limit_io)
    api=reader()
    try:
        previous=replay(api);checks=contract(api)
        write(P/'contraste.json',dict(at=iso(now()),before=previous,valuations=checks,scope='prueba de cálculo contractual únicamente',orders=False))
        print('OK',len(checks),'valuaciones. Dos tickets anteriores conciliados.',[(v['ticket'],v['net'],v['category']) for v in previous])
    finally:api.close()
