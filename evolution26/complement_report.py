"""Summarise immutable development results separately from live virtual evidence."""
import json
import sqlite3
import numpy as np
import pandas as pd
from .complement_study import OUT,PRIOR,ROOT,M
from .alpha_fit import book
from .microstructure_report import tab

def report():
    paths=pd.read_csv(OUT/'brackets.csv');selections=pd.read_csv(OUT/'decisiones.csv')
    books=pd.read_csv(OUT/'carteras.csv');strata=pd.read_csv(OUT/'escenarios.csv')
    candidates=pd.read_csv(PRIOR/'mechanisms.csv');u=pd.read_pickle(PRIOR/'universe.pkl')
    u=u[u.bound.isin(candidates.bound)];u['key']=u.symbol+'/'+u.side.astype(str)
    u=u.merge(paths,on=['key','bound']).dropna(subset=['net_r'])
    u['regime']=np.sign(u.h4*u.side);u['week']=pd.to_datetime(u.bound,unit='ms',utc=True).dt.strftime('%G-W%V')
    u['mid_failed']=u.mid_mfe_r<.25
    u['cost_limited']=(~u.mid_failed)&(u.hit25==0)
    period=u.groupby(['week','side']).agg(n=('key','size'),acierto=('direction','mean'),r=('net_r','mean')).reset_index()
    cases=u.groupby(['side','mid_failed']).agg(n=('key','size'),acierto=('direction','mean'),r=('net_r','mean'),room=('room_r','mean'),spread=('spread_r','mean'),mfe=('mfe','mean')).reset_index()
    cases.to_csv(OUT/'fallo_recorrido.csv',index=False)
    period.to_csv(OUT/'semanas.csv',index=False)
    closed=u[u.bracket_r_before_financing.notna()&~u.carry_unknown].copy()
    grouped=selections[selections.policy.isin([f'P{i}' for i in range(9)])].merge(u,on=['bound','key']).sort_values('bound')
    full=[];details=[]
    for policy,g in grouped.groupby('policy'):
        ok=g.bracket_r_before_financing.notna()&~g.carry_unknown
        h=g[ok].copy();h['net']=h.bracket_r_before_financing*h.unit;h['end']=h.end_bracket
        br=book(h);orig=book(g[ok])
        unknown=g.loc[~ok,'bound'];prefix=h[h.bound<unknown.min()] if len(unknown) else h
        pr=book(prefix)
        full.append(dict(policy=policy,complete=len(h),censored=len(unknown),fills_full=len(br),net_full=br.sum(),
            net30_paired=orig.sum(),verified_prefix_net=pr.sum(),verified_prefix_fills=len(pr),mean30=h.net_r.mean(),mean_sltp=h.bracket_r_before_financing.mean()))
        if policy in ('P0','P1','P7','P8','P4'):
            by=g[g.exclusive].merge(candidates[['bound','key','A','B','C','D','E','F']],on=['bound','key'])
            for r in by.itertuples():
                details.append(dict(policy=policy,bound=r.bound,key=r.key,mechanisms=''.join(m for m in 'ABCDEF' if getattr(r,m)),r=r.net_r,bracket=r.bracket,full_r=r.bracket_r_before_financing))
    full=pd.DataFrame(full);full.to_csv(OUT/'carteras_bracket.csv',index=False)
    pd.DataFrame(details).to_csv(OUT/'exclusivas.csv',index=False)
    reference=selections[selections.policy=='P1'].set_index('bound').key
    overlaps=[]
    for mechanism in 'ABCDEF':
        active=candidates[candidates[mechanism]].copy()
        ref=active.bound.map(reference)
        overlaps.append(dict(mechanism=mechanism,raw=len(active),same_key=(active.key==ref).sum(),
            different_key_same_hour=(ref.notna()&(active.key!=ref)).sum(),no_reference=ref.isna().sum(),
            exclusive_hours=active.loc[ref.isna(),'bound'].nunique()))
    pd.DataFrame(overlaps).to_csv(OUT/'coincidencias.csv',index=False)
    archive=pd.read_pickle(PRIOR/'universe.pkl');archive=archive[archive.bound.isin(candidates.bound)].copy()
    archive['key']=archive.symbol+'/'+archive.side.astype(str)
    # Draw on the same eight dates and hours, before joining priced outcomes.
    p4=selections[selections.policy=='P4']
    core=p4[p4.reference.notna()].merge(archive,on=['bound','key'])
    choices=[archive[archive.bound==b].sort_values('key') for b in p4.loc[p4.exclusive,'bound']]
    rng4=np.random.default_rng(2704);null=[]
    for seed in range(100):
        add=[pool.iloc[[rng4.integers(len(pool))]] for pool in choices]
        test=pd.concat([core,*add]).sort_values('bound')
        null.append(book(test[test.filled.eq(True)].dropna(subset=['net'])).sum())
    random4=pd.Series(null);random4.to_csv(OUT/'control_P4.csv',index_label='replica',header=['net'])
    trend=[]
    for s in archive.symbol.unique():
        bars=pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl')
        start=pd.to_datetime(archive.bound.min(),unit='ms',utc=True)
        stop=pd.to_datetime(archive.bound.max()+30*M,unit='ms',utc=True)
        sl=bars.loc[start:stop]
        trend.append(dict(symbol=s,first=start,last=stop,return_pct=100*(sl.close.iloc[-1]/sl.open.iloc[0]-1)))
    trend=pd.DataFrame(trend);trend.to_csv(OUT/'periodo_mercado.csv',index=False)
    admission=[]
    for p in ['P2','P3','P4','P5','P6','P7','P8']:
        base_name='P0' if p=='P7' else 'P1'
        both=grouped[grouped.policy.isin([p,base_name])].copy()
        # A common set of hours for comparing physical displacement.
        invalid=both.loc[both.bracket_r_before_financing.isna()|both.carry_unknown,'bound'].unique()
        both=both[~both.bound.isin(invalid)]
        both['net']=both.bracket_r_before_financing*both.unit;both['end']=both.end_bracket
        base_rows=both[both.policy==base_name];p_rows=both[both.policy==p]
        vb=book(base_rows);vp=book(p_rows);admitted=p_rows[p_rows.bound.isin(vp.index)&p_rows.exclusive]
        lost=0.;won=0.;count=0
        for q in base_rows[base_rows.bound.isin(vb.index.difference(vp.index))].itertuples():
            if ((admitted.entry_ms<=q.entry_ms)&(admitted.end>=q.entry_ms)).any():
                count+=1;lost+=max(0,vb[q.bound]);won+=min(0,vb[q.bound])
        admission.append(dict(policy=p,reference_displaced=count,profit_sacrificed=lost,loss_avoided=-won))
    pd.DataFrame(admission).to_csv(OUT/'desplazamiento_bracket.csv',index=False)
    rng=books[books.policy.str.startswith('random')].net
    base=books[books.policy.str.startswith('P')]
    gaps=pd.read_csv(OUT/'brechas.csv');gapstats=gaps.groupby('symbol').archive_interior.agg(total='size',con_ticks=lambda s:(s>0).sum(),sin_ticks=lambda s:(s==0).sum()).reset_index()
    pair=u[u.h4.notna()];bench=pair.groupby(np.sign(pair.h4)).agg(n=('key','size'),direction=('direction','mean'),net_r=('net_r','mean')).reset_index()
    case=json.loads((OUT/'ETH_2030.json').read_text())
    legs=pd.DataFrame(case['rows']);legs=legs[legs.source.notna()&legs.policy.isin(['joint','better'])]
    c=sqlite3.connect((ROOT/'evolution26/results/shadow.sqlite3').as_uri()+'?mode=ro',uri=True)
    mem=sqlite3.connect((ROOT/'evolution23/results/experience.sqlite3').as_uri()+'?mode=ro',uri=True)
    observed=c.execute("select count(*),max(seal) from scenario_menus where version like 'precision:complement:%'").fetchone()
    states=mem.execute("select state,count(*),sum(eligible) from experiences where version like 'precision:complement:%' group by state").fetchall()
    trained=mem.execute("select count(*) from impulse_reviews where version like 'precision:complement:%'").fetchone()[0]
    sections=['# Quantum · Evaluación económica de entradas complementarias',str(pd.Timestamp.now(tz='America/Bogota')),
      '## Resultado de ETHUSD', 'Venta virtual del 10 de diciembre, 20:30:20, hora de Bogotá. K2 requería continuación; el sello registró ruptura y reanudación, con continuación falsa. Compresión 0,813, aceleración direccional +0,249, eficiencia 1, ruptura estructural favorable y fase S2. Presión spot firmada a favor de la venta 0,889 (cuatro muestras), recorrido al obstáculo −0,599R y spread del sello 18,16 % de la distancia al stop. El modelo de escenario a 30 minutos estimaba −0,187R. SL 1462,90499 y TP 1438,69898. Esta mezcla de evidencia hacía plausible un desplazamiento bajista, pero cuestionaba su recorrido después de costos.',
      tab(legs.reindex(columns=['policy','source','horizon','state','entry','net_per_lot','r','fixed_mark_r','mfe_r','mae_r'])),
      'El retesteo compartió el brazo de mejor precio porque la reanudación ya estaba presente; es una sola trayectoria. Confirmación quedó sin entrada registrada. Una trayectoria censurada no produce etiqueta económica. El archivo ajustado se conserva aparte. ETH_2030.json se actualiza en el observador hasta el desenlace o la censura y el último horizonte.',
      '## Carteras P0–P8', 'Desarrollo reutilizado del 18 de noviembre al 1 de diciembre. 204 horas comparables, 8.000 USD iniciales, un puesto, riesgo 0,50 %, margen y límites originales. P0 continuación, P1 K2, P2 expansión, P3 reversión, P4 ruptura fallida, P5 continuación eficiente, P6 flujo, P7 técnica más conjunto y P8 K2 más conjunto. P5 es subconjunto de la referencia. En noviembre F carece de instantáneas externas causales.',
      tab(base[(base.source=='archivo')&(base.stress==1)][['policy','fills','wins','net','pf','dd','exclusive_fills','exclusive_wins','exclusive_losses','exclusive_net','delta']]),
      tab(base[base.source=='directo_modelado'].pivot(index='policy',columns='stress',values='net').reset_index()),
      f'Las 100 carteras de control conservan K2 y el horario de cada propuesta adicional de P8. Mediana {rng.median():.2f} USD; percentiles 5 y 95 de {rng.quantile(.05):.2f} a {rng.quantile(.95):.2f}. Las cinco ganadoras exclusivas de P8 pertenecen al conjunto completo de 16 exclusivas. Seleccionar las cinco por su resultado introduciría información posterior. La rejilla horaria excede el horizonte de 30 minutos: el desplazamiento por solapamiento físico vale cero en esta comparación. Capital y reducción por rachas sí afectan el tamaño y admisión posteriores. En carteras.csv missing_ref registra todas las ausencias de referencia y reference_resize_delta el efecto residual sobre las entradas comunes.',
      '## Dirección, escenario y coste de los errores',tab(period),tab(bench),tab(cases),
      f'De {len(u)} lados valorables, {int(u.mid_failed.sum())} no alcanzaron +0,25R de recorrido del punto medio; otros {int(u.cost_limited.sum())} lo alcanzaron en el punto medio pero no en el precio ejecutable neto. La primera categoría apunta a limitación del desplazamiento durante el horizonte; no identifica por sí sola una causa de dirección, fase o localización. Las tablas por semana y por régimen H4 son controles descriptivos, con ambos lados de cada hora dependientes. escenarios.csv contiene los desgloses por familia, estructura, fase, hora UTC, volatilidad, instrumento y mecanismo.',
      '## Horizonte frente al bracket',tab(full),
      f'{len(closed)} recorridos tienen primer toque de SL/TP valorable sin financiación interdiaria desconocida. net_full y net30_paired usan las mismas entradas disponibles en cada cartera y aplican ocupación del capital con su respectiva duración. Si hay datos censurados, ambas estimaciones de ese subconjunto pueden tener sesgo de selección. verified_prefix_net termina antes de la primera entrada de desenlace desconocido. Los máximos flotantes no se tratan como precio de salida.',
      '## Precios y cobertura',tab(pd.read_csv(OUT/'costos.csv')),tab(gapstats),
      'Los desfases se estimaron emparejando por milisegundo ticks directos y archivo MT5. El escenario directo_modelado aplica esos diferenciales actuales a las trayectorias históricas con SL y TP originales; no es una factura histórica. Comisión de ida y vuelta modelada al 0,015 % del nominal, deslizamiento modelado según tipo de salida y margen contractual. La latencia tabulada mide recepción del tick, no ejecución de una orden. La financiación de un bracket que cruce día queda como desconocida si no hay liquidación verificable. La combinación de muestreo puntual, procesamiento secuencial y falta de ticks en algunos contratos explica parte de las brechas. Un tick de archivo intermedio demuestra que el capturador no lo conservó en directo; no prueba por sí solo desconexión ni bloqueo SQLite. Se reutilizó la captura directa durante el intervalo ocioso del observador. Se requiere seguimiento posterior para medir la reducción.',
      '## Validación prospectiva',f'Menús P0–P8 sellados: {observed[0]}. Experience Engine por estado, total y elegibles: {states}. Revisiones de modelos ejecutadas para esta versión: {trained}. La revisión existente conserva 60 bloques iniciales y 30 adicionales. complement_paths conserva el cursor de cada bracket hasta toque o brecha, incluso si cambia el día. complement_equity reconstruye cada cartera con capital compartido y detiene el saldo verificable al primer episodio pendiente o censurado. Los datos reconstruidos del archivo no alimentan esos saldos.',
      '## Decisión','Dar prioridad prospectiva a P4 frente a P1 y al control aleatorio emparejado. Revisar atribución a cada exclusiva, ganadoras desplazadas y financiación real. El desarrollo reutilizado no autoriza promoción. La suma de todos los mecanismos no está respaldada por los resultados.']
    invoices=OUT/'costos_confirmados_MT5.csv'
    if invoices.exists():
        inv=pd.read_csv(invoices)
        sections+=['## Costos confirmados del piloto',tab(inv.groupby('symbol').agg(operaciones=('ticket','count'),comision_y_fee_usd=('commission','sum'),swap_usd=('swap','sum'),deslizamiento_adverso_mediano_precio=('adverse_entry_slip','median'),latencia_mediana_ms=('latency_ms','median')).reset_index()),
            'Solo se incluyen operaciones cerradas con todos los deals de entrada y salida conciliados. Estas liquidaciones pertenecen a operaciones demo previas. Los comparadores utilizan comisión y deslizamiento modelados, y una reconstrucción no genera una liquidación del broker.']
    fees=OUT/'sensibilidad_comision_observada.csv'
    if fees.exists():
        sections+=['### Sensibilidad a la comisión',tab(pd.read_csv(fees)),
            'Spread ajustado a la muestra directa al 100 %. Se aplica comisión cero en los tres instrumentos con liquidaciones de comisión cero. BTC conserva el supuesto original. Se mantiene el deslizamiento modelado y se vuelve a dimensionar cada entrada. El resultado sigue siendo una simulación.']
    paired=OUT/'bracket_spread_directo.csv'
    if paired.exists():
        sections+=['### Bracket con spread ajustado y comisión observada',tab(pd.read_csv(paired)),
            'Cada política se compara sobre sus propias entradas con primer toque verificable. El ejecutor virtual puede admitir menos señales cuando la posición dura más. Los candidatos censurados se cuentan aparte.']
    sections+=['## Atribución compartida',tab(pd.DataFrame(overlaps)),tab(pd.DataFrame(admission)),
               'El desplazamiento del bracket se atribuye únicamente cuando una exclusiva admitida seguía ocupando la plaza en el momento ejecutable de una referencia ganadora o perdedora. Comparación sobre horas con desenlace conocido para ambos libros.']
    sections+=['## Control específico de P4 y tendencia del período',
               f'Con las mismas ocho horas adicionales, 100 controles aleatorios produjeron mediana de {random4.median():.2f} USD y percentiles 5/95 de {random4.quantile(.05):.2f} y {random4.quantile(.95):.2f}. Control de desarrollo con costos de archivo, capital compartido y orden cronológico. Las tres exclusivas ganadoras de P4 fueron compras, dos de ETH y una de SOL, agrupadas en dos días UTC. Las dos ventas de P4 perdieron. Esta concentración limita la generalización.',
               tab(trend),'El movimiento acumulado entre extremos aporta contexto descriptivo. El régimen empleado para decidir se calculó antes de la entrada.']
    cursor=c.execute("select state,outcome from complement_paths where bound=1796952600000 and arm='ETHUSD/-1/immediate'").fetchone()
    if cursor and cursor[0]=='gap':
        gap=json.loads(cursor[1]);zone='America/Bogota'
        stamps=[pd.Timestamp(gap[k],unit='ms',tz='UTC').tz_convert(zone).isoformat() for k in ['last','next']]
        sections+=['## Límite de la evidencia directa de ETH',
            f"Primera discontinuidad de {(gap['next']-gap['last'])/1000:.3f} segundos, entre {stamps[0]} y {stamps[1]}. Coincide con la ventana de despliegue del observador. Se conserva la censura original. Las cifras posteriores de archivo_ajustado dependen de que el diferencial observado siguiera vigente durante la interrupción."]
    coverage=OUT/'cobertura_pareada.csv'
    if coverage.exists():
        sections+=['## Comprobación posterior del capturador',tab(pd.read_csv(coverage)[['window','symbol','direct','archive','gaps','with_archive_ticks','max_gap_s','receipt_p95_ms']]),
                   'Ventanas de 15 minutos del 10 de diciembre (19:50–20:05 y 20:47–21:02 Bogotá). Aumentaron las muestras directas de BTC y ETH. Persistieron huecos en SOL y XRP. La distinta actividad del mercado limita una inferencia causal sobre el efecto del cambio.']
    (OUT/'INFORME.md').write_text('\n\n'.join(sections)+'\n',encoding='utf8')
if __name__=='__main__':report()
