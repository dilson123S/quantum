"""Generate the dated audit from closed books and the latest causally aligned receipts."""
import json
import sqlite3
from pathlib import Path
import numpy as np
import pandas as pd
from .quote_microstructure import OUT,PREVIOUS,scenario
from .scenario_study import FOLDS,epoch,DAY,M
from .feed import ROOT

def tab(df):
    def fmt(x):return f'{x:.3f}' if isinstance(x,(float,np.floating)) else str(x)
    return '\n'.join(['| '+' | '.join(map(str,df.columns))+' |','|'+'---|'*len(df.columns)]+['| '+' | '.join(map(fmt,r))+' |' for r in df.itertuples(index=False,name=None)])

def report():
    b=pd.read_csv(OUT/'books.csv');legs=pd.read_csv(OUT/'legs.csv');q=pd.read_csv(OUT/'quality.csv')
    sample=pd.read_pickle(OUT/'sample.pkl');cc=pd.read_csv(OUT/'features.csv')
    paired=[];rng=np.random.default_rng(2711);reg=[]
    for f,g in legs.groupby('fold'):
        wide=g.pivot(index='bound',columns='policy',values='net').fillna(0)
        for ref in ['A','B','D','F','K2','base']:
            a=wide.M1;v=wide[ref];daily=(a-v).groupby(a.index//DAY).sum();boot=rng.choice(daily,(5000,len(daily))).sum(axis=1)
            paired.append(dict(fold=f,ref=ref,delta=(a-v).sum(),lo=np.quantile(boot,.025),hi=np.quantile(boot,.975),
                new_wins=((a>0)&(v==0)).sum(),converted=((a>0)&(v<0)).sum(),sacrificed=((a<=0)&(v>0)).sum(),new_losses=((a<0)&(v>=0)).sum()))
        _,start,end=map(epoch,FOLDS[f]);z=sample[sample.original & sample.filled & sample.bound.between(start,end-125*M)].copy()
        z['hypothesis']=[scenario(x,x['side']) for x in z.to_dict('records')]
        z['pressure']=np.select([z.q60_move>0,z.q60_move<0,z.q60_move==0],['aligned','opposed','flat'],default='missing')
        for (hyp,press),u in z.groupby(['hypothesis','pressure']):
            reg.append(dict(fold=f,hypothesis=hyp,pressure=press,n=len(u),**u[['dir5','persist15','q25','dir1','mfe','mae1','net_r']].mean().to_dict()))
    paired=pd.DataFrame(paired);paired.to_csv(OUT/'incremental.csv',index=False);pd.DataFrame(reg).to_csv(OUT/'hypotheses.csv',index=False)
    c=sqlite3.connect((ROOT/'evolution26/results/shadow.sqlite3').as_uri()+'?mode=ro',uri=True)
    snapshots=pd.read_sql('select symbol,source,requested,received,event,status,value from micro_external order by received',c)
    stats=[];align=[]
    for r in snapshots.itertuples():
        if r.source not in ['depth','perp'] or r.status!='ok':continue
        l=c.execute('select broker,receipt,bid,ask from alpha_direct where symbol=? and receipt<=? and broker<=? order by broker desc limit 1',(r.symbol,r.received,r.received)).fetchone()
        if not l or r.received-l[0]>10000:continue
        x=json.loads(r.value);v=(float(x.get('bid',x.get('bidPx')))+float(x.get('ask',x.get('askPx'))))/2;d=(l[2]+l[3])/2
        pair=dict(symbol=r.symbol,source=r.source,receipt=r.received,deriv_broker=l[0],source_event=r.event,spot_or_perp=v,deriv=d,basis_bps=(v/d-1)*10000,rtt=r.received-r.requested,age_ms=r.received-r.event)
        for seconds in (5,15,60):
            target=r.received+seconds*1000
            future=c.execute('select bid,ask from alpha_direct where symbol=? and broker between ? and ? and receipt between broker and broker+10000 order by broker limit 1',(r.symbol,target,target+5000)).fetchone()
            if future:pair['next_'+str(seconds)]=(np.mean(future)/d-1)*10000
        align.append(pair)
    aligned=pd.DataFrame(align)
    aligned.to_csv(OUT/'alignment.csv',index=False)
    lead=[]
    if len(aligned):
        for (sym,src),g in aligned.groupby(['symbol','source']):
            g=g.copy();g['external_ret']=g.spot_or_perp.pct_change(fill_method=None);g['deriv_ret']=g.deriv.pct_change(fill_method=None)
            for horizon in ('deriv_ret','next_5','next_15','next_60'):
                if horizon not in g:continue
                pairs=g[['external_ret',horizon]].dropna()
                lead.append(dict(symbol=sym,source=src,target=horizon,n=len(pairs),correlation=pairs.corr().iloc[0,1] if len(pairs)>=3 and pairs.nunique().min()>1 else None))
    pd.DataFrame(lead).to_csv(OUT/'lead_lag.csv',index=False)
    for (s,k),g in snapshots.groupby(['symbol','source']):
        stats.append(dict(symbol=s,source=k,receipts=len(g),usable=g.status.eq('ok').sum(),median_rtt_ms=(g.received-g.requested).median(),median_age_ms=(g.received-g.event).median()))
    pd.DataFrame(stats).to_csv(OUT/'sources.csv',index=False)
    seals=c.execute("select seal,plan from scenario_menus where version like 'precision:micro:%' order by seal").fetchall()
    e=sqlite3.connect((ROOT/'evolution23/results/experience.sqlite3').as_uri()+'?mode=ro',uri=True)
    mem=e.execute("select state,count(*),sum(eligible) from experiences where source='quote_microstructure' group by state").fetchall()
    reviews=e.execute("select count(*) from impulse_reviews where source='quote_microstructure'").fetchone()[0]
    nb=b[(b.stress==1)&b['mode'].eq('natural')];bb=b[(b.fold==1)&(b.stress==1)&b['mode'].eq('same_B_time')]
    pl=pd.read_csv(OUT/'placebos.csv');ps=[]
    for f,g in pl.groupby('fold'):
        m=nb[(nb.fold==f)&(nb.policy=='M1')].iloc[0]
        ps.append(dict(fold=f,median=g.net.median(),p_random_ge_M1=(g.net>=m.net).mean()))
    sections=['# Quantum · Auditoría de microestructura y dirección',
    '## Decisión económica',
    'M1 continúa como candidato consultivo. El control lineal idéntico pierde 171,80 USD menos de ventaja relativa en P1 al añadir ticks (M1 menos control = −171,80 USD), y M1 gana 187,50 USD adicionales en P2. En ambos períodos la puntuación de la primera barrera favorable discrimina peor al añadir ticks. F supera económicamente a M1 en los dos períodos. La inestabilidad impide recomendar un sustituto.',
    '## Diseño y procedencia',
    f'Datos históricos reutilizados. {len(sample)} filas lado/instrumento en {sample.bound.nunique()} tiempos distintos, incluidos lados contrarios y propuestas sin ejecución. M1 se ajusta sobre las continuaciones técnicas naturales. P1 = 28 oct.–4 nov.; P2 = 18 nov.–1 dic., UTC. Entrenamiento anterior al inicio de la calibración heredada, con purga de 125 minutos. El tramo de calibración se dejó libre en este ajuste de hiperparámetros fijos. La grilla de evaluación económica es la histórica común. Los cuatro contratos comparten 8.000 USD iniciales por cartera, una plaza y límites de lotaje, margen y rachas. Se usan bid/ask Deriv, bracket original, siguiente tick ejecutable y costos explícitos modelados. El valor nominal de 30 minutos compara trayectorias; los horizontes direccionales son independientes del cierre. El DD es realizado. Todos los importes de la tabla son simulaciones históricas.',
    tab(nb[['fold','policy','fills','net','dd','pf','expect_r','dir15','q25']]),
    'P1 y P2 se identifican como 0 y 1. El control base emplea el mismo estimador y la misma selección que M1 omitiendo las nuevas cotizaciones. El control no lineal es boosting de profundidad limitada. No se seleccionó retrospectivamente como candidato.',
    tab(paired[paired.ref.isin(['A','F','K2','base'])]),'Intervalos descriptivos del 95 % mediante 5.000 remuestreos de días completos. Cada episodio con todos sus instrumentos y alternativas permanece agrupado. Los cambios de resultado incluyen el efecto del capital compartido. En placebos.csv constan 200 selecciones aleatorias con los mismos horarios y una plaza por menú. La frecuencia ejecutada puede variar por restricciones contractuales.',
    tab(pd.DataFrame(ps)),
    tab(b[b.policy.isin(['M1','B','F','K2'])&b['mode'].eq('natural')].pivot(index=['fold','policy'],columns='stress',values='net').reset_index()),
    '## Qué reciben los modelos',
    'A usa la continuación técnica y la prioridad original; B restringe la selección a la fase 2 del impulso; D añade el menor spread relativo entre esas alternativas; F ordena por expectativa histórica. K1 recibe estructura y pivotes de velas hasta H4; K2 recibe localización, impulso, costo relativo y contexto entre activos; K3 combina ambos. Los pivotes, momentum y volatilidad de OHLC son transformaciones de precios relacionados. Spread/SL es información de ejecución. Margen y lotaje limitan la cartera. La información económica posterior constituye las etiquetas, nunca entradas. Ninguno de esos modelos congelados recibía operaciones agresoras externas o profundidad. El Brier de K2 para dirección y su AUC próxima a 0,50 justifican separar dirección de recuperación de costos.',
    f'M1 utiliza ventanas de 5, 15, 30, 60, 180 y 300 segundos. Mide intensidad ascendente/descendente, movimiento, velocidad y aceleración, continuidad, desplazamiento de bid/ask, anchura y cambio del spread, recuperación, cruces repetidos del nivel inicial como aproximación a rechazo, concentración, tiempos, variación realizada y reversión intraventana. Calcula las variables hasta el cierre conocido. Un hueco >15 s o último tick >10 s deja sin valor las mediciones afectadas; se registran silencio, cobertura y edad. La presión representa cotizaciones. En P2 la mediana de la mayor correlación absoluta de Spearman entre cada variable nueva y las previas fue {cc[cc.fold==1].rho_abs.median():.3f}; ver features.csv. Redundancia baja tampoco garantiza información predictiva.',
    tab(q[q.symbol.eq('ALL')&q.target.isin(['dir1','dir5','dir15','dir30','dir60','q25'])&q.model.isin(['base','M1'])][['fold','model','target','n','auc','error','pred','observed']]),
    'quality.csv incluye 14 objetivos y resultados por instrumento. Error es Brier para probabilidades y error absoluto medio para variables continuas. La persistencia requiere desplazamiento favorable observado a 3, 5 y 15 minutos. MAE se mide durante el primer minuto y MFE hasta el cierre. La ausencia de dirección en una ventana con tick tardío figura como desconocida.',
    '## Qué explica el 69,7 % de B',
    'B selecciona un subconjunto de impulsos en fase 2. En P2 hubo 23 desplazamientos favorables de 33 observables a quince minutos, sobre 34 operaciones. Al restringir la comparación a los horarios en que B sí ejecutó, A y K2 también mejoran. La tabla describe selección condicionada a las ejecuciones de B. En el cruce exacto de instrumento, lado y hora se observa la misma trayectoria. No hay evidencia de que copiar el horario de B antes de conocer la señal conserve toda la frecuencia de F. En P1 B alcanzó solo 52,2 %. B_profile.csv separa ganadoras y perdedoras por edad, persistencia, eficiencia, localización, recorrido, spread e intensidad de ticks.',
    tab(bb[['policy','fills','dir15','q25','net']]),
    '## Escenarios y datos externos',
    'Las hipótesis previas de continuación alcista/bajista, rebote, reversión, ruptura sostenible/fallida, agotamiento y consolidación se etiquetan con estructura causal; una estructura ambigua conserva la categoría indeterminada. hypotheses.csv cruza esas hipótesis con presión alineada, opuesta o desconocida y mide recorrido, persistencia, barreras y expectativa. scenarios.csv describe el desenlace posterior de la taxonomía ya congelada. Una categoría con pocas observaciones no valida una política.',
    'El observador consulta OKX spot contra USDT y swaps perpetuos lineales USDT. Persiste hora del proveedor, solicitud, recepción, IDs de trades, cantidades agresoras, diez niveles agregados por lado, OI, financiación anunciada y bid/ask del perpetuo. El campo fundingTime es la hora del evento de financiación; se usa ts para disponibilidad. Los lotes de operaciones se solapan o tienen huecos; un CVD acumulado continuo solo sería válido deduplicando IDs y demostrando cobertura. Las liquidaciones no se incorporaron. Coinbase respondió al sondeo público, pero su licencia de datos restringe uso en modelos. Se excluyó su contenido de la captura y del ajuste. Uso de OKX limitado a investigación personal interna. [Condiciones Coinbase](https://www.coinbase.com/legal/market_data) · [Condiciones OKX](https://www.okx.com/en-gb/help/okx-api-agreement) · [Datos de mercado OKX](https://www.okx.com/docs-v5/en/).',
    f'En este corte hay {len(snapshots)} respuestas externas persistidas y {len(align)} pares con una cotización de Deriv ya recibida y de edad máxima 10 s. sources.csv muestra latencia y antigüedad por contrato y fuente; alignment.csv muestra diferencial relativo. Spot USDT y CFD USD tienen bases distintas. El muestreo rotativo limita la identificación de liderazgo a segundos. Aún se desconoce estabilidad, correlación predictiva y disponibilidad durante las pausas futuras del broker. No había muestras externas contemporáneas con hora de recepción verificable en los períodos de desarrollo. M2 y M3 permanecen en captura, sin P&L atribuible.',
    '## Captura, maduración y entrenamiento',
    f'M1 entrenado y congelado con huella {(OUT/"m1.sha256").read_text()}. Menús nuevos sellados: {len(seals)}. Estados persistidos en Experience Engine (estado, episodios, elegibles): {mem}. Revisiones prospectivas efectivas: {reviews}. Las predicciones persisten antes de la cotización de entrada; un menú sin operación conserva el pronóstico disponible. Los instrumentos simultáneos comparten episodio y la revisión usa anclas de dos horas, 60 bloques iniciales y luego 30 nuevos. Registro pendiente o maduro sin elegibilidad no acredita entrenamiento. Las alternativas nuevas carecen de autoridad operativa.']
    sections[1+1]=sections[2].replace('El control lineal idéntico pierde 171,80 USD menos de ventaja relativa en P1 al añadir ticks (M1 menos control = −171,80 USD), y M1 gana','Añadir ticks al control lineal restó 171,80 USD en P1 y aportó')
    new=pd.read_csv(OUT/'new_period.csv')
    cv=pd.read_csv(OUT/'new_coverage.csv')
    closed=cv[cv.state.str.startswith('unknown')].bound.nunique()
    legs=pd.read_csv(OUT/'new_legs.csv').pivot(index='bound',columns='policy',values='net').fillna(0)
    deltas=[]
    for ref in ['A','B','D','F','K2']:
        v=legs.M1;w=legs[ref];delta=v-w
        days=delta.groupby(delta.index//DAY).sum()
        boot=rng.choice(days,(5000,len(days))).sum(axis=1)
        deltas.append(dict(ref=ref,net=delta.sum(),lo=np.quantile(boot,.025),hi=np.quantile(boot,.975),new_wins=((v>0)&(w==0)).sum(),converted=((v>0)&(w<0)).sum(),sacrificed=((v<=0)&(w>0)).sum(),new_losses=((v<0)&(w>=0)).sum()))
    sections[3:3]=['## Comprobación temporal adicional del 2 al 9 de diciembre, UTC',
        f'Reconstrucción posterior a los períodos de ajuste con modelos fijos. Muestreo horario de 01:00 a 18:00 UTC, 144 ventanas de cartera y cuatro símbolos. Se apartaron {closed} horarios para todas las políticas por cotización inicial o trayectoria incompleta en al menos un instrumento. La selección de horarios completos introduce incertidumbre de cobertura. Diciembre ya era conocido en el proyecto; la prueba sigue siendo retrospectiva. Nuevos pronósticos sellados figuran aparte.',
        tab(new),tab(pd.DataFrame(deltas)),
        'M1 obtuvo una ganadora más que K2 y ganó 363,66 USD menos. B cayó a 44,7 % favorable al minuto quince. Esa variación respalda la interpretación de que su 69,7 % anterior dependía del período y del conjunto de oportunidades.']
    if seals:
        seal,raw=seals[0];pl=json.loads(raw)
        sections.append(f"Primer sello M1: {pd.to_datetime(seal,unit='ms',utc=True).tz_convert('America/Bogota')}. Elección virtual: {pl['picks'].get('M1')}.")
    sections.append('Para M2/M3 se implementó una revisión de ablación sobre el mismo brazo A y los mismos bloques de dos horas. Exige recepción causal reciente de las cinco fuentes, resultado económico virtual con cobertura y etiqueta direccional directa. Ajusta el primer 75 % cronológico y evalúa el tramo final. La prueba funcional verifica 59 bloques sin entrenamiento, primera revisión en 60 e idempotencia posterior; no constituye un entrenamiento con experiencias reales.')
    (OUT/'INFORME.md').write_text('\n\n'.join(sections)+'\n',encoding='utf8')
if __name__=='__main__':report()

