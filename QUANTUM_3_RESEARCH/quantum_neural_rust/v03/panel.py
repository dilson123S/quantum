from pathlib import Path
import csv,json
R=Path(__file__).resolve().parent/'results'
def read(s):
 with (R/(s+'.csv')).open(encoding='utf8') as f:return list(csv.DictReader(f))
info={k:read(k) for k in ['daily_portfolio','portfolio_comparison','frequency_results','statistical_results','opportunity_cost','by_asset']}
info['status']=json.loads((R/'continuity.json').read_bytes())['status']
page="""<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Quantum · Competencia de NanoJev</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f5f6f4;color:#182c39;font:15px/1.5 system-ui}main,header>div{max-width:1130px;margin:auto;padding:24px}
header{background:#132c39;color:#fafafa}header>div{padding-block:34px}h1{font-size:clamp(28px,4.5vw,49px);line-height:1.1;letter-spacing:-.045em;margin:18px 0}header p{color:#c7d5d9;max-width:800px}small{letter-spacing:.12em;font-weight:700;color:#79decd}h2{font-size:21px;line-height:1.3;margin:0}h3{font-size:16px;margin:0}
section{background:white;padding:22px;margin-bottom:18px;border:1px solid #dce2e1;border-radius:12px}p{margin:10px 0}select{font:inherit;color:inherit;padding:8px 12px;border:1px solid #b3c4cb;border-radius:6px;background:white}label{font-size:14px}svg{width:100%;display:block;margin-top:12px}svg text{font:15px system-ui;fill:#556c75}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px}.line{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}.scroll{overflow:auto}table{width:100%;font-variant-numeric:tabular-nums;border-collapse:collapse;font-size:14px;white-space:nowrap}th,td{text-align:right;border-bottom:1px solid #e6ecec;padding:10px 8px}td:first-child,th:first-child{text-align:left;padding-left:1px}th{font-size:12px;color:#586f7a}tr:last-child td{border:0}.bad{color:#a23826}.good{color:#066d5d}.dot{display:inline-block;border-radius:50%;width:10px;height:10px;margin-right:6px}.note{font-size:13px;color:#4c626c}strong{font-weight:650}.tag{background:#ffe6b7;color:#613912;font-size:12px;font-weight:700;letter-spacing:.05em;padding:6px 10px;border-radius:5px}
@media(max-width:760px){main,header>div{padding:14px}.grid{grid-template-columns:1fr;gap:0}section{padding:15px}.scroll{max-width:100%}.grid section{min-width:0}svg text{font-size:23px}}
</style><header><div><div class="line"><small>QUANTUM NEURAL RUST　/　V0.3</small><span class="tag">SIN PROMOCIONES</span></div>
<h1>¿Cuándo conviene cambiar de modelo?</h1><p>En 84 sesiones, el selector P3 mejoró el neto de V1 en 405,10 USD. Toda la diferencia se produjo en el segundo período. El resultado todavía depende de Nasdaq y no supera la corrección por comparaciones múltiples.</p></div></header>
<main>
<section><div class="line"><h2>Beneficio neto acumulado · USD</h2><label>Comparar con V1　<select id="model"></select></label></div>
<p class="note" id="detail"></p><svg id="curve" viewBox="0 0 930 282" role="img" aria-label="Neto acumulado diario del sistema seleccionado y V1"></svg><div class="line"><div><span class="dot" style="background:#096e66"></span><b id="key"></b>　<span class="dot" style="background:#926924"></span>V1 congelado</div><span class="note">Cierres diarios · El eje vertical se adapta a la selección.</span></div></section>
<section><div class="line"><h2>Competición en Rust</h2><label>Período　<select id="sample"><option value="total">Mayo a agosto · 84 sesiones</option><option value="fold0">Mayo a junio · 41 sesiones</option><option value="fold1">Julio a agosto · 43 sesiones</option></select></label></div><div class="scroll" id="books"></div><p class="note">Capital simulado de 10.000 USD. Ganancias y pérdidas tras spread y cargos estimados. Los casos sin desenlace verificable no se suman. El estrés mantiene las decisiones y los lotes originales. Los DD se muestran en USD.</p></section>
<div class="grid"><section><h2>Atribución por instrumento</h2><div class="scroll" id="assets"></div><p class="note">Cartera completa del modelo seleccionado. Los aportes dependen del capital y los límites compartidos.</p></section><section><h2>Oportunidades frente a V1</h2><div class="scroll" id="missed"></div><p class="note">Coincidencia por identificación y dirección. El cambio de volumen de entradas comunes completa el neto.</p></section></div>
<section><h2>¿Cuánta incertidumbre queda?</h2><div class="scroll" id="tests"></div><p class="note">Diecinueve semanas de calendario. Intervalos puntuales con 10.000 réplicas por semanas comunes. P ajustada con Holm para las tres comparaciones. Ninguna supera el criterio conjunto.</p></section>
<div class="grid"><section><h2>Nasdaq fuera del período original</h2><p>En noviembre y diciembre de 2025, V1 perdió <strong>198,00 USD</strong> en 117 ventas. El control de momentum perdió 98,72 USD. En 79 pares contra ventas comparables, la diferencia media fue +0,116 R, con intervalo de −0,211 a +0,501 R.</p><p class="note">Reconstrucción con pesos posteriores. En mayo de 2026 V1 no entró con ninguna fuente. La cobertura pública alcanzó 16 de las 20 sesiones.</p></section>
<section><h2>Observación prospectiva</h2><p id="status"></p><p class="note">Corte del informe. El proceso de observación escribe el estado actual en prospective_status.json. No tiene autoridad para operar. Las etiquetas futuras se guardan por separado.</p></section></div>
<p class="note">Laboratorio local • Diciembre de 2026 • Datos históricos reutilizados • Ninguna operación de esta comparación se envió a la demo.</p></main>
<script>
const data=__DATA__,el=id=>document.getElementById(id),n=(x,d=2)=>x===''||x==null?'—':Number(x).toLocaleString('es-CO',{minimumFractionDigits:d,maximumFractionDigits:d}),money=x=>'<span class="'+(x<0?'bad':'good')+'">'+n(x)+'</span>';
function tbl(id,heads,rows){el(id).innerHTML='<table><thead><tr>'+heads.map(x=>'<th>'+x+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(e=>'<td>'+e+'</td>').join('')+'</tr>').join('')+'</tbody></table>'}
const full=data.portfolio_comparison;el('model').innerHTML=full.map(x=>'<option>'+x.system+'</option>').join('');el('model').value='P3';
function update(){
 const k=el('model').value,f=full.find(x=>x.system===k),o=data.opportunity_cost.find(x=>x.system===k);
 el('key').textContent=k;el('detail').textContent=k+'  ·  '+n(f.net)+' USD netos  ·  '+n(f.freq)+' operaciones valoradas por sesión  ·  '+n(f.floating_dd)+' USD de caída máxima flotante';
 function line(m){let a=[0];for(const x of data.daily_portfolio.filter(x=>x.system===m))a.push(a.at(-1)+Number(x.net));return a}
 let a=line(k),b=line('V1'),hi=Math.max(...a,...b),lo=Math.min(...a,...b),X=i=>108+i*9.45,Y=y=>15+221*(hi-y)/(hi-lo),path=l=>l.map((v,i)=>X(i)+','+Y(v)).join(' ');
 el('curve').innerHTML=[hi,0,lo].map(v=>'<path stroke="#d5dcde" d="M105 '+Y(v)+'H908"/><text x="98" y="'+(Y(v)+6)+'" text-anchor="end">'+n(v,0)+'</text>').join('')+'<path stroke="#a6b2bb" stroke-dasharray="5 4" d="M'+X(41)+' 15V238"/><polyline fill="none" stroke="#926924" stroke-width="3" points="'+path(b)+'"/><polyline fill="none" stroke="#096e66" stroke-width="3.5" points="'+path(a)+'"/><text x="108" y="269">Mayo</text><text x="495" y="269">Julio</text><text x="900" y="269" text-anchor="end">Fin de agosto</text>';
 tbl('assets',['Instrumento','Cierres','Ganó','Neto'],data.by_asset.filter(r=>r.system===k).map(r=>[r.symbol,r.n,r.wins,money(r.net)]));
 tbl('missed',['Movimiento','Cantidad','USD'],[['Ganadoras añadidas',o.added_wins,money(o.added_profit)],['Nuevas pérdidas',o.added_losses,money(-o.added_cost)],['Pérdidas evitadas',o.avoided_losses,money(o.saved)],['Ganancias sacrificadas',o.missed_wins,money(-o.sacrificed)],['Cambio de tamaño',o.shared,money(o.shared_sizing)],['Incremento neto','',money(o.delta)]]);
}
function books(){let z=el('sample').value,all=z==='total';tbl('books',['Modelo','Cierres','Sin resolver','Por día','Neto USD','PF','R media','DD realizado',...(all?['DD flotante','Estrés ×1,5']:[])],(all?full:data.frequency_results.filter(r=>r.sample===z)).map(r=>[r.system,r.n,r.unresolved,n(r.freq),money(r.net),n(r.pf),n(r.mean_r,3),n(r.dd),...(all?[n(r.floating_dd),money(r.stress_net)]:[])]))}
el('model').onchange=update;el('sample').onchange=books;books();update();
tbl('tests',['Política','Δ USD','Sin mejor semana','IC 95 % · USD/día','p ajustada'],data.statistical_results.map(r=>[r.system,money(r.delta),money(r.without_best_week),n(r.ci_low)+' a '+n(r.ci_high),n(r.p_holm,3)]));
const s=data.status;el('status').textContent='Corte UTC '+new Date(s.through).toISOString().slice(0,16).replace('T',' ')+' · '+s.candles.XAUUSD[2]+' de 74 velas H1 mínimas en oro. '+s.forecasts+' oportunidades con pronósticos sellados y '+s.mature_sides+' etiquetas maduras. Registros de Core separados del calentamiento.';
</script></html>"""
(R/'Quantum_Neural_Rust_V03.html').write_text(page.replace('__DATA__',json.dumps(info,ensure_ascii=False)),encoding='utf8')

