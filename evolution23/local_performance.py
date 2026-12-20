"""Contabilidad local separada de la validación congelada y de cualquier ejecutor."""
import csv
import datetime as dt
import io
import json
import math
import sqlite3
import sys
import time
from collections import Counter,defaultdict
from contextlib import closing
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import local_watch as w
from local_watch import OUT, M5, DAY, SY, ARMS, BOG

BOOKS=('V1','P3','N1','Logit','Hybrid')
LABELS=dict(zip(ARMS,('K0 Oro','K0 Nasdaq','Q-Impulse Nasdaq','Q-Impulse S&P 500')))
LABELS.update(Core='Quantum Core',V1='NanoJev V1',N1='NanoJev N1',P3='NanoJev P3',Logit='Logística',
              Hybrid='Hybrid V1',HybridV1='Hybrid V1',HybridP3='Hybrid P3',receipt='V1 recibido en D002')
def ms(s):return int(dt.datetime.fromisoformat(s).timestamp()*1000)
def stamp(t):return dt.datetime.fromtimestamp(t/1000,BOG).isoformat(timespec='seconds')
def localday(t):return (t-5*3600000)//DAY
def session(t):return (t+3600000)//DAY
def floor5(t):return t//M5*M5
def timely(t,av,se,commit):return None not in (av,se,commit) and t<=av<=se<=t+commit<t+1000
def received(rows,t):
    return (len(rows)==4 and {r['symbol'] for r in rows}==set(SY) and
            all(r['origin']==t and r['expert']=='V1' and r['proof_ok'] and r['selector_verified']
                and t<=r['sealed']<=r['commit']<=r['seen']<t+1000 for r in rows))

def ratio(n,d):return n/d if d else None
def metrics(lo,hi,available,trades,step=M5):
    # Las entradas se asignan al fill y el neto al cierre, incluso en días diferentes.
    days=max(0,localday(hi-1)-localday(lo)+1) if hi>lo else 0
    slots={t for t in available if lo<=t<hi}
    active={session(t) for t in slots}
    entries=[t for t,_,_ in trades if lo<=t<hi]
    in_view=sum(t//step*step in slots for t in entries)
    valued=sorted((t,x) for _,t,x in trades if t is not None and lo<=t<hi and x is not None)
    high=bal=loss=pos=dd=0.
    for t,x in valued:
        bal+=x
        loss+=max(-x,0)
        pos+=max(x,0)
        high=max(high,bal)
        dd=max(dd,high-bal)
    hours=len(slots)*step/3600000
    return dict(days=days,active=len(active),hours=hours,matched=in_view,fills=len(entries),
                per_day=ratio(len(entries),days),per_session=ratio(in_view,len(active)),per_hour=ratio(in_view,hours),
                closed=len(valued),wins=sum(x>0 for _,x in valued),losses=sum(x<0 for _,x in valued),
                net=bal if valued else None,expectancy=ratio(bal,len(valued)),pf=ratio(pos,loss),dd=dd if valued else None)

def read_virtual():
    # Los libros son de solo lectura. El adaptador solo genera el anexo de informe.
    import local_intervals
    directory=local_intervals.select()
    state=w.read(directory/'estado.json')
    if not state['shadow_exact'] or state['orders'] or state['terminal']:raise ValueError('origen virtual')
    start,end=map(ms,(state['from_utc'],state['until_utc']))
    totals={(b['model'],b['policy']):b for b in state['books']}
    for info in totals.values():
        info['keys']={}
        info['marks']={}
        info['ledger']={}
    groups={key:[] for key in totals}
    ids=set()
    with (directory/'detalle.csv').open(encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            if r['model']=='HybridV1' and r['policy']=='Flexible':
                book=totals[r['model'],r['policy']]['ledger']
                if r['ref'] in book:raise ValueError('referencia repetida en Flexible')
                book[r['ref']]={k:r[k] for k in ('request','reason','fill_ms','close_ms','net','mark_net','price','lots')}
            if r['reason']!='accepted':continue
            key=r['model'],r['policy']
            uid=key,r['uid']
            t=int(r['fill_ms'])
            if uid in ids or not start<=int(r['request'])<=int(r['seal'])<t<=end:
                raise ValueError('cronología virtual o propuesta duplicada')
            ids.add(uid)
            close=int(r['close_ms']) if r['close_ms'] else None
            net=float(r['net']) if r['net'] else None
            if net is not None and (not close or not t<=close<=end or not math.isfinite(net)):raise ValueError('cierre')
            groups[key].append((t,close,net))
            ident=(r['ref'],r['symbol'],r['side'],t)
            if ident in totals[key]['keys']:raise ValueError('entrada repetida en el mismo libro')
            totals[key]['keys'][ident]=(r['expert'],float(r['lots']),close,net)
            if close is None and r.get('mark_net') and r['ref'].startswith('N|'):
                mark=float(r['mark_net'])
                if not math.isfinite(mark):raise ValueError('marca no finita')
                terms=(r['ref'],t,round(float(r['price'])*100),int(r['sl']),int(r['tp']),
                       float(r['lots']),round(float(r['risk']),6),int(r['expiry']))
                totals[key]['marks'][terms]=mark
    for key,b in totals.items():
        rows=groups[key]
        settled=[x for _,_,x in rows if x is not None]
        if (len(rows),len(settled))!=(b['admitted'],b['closed']) or abs(sum(settled)-b['net'])>1e-5:
            raise ValueError('corte incoherente entre diario y resumen virtual')
    if w.read(directory/'estado.json')['updated']!=state['updated']:raise ValueError('cambio de corte')
    return start,end,groups,totals

def real_books():
    events=[]
    receipts={}
    trades=defaultdict(list)
    with w.ro(w.DEMO/'demo.sqlite') as c:
        c.execute('begin')
        cut=int(c.execute("select v from control where k='epoch'").fetchone()[0])
        hold=None
        for t,k,raw in c.execute("select ms,kind,body from log where kind in ('neural','manual_identity_review','fault','boot') order by n"):
            obj=json.loads(raw)
            if k=='neural':
                from local_conversion import receipt_D002
                rows=receipt_D002(obj)
                u=rows[0]['origin']
                if u in receipts or not received(rows,u):raise ValueError('prueba de entrega neural')
                receipts[u]=rows
            elif k=='manual_identity_review':
                events.append((t,'revision_manual','D002'))
                hold=None
            elif k=='boot':events.append((t,'inicio_servicio','D002'))
            else:
                msg=obj['message']
                if 'wrong_terminal' in msg or 'wrong_account' in msg:
                    if not hold:events.append((t,'proteccion','D002'))
                    hold=True
                reason=w.classify({'fault':msg},'stale_quote' in msg and w.closed(SY[0],t))
                events.append((t,reason,'D002'))
        # Una revisión, intención o propuesta no demuestra una entrada.
        known=set()
        for ticket,raw,close,net,info,plan in c.execute("""select r.ticket,l.body,d.actual,d.net,d.info,r.terms
                from reviews r left join log l on r.id=l.id and l.kind='confirmed_entry'
                left join deals d on d.id=r.id and d.ticket=r.ticket where r.status in ('OPEN','CLOSED')"""):
            if raw:
                deal=json.loads(raw)
                if deal['ticket']!=ticket:raise ValueError('ticket ajeno')
                fill=deal['at']
            elif info:fill=min(z['ms'] for z in json.loads(info))
            else:raise ValueError('falta acuse de entrada')
            if not ticket or ticket in known or fill<cut or (close and close<fill):raise ValueError('cronología D002')
            known.add(ticket)
            plan=json.loads(plan)
            source=plan.get('strategy') or plan.get('decision',{}).get('strategy','Sin atribuir')
            trades['D002'].append((fill,close,net))
            trades['D002/'+source].append((fill,close,net))
    with w.ro(w.ROOT/'evolution/runtime/demo-live.sqlite3') as c:
        for arm,raw in c.execute("select candidate,report from intents where report is not null and candidate in (?,?,?,?)",ARMS):
            r=json.loads(raw)
            if not r.get('entry_deals') or not r.get('entry_time_ms'):continue
            t=r['entry_time_ms']
            close=r.get('exit_time_ms') if r.get('state')=='CLOSED' and r.get('exit_deals') else None
            net=r.get('diagnostics',{}).get('realized_net') if close else None
            trades['D001'].append((t,close,net))
            trades['D001/'+arm].append((t,close,net))
    return cut,receipts,trades,events

def scan_grid(cache,receipts,first,now):
    # Solo traducir decisiones ya registradas. Volver a leer el borde para publicaciones demoradas.
    cache.execute("create table if not exists grid(t integer primary key, proof text)")
    last=cache.execute('select max(t) from grid').fetchone()[0]
    lo=max(first,(last or first)-DAY)
    hi=floor5(now-45000)
    native={}
    sig={}
    sealed=defaultdict(dict)
    choices=defaultdict(dict)
    bad=defaultdict(set)
    sources=defaultdict(list)
    with w.ro(w.LIVE/'stream.sqlite') as db:
        db.execute('begin')
        rollout=db.execute("select start from rollout").fetchone()[0]
        lo=max(lo,rollout)
        for k,s,t,seal,a in db.execute('select k,s,t,stamp,action from core where t between ? and ?',(lo,hi)):
            if k in ('Impulse','K0_scan'):native[k,s,t]=(a,seal)
            elif k=='K0':sig[s,t]=(a,seal)
            elif k=='K0_gap':bad[t].add(s)
        for t,j,status,av,se,cm,fid,model in db.execute("""select e.t,e.j,e.status,e.available,f.sealed,h.commit_ms,f.id,f.model_hash
                    from evaluations e left join forecasts f using(t,j) left join timing h using(t)
                    where e.t between ? and ?""",(lo,hi)):
            if status=='sealed' and timely(t,av,se,cm):sealed[t][j]=(fid,se,model,t+cm)
            else:bad[t].add(status if status!='sealed' else 'late_commit')
        for b in BOOKS:
            for t,j,seal,ref,fid in db.execute("""select request,j,stamp,ref,json_extract(spec,'$.forecast') from choices
                    where book=? and ref>=? and ref<? and action in ('propose','abstain')""",
                    (b,f'N|{lo*10}',f'N|{(hi+1)*10}')):
                if j in sealed[t] and sealed[t][j][:2]==(fid,seal):
                    choices[t,b][j]=ref
        for b,t,close,net,ref in db.execute("""select e.book,e.fill,r.closed,r.net,e.ref from executions e
                left join results r using(book,ref) where e.code=1"""):
            sources[b].append((t,close,net))
    records=[]
    for t in range((lo+M5-1)//M5*M5,hi+1,M5):
        ok={}
        for i,key in enumerate(ARMS):
            if i<2 and t%(3*M5):continue
            sym=SY[(0,1,1,2)[i]]
            a,st=native.get(('K0_scan' if i<2 else 'Impulse',sym,t),('sin_registro',0))
            if w.closed(sym,t):a='mercado_cerrado'
            elif sym in bad[t]:a='incompleto'
            elif a=='slot' and (sym,t) not in sig:a='pendiente'
            elif a in ('no_slot','slot','no_signal','signal','wait','setup','too_deep'):
                # Cobertura de escaneo. Las propuestas admitidas se leen únicamente de los libros.
                a='ok' if 0<=st-t<(3*M5 if i<2 else M5) else 'tardia'
            ok[key]=a
        ok['Core']='ok' if all(val=='ok' for val in ok.values()) else 'parcial'
        for b in BOOKS:
            if len(choices[t,b])==4:ok[b]='ok'
            elif all(w.closed(s,t) for s in SY):ok[b]='mercado_cerrado'
            else:ok[b]=next((v for v in ('late','late_commit','warmup','incomplete_or_off_session') if v in bad[t]),'sin_registro')
        ok['HybridV1']='ok' if ok['Core']==ok['Hybrid']=='ok' else 'parcial'
        ok['HybridP3']='ok' if ok['Core']==ok['P3']=='ok' else 'parcial'
        ok['faltan_V1']=', '.join(s for j,s in enumerate(SY) if j not in choices[t,'V1'])
        ok['sellos_V1']=len(choices[t,'V1'])
        ok['propuestas_V1']=', '.join(('Compra ' if ref.endswith('|1') else 'Venta ')+SY[j]
                                    for j,ref in sorted(choices[t,'V1'].items()) if not ref.endswith('|0'))
        ok['receipt']='sin_acuse'
        if t in receipts and any(not x.get('matched_D002',True) for x in receipts[t]):
            ok['receipt']='referencia_v1_no_verificable'
        elif t in receipts:
            for r in receipts[t]:
                j=SY.index(r['symbol'])
                if choices[t,'Hybrid'].get(j)!=r['id'] or sealed[t][j][1:]!=(r.get('reference_seal',r['sealed']),r['model'],r.get('reference_commit',r['commit'])):
                    raise ValueError('divergencia de acuse D002')
                if r.get('route_D002')=='WAL':
                    ok['modo_D002']={1:'revision',0:'servicio',None:'sin_entrega'}[r['review_D002']]
            ok['receipt']='ok'
        records.append((t,json.dumps(ok,separators=(',',':'))))
    cache.executemany('insert or replace into grid values(?,?)',records)
    cache.commit()
    return rollout,hi,sources

def intervals(events,opening,closing):
    out=[]
    t0=None
    for t,k,_ in sorted(events):
        if k==opening and t0 is None:t0=t
        if k==closing and t0 is not None:
            out.append((t0,t,opening))
            t0=None
    return out

def annotate(records,events,spans,observed):
    power=w.periods([(t,k) for t,k,s in events if s=='Windows'])
    protection=intervals(events,'proteccion','revision_manual')
    network=intervals(events,'desconexion','reconexion')
    user=[(ms(x['from']),ms(x['until']),'apagado_voluntario') for x in spans]
    incidents=sorted(user+power+network+protection)
    near={((t+59999)//60000)*60000:k for t,k,src in sorted(events) if src=='D002'
          and k in ('fuente_K0','observador_no_disponible','recursos','reloj','fallo_interno')}
    for t,d in records.items():
        machine=next((tag for lo,hi,tag in user+power if lo<=t<hi),None)
        pc=observed.get(t//60000)
        prior=observed.get(t//60000-1,{})
        d['equipo']=machine or ('muestra' if pc else 'sin_muestra')
        d['causa_V1']=d['V1']
        if d['V1'] not in ('ok','mercado_cerrado'):
            if machine:d['causa_V1']=machine
            elif pc and pc['cause'] in ('recursos','pausa_preventiva','fallo_interno','desconexion'):
                d['causa_V1']='coincide_'+pc['cause']
            elif (prior.get('pausa_fuente') and prior.get('cause')=='recursos' and
                    0<t-prior.get('at',0)<=60000 and prior.get('feed_until',t)<t):
                d['causa_V1']='precedida_pausa_recursos'
            elif d['V1'] in ('late','late_commit'):d['causa_V1']='tardia_sin_atribuir'
        if d['receipt']!='ok':
            channel='coincide_'+near[t] if t in near else None
            if 0<d.get('sellos_V1',0)<4:channel='cobertura_incompleta'
            if not channel and pc and pc.get('flex') is False:channel=pc.get('flex_state')
            if pc and pc.get('feed_issues') and pc.get('flex') is False:
                channel='revision_cotizaciones' if 'revision_cotizaciones' in pc['feed_issues'].values() else 'fuente_K0'
            d['causa_D002']=next((k for a,b,k in network+protection if a<=t<b),machine or channel or 'sin_evidencia')
        else:d['causa_D002']='ok'
    return incidents

def fmt(v):
    if v is None:return '—'
    if isinstance(v,float):return f'{v:.3f}'.replace('.',',')
    return str(v)

def table(header,lines):
    def row(vals):return '| '+' | '.join(fmt(v) for v in vals)+' |'
    return '\n'.join([row(header),row(['---']*len(header)),*(row(z) for z in lines)])

def economic_table(summary):
    cols=['fills','closed','wins','losses','net','expectancy','pf','dd','days','active','hours','matched','per_day','per_session','per_hour']
    return table(['Libro','Entradas','Cierres','G','P','Neto USD','USD/cierre','PF','DD USD','Días','Ses.','Horas','En cobertura','Por día','Por sesión','Por hora'],
                 [[name]+[r[k] for k in cols] for name,r in summary.items()])

def overlap(totals,lo,hi):
    result=[]
    for mode in ('Flexible','B'):
        def selected(model):
            return {k:v for k,v in totals[model,mode]['keys'].items() if lo<=k[3]<hi}
        a,b=selected('HybridV1'),selected('HybridP3')
        both=set(a)&set(b)
        experts=Counter(v[0] for v in b.values())
        same=sum(a[k][1:]==b[k][1:] and a[k][2] is not None and a[k][2]<hi for k in both)
        result.append([mode,len(a),len(b),len(both),same,', '.join(f'{k} × {n}' for k,n in sorted(experts.items())) or '—'])
    return result

def status_note(sample):
    if not sample:return 'Sin telemetría directa de los permisos durante esta ventana.'
    ready=', '.join(LABELS[k] for k in sample['main_ready'] if k in LABELS) if sample['principal'] else ''
    cause=sample.get('flex_state','sin detalle').replace('_',' ')
    parts=[f"Última muestra de permisos a las {stamp(sample['at'])[11:19]} de Bogotá.",
           'Fuentes listas en la D001, '+(ready or 'ninguna verificada')+'.',
           'D002 habilitada.' if sample['flex'] else
           'D002 sin permiso de entrada comprobado ('+cause+').']
    for symbol,reason in sample.get('feed_issues',{}).items():
        cursor=sample['cursors'].get(symbol)
        if reason=='revision_cotizaciones':reason='discrepancia de cotizaciones'
        parts.append(f"K0 {symbol} · {reason}. Último cursor {stamp(ms(cursor)) if cursor else 'desconocido'}.")
    return ' '.join(parts)

def window(start,end,context):
    base,cut,virtual_start,virtual_end,groups,totals,sources,live,grid,events,intervals_,samples=context
    lo=max(start,base)
    rows={t:d for t,d in grid.items() if lo<=t<end}
    good={name:{t for t,d in rows.items() if d.get(name)=='ok'} for name in LABELS}
    # Separar lo que ejecutó cada libro de las horas estrictamente comparables.
    vstart,vend=max(lo,virtual_start),min(end,virtual_end)
    ok={k for k in rows if vstart<=k<vend}
    common=ok & good['V1'] & good['Core'] & good['HybridV1'] & good['HybridP3']
    main={}
    native={}
    match={}
    for k in ('Core','V1','P3','N1','Logit','Hybrid'):
        native[LABELS[k]]=metrics(lo,end,good['HybridV1' if k=='Hybrid' else k],sources[k])
    for (model,mode),entries in groups.items():
        if model=='Logit':continue
        label=LABELS[model]+' · '+mode
        main[label]=metrics(vstart,vend,good[model],entries)
        same=[r for r in entries if floor5(r[0]) in common]
        match[label]=metrics(vstart,vend,common,same)
        match[label]['pendientes']=sum(c is None or c>=vend for t,c,v in same)
    demo={}
    demo['Hybrid V1 Flexible · D002']=metrics(max(cut,lo),end,good['receipt'],live['D002'])
    for k,entries in live.items():
        if k.startswith('D002/'):
            demo['D002 · '+k[5:]]=metrics(max(cut,lo),end,good['receipt'],entries)
    demo['Core · D001']=metrics(lo,end,good['Core'],live['D001'])
    for arm in ARMS:
        demo[LABELS[arm]+' · D001']=metrics(lo,end,good[arm],live['D001/'+arm],3*M5 if arm.startswith('K0') else M5)
    avail=[]
    for k in [*ARMS,'Core','V1','P3','N1','Logit','HybridV1','HybridP3','receipt']:
        start_at=max(lo,cut) if k=='receipt' else max(lo,virtual_start) if k.startswith('Hybrid') else lo
        last=vend if k.startswith('Hybrid') else end
        units=3 if k.startswith('K0') else 1
        possible=[(t,d) for t,d in rows.items() if start_at<=t<last and k in d]
        n=sum(d[k]=='ok' for t,d in possible)
        def off(t):
            if k in ARMS:return w.closed(SY[(0,1,1,2)[ARMS.index(k)]],t)
            return all(w.closed(s,t) for s in SY)
        pause=sum(off(t) and d[k]!='ok' for t,d in possible)
        pause_hours=pause*units/12
        expected=len(possible)-pause
        active=len({session(t) for t,d in possible if d[k]=='ok'})
        avail.append([LABELS[k],n,expected,n*units/12,active,100*n/expected if expected else None,pause_hours])
    sampled=[a for a in samples.values() if lo<=a['at']<end]
    sample_data=Counter()
    for a in sampled:
        for k in ['principal','flex','neural']:
            if a[k]:sample_data[k]+=1
        for arm in ARMS:
            if a['principal'] and arm in a['main_ready']:sample_data['D001/'+arm]+=1
            if a['flex'] and arm in a['flex_ready']:sample_data['D002/'+arm]+=1
    spans=[(max(a,lo),min(b,end),tag) for a,b,tag in intervals_ if a<end and b>lo]
    # Cobertura del permiso real, únicamente a partir de la primera lectura local.
    direct={}
    for account,flag in [('D001','principal'),('D002','flex')]:
        if sampled:
            mins={a['at']//60000*60000 for a in sampled if a[flag] and
                  any(not w.closed(s,a['at']) for s in SY)}
            first_min=sampled[0]['at']//60000*60000
            entries=[r for r in live[account] if r[0]>=sampled[0]['at']]
            direct[account]=metrics(first_min,end,mins,entries,60000)
    late=Counter(d['causa_V1'] for d in rows.values() if d['V1'] in ('late','late_commit'))
    tags=Counter(k for t,k,s in events if lo<=t<end)
    last_sample=sampled[-1] if sampled else {}
    asof=stamp(end)
    doc=['# Quantum · Seguimiento local',f'Bogotá, desde {stamp(lo)} hasta {asof}. La jornada y las sesiones de los extremos pueden ser parciales.',
         status_note(last_sample),
         '## Operaciones confirmadas en demo',
         'Las filas de las cuatro candidatas desglosan la D001. Cada cuenta se conserva por separado. En la D002 solo cuentan los tickets confirmados. Los acuses de NanoJev miden la disponibilidad del canal neural, no todas las entradas posibles de Core.',
         economic_table(demo),'## Comparación virtual con Core']
    shared=overlap(totals,vstart,vend)
    if vend>vstart:
        doc.extend([f'Publicación de competencia desde {stamp(vstart)} hasta {stamp(vend)}. Flexible y B tienen restricciones diferentes. Los cierres incluyen los costes de su libro.',
                    economic_table(main),'### Dependencia entre Hybrid V1 y Hybrid P3',
                    table(['Modalidad','Entradas V1','Entradas P3','Comunes','Cierres idénticos','Origen en Hybrid P3'],shared),
                    'Se emparejan referencia, símbolo, lado y momento de ejecución. Un cierre idéntico exige además igual lote, hora de cierre y neto. Las coincidencias no aportan evidencia independiente.',
                    '### Cortes de decisión comunes',
                    f'{len(common)} cortes de cinco minutos, equivalentes a {fmt(len(common)/12)} horas. Se conservan las asignaciones de cartera originales. Esta vista descriptiva filtra entradas y atribuye sus resultados al corte de origen. No simula una cartera nueva.',
                    table(['Libro','Entradas','Cierres','Pendientes o sin valoración','Neto USD','Δ USD vs Core'],
                       [[name,m['fills'],m['closed'],m['pendientes'],m['net'],delta(m,match["Quantum Core · "+name.split(' · ')[1]])] for name,m in match.items()])])
    else:doc.append('Sin publicación de la competencia en esta ventana.')
    doc.extend(['## Libros virtuales originales', 'Estos libros comenzaron en otro corte y conservan las restricciones originales. No sumar sus operaciones a las de la competencia ni a las de MT5.',
                economic_table(native),'## Disponibilidad de evaluación',
                table(['Fuente','Cortes válidos','Cortes previstos','Horas equivalentes','Sesiones activas','Cobertura %','Pausa de referencia h'],avail),
                f'Tandas tardías de NanoJev V1, {sum(late.values())}. '+', '.join(f'{k} {v}' for k,v in sorted(late.items()))+'.',
                '## Continuidad local'])
    if sampled:
        doc.append(f'Muestreo independiente desde {stamp(sampled[0]["at"])}. De {len(sampled)} lecturas, una por minuto observado, {sample_data["principal"]} encontraron habilitada la principal, {sample_data["flex"]} la D002 y {sample_data["neural"]} al observador neural con contexto y cursor fresco.')
        doc.append(table(['Fuente', 'Lista D001','Lista D002'],[[LABELS[a],sample_data['D001/'+a],sample_data['D002/'+a]] for a in ARMS]))
        doc.append('Frecuencia con permiso observado desde el inicio del muestreo. Cada minuto con permiso vigente fuera de pausa aporta una unidad. No se completa el tiempo anterior a la instalación.')
        doc.append(table(['Cuenta','Minutos habilitados','Entradas cubiertas','Por sesión','Por hora'],
                         [[k,round(m['hours']*60),m['matched'],m['per_session'],m['per_hour']] for k,m in direct.items()]))
    else:doc.append('Sin muestras directas de permiso en este intervalo. Se conservan solo los recibos y evaluaciones existentes.')
    audit=[(stamp(t)[11:19],d.get('sellos_V1','—'),d.get('faltan_V1') or '—',d.get('propuestas_V1') or '—',d['causa_D002'])
           for t,d in rows.items() if t>=cut and d.get('sellos_V1',0)>0]
    if audit:
        doc.extend(['### Entrega a la D002',
                    'Últimos cortes con al menos un sello. Un acuse confirma la recepción de decisiones. Solo el libro de MT5 acredita una ejecución. Los huecos de este canal no se completan después.',
                    table(['Bogotá','Sellos de 4','Faltan','Propuestas virtuales V1','Recepción o incidencia'],audit[-10:])])
    if spans:
        doc.append(table(['Desde Bogotá','Hasta Bogotá','Tipo','Minutos'],[[stamp(a),stamp(b),k,(b-a)/60000] for a,b,k in spans[-20:]]))
    else:doc.append('Sin intervalos de interrupción con ambos extremos comprobados.')
    doc.append('Los incidentes de conexión y la suspensión de entradas pueden solaparse. Cada marca es un evento registrado. Los fallos internos requieren evidencia positiva. Un hueco sin telemetría queda sin atribuir.')
    doc.append(table(['Tipo de registro','Marcas'],[[k,tags[k]] for k in sorted(set(tags)|{'apagado_voluntario','reinicio','recursos','fallo_interno','desconexion','mercado_cerrado'})]))
    recovered=[(stamp(t),source) for t,k,source in events if lo<=t<end and k=='recuperacion_solo_contexto']
    if recovered:
        doc.extend(['Últimas recuperaciones de K0. Los ticks conciliados se conservan como contexto. Ninguno genera una decisión en este informe.',
                    table(['Hora de conciliación','Instrumento y ticks'],recovered[-5:])])
    if lo<1797558752813 and end>1797558651196:
        doc.append('El usuario comunicó que cerró el equipo durante la pausa nocturna del 17 de diciembre. Entre las 20:50 y las 20:53 hubo dos pérdidas de conexión. Sin marcas exactas de energía, no se asigna una duración de apagado ni un fallo interno.')
    for path in sorted(OUT.glob('disp_cotizaciones_*.json')):
        for symbol,v in w.read(path).items():
            if lo<=ms(v['at'])<end and v['matches_x3']:
                doc.append(f"Comprobación de {symbol} a las {stamp(ms(v['at']))}. En los cinco segundos finales hasta {stamp(v['cut'])}, la cinta local contenía {v['count_before']} ticks. Tres consultas de MT5 devolvieron {v['count_after']}. Faltaron {v['missing']} y aparecieron {v['added']} adicionales. [Huellas del contraste]({path.name}).")
    doc.extend(['[Recorrido actualizado de las propuestas y valoración flotante](conversion.md) · Ventana independiente de este informe.',
                '## Cómo interpretar las cifras',
      'Las horas equivalentes suman intervalos con evaluación comprobada, M15 para K0 y M5 para las demás filas. En Core se exigen las fuentes debidas en cada corte. En Hybrid se exige además el lote neural. Que no haya señal cuenta como evaluación. El cierre semanal y las pausas son referencias del calendario de Deriv local. Los festivos requieren confirmación fechada.',
      'El día calendario es cada fecha de Bogotá tocada, incluidos los días sin actividad. Una sesión activa tiene al menos un corte válido dentro del ciclo de 23:00 a 23:00 UTC. Las tasas por sesión y hora usan solo entradas en cortes cubiertos. Los minutos muestreados no se extrapolan. La cobertura de un escaneo no garantiza que la cuenta pudiera ejecutar.',
      'El neto se reconoce al cierre. DD es la caída máxima de los resultados cerrados dentro de la ventana. Las cifras ausentes quedan en blanco o con raya. Una interrupción sin evidencia se mantiene sin atribuir. Ninguna operación omitida se reconstruye.',
      'Este seguimiento no sustituye las revisiones prospectivas congeladas. Una muestra parcial no permite justificar un gasto recurrente.'])
    data=dict(start=stamp(lo),until=asof,demo=demo,native=native,competition=main,common=match,
              overlap=shared,common_slots=len(common),active_slots=avail,late=late,events=tags,intervals=spans,
              samples=len(sampled),sample_counts=sample_data,direct=direct,last_sample=last_sample,availability_note=status_note(last_sample),
              competition_until=stamp(vend) if vend>vstart else None)
    return '\n\n'.join(doc)+'\n',data

def delta(a,b):
    if a['pendientes'] or b['pendientes'] or not (a['fills'] or b['fills']):return None
    return (a['net'] or 0)-(b['net'] or 0)

def dumpcsv(name,header,rows):
    tmp=io.StringIO(newline='')
    writer=csv.writer(tmp)
    writer.writerow(header)
    writer.writerows(rows)
    w.put(OUT/name,tmp.getvalue())

def publish(db,now,first):
    start,end,groups,totals=read_virtual()
    cut,receipts,trades,events=real_books()
    rollout,hi,sources=scan_grid(db,receipts,first,now)
    grid={t:json.loads(raw) for t,raw in db.execute('select t,proof from grid order by t')}
    events+=db.execute("select ms,kind,source from events order by ms").fetchall()
    events.sort()
    spans=w.read(OUT/'apagados_confirmados.json') if (OUT/'apagados_confirmados.json').is_file() else []
    observed={m:json.loads(x) for m,x in db.execute("select minute,data from samples order by minute")}
    outages=annotate(grid,events,spans,observed)
    context=(rollout,cut,start,end,groups,totals,sources,trades,grid,events,outages,observed)
    current=localday(now)
    checkpoint=db.execute("select t from marks where k='ultimo_informe'").fetchone()
    begin=max(localday(rollout),localday(checkpoint[0])-1 if checkpoint else localday(rollout))
    for d in range(begin,current+1):
        a=d*DAY+5*3600000
        if min(now,a+DAY)<=max(rollout,a):continue
        doc,data=window(a,min(now,a+DAY),context)
        name=stamp(a)[:10]
        w.put(OUT/(name+'.md'),doc)
        w.put(OUT/(name+'.json'),json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False))
    doc,data=window(rollout,now,context)
    origin=w.read(OUT/'origen_comparacion.json')
    data['origen_comparacion']=origin
    if origin['origen']=='intervalos_verificados':
        doc+='\nComparación por intervalos verificada contra los libros originales. [Procedencia y hora del cálculo](origen_comparacion.json).\n'
    if origin.get('aviso'):
        doc+='\nAviso de actualización. Se conserva el último corte verificable. [Detalle de procedencia](origen_comparacion.json).\n'
    # El fallo de este anexo nunca interrumpe la medición de disponibilidad.
    try:
        import local_conversion
        data['conversion']=local_conversion.publish(db,now,cut,grid,observed,totals,end)
    except Exception as exc:
        db.rollback()
        message=type(exc).__name__+' '+str(exc)[:140]
        data['conversion_error']=message
        w.put(OUT/'conversion.md','# Conversión sin actualizar\n\n'+stamp(now)+' · '+message+'\n')
        w.put(OUT/'conversion.json',json.dumps(dict(at=now,error=message)))
        doc+='\nAviso de conversión pendiente de comprobación. '+message+'\n'
    cols=sorted({k for d in grid.values() for k in d})
    dumpcsv('cortes.csv',['bogota','ms',*cols],([stamp(t),t,*[d.get(k,'') for k in cols]] for t,d in grid.items()))
    dumpcsv('incidencias.csv',['bogota','evento','origen'],([stamp(t),k,s] for t,k,s in events))
    w.put(OUT/'actual.md',doc)
    w.put(OUT/'actual.json',json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False))
    db.execute("insert or replace into marks values('ultimo_informe',?)",(now,))
    db.commit()
    return data

def run(force=False):
    import psutil
    psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    OUT.mkdir(parents=True,exist_ok=True)
    now=time.time_ns()//1000000
    with closing(sqlite3.connect(OUT/'seguimiento.sqlite',timeout=1)) as db:
        with w.ro(w.LIVE/'stream.sqlite') as src:
            first=src.execute('select start from rollout').fetchone()[0]
        s=w.collect(db,now,first)
        prev=db.execute("select t from marks where k='ultimo_informe'").fetchone()
        if force or now//60000%5==4 or not prev or now-prev[0]>360000 or localday(prev[0])!=localday(now):
            data=publish(db,now+1,first)
            print(data['until'],data['late'],data['common_slots'])
        w.put(OUT/'salud.json',json.dumps(s))
        return s

if __name__=='__main__':
    try:run('--publicar' in sys.argv)
    except Exception as exc:
        if OUT.is_dir():w.put(OUT/'salud.json',json.dumps(dict(at=int(time.time()*1000),error=type(exc).__name__,detail=str(exc)[:180])))
        raise
