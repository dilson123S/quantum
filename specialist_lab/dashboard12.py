"""Read-only projection of the three separately stored research populations."""
from contextlib import closing
from datetime import datetime,timezone
from html import escape
from pathlib import Path
import csv
import json
import os
import sqlite3
import tempfile

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'results'
EVO=ROOT.parent/'evolution'/'results'
PRO=ROOT/'prospective'


def load(p):
    return json.loads(p.read_text(encoding='utf-8-sig')) if p.exists() else {}


def value(v):
    if v is None:return 'Pendiente'
    if isinstance(v,float):return f'{v:.3f}'
    if isinstance(v,(dict,list)):return json.dumps(v,ensure_ascii=False)
    return str(v)


def table(header,rows):
    def cell(v):return '<td>'+escape(value(v))+'</td>'
    return '<div class="scroll"><table><thead><tr>'+''.join('<th>'+escape(h)+'</th>' for h in header)+'</tr></thead><tbody>'+''.join('<tr>'+''.join(map(cell,row))+'</tr>' for row in rows)+'</tbody></table></div>'


def ro(path):
    return sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)


def parsed(v):
    if not v:return {}
    try:return json.loads(v)
    except (TypeError,ValueError):return {}


def render():
    now=datetime.now(timezone.utc)
    b=load(EVO/'observer.json')
    report=load(EVO/'reports'/('daily_'+str(now.date())+'.json')).get('activity',{}).get('demo',{})
    pro=load(PRO/'observer.json')
    info=[('Heartbeat B1-NE UTC',b.get('at_utc')),('PID',b.get('pid')),('Servidor',b.get('connection')),
          ('Posiciones de Evolution',b.get('evolution_positions')),('Equity USD',b.get('account',{}).get('equity')),
          ('Cierres demo hoy',report.get('closes')),('Neto demo hoy USD',report.get('net_usd')),('Límite agregado', '0,75 %')]
    with closing(ro(EVO.parent/'runtime/demo-live.sqlite3')) as c:
        exposure=c.execute("select sum(json_extract(packet,'$.risk')) from intents where state not in ('CLOSED','REJECTED')").fetchone()[0] or 0.
    info.append(('Reserva de riesgo de intenciones activas USD',exposure))
    body='<h1>Quantum Evolution 1.3</h1><p>Corte UTC '+now.isoformat(timespec='seconds')+'</p><h2>B1-NE · ejecución demo</h2>'+table(['Indicador','Último dato'],info)
    body+='<p><a href="../../evolution/results/dashboard.html">Panel operativo de Evolution</a></p><h2>Especialistas · observación hipotética</h2>'
    body+=table(['Estado del observador','Valor'],[(k,v) for k,v in pro.items() if not isinstance(v,(dict,list))] or [('Inicio','Pendiente de heartbeat')])
    registry=load(OUT/'models/registry.json')
    review=load(OUT/'models/daily_review.json')
    body+=table(['Aprendizaje local','Estado'],[('Referencia',registry.get('champion')),('Versión consultiva',registry.get('candidate')),('Challengers',registry.get('challengers')),('Última revisión diaria',review.get('status')),('Elegibles al corte de esa revisión',review.get('mature_hypothetical'))])
    db=PRO/'memory.sqlite3'
    if db.exists():
        from .models12 import review_db
        from .learning13 import diagnose
        eligibility=review_db(db,int(now.timestamp()*1000),assessment_only=True)
        body+=table(['Aprendizaje prospectivo','Ahora'],[('Maduras examinadas',eligibility['mature_examined']),('Elegibles ahora',eligibility['mature_hypothetical']),('Descartadas por integridad',eligibility['ineligible_ids']),('Comparación por versión',eligibility['prospective_by_version'])])
        with closing(ro(db)) as c:
            c.row_factory=sqlite3.Row
            records=c.execute('SELECT o.*,p.state,p.outcome FROM opportunities o LEFT JOIN paths p USING(id) ORDER BY o.sealed_ms DESC').fetchall()
        from collections import Counter
        stats={}; recent=[]; cash={}; decisions=Counter(); availability=Counter(); diagnostic_rows=[]
        for r in records:
            k=(r['symbol'],r['strategy'],r['minutes'])
            group=stats.setdefault(k,[0,0,0.,0,0,0.])
            group[0]+=1
            decisions[r["decision"]]+=1
            post=parsed(r['outcome']);pred=parsed(r['prediction']);cost=parsed(r['cost'])
            era='1.3' if 'decision_engine' in pred else '1.2'
            kind='inválida' if cost.get('error') else 'válida' if 'quote_ms' in cost else 'sin datos'
            availability[(era,r['symbol'],kind)]+=1
            if post:diagnostic_rows.append([r['symbol'],r['strategy'],post.get('diagnosis13') or diagnose(parsed(r['features']),post,cost)])
            net=post.get('r',post.get('net_r'))
            if isinstance(net,(float,int)):
                group[1]+=1; group[2]+=net
                bucket=cash.setdefault((r["symbol"],r["decision"]),[0,0.,0.,0.])
                bucket[0]+=1; bucket[1]+=post["gross"];bucket[2]+=post["net"];bucket[3]+=post["gross"]-post["net"]
                exp=pred.get('expected_r',pred.get('expected_net_r'))
                if isinstance(exp,(float,int)):group[3]+=int((exp>0)==(net>0));group[4]+=1
            if isinstance(cost.get('expected_cost_r'),(int,float)):group[5]+=cost['expected_cost_r']
            if len(recent)<12:recent.append([*k,r['decision'],r['state'],pred,cost,post])
        body+='<p>'+str(len(records))+' oportunidades registradas desde la puesta en marcha.</p>'
        body+=table(['Instrumento','Estrategia','Min','Oportunidades','Maduras','Σ neto R','Aciertos / evaluables','Σ costo previsto R'],[list(k)+[v[0],v[1],v[2],f'{v[3]} / {v[4]}',v[5]] for k,v in stats.items()])
        body+=table(['Decisión sellada','Total'],list(decisions.items()))
        body+=table(['Versión','Instrumento','Cotización al decidir','Oportunidades'],[list(k)+[v] for k,v in availability.items()])
        body+=table(['Instrumento','Estrategia','Diagnóstico tras el cierre'],diagnostic_rows[:30])
        body+=table(['Instrumento','Decisión original','Maduras','Bruto USD/lote','Neto USD/lote','Costos USD/lote'],[list(k)+v for k,v in cash.items()])
        body+='<h3>Últimas recomendaciones y diagnósticos</h3>'+table(['Instrumento','Estrategia','Min','Decisión','Maduración','Predicción y versión','Costos previstos','Resultado y costos modelados'],recent)
    body+='<h2>Evaluación histórica y entrenamiento</h2><p>Los resultados de archivo se calcularon sobre el histórico reutilizado de Q5. Los modelos son consultivos.</p>'
    ind=OUT/'specialist_individual.csv'
    if ind.exists():
        with ind.open(encoding='utf-8-sig',newline='') as f:
            rd=list(csv.DictReader(f))
        final=[r for r in rd if r['period']=='walk_forward' and float(r['cost'])==1]
        body+=table(['Especialista','Cierres','Bruto USD','Neto USD','Costos USD','Entradas / día','Entradas / jornada con ticks'],[[r['arm'],r['n'],round(float(r['gross_usd']),2),round(float(r['net_usd']),2),round(float(r['cost_usd']),2),round(float(r['per_calendar_day']),3),round(float(r['per_market_day']),3)] for r in final])
    trial=load(OUT/'pilot13_replay.json')
    body+='<h2>Qué está aprendiendo Quantum</h2><p>Comparación sobre histórico reutilizado. Los modelos se aplican al mismo especialista de reversión M30 y comparten capital con B1.</p>'
    body+=table(['Capital USD','Filtro','Operaciones','Neto USD','DD %','Pérdidas omitidas R¹','Beneficios descartados R¹'],[[r[k] for k in ('initial','policy','n','net','dd_pct','avoided_loss_r','rejected_profit_r')] for r in trial.get('rows',[])])
    body+='<p>¹ Oportunidades hipotéticas antes de asignar capital. La columna de neto aplica las restricciones compartidas.</p>'
    with closing(ro(EVO.parent/'runtime/demo-live.sqlite3')) as c:
        deals=c.execute("SELECT candidate,report FROM intents WHERE report IS NOT NULL").fetchall()
        armed=c.execute("SELECT 1 FROM controls JOIN authority ON controls.value=authority.login WHERE controls.key='nasdaq_m30_demo' AND authority.id=1").fetchone()
    body+=table(['Estrategia','Estado del piloto'],[['Reversión M30 · US Tech 100',b.get('pilot_m30','Pendiente de transición') if armed else 'En sombra']])
    with closing(ro(EVO/'memory.sqlite3')) as c:
        actual=c.execute("SELECT o.symbol,o.strategy,o.decision,o.reason,o.prediction,x.diagnostic FROM opportunities o LEFT JOIN outcomes x USING(id) WHERE o.origin='demo' ORDER BY o.decision_ms DESC LIMIT 12").fetchall()
    body+=table(['Instrumento demo','Estrategia','Decisión registrada','Motivo','Predicción sellada','Diagnóstico del cierre'],actual)
    for days in (1,7,30):
        closed=[(name,r) for name,s in deals if (r:=parsed(s)).get('state')=='CLOSED' and (now.timestamp()-days*86400)*1000 < (r.get('exit_time_ms') or 0)]
        body+=table([f'Demo últimos {days} días','Cierres','Neto USD','Comisión MT5','Swap MT5'],[[name,len(group),sum(r['diagnostics']['realized_net'] for r in group),sum(r['diagnostics']['commission'] for r in group),sum(r['diagnostics']['swap'] for r in group)] for name in sorted(set(n for n,_ in closed)|{'Global'}) for group in [[r for n,r in closed if name=='Global' or name==n]]])
    for p in sorted(OUT.rglob('*')):
        if p.suffix in ('.csv','.json','.md') and p.name!='dashboard.html':
            body+='<a class="file" href="'+escape(p.relative_to(OUT).as_posix(),quote=True)+'">'+escape(p.stem)+'</a> '
    html='<!doctype html><html lang="es"><meta charset="utf-8"><meta http-equiv="refresh" content="45"><meta name="viewport" content="width=device-width"><title>Quantum Evolution 1.3</title><style>body{max-width:1040px;margin:2em auto;padding:0 1em;background:#f9faf7;color:#173139;font:16px system-ui}h2{border-top:2px solid #377169;padding-top:.7em}td,th{text-align:left;border-bottom:1px solid #c9d6d1;padding:.55em;overflow-wrap:anywhere}table{border-collapse:collapse;width:100%}.scroll{overflow:auto}a{color:#135c52}.file{display:inline-block;padding:.55em}</style>'+body+'</html>'
    with tempfile.NamedTemporaryFile('w',encoding='utf8',delete=False,dir=OUT) as f:f.write(html)
    os.replace(f.name,OUT/'dashboard.html')

if __name__=='__main__':render()
