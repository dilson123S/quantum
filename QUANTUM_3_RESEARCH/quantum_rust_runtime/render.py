"""Genera HTML autosuficiente sin paquetes externos ni red."""
import html,csv,re
from pathlib import Path
P=Path(__file__).resolve().parent
def markup(s):
 s=html.escape(s)
 return re.sub(r'[*][*](.+?)[*][*]',r'<strong>\1</strong>',re.sub(r'\x60([^\x60]+)\x60',r'<code>\1</code>',s))
css="""*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:60px}body{margin:0;background:#f4f5f1;color:#19353c;font:16px/1.64 system-ui,sans-serif}main,header>div,nav>div{max-width:1120px;margin:auto;padding:0 26px}header{background:#0c3038;color:#fff;padding:41px 0}header p{color:#c8dcdc;max-width:720px;margin:6px 0}header b,.cap{letter-spacing:.16em;font-size:12px;color:#7ce5c4}h1{font-size:clamp(27px,4vw,45px);line-height:1.2;letter-spacing:-.04em;margin:14px 0}nav{position:sticky;top:0;background:#fff;border-bottom:1px solid #ddd;z-index:1}nav>div{display:flex;overflow:auto;gap:21px;padding-top:11px;padding-bottom:11px}nav a{white-space:nowrap;font-size:13px;font-weight:650;color:#195459;text-decoration:none}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;padding:24px 0 6px}.card,article{background:white;border:1px solid #d8e0dd;border-radius:13px}.card{padding:16px 19px;font-size:14px}.card b{display:block;font-size:28px;color:#00725b;letter-spacing:-1px}.card:last-child b{color:#9e4731}article{padding:clamp(18px,4vw,40px);margin:16px 0}h2{font-size:23px;letter-spacing:-.03em;line-height:1.3;margin:0 0 17px}p{max-width:86ch}article p:last-child{margin-bottom:0}.table{overflow:auto}table{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}td,th{border-bottom:1px solid #dbe7e3;text-align:right;padding:12px 10px;vertical-align:top}td:first-child,th:first-child,td:nth-child(2):last-child,th:nth-child(2):last-child{text-align:left}th{background:#eff4f2}code{font-size:.91em;background:#edf4f3;overflow-wrap:anywhere}small{color:#425e60}strong{color:#07574b}button{border:1px solid #ccdeda;background:#fff;border-radius:6px;padding:9px 16px;cursor:pointer;color:#19353c;font-weight:bold}button[aria-pressed=true]{background:#135850;color:#fff}figure{margin:16px 0;padding:16px;background:#f6f9f8;border-radius:10px}.bar{display:grid;grid-template-columns:minmax(74px,145px) 1fr 79px;align-items:center;font-size:13px;gap:9px;margin:10px 0}.bar b{text-align:right}.bar i{background:#27776f;height:12px;border-radius:3px}footer{padding:20px 0 70px;font-size:13px}@media print{body{font-size:11pt;background:#fff}nav,button{display:none}article{padding:14px 0;border:0}h2{break-after:avoid}table,figure,tr{break-inside:avoid}header{padding:0}header,header p,header b{color:#12464c}}"""
doc=['<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Quantum · Aislamiento operativo</title><style>'+css+'</style><header><div><b>QUANTUM / RUST RUNTIME V0.1</b><h1>Más evaluaciones, ninguna entrada adicional</h1><p>Estudio local de recepción, riesgo y ejecución · 18 dic 2026 · Bogotá</p><p>Solo lectura · Sin despliegue · Valoración hasta las 11:50</p></div></header>']
nav=['Decisión','Dependencias','Cobertura','Oro','Carteras','En vivo','Rendimiento','Pruebas','Conclusión']
doc.append('<nav><div>'+''.join(f'<a href="#s{i}">{s}</a>' for i,s in enumerate(nav))+'</div></nav><main><div class="cards">')
for n,s in [('403','pronósticos comprobados'),('+39','lecturas antes bloqueadas'),('0','entradas nuevas'),('−22,80 USD','diferencia cerrada de B en el archivo')]:
 doc.append(f'<div class="card"><b>{n}</b>{s}</div>')
doc.append('</div>')
idx=-1;table=False
for line in (P/'INFORME.md').read_text(encoding='utf8').splitlines():
 if table and not line.startswith('|'):
  doc.append('</table></div>');table=False
 if line.startswith('### '):
  doc.append('<h3>'+markup(line[4:])+'</h3>')
 elif line.startswith('## '):
  if idx>=0:doc.append('</article>')
  idx+=1;doc.append(f'<article id="s{idx}"><h2>{markup(line[3:])}</h2>')
  if idx==6:doc.append('<figure><figcaption>Tiempo por lote en microsegundos. Menor es mejor.</figcaption><div id="tabs"></div><div id="chart" aria-live="polite"></div><small>La mediana y los extremos corresponden al procesamiento local de datos ya descomprimidos.</small></figure>')
 elif line.startswith('|'):
  if line.startswith('|---'):continue
  tag='td' if table else 'th'
  if not table:doc.append('<div class="table"><table>');table=True
  doc.append('<tr>'+''.join(f'<{tag}>{markup(v.strip())}</{tag}>' for v in line.strip('|').split('|'))+'</tr>')
 elif line and not line.startswith('#'):doc.append('<p>'+markup(line)+'</p>')
doc.append('</article><footer>Quantum · Laboratorio local · Consulta los archivos CSV y el registro de pruebas incluidos en el ZIP para auditar las cifras.</footer></main>')
import json
with (P/'runtime_benchmark.csv').open(encoding='utf8') as f:bench=[x for x in csv.DictReader(f) if x['symbol']=='batch']
doc.append('<script>const rows='+json.dumps(bench)+""";
const tabs=document.querySelector('#tabs'),chart=document.querySelector('#chart');
for(const [k,label] of Object.entries({median_us:'Mediana',p95_us:'P95',p99_us:'P99',max_us:'Máximo'})){
const btn=document.createElement('button');btn.textContent=label;tabs.append(btn);btn.onclick=()=>{
for(const el of tabs.children) el.setAttribute('aria-pressed',String(el===btn));
chart.replaceChildren();const max=Math.max(...rows.map(r=>+r[k]));
for(const r of rows){const d=document.createElement('div');d.className='bar';const name=document.createElement('span'),bar=document.createElement('i'),val=document.createElement('b');name.textContent=r.runtime;bar.style.width=(100*r[k]/max)+'%';val.textContent=Number(r[k]).toLocaleString('es-CO');d.append(name,bar,val);chart.append(d)}
};}tabs.children[1].click();</script></html>""")
assert idx==8
(P/'Quantum_Rust_Runtime.html').write_text('\n'.join(doc),encoding='utf8')
