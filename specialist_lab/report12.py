"""Build report from completed books, with identification of optimistic reuse of 1.1."""
from pathlib import Path
import json
import pandas as pd
from .costs import OUT

ROOT=OUT.parent
def table(cols,rows):
    return '\n'.join(['| '+' | '.join(cols)+' |','|'+'---|'*len(cols)]+['| '+' | '.join(f'{v:.2f}' if isinstance(v,float) else str(v) for v in row)+' |' for row in rows])


def main():
    ind=pd.read_csv(OUT/'specialist_individual.csv')
    wf=ind[(ind.period=='walk_forward')&(ind.cost==1.)].sort_values('net_usd',ascending=False)
    books=pd.read_csv(OUT/'specialist_shared.csv')
    base=books[(books.period=='walk_forward')&(books.cost==1)].set_index('book')
    paired=pd.read_csv(OUT/'specialist_shared_mc.csv').query('cost==1').set_index('book')
    content=['# Quantum Specialist Lab 1.2','## Decisión',
      'B1-NE continúa como único ejecutor demo. El primer candidato para un futuro piloto es reversión a la media M30 en US Tech 100. Mantener primero observación sellada en sombra: el primer entrenamiento y los tres rebalanceos no identificaron especialistas bajo los criterios previos. Las trece combinaciones se eligieron con conocimiento de los resultados de 1.1. Por tanto, incluso el último trimestre forma parte de un histórico reutilizado.',
      'La propuesta de piloto, pendiente de revisión y autorización expresa, usaría un solo especialista y hasta 0,10 % de riesgo por entrada dentro del presupuesto agregado de 0,75 %. Los números siguientes usan los límites anteriores de 0,25 % y 0,75 %; el piloto reducido exigiría volver a verificar lotes y aporte incremental al presupuesto propuesto.',
      '## Especialistas y contribución a la cuenta compartida',
      'Enero–septiembre de 2026. Las columnas de operaciones y neto individual proceden del libro independiente. El incremento es la diferencia entre B1 más un especialista y B1 solo, con el mismo capital inicial de 10.000 USD. El intervalo bootstrap usa percentiles 5 y 95 de 10.000 remuestreos de bloques conjuntos de siete días. Incluye operaciones desplazadas por el presupuesto y por los conflictos de señal.',
      table(['Especialista','Ops. ind.','Neto ind. USD','PF ind.','Δ cartera USD','Δ al 200 % USD','P05/P95 Δ USD'],[
       [r.arm,r.n,r.net_usd,r.pf,base.loc['plus:'+r.arm,'delta_vs_b1_usd'],
        books.query("cost==2 and period=='walk_forward'").set_index('book').loc['plus:'+r.arm,'delta_vs_b1_usd'],
        f"{paired.loc['plus:'+r.arm,'delta_p05_usd']:.0f} / {paired.loc['plus:'+r.arm,'delta_p95_usd']:.0f}"] for r in wf.itertuples()]),
      '## Libros ejecutables en simulación',
      table(['Libro','Ops.','Neto USD','PF','DD ticks %','Por día calendario','Por jornada con ticks'],[[k,r.n,r.net_usd,r.pf,r.tick_dd_pct,r.per_calendar_day,r.per_market_day] for k,r in base.iterrows() if not k.startswith('plus:') or 'mean_reversion/M30/US Tech' in k]),
      'Los días con ticks se cuentan por fecha UTC; incluyen jornadas parciales. Los límites de lotaje, la concentración, las salidas y el drawdown generan diferencias no lineales. Los datos de margen, cola de órdenes y liquidez histórica no permiten afirmar que MT5 habría aceptado todas las operaciones.',
      '## Atribución de contexto y costos',
      'El control contextual compara políticas emparejadas sobre el mismo universo. Los resultados de los dos índices y los de Momentum M15 en los ocho activos se muestran por separado. La barrera de costos usa información disponible en la cotización de decisión y se evalúa contra la misma cartera sin barrera. El clasificador estima una probabilidad de falso rompimiento mediante una etiqueta indirecta de excursión favorable seguida de pérdida; el evento causal sigue sin confirmarse.',
      'En la comparación consultiva la unidad es una oportunidad hipotética por lote. Una orden límite necesita un cruce por un tick antes de 180 segundos. Los rechazos y las expiraciones computan como cero R por oportunidad. No se ha modelado posición en la cola. Los siguientes resultados agrupan los especialistas y el universo Momentum M15 sin duplicar claves; comparan reglas de ejecución en julio–septiembre, fuera de los libros de capital.',
      ]
    stress=books[(books.period=='walk_forward')&(books.book=='plus:mean_reversion/M30/US Tech 100')].sort_values('cost')
    attribution=pd.read_csv(OUT/'specialist_shared_attribution.csv').query("period=='walk_forward' and cost==1")
    content.extend([table(['Multiplicador de costos','Neto B1 + reversión M30 USD','Incremento sobre B1 USD'],
                          [[r.cost,r.net_usd,r.delta_vs_b1_usd] for r in stress.itertuples()]),
                    table(['Política evaluada','Control','Δ neto USD','P05 Δ USD','P95 Δ USD'],
                          [[r.treatment,r.control,r.net_incremental_usd,r.delta_p05_usd,r.delta_p95_usd] for r in attribution.itertuples()])])
    results=json.loads((OUT/'models/evaluation.json').read_text())['aggregate']
    content.extend(['### Selección sobre oportunidades históricas superpuestas',
                    table(['Modelo','Oportunidades','Aceptadas','Total R netas','R por aceptada','PF'],
                          [[name,r['n'],r['accepted'],r['total_r'],r['mean_net_r'],r['profit_factor']] for name,r in results.items()]),
                    'Los resultados en R suman oportunidades concurrentes. Para valorar la frecuencia y el dinero realizables con el presupuesto simulado se usan los libros de capital compartido.',
                    '### Comparación de tipos de entrada'])
    d=pd.read_pickle(OUT/'alternative_labels.pkl')
    rows=[]
    for pol,g in d.groupby('policy'):
        fill=g[g.status=='filled'];rows.append([pol,len(g),len(fill),sum(g.status=='expired'),sum(g.status=='cost_veto'),sum(~g.status.isin(['filled','expired','cost_veto'])),f"{g.r.fillna(0).mean():.4f}",f"{fill.immediate_r.mean()-g.immediate_r.mean():.4f}"])
    content+= [table(['Ejecución','Intentos','Fills','Vencidas','Veto costo','Otros sin fill','R por intento','Sesgo de selección¹'],rows),
               '¹ Diferencia entre el resultado inmediato en las señales finalmente llenadas y el resultado inmediato de todas las señales. Ayuda a detectar selección adversa sin confundirla con el efecto del nuevo precio.',
               '## Aprendizaje y operación',
               'La referencia de contracción por régimen, instrumento y estrategia se reconstruyó exactamente en 3.773 decisiones previas. La regresión logística y el árbol se ajustaron en ventanas temporales con calibración posterior y etiquetas maduras. Se guardan incertidumbre, magnitudes condicionales, probabilidad de acierto y costos esperados. La revisión usa 60 resultados hipotéticos maduros y 30 nuevos entre ajustes. Ninguna revisión concede autoridad sobre órdenes.',
               'El supervisor del laboratorio mantiene un observador MT5 separado, sin interfaz de envío de órdenes. Las recomendaciones prospectivas quedan selladas en SQLite antes del primer tick elegible de entrada. Las oportunidades rechazadas con cotización válida también producen etiquetas contrafactuales. Datos sin precio, sin contexto o fuera de plazo conservan su estado. Resultados históricos, hipotéticos y deals demo tienen almacenes diferenciados. El panel lee el estado de B1-NE sin modificarlo.',
               '[Panel del laboratorio](results/dashboard.html) · [Atribución del selector y del coste](results/specialist_shared_attribution.csv) · [Resultados de modelos](results/models/evaluation.json) · [Costos y ejecución por especialista](results/entry_policies.csv)']
    (ROOT/'INFORME_1_2.md').write_text('\n\n'.join(content)+'\n',encoding='utf8')

if __name__=='__main__':main()
