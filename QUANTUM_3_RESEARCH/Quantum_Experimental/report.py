from pathlib import Path
import csv,json,datetime as dt
from decimal import Decimal,ROUND_HALF_UP
L=Path(__file__).resolve().parent
R=L/'results';U=L.parent/'Quantum_Unrestricted_Lab'
rows={(v['sample'],v['model'],v['policy']):v for v in csv.DictReader((R/'portfolios.csv').open(encoding='utf-8-sig'))}
def fmt(x,n=2):
 if x=='':return '—'
 d=Decimal(x).quantize(Decimal(10)**(-n),rounding=ROUND_HALF_UP)
 return f'{d:,.{n}f}'.translate(str.maketrans('.,',',.'))
def table(headers,rs):
 return '\n'.join(['| '+' | '.join(headers)+' |','|---|'+'---:|'*(len(headers)-1)]+['| '+' | '.join(r)+' |' for r in rs])
mm=['Core','V1','P3','Logit','HybridV1','HybridP3'];pp=['A','Flexible','B','C','D']
def full(sample,models):
 return table(['Libro','Perfil','Cierres','G / P','Por sesión','Costes USD','Neto USD','USD por cierre','PF','DD %','Neto / DD'],[[m,p,r['n'],r['wins']+' / '+r['losses'],*[fmt(r[k]) for k in ['freq','cost','net','expectancy','pf','dd_pct','net_dd']]] for p in pp for m in models for r in [rows[sample,m,p]]])
def side(a,b):
 return table(['Libro','Perfil', 'Cierres previos','Neto previo USD','Cierres nuevos','Neto nuevo USD','Δ USD'],[[m,p,x['n'],fmt(x['net']),y['n'],fmt(y['net']),fmt(Decimal(y['net'])-Decimal(x['net']))] for p in pp for m in mm[-2:] for x,y in [(rows[a,m,p],rows[b,m,p])]])
controls=table(['Libro','Perfil','Riesgo consumido con techo USD','Neto con techo USD','Neto en estrés USD','DD en estrés %'],[[m,p,fmt(x['risk']),fmt(x['net']),fmt(y['net']),fmt(y['dd_pct'])] for p in pp for m in mm[-2:] for x,y in [(rows['weights1_cap',m,p],rows['weights1_stress',m,p])]])
forward=json.loads((R/'prospective_books.json').read_bytes())
previous=json.loads((U/'results/prospective_books.json').read_bytes())
(R/'prior_cut.json').write_text(json.dumps({k:previous[k] for k in ('through','books','issues','late','stalled')},indent=2))
local=lambda t:dt.datetime.fromtimestamp(t/1000,dt.timezone(dt.timedelta(hours=-5))).strftime('%d/%m/%Y %H:%M:%S')
assert forward['orders']==forward['terminal']==False
def summary(state):
 return table(['Libro','Decisiones','Propuestas valoradas','Admitidas','Abiertas al corte','Cerradas','Neto cerrado USD'],[[name,str(v['decisions']),str(v['proposals']),str(v['accepted']),str(v['unresolved']),str(v['closed']),fmt(v['net'])] for name,v in state['books'].items()])
s=f"""**Inicio experimental el {local(forward['from_ms'])} de Bogotá.** Cinta procesada hasta {local(forward['through'])}. Los conteos se repiten entre perfiles que reciben la misma fuente. Hay {forward['late']} evaluaciones tardías y {len(forward['issues'])} incidencias registradas en el corte nuevo.

{summary(forward)}

**Libros anteriores**, con origen y orden de servicio distintos. Corte del {local(previous['through'])}. Tardanzas acumuladas desde su propio inicio, {previous['late']}. Las operaciones de estos libros no se trasladan al nuevo experimento.

{summary(previous)}

Durante la preparación, el observador K0 retuvo temporalmente los cursores de Nasdaq y oro por revisiones tardías del proveedor. Ambos volvieron a avanzar sin intervención. Una interrupción o una evaluación tardía no se interpreta como rechazo económico ni como oportunidad perdida demostrada."""
template=(L/'INFORME.plantilla.md').read_text(encoding='utf-8-sig')
out=template.replace('@@CURRENT@@',full('weights1_reset',mm)).replace('@@ALL@@',full('all',mm)).replace('@@CONTROLS@@',controls).replace('@@CLOCK@@',side('legacy','all')).replace('@@FORWARD@@',s)
assert '@@' not in out and len(rows)==300
(R/'INFORME.md').write_text(out,encoding='utf8')
print(local(forward['through']),forward['observation_counts'],forward['books']['HybridP3_Flexible'],previous['books']['B'])

