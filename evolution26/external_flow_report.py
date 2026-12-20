"""Reproducible paired audit of OKX receipts against executable Deriv quotes."""
import json,sqlite3
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score
from .external_flow import snapshot,HORIZONS
from .feed import ROOT
from .scenario_advisory import quotes
from .scenario_study import SPEC,M
from .pricing import settlement
from .alpha_fit import book
from .microstructure_report import tab

OUT=ROOT/'evolution23/results/reports/external_flow_20261210'

def report():
    OUT.mkdir(exist_ok=True)
    c=sqlite3.connect((ROOT/'evolution26/results/shadow.sqlite3').as_uri()+'?mode=ro',uri=True)
    c.execute('begin')
    menus=[];stress=[];delays=[]
    for seal,raw,armraw,res in c.execute("select seal,plan,arms,result from scenario_menus where version like 'precision:micro:%' order by seal"):
        p=json.loads(raw);arms=json.loads(armraw);op=[k+'/immediate' for k,v in p['forecasts'].items() if v['menu']['continuation']]
        def score(k,policy):
            leg=k.rsplit('/',1)[0]
            if policy=='K2':return p['precision']['forecasts'][k]['predictions']['K2']['q25']
            if policy=='M1':return p['microstructure']['predictions'][leg]['q25']
            if policy=='F':return p['forecasts'][leg]['F']
            return -p['forecasts'][leg]['context']['spread_r']
        m=dict(seal=seal,n=len(op),k2=p['picks']['K2'])
        for name in ('K2','M1','F','cheap'):
            # The precision comparator refreshes quotes after the parent references are frozen.
            ranked=sorted(op,key=lambda k:(-score(k,name),k))
            m[name]=p['picks'].get(name) if name!='cheap' else p.get('economic_audit',{}).get('cheap')
            m[name+'_reconstructed']=ranked[0] if ranked else None
            m[name+'_margin']=score(ranked[0],name)-score(ranked[1],name) if len(ranked)>1 else None
        m['A']=p['picks'].get('A');m['B']=p['picks'].get('B');m['D']=p['picks'].get('D')
        menus.append(m)
        for v in arms.values():
            if v.get('fill'):delays.append(v['fill']['receipt']-seal)
        leg=arms.get(m['k2'],{})
        if not p.get('economic_audit') or leg.get('state')!='sampled_direct' or len(stress)>=9:continue
        f=p['forecasts'][m['k2'].rsplit('/',1)[0]];s=f['symbol'];side=f['side'];sp=SPEC[s];q=leg['fill'];g=f['geometry'];end=seal+30*M
        t,b,a=np.array([(q['broker'],q['bid'],q['ask']),*quotes(c,s,q['broker'],end+15000)]).T
        gap=np.flatnonzero(np.diff(t)>15000);n=gap[0]+1 if len(gap) else len(t);t,b,a=t[:n],b[:n],a[:n]
        row=dict(bogota=pd.to_datetime(seal,unit='ms',utc=True).tz_convert('America/Bogota').strftime('%H:%M:%S'),symbol=s)
        for mult in [1,1.5,2]:
            mid=(b[0]+a[0])/2;px=mid+side*mult*((a[0]-b[0])/2+sp['point']);plan=dict(g,entry=px,mid=mid,fee=px*sp['trade_contract_size']*.00015*mult)
            adj=mid-side*(a[0]-b[0])*mult/2
            if min(side*(adj-g['stop']),side*(g['target']-adj))<max(sp['trade_tick_size'],sp['point']*sp['trade_stops_level']):
                row[str(mult)]=0;row['exit'+str(mult)]='inadmisible';continue
            z=settlement(plan,t,b,a,end,sp,mult)
            if z:
                row[str(mult)]=z['net']/((abs(px-g['stop'])+2*sp['point']*mult+px*.00015*mult)*sp['trade_contract_size'])
                row['exit'+str(mult)]=z['reason']
        stress.append(row)
    menus=pd.DataFrame(menus);stress=pd.DataFrame(stress)
    menus.to_csv(OUT/'coincidencias.csv',index=False);stress.to_csv(OUT/'costos.csv',index=False)
    delay=int(np.median(delays));obs=[]
    for sym,lo,hi in c.execute("select symbol,min(received),max(received) from micro_external group by symbol"):
        # Time-index available quotes by receipt. Require both broker and receipt after decision.
        tape=c.execute('select receipt,broker,bid,ask from alpha_direct where symbol=? and broker>=? and receipt>=broker and receipt-broker<=10000 order by receipt,broker',(sym,lo-20000)).fetchall()
        if not tape:continue
        receive,bt,b,a=np.array(tape).T
        for at, in c.execute("select received from micro_external where symbol=? and source='perp' and status='ok' order by received",(sym,)):
            x=snapshot(c,sym,at)
            if not x or not x['pressure']:continue
            side=np.sign(x['pressure']);i=receive.searchsorted(at+delay)
            while i<len(bt) and bt[i]<=at:i+=1
            if i>=len(bt) or receive[i]>at+delay+10000:continue
            pt=SPEC[sym]['point'];px=(a[i] if side>0 else b[i])+side*pt
            for h in HORIZONS:
                j=receive.searchsorted(at+h*1000)
                if receive[i]>=at+h*1000 or j<=i or j>=len(bt) or receive[j]>at+h*1000+5000 or bt[j]<=bt[i] or np.diff(np.r_[at,receive[i:j+1]]).max()>15000:continue
                mark=b[j] if side>0 else a[j];net=side*(mark-px)-pt-px*.00015
                obs.append(dict(symbol=sym,seal=at,block=at//7200000,h=h,wait_ms=receive[i]-at,age_ms=at-x['events']['trades'],side=side,pressure=x['pressure'],book=x['book'],basis=x['basis'],concentration=x['concentration5'],oi=x['oi_change'],direction=int(b[j]+a[j]>b[i]+a[i]),favorable=int(side*(b[j]+a[j]-b[i]-a[i])>0),net_bps=10000*net/px,elapsed=(receive[j]-at)/1000))
    obs=pd.DataFrame(obs);obs.to_csv(OUT/'anticipacion.csv',index=False)
    horizons=[]
    for h,g in obs.groupby('h'):
        horizons.append(dict(seg=h,n=len(g),bloques=g.block.nunique(),espera_ms=g.wait_ms.median(),tiempo_s=g.elapsed.median(),acierto=g.favorable.mean(),auc=roc_auc_score(g.direction,g.pressure) if g.direction.nunique()>1 else None,neto_pb=g.net_bps.mean(),rentables=(g.net_bps>0).mean()))
    horizons=pd.DataFrame(horizons);horizons.to_csv(OUT/'horizontes.csv',index=False)
    audit=menus[menus.n>=2];rank=[]
    for name in ['A','B','D','F','M1','cheap']:
        mask=audit[name].notna();pairs=audit[mask]
        rank.append(dict(control=name,doble_eleccion=len(pairs),coincide_K2=(pairs[name]==pairs.K2).sum(),margen_mediano=pairs[name+'_margin'].median() if name+'_margin' in pairs else None))
    learn=sqlite3.connect((ROOT/'evolution23/results/experience.sqlite3').as_uri()+'?mode=ro',uri=True)
    state=learn.execute("select source,state,count(*),sum(eligible) from experiences where source in ('quote_microstructure','external_flow') group by 1,2").fetchall()
    flow=[];economic=[];trajectory=[]
    for bound,seal,raw,armraw,res in c.execute("select bound,seal,plan,arms,result from scenario_menus where version like 'precision:flow:%' order by bound"):
        p=json.loads(raw);f=p['external_flow'];arms=json.loads(armraw)
        for name,k in p['picks'].items():
            leg=arms.get(k,{})
            flow.append(dict(bound=bound,seal=seal,policy=name,arm=k,k2=p['picks']['K2'],state='pending' if res is None else leg.get('state','wait'),net_r=leg.get('net_r'),processing_ms=seal-f['cutoff']))
            if leg.get('state')=='sampled_direct':
                sym,sd,_=k.split('/');q=leg['fill'];geo=p['forecasts'][sym+'/'+sd]['geometry'];sp=SPEC[sym];entry=q['entry'];unit=(abs(entry-geo['stop'])+2*sp['point']+entry*.00015)*sp['trade_contract_size']
                economic.append(dict(policy=name,bound=bound,symbol=sym,entry=entry,entry_ms=q['broker'],end=leg['outcome']['end'],unit=unit,net=leg['outcome']['net']))
                side=int(sd);end=leg['outcome']['end'];direct=quotes(c,sym,q['broker'],end)
                tape=np.array([(q['broker'],q['bid'],q['ask']),*direct]);t,b,a=tape.T
                rr=(side*((b if side>0 else a)-entry)-sp['point']-entry*.00015)*sp['trade_contract_size']/unit
                up=np.flatnonzero(rr>=.25);dn=np.flatnonzero(rr<=-.25)
                # Duration of longest observed contiguous positive net excursion, censored at exit.
                starts=np.where((rr>0)&~np.r_[False,rr[:-1]>0])[0];ends=np.where((rr>0)&~np.r_[rr[1:]>0,False])[0]
                trajectory.append(dict(bound=bound,policy=name,arm=k,net_r=leg['net_r'],mfe=max(0,rr.max()),mae=min(0,rr.min()),recover=rr.max()>0,
                    first25=bool(len(up) and (not len(dn) or t[up[0]]<t[dn[0]])),hit50=rr.max()>=.5,hit1=rr.max()>=1,hit15=rr.max()>=1.5,
                    seconds_positive=max((t[ends]-t[starts])/1000,default=0),exit=leg['outcome']['reason'],bracket_known=leg['outcome']['reason'] in ('SL','TP')))
    df=pd.DataFrame(flow);df.to_csv(OUT/'sellos.csv',index=False)
    if trajectory:pd.DataFrame(trajectory).to_csv(OUT/'trayectorias.csv',index=False)
    if len(df):
        closed=df[~df.state.isin(['pending','gap'])].copy()
        closed['net_r']=closed.net_r.fillna(0)
        ref=closed[closed.policy=='K2'][['bound','net_r']].rename(columns={'net_r':'baseline'})
        summary=[]
        for name,g in closed.merge(ref,on='bound').groupby('policy'):
            r=g.net_r;b=g.baseline
            summary.append(dict(policy=name,episodes=len(g),fills=g.state.eq('sampled_direct').sum(),new_wins=((r>0)&(b==0)).sum(),
                       converted=((r>0)&(b<0)).sum(),amplified=((r>b)&(b>0)).sum(),sacrificed=((r<=0)&(b>0)).sum(),new_losses=((r<0)&(b>=0)).sum(),
                       incremental=(r-b).sum(),expectancy=r.mean()))
        if summary:pd.DataFrame(summary).to_csv(OUT/'incremento.csv',index=False)
    if economic:
        ed=pd.DataFrame(economic);books=[]
        for pol,g in ed.groupby('policy'):
            net=book(g.sort_values('bound'));path=np.r_[0,net.cumsum()];books.append(dict(policy=pol,n=len(net),usd=net.sum(),dd=max(np.maximum.accumulate(path)-path),pf=net[net>0].sum()/-net[net<0].sum() if (net<0).any() else None))
        pd.DataFrame(books).to_csv(OUT/'carteras_parciales.csv',index=False)
    totals=stress[['1','1.5','2']].sum()
    stats=dict(menus=len(menus),no_op=int((menus.n==0).sum()),single=int((menus.n==1).sum()),multi=len(audit),external_menus=df.bound.nunique() if len(df) else 0,training=learn.execute("select count(*) from impulse_reviews where source in ('external_flow','k2_external_ablation','micro_external_ablation')").fetchone()[0])
    links=[]
    for h,g in obs.groupby('h'):
        for feature in ['pressure','book','basis','concentration','oi']:
            z=g.dropna(subset=[feature]);truth=z.direction if feature in ['pressure','book','basis'] else z.favorable
            if truth.nunique()>1:
                links.append(dict(h=h,feature=feature,n=len(z),auc=roc_auc_score(truth,z[feature]),rho_net=z[feature].corr(z.net_bps,method='spearman')))
    pd.DataFrame(links).to_csv(OUT/'fuentes_por_horizonte.csv',index=False)
    results=['# Quantum · Dirección y flujo externo',str(pd.Timestamp.now(tz='America/Bogota')),
    '## Coincidencias',str(stats),tab(pd.DataFrame(rank)),
    'La comparación usa opciones naturales de continuación de cuatro criptos. A elige por prioridad, K2 por la primera barrera, F por expectativa y M1 por su propia probabilidad. En coincidencias.csv se guardan el ganador independiente del ranking, la elección persistida y la distancia al segundo. F y K2 conservan decisiones del sello padre, por lo que su spread puede cambiar al refrescarse la cotización.',
    '## Estrés de las nueve señales originales',tab(stress),f"Totales unitarios: {totals.to_dict()}. Se ensancha el spread alrededor del punto medio, se incrementan comisión y deslizamiento, se comprueba el bracket original y se recalcula el denominador de riesgo. La cartera compartida base publicada solo pudo tomar dos de esas señales (+22,09 USD). Los valores unitarios no se suman al saldo demo.",
    '## Anticipación de OKX sobre Deriv',tab(horizons),
    f'Reconstrucción exploratoria a partir de recepciones archivadas. Ancla en la recepción del ticker perpetuo; lado según presión agresora spot conocida. Desde ese instante se espera {delay} ms (mediana observada hasta entrada virtual) y el primer bid/ask directo posterior. Salida al horizonte medido desde la recepción; si el horizonte expira antes de entrar se omite. Descuento de spread de ida/vuelta por lados ejecutables, un punto de deslizamiento por lado y comisión modelada de 0,015 %. Son precios observados con latencia simulada, no ejecuciones reales. Un pb es 0,01 % del precio. Los instrumentos y horizontes se solapan. La latencia del broker para una orden real sigue sin medirse aquí.',
    '## Interpretación y seguimiento',
    'El baseline de dirección a 1/5/15 min (AUC 0,525/0,518/0,512), +1R (0,528) y persistencia (0,469) justifica medir por separado. La presión firmada y su concentración apuntan al comienzo del movimiento; la evolución de profundidad, OI y prima perpetua son hipótesis para persistencia y recorrido. El volumen es una muestra de hasta 100 trades y las diferencias de profundidad son entre instantáneas. Una presión sin desplazamiento no demuestra absorción. El cambio de OI en USD también varía con el precio.',
    'Los sellos del mismo observador conservan entradas hipotéticas con la geometría Deriv original y un sello posterior común propio. M2_flujo exige presión y libro alineados con una hipótesis técnica causal. M3_flujo exige además movimiento directo alineado a 60 s. K2_direccion clasifica continuaciones con presión compatible; K2_contexto exige también compatibilidad del libro; K2_recorrido usa el retorno estimado de K2 dentro de ese conjunto. Son hipótesis preespecificadas. Antes de suficientes bloques, las probabilidades de magnitud y persistencia disponibles pertenecen a los modelos anteriores. Se conserva el pronóstico general incluso sin brazo admisible. Continuación, impulso, reversión con rechazo y ruptura tienen identificadores separados por escenario; agotamiento y ruptura fallida pueden coincidir y no añaden operaciones independientes.',
    f'Experience Engine (fuente, estado, episodios, elegibles): {state}. Revisión 60/30 por bloques de dos horas, con decisiones originales intactas. Los resultados virtuales, el diagnóstico retrospectivo por horizontes y los deals demo tienen procedencia separada. No hay evidencia suficiente para una promoción.']
    results.extend(['## Estado de los experimentos',
        'Las métricas de anticipación describen muestras seleccionadas con datos completos. La cobertura difiere entre horizontes. El costo medio por oportunidad no demuestra P&L de una cartera. En particular, una AUC superior a 0,50 en un horizonte puede coexistir con una pérdida neta media.',
        'El escenario de retroceso registra deterioro contra la continuación y el de mercado sin dirección conserva exposición cero. Las comparaciones que toman una entrada reutilizan la cotización, el presupuesto y el bracket de esa dirección. La localización en el tiempo es común: esta tanda puede identificar diferencias por lado e instrumento, pero no acredita una mejor elección del instante de ejecución. Las alternativas de retorno usan la expectativa de K2 como aproximación y todavía no disponen de un pronóstico externo validado de la duración del impulso. El cierre por horizonte de investigación deja censurado el desenlace posterior del bracket.',
        tab(df.groupby(['policy','state']).size().rename('n').reset_index()) if len(df) else 'Aún no se selló un menú de flujo.',
        f"En {len(audit)} menús con alternativas hubo {int((audit.K2!=audit.K2_reconstructed).sum())} discrepancias entre la elección K2 guardada y el máximo de su puntuación, y {int((audit.M1!=audit.M1_reconstructed).sum())} en M1. Coincidir en la primera posición no equivale a copiar una decisión."])
    (OUT/'INFORME.md').write_text('\n\n'.join(results)+'\n',encoding='utf8')
if __name__=='__main__':report()
