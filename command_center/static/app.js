'use strict';
(() => {
const nav = {
 multimarket:['Plataforma multimercado','Multi-Market Overview','globe'],cryptoalpha:['Crypto Alpha Intelligence','Crypto Alpha Intelligence','chart'],crypto26:['Crypto Center','Crypto Center','chart'],
 synthetic26:['Synthetic Center','Synthetic Center','layers'],weekend26:['Inteligencia de fin de semana','Weekend Intelligence','clock'],
 overview:['Centro de comando','Command center','home'], terminal:['Terminal de trading','Trading terminal','terminal'],
 activity:['Actividad en vivo','Live activity','pulse'], radar:['Radar de oportunidades','Opportunity radar','radar'],
 market:['Mercado','Market intelligence','market'], strategies:['Estrategias','Strategy center','layers'],
 brain:['Quantum Brain','Quantum Brain','brain'], adaptive:['Adaptive Intelligence','Adaptive Intelligence','pulse'], decisions:['Explorador de decisiones','Decision explorer','branch'],
 memory:['Memoria y aprendizaje','Memory & learning','memory'], autopsy:['Autopsia de operaciones','Trade autopsy','scan'],
 assistant:['Quantum Assistant','Quantum Assistant','chat'], risk:['Risk Guardian','Risk Guardian','shield'],
 performance:['Rendimiento','Performance','chart'], research:['Laboratorio cuantitativo','Quantitative research','lab'],
 reports:['Informes','Reports','file'],health:['Infraestructura','System health','server'],
 settings:['Administración','Administration','settings'], presentation:['Presentación','Presentation','screen']
};
const groups=[['Multimercado','Multi-market',['multimarket','crypto26','cryptoalpha','synthetic26','weekend26']],['Operaciones','Operations',['overview','terminal','activity','radar','market','strategies']],['Inteligencia','Intelligence',['brain','adaptive','decisions','memory','autopsy','assistant']],['Análisis y control','Analytics & control',['risk','performance','research','reports','health']],['Espacio de trabajo','Workspace',['presentation','settings']]];
const paths={home:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',terminal:'M3 4h18v16H3z M6 9l3 3-3 3m6 0h5',pulse:'M2 13h5l3-9 4 16 3-9 2 2h3',radar:'M20 9a9 9 0 1 1-6-6 M16 10a5 5 0 1 0 1 4 M12 12l8-9',market:'M5 4v16m-2-11h4v6H3z M12 2v17m-2-14h4v6h-4z M19 6v16m-2-11h4v6h-4z',layers:'M2 8l10-5 10 5-10 5z M3 12l9 5 9-5 M3 16l9 5 9-5',brain:'M12 5c-3-5-8-1-7 2-4 1-4 6-2 8-1 4 4 7 7 4l2-2V5zm0 0c3-5 8-1 7 2 4 1 4 6 2 8 1 4-4 7-7 4l-2-2 M5 9l3 2m11-2-3 2',branch:'M6 4v16 M6 14c8 0 12-2 12-10 M3 5h6 M3 19h6 M15 5h6',memory:'M4 6c0-4 16-4 16 0s-16 4-16 0z M4 6v12c0 4 16 4 16 0V6 M4 12c0 4 16 4 16 0',scan:'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6 M6 14l4-5 4 5 4-4',chat:'M3 4h18v13H9l-5 4v-4H3z M7 9h10m-10 4h6',shield:'M12 2l8 4v6c0 4-4 8-8 10-4-2-8-6-8-10V6z M8 12l3 3 5-6',chart:'M3 3v18h18 M6 16l4-5 4 2 6-8',lab:'M8 3h8m-6 0v6l-6 10q-1 2 2 2h12q3 0 2-2L14 9V3 M7 15h10',file:'M5 2h9l5 5v15H5z M14 2v6h5 M8 12h8m-8 4h6',server:'M3 3h18v7H3z M3 14h18v7H3z M6 6h1m-1 11h1',settings:'M3 6h8m4 0h6 M3 17h3m4 0h11 M11 3h4v6h-4z M6 14h4v6H6z',screen:'M3 3h18v13H3z M12 16v4m-5 1h10',search:'M16 16l5 5 M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0',refresh:'M20 8a8 8 0 1 0 0 8 M20 3v6h-6',expand:'M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5',close:'M5 5l14 14m0-14L5 19',menu:'M3 6h18M3 12h18M3 18h18',arrow:'M4 12h14m-5-5 5 5-5 5',clock:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z M12 6v6l4 2',filter:'M3 4h18l-7 8v6l-4 3v-9z',external:'M14 3h7v7m0-7-10 10 M10 4H4v16h16v-6',copy:'M3 7h13v14H3z M8 3h13v13'};
const $=(s,node=document)=>node.querySelector(s);
const configKey='quantum.cc.preferences.v1';
let prefs={lang:'es',theme:'dark',zone:'UTC',refresh:30,alerts:true,widgets:{metrics:true,curve:true,quotes:true,account:true}};
try{const previous=JSON.parse(localStorage.getItem(configKey)||'{}');prefs={...prefs,...previous,widgets:{...prefs.widgets,...previous.widgets}}}catch{}
let view='overview', data=null, aux=null, generation=0, controller=null, polling=0, loading=false;
let filters={}, page=1, localSearch='', sortKey='', sortDesc=false, sectionPages={}, charts=[], graphs=[], rowsById=[], dialogVersion=0, slides=null, cacheStamp='', modalPayload=null;
const sectionSize=12,limit=50;
const t=(es,en)=>prefs.lang==='en'?en:es;
const title=id=>nav[id]?.[prefs.lang==='en'?1:0]||id;
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const icon=k=>`<svg aria-hidden="true" viewBox="0 0 24 24" class="ico"><path d="${paths[k]||paths.file}"/></svg>`;
const logo='<svg viewBox="0 0 48 48" fill="none" aria-hidden="true"><path d="m24 4 17 10v19l-17 10L7 33V14L24 4Z M24 12l10 6v11l-10 6-10-6V18l10-6Z M24 23l18 16" stroke="currentColor" stroke-width="2.7" stroke-linejoin="round"/></svg>';
const byId=i=>document.getElementById(i);
const num=v=>v!==null&&v!==''&&v!==undefined&&Number.isFinite(Number(v))?Number(v):null;
const fmt=(v,places=2)=>num(v)===null?'—':new Intl.NumberFormat(prefs.lang,{maximumFractionDigits:places,minimumFractionDigits:0}).format(Number(v));
const trKey={time:['Fecha','Time'],symbol:['Instrumento','Instrument'],source:['Fuente','Source'],strategy:['Estrategia','Strategy'],origin:['Ámbito','Scope'],profit:['Beneficio','Profit'],balance:['Balance','Balance'],equity:['Equity','Equity'],regime:['Régimen','Regime'],spread:['Spread','Spread'],age_ms:['Antigüedad (ms)','Age (ms)'],asof:['Fecha de corte','As of'],state:['Estado','State'],status:['Estado','Status'],net:['Neto','Net'],n:['Muestra','Sample'],win_rate_pct:['Acierto (%)','Win rate (%)'],drawdown:['Drawdown','Drawdown'],change_pct:['Variación (%)','Change (%)'],volatility_pct:['Volatilidad (%)','Volatility (%)'],fecha:['Fecha','Date'],nombre:['Nombre','Name'],función:['Función','Function'],estado:['Estado','State'],fuente:['Fuente','Source'],tipo:['Tipo','Type'],título:['Título','Title'],evidencia:['Evidencia','Evidence'],close:['Cierre','Close'],stage:['Etapa','Stage'],volume:['Volumen','Volume'],instrument:['Instrumento','Instrument']};
const keyLabel=k=>trKey[k]?.[prefs.lang==='en'?1:0]||String(k).replace(/_/g,' ').replace(/^./,c=>c.toUpperCase());
Object.assign(trKey,{
 sealed_ms:['Decisión sellada','Decision sealed'],decision_ms:['Decisión','Decision'],fill_ms:['Entrada','Fill'],
 action:['Acción','Action'],net_r:['Resultado neto (R)','Net return (R)'],tradable:['Operable','Tradable'],
 prob_tp:['Prob. de TP','TP probability'],prob_sl:['Prob. de SL','SL probability'],
 test_start_ms:['Inicio de evaluación','Test start'],entry_train:['Muestras de entrada','Entry samples'],
 exit_train:['Muestras de salida','Exit samples'],latest_entry_label:['Última etiqueta de entrada','Last entry label'],
 latest_exit_label:['Última etiqueta de salida','Last exit label'],unique:['Oportunidades únicas','Unique opportunities'],
 mature_hypothetical:['Trayectorias maduras','Mature hypothetical paths'],positive:['Positivas','Positive'],negative:['Negativas','Negative']
});
const policyNames={IMMEDIATE:'Entrar ahora',REJECT:'Rechazar',WAIT_CONFIRM:'Esperar confirmación',WAIT_PULLBACK:'Esperar retroceso',
 BETTER_PRICE:'Esperar mejor precio',REDUCE_RISK:'Reducir riesgo',HOLD:'Mantener',CLOSE:'Cerrar',CLOSE_PARTIAL:'Cerrar parcialmente',
 PROTECT:'Proteger beneficio',TRAIL:'Aplicar trailing stop',INVALIDATION:'Salir por invalidación',DETERIORATION:'Salir por deterioro'};
const timeText=(v,short=false)=>{if(v===null||v===undefined||v==='')return '—';const d=new Date(typeof v==='number'&&v<1e11?v*1000:v);if(!Number.isFinite(d.getTime()))return String(v);return new Intl.DateTimeFormat(prefs.lang,{...(short?{hour:'2-digit',minute:'2-digit'}:{year:'numeric',month:'short',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit'}),timeZone:prefs.zone,hour12:false}).format(d)};
const display=v=>v==null||v===''?'—':typeof v==='boolean'?(v?t('Sí','Yes'):t('No','No')):typeof v==='object'?JSON.stringify(v):String(v);
const arr=v=>Array.isArray(v)?v:[];
const isRecord=v=>v&&typeof v==='object'&&!Array.isArray(v);
const scope=()=>data?.source||'';
const sourceLine=d=>`<p class="source">${icon('clock')}<span>${esc([display(d?.source),timeText(d?.asof),prefs.zone].join(' · '))}</span></p>`;
const empty=(label=t('Sin registros en esta consulta','No records for this query'))=>`<div class="empty">${esc(label)}</div>`;
const panel=(name,body,extra='',symbol='')=>`<section class="panel"><div class="panel-head"><h2 class="inline">${symbol?icon(symbol):''}${esc(name)}</h2>${extra}</div>${body}</section>`;
const button=(action,label,symbol='')=>`<button type="button" data-action="${action}" ${symbol?`class="icon-btn" title="${esc(label)}" aria-label="${esc(label)}"`:''}>${symbol?icon(symbol):esc(label)}</button>`;
const store=()=>{try{localStorage.setItem(configKey,JSON.stringify(prefs))}catch{}};
function shell(){
 document.documentElement.lang=prefs.lang;document.documentElement.dataset.theme=prefs.theme;
 byId('sidebar').innerHTML=`<a class="brand" href="#overview" aria-label="Quantum Command Center">${logo}<span><b>QUANTUM</b><small>Command Center</small></span></a><nav class="nav-scroll" aria-label="${t('Módulos','Modules')}">${groups.map(([es,en,ids])=>`<div class="nav-heading">${t(es,en)}</div>${ids.map(id=>`<a class="nav-link ${view===id?'active':''}" href="#${id}" ${view===id?'aria-current="page"':''}>${icon(nav[id][2])}${esc(title(id))}</a>`).join('')}`).join('')}</nav><div class="rail-foot">${icon('server')} Quantum Evolution</div>`;
 const group=groups.find(g=>g[2].includes(view))||groups[0];
 byId('topbar').innerHTML=`<div class="crumb"><button class="icon-btn menu-btn" data-action="menu" aria-label="${t('Menú','Menu')}">${icon('menu')}</button><span>Quantum Evolution &nbsp; / </span><strong>${t(group[0],group[1])}</strong></div><div class="actions"><button class="search-btn" data-action="search">${icon('search')}<span>${t('Buscar','Search')}</span><kbd>Ctrl K</kbd></button>${button('global',t('Filtros globales','Global filters'),'filter')}${button('new-window',t('Abrir en otra ventana','Open in another window'),'external')}${button('fullscreen',t('Pantalla completa','Fullscreen'),'expand')}</div>`;
 byId('skip').textContent=t('Saltar al contenido','Skip to content');document.title=`${title(view)} · Quantum`;
}
async function get(name,query={},signal){
 const u=new URL('/api/'+name,location.origin);for(const [k,v] of Object.entries(query))if(v!==''&&v!=null)u.searchParams.set(k,v);
 const r=await fetch(u,{signal,cache:'no-store'});if(!r.ok)throw Error((await r.json().catch(()=>({}))).error||r.statusText);return r.json();
}
function route(){
 const requested=location.hash.slice(1).split('?')[0];view=Object.hasOwn(nav,requested)?requested:'overview';
 if(view==='presentation'&&!slides)slides={index:0};
 if(view!=='presentation')slides=null;
 document.body.classList.toggle('presenting',!!slides);menu(false);closeModal();page=1;sortKey='';localSearch='';sectionPages={};data=null;aux=null;cacheStamp='';shell();window.scrollTo(0,0);load();
}
const slideIds=['overview','brain','strategies','memory','risk','performance','research','decisions','health'];
const actualView=()=>slides?slideIds[slides.index]:view;
async function load(quiet=false){
 if(quiet&&(loading||document.hidden||document.querySelector('dialog[open], #main input:focus, #main select:focus, #main canvas:focus')||['settings','assistant'].includes(view)))return;
 const id=actualView(),token=++generation;controller?.abort();controller=new AbortController();const {signal}=controller;
 if(id==='settings'){loading=false;data={};shell();render();return}
 if(!quiet&&!data)byId('main').innerHTML=pageHead()+`<div class="empty" role="status">${t('Cargando fuentes…','Loading sources…')}</div>`;
 loading=true;
 try{
  const endpoint=id;
  const query={...filters,page,limit};if(id==='assistant')query.q=filters.assistantQ||'';delete query.assistantQ;
  const extraView=id==='terminal'?'market':id==='overview'?'activity':null;
  const [d,extra]=await Promise.all([slides?get('presentation',{slide:id},signal):get(endpoint,query,signal),!slides&&extraView?get(extraView,{...query,limit:id==='overview'?4:limit},signal).catch(()=>null):Promise.resolve(null)]);
  if(token!==generation)return;
  const stamp=JSON.stringify([d,extra]);if(quiet&&stamp===cacheStamp)return;cacheStamp=stamp;
  data=d;aux=extra;render();
 }catch(e){if(token!==generation||e.name==='AbortError')return;
  if(data&&quiet){const el=byId('live-state');if(el)el.textContent=t('Reconectando · último corte visible','Reconnecting · last snapshot shown');return}
  data=null;byId('main').innerHTML=pageHead()+`<div class="error" role="alert">${t('Fuente desconectada','Source disconnected')}<small>${esc(e.message)}</small><p>${button('refresh',t('Reintentar','Retry'))}</p></div>`;
 }finally{if(token===generation)loading=false}
}
function pageHead(){
 const id=actualView(), group=groups.find(g=>g[2].includes(id));
 return `<div class="page-head"><div><div class="eyebrow">${esc(slides?t('Presentación ejecutiva','Executive presentation'):t(group[0],group[1]))} &nbsp; / &nbsp; Quantum Evolution${data?.version?' '+esc(data.version):''}</div><h1>${esc(title(id))}</h1>${data?.asof?`<div class="summary-line" id="live-state">${t('Corte','As of')} ${esc(timeText(data.asof))} · ${esc(prefs.zone)}</div>`:''}</div><div class="controls">${id==='overview'&&data?`<span class="pill ${data.online===true?'ok':'warn'}"><i class="dot ${data.online===true?'ok':'warn'}"></i>${data.online===true?t('Conectado','Connected'):t('Estado sin confirmar','Unconfirmed status')}</span>`:''}${button('refresh',t('Actualizar','Refresh'),'refresh')}${id!=='settings'?button('export',t('Exportar','Export'),'file'):''}</div></div>`;
}
function menu(open){document.body.classList.toggle('nav-open',open);byId('shade').hidden=!open}
function note(msg){if(!prefs.alerts)return;byId('notice').textContent=msg;clearTimeout(note.timer);note.timer=setTimeout(()=>{byId('notice').textContent=''},3200)}
const preferred={overview:['symbol','regime','age_ms'],brain:['nombre','estado','autoridad','arquitectura','versión'],market:['symbol','close','change_pct','volatility_pct','regime','spread','bar_utc'],autopsy:['symbol','strategy','origin','state','decision','reason','sealed_ms'],decisions:['symbol','strategy','origin','state','decision','reason','sealed_ms'],research:['título','tipo','fecha','fuente'],reports:['título','tipo','fecha','fuente'],terminal:['symbol','candidate','state','side','volume','fill_price','current','float_usd'],performance:['origin','source','unit','n','net','win_rate_pct','pf','expectancy_r','dd']};
function register(row,kind='row'){return rowsById.push({row,kind})-1}
preferred.decisions=['time','sealed_ms','symbol','strategy','clasificación','motivo','procedencia','registros'];
preferred.autopsy=['time','symbol','strategy','procedencia','regime','neto_r'];
preferred.adaptive=['time','symbol','strategy','procedencia','recomendación','acción_ejecutada'];
function properties(obj){
 if(!isRecord(obj))return `<pre class="document">${esc(display(obj))}</pre>`;
 return `<dl class="properties">${Object.entries(obj).map(([k,v])=>`<dt>${esc(keyLabel(k))}</dt><dd>${v&&typeof v==='object'?`<pre>${esc(JSON.stringify(v,null,2))}</pre>`:esc(display(v))}</dd>`).join('')}</dl>`;
}
function cell(k,v){
 if(v==null)return '<span class="quiet">—</span>';
 if(/^(prob_|.*_probability$)/.test(k)&&num(v)!==null)return esc(fmt(v*100,1)+' %');
 if(['action','acción','recomendación'].includes(k)&&prefs.lang==='es'&&policyNames[v])return esc(policyNames[v]);
 if(/(?:^time$|^fecha$|_utc$|(?:at|sealed|end|signal|entry|decision|fill|start)_ms$|^latest_(?:entry|exit)_label$)/.test(k)&&Number.isFinite(new Date(v).getTime()))return esc(timeText(v));
 return esc(typeof v==='number'&&!Number.isInteger(v)&&['adaptive','autopsy'].includes(actualView())?fmt(v,4):display(v));
}
function table(rows,kind='row',key='',cols=[]){
 if(!rows?.length)return empty();
 const records=rows.map(r=>isRecord(r)?r:{valor:r});
 let keys=[...new Set(records.flatMap(Object.keys))];
 const chosen=cols.filter(k=>keys.includes(k));keys=[...chosen,...keys.filter(k=>!chosen.includes(k)&&!['id','referencias'].includes(k))].slice(0,8);if(!keys.length)keys=['id'];
 const current=key?Math.min(sectionPages[key]||1,Math.ceil(records.length/sectionSize)):1;
 const list=key?records.slice((current-1)*sectionSize,current*sectionSize):records;
 return `<div class="table-scroll"><table><thead><tr>${keys.map(k=>`<th scope="col">${key?esc(keyLabel(k)):`<button data-sort="${esc(k)}">${esc(keyLabel(k))}${sortKey===k?(sortDesc?' ↓':' ↑'):''}</button>`}</th>`).join('')}</tr></thead><tbody>${list.map(r=>`<tr class="selectable" tabindex="0" data-row="${register(r,kind)}" aria-label="${esc(t('Ver detalle','View details')+' '+display(r.symbol||r.nombre||r.título||r.id||Object.values(r)[0]))}">${keys.map(k=>`<td title="${esc(display(r[k]).slice(0,1300))}">${cell(k,r[k])}</td>`).join('')}</tr>`).join('')}</tbody></table></div>${key&&records.length>sectionSize?`<div class="panel-foot">${current} / ${Math.ceil(records.length/sectionSize)} <span><button data-section="${esc(key)}" data-delta="-1" ${current===1?'disabled':''}>‹</button> <button data-section="${esc(key)}" data-delta="1" ${current*sectionSize>=records.length?'disabled':''}>›</button></span></div>`:''}`;
}
function chartPanel(name,points,type='equity',markers=[]){
 const id=charts.push({points:arr(points),type,markers})-1;
 const keys=type==='candles'?['open','high','low','close']:type==='realized'?['cumulative_net']:['equity','balance'];
 const valid=arr(points).filter(p=>keys.some(k=>num(p[k])!==null));charts[id].points=valid;
 const legend=type==='candles'?'OHLC · EMA 8 · ATR 14':type==='realized'?t('Resultado acumulado','Cumulative result'):'<i class="swatch"></i>Equity &nbsp; <i class="swatch alt"></i>Balance';
 return panel(name,valid.length?`<div class="chart-box"><div class="legend">${legend}</div><canvas class="chart" id="chart-${id}" tabindex="0" role="img" aria-label="${esc(name)}"></canvas><div class="chart-info" id="readout-${id}"></div></div><div class="panel-foot"><span>${valid.length} ${t('observaciones','observations')}</span><span>${t('← → para inspeccionar','← → to inspect')}</span></div>`:empty(t('Sin observaciones para este instrumento o período','No observations for this instrument or period')),valid.length?`<select data-chart-range="${id}" aria-label="${t('Rango del gráfico','Chart range')}"><option value="0">${t('Todo','All')}</option>${[24,60,120].filter(n=>n<valid.length).map(n=>`<option value="${n}">${n} ${type==='candles'?t('velas','bars'):t('muestras','samples')}</option>`).join('')}</select>`:'',type==='candles'?'market':'chart');
}
let observers=[];
function attachCharts(){
 for(const ob of observers)ob.disconnect();observers=[];
 charts.forEach((spec,i)=>{
 const canvas=byId('chart-'+i);if(!canvas)return;
 const ctx=canvas.getContext('2d'),read=byId('readout-'+i),range=$(`[data-chart-range="${i}"]`);let selected=null,windowSize=0,offset=0,geometry=null;
 function draw(){
 const width=canvas.clientWidth,height=canvas.clientHeight;if(width<4)return;
 const dpr=window.devicePixelRatio||1;canvas.width=Math.round(width*dpr);canvas.height=Math.round(height*dpr);ctx.setTransform(dpr,0,0,dpr,0,0);
 const css=getComputedStyle(document.documentElement);const col=v=>css.getPropertyValue('--'+v).trim();
 const n=windowSize||spec.points.length,end=spec.points.length-offset,points=spec.points.slice(Math.max(0,end-n),end);if(!points.length)return;
 const candle=spec.type==='candles',keys=candle?['low','high']:spec.type==='realized'?['cumulative_net']:['equity','balance'];
 const values=points.flatMap(p=>keys.map(k=>num(p[k])).filter(v=>v!==null));if(!values.length)return;
 let lo=Math.min(...values),hi=Math.max(...values);const pad=(hi-lo)*.12||Math.max(Math.abs(lo)*.0002,.001);lo-=pad;hi+=pad;
 const top=15,bottom=height-28,left=8,right=width-(width<380?54:69);const step=(right-left)/Math.max(1,points.length);
 const x=j=>left+step*(j+.5),y=v=>bottom-(v-lo)*(bottom-top)/(hi-lo);geometry={p:points,x,step,left};
 ctx.font='10px "Segoe UI",sans-serif';ctx.lineWidth=1;ctx.textBaseline='middle';ctx.textAlign='left';
 for(let j=0;j<5;j++){const py=top+(bottom-top)*j/4;ctx.strokeStyle=col('line');ctx.setLineDash([2,4]);ctx.beginPath();ctx.moveTo(left,py);ctx.lineTo(right,py);ctx.stroke();ctx.setLineDash([]);ctx.fillStyle=col('quiet');ctx.fillText(fmt(hi-(hi-lo)*j/4,Math.abs(hi-lo)<1?5:2),right+5,py)}
 function plot(k,color,fill=false){
 const valid=points.map((p,j)=>[j,num(p[k])]).filter(v=>v[1]!==null);if(!valid.length)return;
 const trace=()=>{ctx.beginPath();valid.forEach(([j,v],idx)=>idx?ctx.lineTo(x(j),y(v)):ctx.moveTo(x(j),y(v)))};
 if(fill&&valid.length>1){const grad=ctx.createLinearGradient(0,top,0,bottom);grad.addColorStop(0,col('violet')+'48');grad.addColorStop(1,col('violet')+'01');trace();ctx.lineTo(x(valid.at(-1)[0]),bottom);ctx.lineTo(x(valid[0][0]),bottom);ctx.closePath();ctx.fillStyle=grad;ctx.fill()}
 trace();ctx.lineWidth=k==='balance'?1.5:2.2;ctx.strokeStyle=color;ctx.setLineDash(k==='balance'?[5,4]:[]);ctx.stroke();ctx.setLineDash([]);
 if(valid.length===1){ctx.beginPath();ctx.fillStyle=color;ctx.arc(x(valid[0][0]),y(valid[0][1]),3,0,Math.PI*2);ctx.fill()}
 }
 if(candle){for(const [j,p] of points.entries()){if(['open','close','high','low'].some(k=>num(p[k])===null))continue;const color=col(p.close>=p.open?'green':'red');ctx.strokeStyle=color;ctx.fillStyle=color;ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(x(j),y(p.low));ctx.lineTo(x(j),y(p.high));ctx.stroke();const w=Math.max(1,step*.65);ctx.fillRect(x(j)-w/2,Math.min(y(p.open),y(p.close)),w,Math.max(1,Math.abs(y(p.close)-y(p.open))))}
 plot('ema8',col('accent'));
 for(const m of spec.markers){
   const price=num(m.price);if(price===null||price<lo||price>hi)continue;
   ctx.lineWidth=1;ctx.strokeStyle=col('gold');ctx.fillStyle=col('gold');
   if(m.time){
     const at=Date.parse(m.time),j=points.findIndex(p=>at>=Date.parse(p.time)&&at<Date.parse(p.time)+900000);
     if(j<0)continue;
     ctx.beginPath();ctx.arc(x(j),y(price),3,0,2*Math.PI);ctx.fill();
   }else{
     ctx.setLineDash([3,4]);ctx.beginPath();ctx.moveTo(left,y(price));ctx.lineTo(right,y(price));ctx.stroke();ctx.setLineDash([]);
     ctx.fillText(m.label,left+3,y(price)-6);
   }
 }
 }else if(spec.type==='realized'){plot('cumulative_net',col('accent'),true)}else{plot('equity',col('accent'),true);plot('balance',col('green'))}
 ctx.fillStyle=col('quiet');ctx.textAlign='left';ctx.fillText(timeText(points[0].time,true),left,height-10);if(points.length>1){ctx.textAlign='right';ctx.fillText(timeText(points.at(-1).time,true),right,height-10)}
 selected=selected==null?null:Math.max(0,Math.min(points.length-1,selected));const idx=selected??points.length-1,p=points[idx];
 if(selected!==null){ctx.strokeStyle=col('muted');ctx.setLineDash([3,4]);ctx.beginPath();ctx.moveTo(x(idx),top);ctx.lineTo(x(idx),bottom);ctx.stroke();ctx.setLineDash([])}
 read.textContent=`${timeText(p.time)} · `+(candle?['open','high','low','close']:keys).map(k=>`${candle?k[0].toUpperCase():keyLabel(k)} ${fmt(p[k],candle?5:2)}`).join('   ');
 if(candle){
   const start=Date.parse(p.time);
   const labels=spec.markers.filter(m=>m.time&&Date.parse(m.time)>=start&&Date.parse(m.time)<start+900000).map(m=>m.label);
   read.textContent+=' · EMA 8 '+fmt(p.ema8,5)+' · ATR 14 '+fmt(p.atr14,5)+(labels.length?' · '+[...new Set(labels)].join(' / '):'');
 }
 }
 range.onchange=()=>{windowSize=Number(range.value);offset=0;selected=null;draw()};
 canvas.onpointermove=e=>{if(!geometry)return;selected=Math.floor((e.clientX-canvas.getBoundingClientRect().left-geometry.left)/geometry.step);draw()};
 canvas.onpointerleave=()=>{selected=null;draw()};
 canvas.onkeydown=e=>{if(!['ArrowLeft','ArrowRight'].includes(e.key)||!geometry)return;e.preventDefault();const d=e.key==='ArrowLeft'?-1:1;const target=(selected??geometry.p.length-1)+d;if(target<0&&offset+geometry.p.length<spec.points.length)offset++;if(target>=geometry.p.length&&offset>0)offset--;selected=target;draw()};
 const ob=new ResizeObserver(draw);ob.observe(canvas);observers.push(ob);draw();
 });
}
function metric(label,value,unit='',tooltip='',tone=''){return `<div class="metric" title="${esc(tooltip||label)}"><label>${esc(label)}</label><strong class="${tone}">${esc(value)}</strong><small>${esc(unit)}</small></div>`}
function timeline(rows){return rows.length?`<div class="timeline">${rows.map(r=>`<button class="event" data-row="${register(r,'event')}"><i class="dot"></i><span><b>${esc(r.description||r.evento||r.type)}</b><small>${esc([r.module,r.symbol,r.state,r.severity].filter(Boolean).join(' · '))}</small></span><time>${esc(timeText(r.time||r.utc,true))}</time></button>`).join('')}</div>`:empty()}
function visibleRows(){
 let r=arr(data?.rows);if(localSearch)r=r.filter(row=>JSON.stringify(row).toLocaleLowerCase().includes(localSearch.toLocaleLowerCase()));
 if(sortKey)r=r.slice().sort((a,b)=>{let x=a[sortKey],y=b[sortKey];if(x==null)return 1;if(y==null)return -1;const diff=num(x)!==null&&num(y)!==null?Number(x)-Number(y):String(x).localeCompare(String(y),prefs.lang);return sortDesc?-diff:diff});return r;
}
const localCount=()=>data?.total??arr(data?.rows).length;
function tableTools(){
 if(slides)return '';
 return `<form class="toolbar" data-form="find"><input name="q" aria-label="${t('Buscar registros','Find records')}" placeholder="${t('Buscar registros…','Find records…')}" value="${esc(filters.q||localSearch)}"><button>${icon('search')} ${t('Buscar','Find')}</button>${button('global',t('Filtros','Filters'),'filter')}</form>`;
}
function mainTable(name,kind='row'){
 const all=visibleRows(),total=data.total??all.length,size=data.limit||limit,pages=Math.max(1,Math.ceil(total/size));
 const rows=data.total==null?all.slice((page-1)*size,page*size):all;
 return panel(name,`${tableTools()}${actualView()==='activity'?timeline(rows):table(rows,kind,'',preferred[actualView()]||[])}<div class="panel-foot"><span>${fmt(total,0)} ${t('registros','records')}</span><span>${page} / ${pages} &nbsp; <button data-step="-1" ${page<=1?'disabled':''} aria-label="${t('Anterior','Previous')}">‹</button> <button data-step="1" ${page>=pages?'disabled':''} aria-label="${t('Siguiente','Next')}">›</button></span></div>`);
}
function sectionPanels(d,except=[]){return Object.entries(d?.sections||{}).filter(([k])=>!except.includes(k)).map(([k,v])=>panel(keyLabel(k),table(Array.isArray(v)?v:[v],k==='Cierres demo'?'trade':'row',k))).join('')}
function quoteList(rows){
 if(!rows.length)return empty();
 return `<div class="quotes">${rows.slice(0,6).map(r=>`<button class="quote" data-symbol="${esc(r.symbol)}"><span><strong>${esc(r.symbol)}</strong><small>${esc(r.regime||'—')}</small></span><span class="quote-value">${r.close!=null?fmt(r.close,5):r.age_ms!=null?fmt(r.age_ms,0)+' ms':'—'}<small>${r.close!=null?t('Cierre','Close'):t('Edad al muestreo','Age at sample')}</small></span></button>`).join('')}</div>`;
}
function overview(){
 const a=data.account||{}, cc=a.currency||'USD',w=prefs.widgets;
 return `${w.metrics?`<div class="metrics">${metric('Equity',fmt(a.equity),cc,t('Patrimonio de la cuenta al corte','Account equity at snapshot'))}${metric('Balance',fmt(a.balance),cc)}${metric(t('Beneficio flotante','Floating P&L'),fmt(a.profit),cc,'',num(a.profit)>0?'up':num(a.profit)<0?'down':'')}${metric(t('Posiciones abiertas','Open positions'),fmt(data.positions,0),'Quantum Evolution')}</div>`:''}<div class="stack"><div class="grid">${w.curve?chartPanel(t('Curva de la cuenta','Account equity curve'),data.equity_curve):''}${w.quotes?panel(t('Pulso del mercado','Market pulse'),quoteList(arr(data.quotes)),`<a class="link-btn" href="#market">${t('Ver mercado','View market')} ↗</a>`,'market'):''}</div>${w.account?panel(t('Cuenta y ejecución','Account & execution'),`<div class="panel-body">${properties({[t('Servidor','Server')]:data.server,[t('Broker','Broker')]:a.broker,[t('Cuenta','Account')]:a.account,[t('Margen libre','Free margin')]:a.margin_free,[t('Beneficio realizado','Realized P&L')]:data.realized,[t('Riesgo reservado','Reserved risk')]:data.exposure,[t('Órdenes pendientes','Pending orders')]:data.pending_orders})}</div>`, '', 'terminal'):''}${sectionPanels(data)}${aux?.rows?panel(t('Actividad reciente','Recent activity'),timeline(aux.rows.slice(0,4)),`<a class="link-btn" href="#activity">${t('Ver todo','View all')} ↗</a>`,'pulse'):''}</div>`;
}
let graphFocus='';
function network(){
 const nodes=arr(data.rows),edges=arr(data.sections?.conexiones);if(!edges.length)return '';
 const focus=graphFocus||'core';const ids=focus==='core'?new Set(['strategy','risk','execute','entry','context','return','decision','exit','memory']):new Set([focus,...edges.filter(e=>e.desde===focus||e.hasta===focus).flatMap(e=>[e.desde,e.hasta])]);
 const placed=nodes.filter(n=>ids.has(n.id));const cols=focus==='core'?[['entry','context','return','strategy'],['decision','risk','exit'],['execute'],['memory']]:[placed.filter(n=>edges.some(e=>e.hasta===focus&&e.desde===n.id)).map(n=>n.id),[focus],placed.filter(n=>edges.some(e=>e.desde===focus&&e.hasta===n.id)).map(n=>n.id)];
 const W=850,H=Math.max(220,Math.max(...cols.map(c=>c.length))*43+40),pos={};
 cols.forEach((c,idx)=>c.forEach((id,j)=>{pos[id]={x:38+idx*((W-178)/(cols.length-1)),y:(j+1)*H/(c.length+1)}}));
 const svg=`<svg class="network" viewBox="0 0 ${W} ${H}" role="group" aria-label="${t('Conexiones registradas','Recorded connections')}"><defs><marker id="tip" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto"><polygon points="0,0 10,5 0,10" fill="var(--quiet)"/></marker></defs>${edges.filter(e=>pos[e.desde]&&pos[e.hasta]).map(e=>{const a=pos[e.desde],b=pos[e.hasta],mid=(a.x+b.x)/2;return `<path d="M${a.x+8} ${a.y} C${mid} ${a.y} ${mid} ${b.y} ${b.x-9} ${b.y}" marker-end="url(#tip)"><title>${esc(e.relación)}</title></path>`}).join('')}${placed.filter(n=>pos[n.id]).map(n=>`<g tabindex="0" role="button" data-row="${register(n)}"><title>${esc(n.nombre+' · '+n.estado)}</title><circle cx="${pos[n.id].x}" cy="${pos[n.id].y}" r="7"/><text x="${pos[n.id].x-7}" y="${pos[n.id].y-13}">${esc(n.nombre)}</text></g>`).join('')}</svg>`;
 return panel(t('Arquitectura de decisiones','Decision architecture'),`<div class="graph-wrap">${svg}</div>`,`<select id="graph-focus" aria-label="${t('Componente','Component')}"><option value="core">${t('Núcleo operativo','Operational core')}</option>${nodes.map(n=>`<option ${n.id===focus?'selected':''} value="${esc(n.id)}">${esc(n.nombre)}</option>`).join('')}</select>`,'branch');
}
function matrix(rows){
 if(!rows?.length)return empty();
 const keys=Object.keys(rows[0]).filter(k=>k!=='symbol');
 return `<div class="table-scroll"><table><thead><tr><th>${t('Par','Pair')}</th>${keys.map(k=>`<th>${esc(k)}</th>`).join('')}</tr></thead><tbody>${rows.map(r=>`<tr><th>${esc(r.symbol)}</th>${keys.map(k=>`<td><button data-row="${register({[t('Par','Pair')]:r.symbol+' / '+k,[t('Correlación M15','M15 correlation')]:r[k]})}" style="background:color-mix(in srgb,var(--${r[k]<0?'red':'green'}) ${Math.round(Math.abs(num(r[k])||0)*31)}%,var(--panel))">${fmt(r[k],2)}</button></td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}
function marketChart(d,positions=[]){
 if(!d)return '';
 const names=[...new Set([d.symbol,...arr(d.rows).map(r=>r.symbol),...arr(data.quotes).map(r=>r.symbol)].filter(Boolean))];
 const marks=positions.filter(p=>p.symbol===d.symbol).flatMap(r=>[['SL',r.stop_loss],['TP',r.take_profit],[t('Entrada','Entry'),r.fill_price],[t('Salida','Exit'),r.exit_price]].filter(([,p])=>num(p)!==null).map(([label,price])=>({label,price})));
 const indicators=new Map(arr(d.indicators).map(row=>[row.time,row]));
 const bars=arr(d.candles).map(row=>({...row,...indicators.get(row.time)}));
 for(const event of arr(d.markers))marks.push({time:event.time,price:event.precio,label:[event.tipo,event.origin,event.decision,event.recomendación].filter(Boolean).join(' · ')});
 return `<div><form class="toolbar" data-form="instrument"><label>${t('Instrumento','Instrument')} <input name="symbol" list="symbols" value="${esc(d.symbol||'')}" required></label><datalist id="symbols">${names.map(n=>`<option value="${esc(n)}"></option>`).join('')}</datalist><button>${t('Ver velas','Show candles')}</button></form>${chartPanel(`${d.symbol||t('Instrumento','Instrument')} · M15`,bars,'candles',marks)}</div>`;
}
function settings(){
 const select=(key,options)=>`<select data-pref="${key}">${options.map(([value,label])=>`<option value="${esc(value)}" ${String(prefs[key])===String(value)?'selected':''}>${esc(label)}</option>`).join('')}</select>`;
 const row=(label,control)=>`<label class="pref"><span>${esc(label)}</span>${control}</label>`;
 const flags=[['metrics',t('Resumen de cuenta','Account summary')],['quotes',t('Pulso del mercado','Market pulse')],['curve',t('Curva de equity','Equity curve')],['account',t('Datos de ejecución','Execution details')]];
 return panel(t('Preferencias de esta pantalla','Display preferences'),`<div class="prefs">${row(t('Idioma','Language'),select('lang',[['es','Español'],['en','English']]))}${row(t('Apariencia','Appearance'),select('theme',[['dark',t('Oscuro','Dark')],['light',t('Claro','Light')]]))}${row(t('Zona horaria','Time zone'),select('zone',['UTC','America/Bogota','America/New_York','Europe/London','Asia/Tokyo'].map(v=>[v,v])))}${row(t('Actualización automática','Auto refresh'),select('refresh',[[0,t('Manual','Manual')],[5,'5 s'],[15,'15 s'],[30,'30 s'],[60,'60 s']]))}${row(t('Notificaciones locales','Local notifications'),`<input type="checkbox" data-pref="alerts" ${prefs.alerts?'checked':''}>`)}</div>`)+panel(t('Widgets de inicio','Overview widgets'),flags.map(([k,n])=>row(n,`<input type="checkbox" data-widget="${k}" ${prefs.widgets[k]?'checked':''}>`)).join(''))+'<div id="controls-root" class="panel panel-body"></div>';
}
function content(id){
 if(id==='overview')return overview();
 if(id==='adaptive'){
  const s=data.summary||{};
  return '<div class="metrics">'+metric(t('Pérdidas diagnosticadas','Diagnosed losses'),fmt(s.diagnosed_losses,0),t('Operaciones históricas','Historical trades'))+
   metric(t('Operaciones analizadas','Evaluated trades'),fmt(s.diagnosed_trades,0),t('Replay histórico','Historical replay'))+
   metric('Entry AI',fmt(s.entry_n,0),t('Muestras de entrenamiento','Training samples'))+
   metric('Exit AI',fmt(s.exit_n,0),t('Muestras de entrenamiento','Training samples'))+'</div>'+
   mainTable(t('Predicciones prospectivas de Entry AI y Exit AI','Prospective Entry AI and Exit AI predictions'),'adaptive')+sectionPanels(data);
 }
 if(['multimarket','crypto26','cryptoalpha','synthetic26','weekend26'].includes(id))return sectionPanels(data);
 if(id==='research'&&!slides)return sectionPanels(data)+mainTable(t('Experimentos registrados','Research archive'),'research');
 if(id==='settings')return settings();
 if(id==='brain')return network()+mainTable(t('Inventario de componentes','Component inventory'))+sectionPanels(data);
 if(id==='market'){const r=visibleRows();return panel(t('Mapa de variación · 1 h','Price change map · 1h'),r.length?`<div class="heat-grid">${r.map(x=>`<button data-symbol="${esc(x.symbol)}" class="${num(x.change_pct)>0?'up':num(x.change_pct)<0?'down':''}"><small>${esc(x.symbol)}</small><strong>${fmt(x.change_pct)} %</strong></button>`).join('')}</div>`:empty())+marketChart(data)+mainTable(t('Instrumentos monitorizados','Monitored instruments'))+panel(t('Correlaciones M15','M15 correlations'),matrix(data.sections?.['Correlaciones M15']))+sectionPanels(data,['Correlaciones M15'])}
 if(id==='terminal')return marketChart(aux,arr(data.rows))+mainTable(t('Posiciones del ejecutor','Executor positions'),'trade')+sectionPanels(data);
 if(id==='performance'){const curve=arr(data.sections?.['Balance y equity de cuenta']);return chartPanel(t('Equity y balance observados','Observed account equity & balance'),curve)+mainTable(t('Resultados por procedencia','Results by origin'))+sectionPanels(data)}
 if(id==='activity')return mainTable(t('Línea temporal','Event timeline'),'event')+sectionPanels(data);
 if(id==='radar'){const funnel=arr(data.sections?.Embudo);return (funnel.length?panel(t('Embudo de oportunidades','Opportunity funnel'),`<div class="funnel">${funnel.map(r=>`<div class="funnel-item"><span>${esc(r.stage)}</span><strong>${fmt(r.n,0)}</strong><span>${esc(r.origin)}</span></div>`).join('')}</div>`):'')+mainTable(t('Oportunidades observadas','Observed opportunities'),'candidate')+sectionPanels(data,['Embudo'])}
 if(id==='assistant')return panel(t('Consulta los registros de Quantum','Query Quantum records'),`<div class="panel-body"><form class="assistant-form" data-form="assistant"><input name="question" value="${esc(filters.assistantQ||'')}" required aria-label="${t('Pregunta','Question')}" placeholder="${t('¿Qué oportunidades rechazó Quantum?','Which opportunities did Quantum reject?')}"><button class="primary">${t('Consultar','Ask')}</button></form><p class="meta">${t('Consultas estructuradas de solo lectura','Read-only structured queries')}</p><div class="chips">${['¿Qué está haciendo Quantum ahora?','¿Qué está aprendiendo cada IA?','¿Cuánto riesgo está utilizando?'].map(q=>`<button data-ask="${esc(q)}">${esc(q)}</button>`).join('')}</div>${data.text?`<div class="document">${esc(data.text)}</div>`:''}</div>`)+mainTable(t('Fuentes consultadas','Evidence'))+sectionPanels(data);
 const names={risk:t('Límites autorizados','Authorized limits'),reports:t('Biblioteca de informes','Report library'),research:t('Experimentos registrados','Research archive'),decisions:t('Oportunidades y decisiones','Opportunities & decisions'),autopsy:t('Expedientes de operaciones','Trade dossiers'),health:t('Estado de los componentes','Component status'),strategies:t('Inventario de estrategias','Strategy inventory'),memory:t('Experiencias por procedencia','Experiences by origin')};
 return mainTable(names[id]||title(id),id)+sectionPanels(data)+(id==='risk'&&!slides?'<div id="controls-root" class="panel panel-body"></div>':'');
}
function render(){
 rowsById=[];charts=[];const id=actualView(),active=slides?[]:Object.entries(filters).filter(([k,v])=>k!=='assistantQ'&&v);
 const banner=active.length?`<div class="toolbar"><span>${t('Filtros','Filters')} · ${active.map(([k,v])=>esc(keyLabel(k)+' = '+v)).join(' · ')}</span>${button('clear',t('Restablecer','Reset'))}</div>`:'';
 byId('main').innerHTML=pageHead()+banner+`<div class="stack">${content(id)}</div>${id==='settings'?'':sourceLine(data)}${slides?`<div class="presentation-bar">${button('prev-slide','‹')} <span>${slides.index+1} / ${slideIds.length} · ${esc(title(id))}</span> ${button('next-slide','›')} ${button('leave-slide',t('Salir','Exit'))}</div>`:''}`;
 attachCharts();const root=byId('controls-root');if(root&&window.renderControls)window.renderControls(root).catch(()=>{root.textContent=t('Permisos no disponibles','Permissions unavailable')});
}
function closeModal(){dialogVersion++;for(const d of document.querySelectorAll('dialog[open]'))d.close();modalPayload=null}
function modal(name,html,search=false){
 const dialog=byId(search?'search-dialog':'case-dialog'),id=search?'search-title':'case-title';
 dialog.innerHTML=`<div class="dialog-head"><h2 id="${id}">${esc(name)}</h2>${button('close',t('Cerrar','Close'),'close')}</div><div class="dialog-body">${html}</div>`;
 if(!dialog.open)dialog.showModal();return dialog;
}
const exportTools=()=>`<div class="toolbar">${button('json','JSON')}${button('csv','CSV')}${button('print','PDF / '+t('Imprimir','Print'))}</div>`;
function detailDoc(d){
 modalPayload=d;
 const stageNames={features:t('Contexto previo','Prior context'),prediction:t('Predicción original sellada','Sealed original prediction'),cost:t('Costos','Costs'),outcome:t('Resultado posterior','Subsequent outcome'),diagnosis:t('Diagnóstico registrado','Recorded diagnosis')};
 return exportTools()+sourceLine(d)+(d.text?`<div class="document">${esc(d.text)}</div>`:'')+arr(d.rows).map(properties).join('')+Object.entries(d.sections||{}).map(([k,v])=>panel(stageNames[k]||keyLabel(k),`<div class="panel-body">${arr(v).length?arr(v).map(properties).join(''):empty()}</div>`)).join('');
}
function pathPanel(d){
 const points=arr(d.trajectory).filter(p=>num(p.ms)!==null&&num(p.r)!==null).sort((a,b)=>a.ms-b.ms);
 const label=t('Trayectoria original en R','Original trade path in R');
 if(!points.length)return panel(label,empty(t('Sin trayectoria temporal registrada para este caso','No timed trajectory recorded for this case')));
 const minTime=points[0].ms,maxTime=points.at(-1).ms,values=points.map(p=>p.r);
 const lo=Math.min(0,...values),hi=Math.max(0,...values);
 const x=ms=>55+(ms-minTime)*620/(maxTime-minTime||1);
 const y=r=>16+(hi-r)*118/(hi-lo||1);
 const coords=points.map(p=>x(p.ms).toFixed(2)+','+y(p.r).toFixed(2)).join(' ');
 const axis=[hi,0,lo].filter((v,i,a)=>a.indexOf(v)===i).map(v=>`<line x1="55" x2="675" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text x="49" y="${y(v)+4}" text-anchor="end" fill="currentColor">${esc(fmt(v))}R</text>`).join('');
 const graphic=`<svg viewBox="0 0 700 165" role="img" aria-label="${esc(label)}" style="width:100%;height:auto;max-height:245px;font-size:11px">${axis}<polyline fill="none" stroke="var(--accent)" stroke-width="2" points="${coords}"/><circle fill="var(--accent)" cx="${x(maxTime)}" cy="${y(points.at(-1).r)}" r="3"/><text x="55" y="157" fill="currentColor">${esc(timeText(minTime))}</text><text x="675" y="157" text-anchor="end" fill="currentColor">${esc(timeText(maxTime))}</text></svg>`;
 return panel(label,`<div class="panel-body">${graphic}<p class="meta">${t('Movimiento del precio respecto a la distancia inicial al stop. El resultado neto usa el riesgo monetario reservado e incluye costos.','Price movement relative to the initial stop distance. Net return includes costs and uses reserved cash risk.')}</p><details><summary>${t('Ver muestras','View observations')} (${points.length})</summary>${caseTable(points.map(p=>({time:p.ms,R:p.r})),['time','R'])}</details></div>`);
}
function caseTable(rows,fields){
 const keys=fields.filter(k=>rows.some(r=>Object.hasOwn(r,k)));
 if(!keys.length)return empty();
 return `<div class="table-scroll"><table><thead><tr>${keys.map(k=>`<th scope="col">${esc(keyLabel(k))}</th>`).join('')}</tr></thead><tbody>${rows.map(r=>`<tr>${keys.map(k=>`<td>${cell(k,r[k])}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}
function adaptiveCase(d){
 const alternatives=arr(d.alternatives).map(a=>isRecord(a)?a:{acción:a});
 return pathPanel(d)+panel(t('Alternativas hipotéticas','Hypothetical alternatives'),
   alternatives.length?caseTable(alternatives,['decision_ms','time','fill_ms','nivel_r','action','acción','tradable','net_r','expected_hold_net_r','uncertainty_r']):empty(t('Sin alternativa registrada para este caso','No alternative recorded for this case')))+detailDoc(d);
}
async function openRow(index){
 const item=rowsById[index];if(!item)return;const {row,kind}=item;
 const id=actualView(),name=String(row.nombre||row.título||row.symbol||row.evento||t('Detalle del registro','Record details'));
 let endpoint=null,query={};const dossier=['autopsy','decisions','trade'].includes(kind)&&row.source&&row.id;
 if(dossier){endpoint='experience';query={id:row.id,source:row.source}}
 if(['evolution24_history','evolution24_live'].includes(row.source)&&row.id){endpoint='adaptive-case';query={id:row.id,source:row.source}}
 if(['reports','research'].includes(kind)&&row.id){endpoint=id;query={id:row.id}}
 const ver=++dialogVersion;modalPayload={title:name,source:scope(),asof:data?.asof,rows:[row]};
 if(!endpoint){
 const link=row.id&&row.source&&['candidate','event'].includes(kind)?`<button data-dossier="${index}">${t('Abrir expediente relacionado','Open related dossier')}</button>`:'';
 modal(name,exportTools()+properties(row)+link);return;
 }
 modal(name,`<div class="meta">${t('Cargando expediente…','Loading record…')}</div>`);
 try{const d=await get(endpoint,query);if(ver!==dialogVersion||!byId('case-dialog').open)return;
 const compare=kind==='reports'?`<form class="toolbar" data-form="compare"><input type="hidden" name="id" value="${esc(row.id)}"><label>${t('Comparar con','Compare with')} <select name="compare">${arr(data.rows).filter(r=>r.id&&r.id!==row.id).map(r=>`<option value="${esc(r.id)}">${esc(r.título||r.id)}</option>`).join('')}</select></label><button>${t('Comparar','Compare')}</button></form>`:'';
 const refs=arr(row.referencias);
 const originals=refs.length?panel(t('Observaciones originales','Original observations'),`<div class="panel-body">${refs.map(ref=>`<button data-dossier="${register(ref,'trade')}">${esc(ref.origin+' · '+ref.id)}</button>`).join(' ')}</div>`):'';
 modal(d.title||name,compare+(endpoint==='adaptive-case'?adaptiveCase(d):detailDoc(d))+originals);
 }catch(e){if(ver===dialogVersion)modal(name,properties(row)+`<div class="error">${esc(t('Expediente vinculado sin cobertura','Linked dossier unavailable'))} · ${esc(e.message)}</div>`)}
}
const filterLabels={q:['Texto','Text'],symbol:['Instrumento','Instrument'],strategy:['Estrategia','Strategy'],origin:['Procedencia','Origin'],state:['Estado','State'],type:['Tipo de evento','Event type'],severity:['Gravedad','Severity'],ai:['Inteligencia','AI'],from:['Desde','From'],to:['Hasta','To']};
function filterDialog(){
 const dl=Object.keys(filterLabels).map(key=>{
 const values=[...new Set(arr(data?.rows).map(r=>r[key]).filter(v=>typeof v==='string'))].slice(0,100);
 return `<label class="pref">${t(...filterLabels[key])}<input name="${key}" type="${['from','to'].includes(key)?'date':'text'}" list="filter-${key}" value="${esc(filters[key]||'')}"></label><datalist id="filter-${key}">${values.map(v=>`<option value="${esc(v)}"></option>`).join('')}</datalist>`}).join('');
 modal(t('Filtros globales','Global filters'),`<form data-form="global">${dl}<div class="toolbar"><button class="primary">${t('Aplicar filtros','Apply filters')}</button>${button('clear',t('Limpiar filtros','Clear filters'))}</div></form>`);
}
function searchDialog(){
 const d=modal(t('Buscar en Quantum','Search Quantum'),`<input id="search-query" class="command-input" placeholder="${t('Módulo, instrumento, estrategia…','Module, instrument, strategy…')}" aria-label="${t('Buscar','Search')}"><div class="results" id="search-results"></div>`,true);
 updateSearch('');$('#search-query',d).focus();
}
function updateSearch(input){
 const q=input.trim().toLocaleLowerCase();
 const links=Object.entries(nav).filter(([id,[es,en]])=>(es+' '+en+' '+id).toLocaleLowerCase().includes(q)).map(([id])=>`<button class="result" data-goto="${id}">${icon(nav[id][2])}${esc(title(id))}<small>↗</small></button>`);
 if(q)for(const r of arr(data?.rows).filter(r=>JSON.stringify(r).toLocaleLowerCase().includes(q)).slice(0,8))links.push(`<button class="result" data-found="${register(r,actualView())}">${icon('search')}${esc(r.nombre||r.symbol||r.título||r.strategy||Object.values(r)[0])}<small>${esc(title(actualView()))}</small></button>`);
 byId('search-results').innerHTML=links.join('')||empty();
}
function saveExport(format){
 const d=modalPayload||data;if(!d)return;
 let raw=JSON.stringify(d,null,2),mime='application/json';
 if(format==='csv'){
 const rows=[];for(const [section,list] of [[d.title,arr(d.rows)],...Object.entries(d.sections||{}),...(d.text?[[t('Texto','Text'),[{text:d.text}]]]:[])]){
 for(const r of arr(list))rows.push({section,cutoff:d.asof,record_source:d.source,...(isRecord(r)?r:{value:r})})}
 const keys=[...new Set(rows.flatMap(Object.keys))];const quote=x=>{let s=x==null?'':typeof x==='object'?JSON.stringify(x):String(x);if(typeof x==='string'&&/^[=\-+@\t\r]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"'};
 raw='\ufeff'+[keys,...rows.map(r=>keys.map(k=>r[k]))].map(v=>v.map(quote).join(',')).join('\r\n');mime='text/csv;charset=utf-8';
 }
 const url=URL.createObjectURL(new Blob([raw],{type:mime})),a=document.createElement('a');a.href=url;a.download='quantum-'+actualView()+'-'+new Date().toISOString().slice(0,10)+'.'+format;a.click();setTimeout(()=>URL.revokeObjectURL(url),5000);
}
function resetTimer(){clearInterval(polling);if(Number(prefs.refresh)>0)polling=setInterval(()=>load(true),Number(prefs.refresh)*1000)}
function applyFilters(next){closeModal();filters=next;page=1;localSearch='';sectionPages={};cacheStamp='';load()}
function slide(d){slides.index=(slides.index+d+slideIds.length)%slideIds.length;data=null;aux=null;cacheStamp='';window.scrollTo(0,0);load()}
document.addEventListener('click',async e=>{
 const el=e.target.closest('[data-action],[data-row],[data-goto],[data-found],[data-step],[data-section],[data-sort],[data-symbol],[data-ask],[data-dossier],#shade');if(!el)return;
 if(el.matches('#shade')){menu(false);return}
 if(el.dataset.row!==undefined){await openRow(Number(el.dataset.row));return}
 if(el.dataset.dossier!==undefined){const old=rowsById[el.dataset.dossier];await openRow(register(old.row,'trade'));return}
 if(el.dataset.sort){sortDesc=sortKey===el.dataset.sort?!sortDesc:false;sortKey=el.dataset.sort;render();return}
 if(el.dataset.step){page=Math.max(1,page+Number(el.dataset.step));load();return}
 if(el.dataset.section){sectionPages[el.dataset.section]=Math.max(1,(sectionPages[el.dataset.section]||1)+Number(el.dataset.delta));render();return}
 if(el.dataset.goto){closeModal();location.hash=el.dataset.goto;return}
 if(el.dataset.found!==undefined){byId('search-dialog').close();await openRow(Number(el.dataset.found));return}
 if(el.dataset.symbol){if(slides)return;filters.symbol=el.dataset.symbol;page=1;if(actualView()!=='market')location.hash='market';else load();return}
 if(el.dataset.ask){filters.assistantQ=el.dataset.ask;load();return}
 switch(el.dataset.action){
 case 'menu':menu(true);break;
 case 'close':closeModal();break;
 case 'clear':applyFilters({});break;
 case 'search':searchDialog();break;
 case 'global':filterDialog();break;
 case 'refresh':load();break;
 case 'fullscreen':try{document.fullscreenElement?await document.exitFullscreen():await document.documentElement.requestFullscreen()}catch{note(t('Pantalla completa no disponible','Fullscreen unavailable'))}break;
 case 'new-window':window.open(location.href,'_blank','noopener');break;
 case 'export':modalPayload=null;modal(t('Exportar vista actual','Export current view'),exportTools()+`<p class="meta">${t('Incluye las filas de esta página, sus secciones y su fecha de corte.','Includes this page of results, its sections and snapshot time.')}</p>`);break;
 case 'json':case 'csv':saveExport(el.dataset.action);break;
 case 'print':if(!modalPayload)closeModal();window.print();break;
 case 'prev-slide':slide(-1);break;
 case 'next-slide':slide(1);break;
 case 'leave-slide':location.hash='overview';break;
 }
});
document.addEventListener('submit',async e=>{
 const form=e.target;if(!form.dataset.form)return;e.preventDefault();const fields=Object.fromEntries(new FormData(form));
 switch(form.dataset.form){
 case 'global':applyFilters({...fields,assistantQ:filters.assistantQ});break;
 case 'find':if(['brain','terminal','health','risk','memory'].includes(actualView())){localSearch=String(fields.q).trim();render()}else applyFilters({...filters,q:fields.q});break;
 case 'instrument':applyFilters({...filters,symbol:fields.symbol});break;
 case 'assistant':filters.assistantQ=fields.question;load();break;
 case 'compare':{if(!fields.compare)return;const ver=++dialogVersion;try{const d=await get('reports',fields);if(ver===dialogVersion)modal(d.title,detailDoc(d))}catch(e){if(ver===dialogVersion)note(e.message)}break}
 }
});
document.addEventListener('input',e=>{if(e.target.id==='search-query')updateSearch(e.target.value)});
document.addEventListener('change',e=>{
 const el=e.target;if(el.dataset.pref){const key=el.dataset.pref;prefs[key]=key==='alerts'?el.checked:key==='refresh'?Number(el.value):el.value;store();shell();resetTimer();render()}
 if(el.dataset.widget){prefs.widgets[el.dataset.widget]=el.checked;store()}
 if(el.id==='graph-focus'){graphFocus=el.value;render()}
});
document.addEventListener('keydown',e=>{
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();if(!slides){closeModal();searchDialog()}return}
 if((e.key==='Enter'||e.key===' ')&&e.target.matches('tr[data-row],g[data-row]')){e.preventDefault();openRow(Number(e.target.dataset.row));return}
 if(e.key==='Escape'&&document.body.classList.contains('nav-open'))menu(false);
 if(slides&&!document.querySelector('dialog[open]')&&!['INPUT','SELECT','CANVAS'].includes(e.target.tagName)){
 if(e.key==='ArrowRight')slide(1);if(e.key==='ArrowLeft')slide(-1);if(e.key==='Escape')location.hash='overview';
 }
});
window.addEventListener('hashchange',route);resetTimer();route();
// COMPONENTS
})();

