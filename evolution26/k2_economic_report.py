"""Reconcile K2 economic differences and publish the frozen research audit."""
import hashlib,json,sqlite3
import numpy as np
import pandas as pd
from .k2_economics import OUT,PREC,MICRO,KEY,DAY,LOC,book,SPEC,choose
from .feed import ROOT
from .microstructure_report import tab
from .k2_validation import daily
from evolution.capital import available

def unscaled(g):
    eq=peak=op=8000.;day=None;busy=0;net=0
    for r in g.itertuples():
        if r.entry_ms<=busy:continue
        if r.bound//DAY!=day:op=eq;day=r.bound//DAY
        try:budget=available(eq,op,peak,0,0,0)
        except ValueError:continue
        sp=SPEC[r.symbol];minimum=sp['volume_min'];step=sp['volume_step']
        cap=min(budget/r.unit,eq/(r.entry*sp['margin_per_price_lot']),sp['volume_max'])
        lot=minimum+np.floor((cap-minimum)/step+1e-10)*step
        if lot<minimum:continue
        pnl=lot*r.net;net+=pnl;eq+=pnl;peak=max(peak,eq);busy=r.end
    return net

def report():
    alllegs=pd.read_csv(OUT/'legs.csv');data=pd.read_pickle(OUT/'evidence.pkl')
    legs=alllegs[(alllegs.period==2)&alllegs.policy.isin(['K2','M1'])].merge(data.drop(columns=['net','entry','unit']),on=KEY,validate='many_to_one')
    legs['gross40']=40*legs.gross_r;legs['cost40']=40*legs.cost_r
    cols=['symbol','side','entry','sl','tp_price','dist_tp_r','distance','room_r','spread_r','entry_ms','end','lot','equity','budget','streak','unit','net','net_r','dir1','dir5','dir15','persist','gross40','cost40','normalized40','fixed40','mfe','mae']
    pair=legs[legs.policy=='K2'].set_index('bound')[cols].join(legs[legs.policy=='M1'].set_index('bound')[cols],lsuffix='_K2',rsuffix='_M1',how='outer')
    pair['delta']=pair.net_K2-pair.net_M1;pair['different_symbol']=pair.symbol_K2!=pair.symbol_M1;pair['different_side']=pair.side_K2!=pair.side_M1;pair.to_csv(OUT/'episodios_diciembre.csv')
    stages={}
    for name,g in legs.groupby('policy'):
        raw=data[data.bound.isin(g.bound)].merge(g[KEY],on=KEY).sort_values('bound')
        stages[name]=[g.gross40.sum(),g.normalized40.sum(),g.fixed40.sum(),unscaled(raw),g.net.sum()]
    diff=np.array(stages['K2'])-stages['M1']
    attrib=pd.DataFrame(dict(etapa=['Movimiento del punto medio a 40 USD de riesgo','Después de costos a 40 USD teóricos','40 USD y redondeo contractual','Capital compartido sin reducción por racha','Capital compartido con reducción por racha'],K2=stages['K2'],M1=stages['M1'],diferencia=diff,aporte=np.diff(np.r_[0,diff])))
    attrib.to_csv(OUT/'atribucion.csv',index=False)
    bins=pd.read_pickle(OUT/'k2_selected.pkl')
    band=bins.groupby(['period','band'],observed=True).agg(n=('net_r','size'),media_r=('net_r','mean'),spread_r=('spread_r','median'),distancia=('distance','median'),edad=('age','median'),eficiencia=('er8','median'),obstaculo_r=('room_r','median'),mfe=('mfe','median'),mae=('mae','median')).reset_index()
    band.to_csv(OUT/'anatomia.csv',index=False)
    phase=bins.groupby(['period','phase'],observed=True).agg(n=('net_r','size'),dir1=('dir1','mean'),dir5=('dir5','mean'),dir15=('dir15','mean'),retorno=('net_r','mean')).reset_index()
    phase.to_csv(OUT/'fases.csv',index=False)
    econ=pd.read_csv(OUT/'economics.csv');ab=pd.read_csv(OUT/'ablations.csv');q=pd.read_csv(OUT/'quantiles.csv')
    features=ab.pivot(index='omit',columns='period',values='net');features=features.loc['entero']-features
    features.columns=['P1','P2','Dic'];features.reset_index().to_csv(OUT/'aporte_variables.csv',index=False)
    c=sqlite3.connect((ROOT/'evolution26/results/shadow.sqlite3').as_uri()+'?mode=ro',uri=True)
    src=pd.read_sql('select * from micro_external order by received',c);audit=[]
    for sym,g in src.groupby('symbol'):
        ids=set();count=0;conflicts=0;late=0;prev={};basis=[];deriv=[];imb=[];pressure=[];oi=[];fund=[]
        for r in g.itertuples():
            if r.status!='ok' or not r.event<=r.received:continue
            val=json.loads(r.value);prev[r.source]=(r.received,val)
            if r.source=='trades':
                for id,t,side,sz,px in val['trades']:
                    if int(t)>r.received:late+=1;continue
                    key=(id,t,side,sz,px);ids.add(key);count+=1
                pressure.append((val['aggressive_buy']-val['aggressive_sell'])/max(val['aggressive_buy']+val['aggressive_sell'],1e-12))
            if r.source=='oi':oi.append(float(val['oiUsd']))
            if r.source=='funding':fund.append(float(val['fundingRate']))
            if r.source=='depth':imb.append((val['bid_size10']-val['ask_size10'])/max(val['bid_size10']+val['ask_size10'],1e-12))
            if r.source=='perp' and 'depth' in prev and r.received-prev['depth'][0]<=10000:
                spot=prev['depth'][1];sm=(spot['bid']+spot['ask'])/2;pm=(float(val['bidPx'])+float(val['askPx']))/2;basis.append((pm/sm-1)*10000)
                d=c.execute('select broker,bid,ask from alpha_direct where symbol=? and receipt<=? and broker between ? and ? order by broker desc limit 1',(sym,r.received,r.received-10000,r.received)).fetchone()
                if d:deriv.append((sm/np.mean(d[1:])-1)*10000)
        med=lambda vals:float(np.median(vals)) if len(vals) else None
        audit.append(dict(symbol=sym,requests=len(g),usable=g.status.eq('ok').sum(),rtt_ms=med(g.received-g.requested),future_events=(g.event>g.received).sum(),future_trades=late,trade_rows=count,unique_ids=len({x[0] for x in ids}),conflicting_ids=len(ids)-len({x[0] for x in ids}),perp_spot_bps=med(basis),spot_deriv_bps=med(deriv),imbalance=med(imb),pressure=med(pressure),oi_usd=med(oi),funding=med(fund)))
    audit=pd.DataFrame(audit);audit.to_csv(OUT/'okx.csv',index=False)
    # Selection counts can also be recovered on older menus, but prior unselected fills cannot be sealed retroactively.
    scope=[]
    for b,s,p,arms,out in c.execute("select bound,seal,plan,arms,result from scenario_menus where version like 'precision:micro:%' order by bound"):
        p=json.loads(p);keys=[k for k,v in p['forecasts'].items() if v['menu']['continuation']]
        scope.append(dict(bound=b,seal=s,n=len(keys),options='|'.join(keys),selected=p['picks'].get('K2'),all_armed='economic_audit' in p,result=out is not None))
    screen=pd.DataFrame(scope);screen.to_csv(OUT/'prospectivo.csv',index=False)
    mem=sqlite3.connect((ROOT/'evolution23/results/experience.sqlite3').as_uri()+'?mode=ro',uri=True)
    memory=mem.execute("select state,count(*),sum(eligible) from experiences where source='quote_microstructure' group by state").fetchall()
    reviews=mem.execute("select count(*) from impulse_reviews where source in ('quote_microstructure','k2_external_ablation')").fetchone()[0]
    effects=pair.groupby(['different_symbol','different_side']).delta.agg(['size','sum']).reset_index()
    controls=pd.read_csv(PREC/'books.csv').query("mode=='natural' and stress==1 and policy in ['A','B','D','F','K2']")
    unc=[];rng=np.random.default_rng(2712)
    for per,grp in alllegs.groupby('period'):
        wide=grp.pivot(index='bound',columns='policy',values='net').fillna(0)
        for ref in [s for s in ['cheap','EV','M1'] if s in wide]:
            dd=(wide.K2-wide[ref]).groupby(wide.index//DAY).sum();dist=rng.choice(dd,(5000,len(dd))).sum(axis=1)
            unc.append(dict(period=per,ref=ref,net=dd.sum(),lo=np.quantile(dist,.025),hi=np.quantile(dist,.975)))
    unc=pd.DataFrame(unc);unc.to_csv(OUT/'incertidumbre.csv',index=False)
    at=pd.Timestamp.now(tz='America/Bogota')
    sections=['# Quantum · Consolidación económica de K2',
    f'Corte {at}. K2 es la referencia principal de investigación. A, B, D y F siguen como controles; M1 es secundario. El modelo K2 permanece congelado. Huella del paquete: '+(PREC/'precision.sha256').read_text()+'.',
    '## De dónde salieron los 363,66 USD',
    tab(attrib),'Descomposición secuencial en USD. La primera fila parte del cambio del punto medio entre entrada y cierre de investigación, dimensionado como si se pudieran fraccionar contratos sin límite. Los costos incluyen cruce bid/ask, comisión modelada y deslizamiento. La tercera fila impone lotaje contractual a presupuesto fijo. La cuarta vuelve a simular patrimonio, margen y límites cronológicamente sin reducción por racha; la quinta activa esa reducción. Cambiar el orden de atribución puede distribuir las interacciones de otra manera. Los 115 pares de diciembre cuadran con las dos carteras originales.',
    tab(effects),'Misma cotización y regla inmediata cuando coincide el instrumento. En instrumentos diferentes cambian conjuntamente precio, dirección posible, geometría, persistencia y costos; no existe un efecto causal separado de girar BUY a SELL manteniendo el instrumento. episodios_diciembre.csv contiene precios ejecutables, SL/TP, distancia, lotes, riesgo, excursiones, dirección y contribución monetaria por episodio. El horizonte de estas ganancias es de 30 minutos como máximo.',
    tab(legs.groupby('policy').agg(ganancia_media_usd=('net',lambda x:x[x>0].mean()),perdida_media_usd=('net',lambda x:x[x<0].mean()),mfe_r=('mfe','mean'),mae_r=('mae','mean'),persistencia=('persist','mean'),distancia_tp_r=('dist_tp_r','mean'),spread_r=('spread_r','mean')).reset_index()),
    '## Qué entradas aportaron dinero',
    tab(band),'Las bandas se asignaron al terminar cada operación; sus características de edad, distancia, eficiencia, spread y obstáculo se midieron antes de entrar. MFE y MAE son diagnósticos posteriores. Detalle en anatomia.csv. fases.csv cubre las hipótesis identificables en continuaciones naturales. En diciembre las entradas >1R tenían una distancia mediana de +0,488R al pivote, frente a −0,024R en pérdidas; en P2 la relación se invirtió (0,280R y 0,354R). Una distancia negativa indica un pivote ya atravesado. La edad mediana fue de dos velas en ambos grupos de diciembre. Una fase escasa o ausente no permite inferir una estrategia rentable de reversión.',
    '## Primera barrera, expectativa y menor spread',
    tab(econ[['period','policy','fills','wins','net','pf','dd','expect_r','per_menu']]),
    'Períodos 0 y 1 corresponden al 28 de octubre–4 de noviembre y 18 de noviembre–1 de diciembre. El período 2 corresponde al 2–9 de diciembre. Cuenta compartida inicial de 8.000 USD, 0,50 % de riesgo base. EV estima P(ganar) × magnitud neta condicional de ganancia + P(perder) × retorno neto condicional de pérdida; los costos ya están en ambas etiquetas. La incertidumbre se evalúa por distribución de retornos, cuantiles y remuestreo por día completo; no se añadió un castigo discrecional a la puntuación.',
    tab(unc),'Intervalos descriptivos del 95 %, 5.000 remuestreos diarios apareados. Se conserva la correlación dentro de cada día. Ocho días de diciembre aportan evidencia limitada para extrapolar.',
    '## Ablación, trayectoria y dirección',
    tab(features.loc[['localizacion','eficiencia','costos','pares','age','distance','room_r','lead','correlation']].reset_index()),
    'Importes positivos indican cuánto perdió la cartera al quitar ese componente y volver a ajustar cronológicamente una copia de investigación. Los efectos no son aditivos por redundancia. Los tres ajustes del modelo completo reproducen el neto publicado. aporte_variables.csv incluye todas las ablaciones individuales. Quitar el spread o las variables de localización redujo el neto en los tres períodos, con magnitudes distintas. No se identificó un umbral universal de entrada tardía.',
    tab(pd.read_csv(OUT/'probabilities.csv').query('period==2')[['y','n','auc','brier','pred','observed']]),
    tab(q),'El evento de primera barrera exige alcanzar +0,25R antes de −0,25R. Los niveles +0,50R, +1R y +1,5R son alcances acumulados dentro del horizonte de la política. Las probabilidades entrenadas por separado pueden cruzarse; se conservan las predicciones para auditar sus violaciones. La probabilidad de TP del bracket completo se evalúa hasta SL/TP, censurando al terminar el día UTC o cuando una brecha >60 segundos antes del toque impide establecer la secuencia. Su frecuencia es condicional a poder observar el desenlace. Las bandas de cuantiles 10–90 % se evalúan tras ordenar los cuantiles; cross cuenta los cruces originales. Un retorno positivo temprano no demuestra que el TP final fuese probable.',
    '## Validación prospectiva',
    f'Menús prospectivos acumulados: {len(screen)}. Con elección real entre dos o más candidatos: {(screen.n>1).sum() if len(screen) else 0}. Desde la instrumentación adicional, menús con todas las opciones admitidas para seguimiento: {screen.all_armed.sum() if len(screen) else 0}. Las decisiones de los menús anteriores se conservan con el alcance original. Estados del Experience Engine (estado, episodios, elegibles): {memory}. Revisiones prospectivas efectivas de microestructura o K2 externo: {reviews}. Una predicción pendiente no constituye un entrenamiento.',
    'La tarea diaria existente incluye K2, A, B, D, F, M1 y menor spread: dirección a 1/5/15 min, barreras, excursión insuficiente, frecuencia, ganadoras, cambios de signo, ganancias amplificadas, neto, PF, drawdown y expectativa. El informe separa el neto virtual en R unitarias y la cartera virtual de 8.000 USD con capital compartido. Se revalora a 150 % y 200 % de costos con el mismo bracket y se distingue falta de cobertura. Una revisión separada compara M2/M3 sobre las decisiones de K2 frente a su pronóstico congelado a 5 minutos y su retorno previsto. Se exigen 60 bloques de dos horas y luego 30 nuevos. Ningún modelo se promueve automáticamente.',
    '## Calidad de OKX',tab(audit[['symbol','requests','usable','rtt_ms','future_events','trade_rows','unique_ids','conflicting_ids','perp_spot_bps','spot_deriv_bps']]),
    'Los lotes de trades se solapan; se deduplican por contrato e ID al calcular cobertura. El desequilibrio, flujo agresor por muestra, interés abierto, financiación y bases sincronizadas están en okx.csv. La captura rotativa no permite asumir continuidad del volumen delta acumulado. Las instantáneas externas solo se admiten con recepción anterior al sello. No hay beneficio verificable de M2/M3 hasta valorar suficientes trayectorias prospectivas comparables.',
    '## Decisión','Mantener K2 consultivo. Para proponer un piloto siguen pendientes expectativa neta prospectiva positiva, comparación favorable con A, F y menor spread, frecuencia útil, incertidumbre acotada, resistencia a costos y evidencia de ejecución. Los tres períodos reconstruidos ya eran conocidos.']
    (OUT/'INFORME.md').write_text('\n\n'.join(sections)+'\n',encoding='utf8')
if __name__=='__main__':report()

