"""Contabilidad de conversión en diferido. Lee sellos y recibos, nunca revalúa señales."""
from __future__ import annotations
import csv
import datetime as dt
import hashlib
import io
import json
import sqlite3
from collections import Counter, defaultdict
import local_watch as w

ECON = {'limits','instrument','slots','indices','streak','aggregate','daily','drawdown','margin',
        'budget_or_margin','financing','risk_changed','qi_cost','qi_direct_cost','minimum_lot',
        'budget','daily_limit','drawdown_limit','risk_budget','portfolio_limit'}
NORMAL = {'no_slot','no_signal','wait','setup','too_deep','abstain'}
CLOCK = ('prevista','completada','sello_ms','propuesta','recepcion_ms','tecnica','admision',
         'envio_ms','fill_ms','gestion','cierre_ms')


def bog(t):
    return dt.datetime.fromtimestamp(t/1000,w.BOG).isoformat(timespec='milliseconds')


def new(t, account, strategy, symbol, ref):
    return dict(cuenta=account, estrategia=strategy, simbolo=symbol, id=ref,
                prevista=bog(t), prevista_ms=t, completada=False, sello_ms=None, propuesta=False,
                lado=None, recepcion_ms=None, tecnica=None, admision=None, envio_ms=None,
                fill_ms=None, gestion=None, cierre_ms=None, neto_usd=None, tipo='', motivo='')


def reason(r, msg, stage=None):
    r.update(motivo=msg,tipo=stage or ('economico' if msg in ECON else 'tecnico'))
    return r


def pair(fid, seal, v, p):
    # Compartir un experto o cambiar su nombre no determina una diferencia de decisión.
    if not v or not p or any(z['forecast']!=fid or z['stamp']!=seal for z in (v,p)):
        return 'sin_par'
    return 'distinta' if v['side']!=p['side'] else 'igual'


def receipt_D002(data):
    """Two clocks for one prediction. Compare each timestamp with its own durable source."""
    rows=data['decisions']
    if 'transport' not in data:
        if any('producer_hash' in x for x in rows):raise ValueError('acuse sin transporte D002')
        return rows
    a=data['transport']
    t=a['t']
    if len(rows)!=4 or a['account']!='D002' or a['market_cut']!=t:
        raise ValueError('cobertura de acuse D002')
    with w.ro(w.DEMO/'v1_D002_wal.sqlite') as db:
        db.execute('begin')
        rec=db.execute("""select p.epoch,p.meta,p.sig,c.digest,timing.commit_ms,d.batch,d.review,d.ts
                      from published p join consumed c using(t,epoch) join timing using(t)
                      left join delivered d using(t,epoch) where p.t=?""",(t,)).fetchone()
        forecasts=list(db.execute("""select f.j,f.atr,f.sealed,f.available,f.model_hash,f.payload,c.ref,c.side,c.stamp,c.action
                                 from forecasts f join choices c on f.t=c.request and f.j=c.j
                                 where f.t=? and c.book='Hybrid' order by f.j""",(t,)))
    if (not rec or rec[0]!=a['epoch'] or rec[2]!=rec[3] or len(forecasts)!=4
        or any(a.get(k)!=v for k,v in json.loads(rec[1]).items()) or t+rec[4]!=a['commit'][0]
        or not t<=a['commit'][0]<=a['read'][0]<=a['ack'][0]<t+1000
        or (rec[5] is not None and rows!=json.loads(rec[5]))):
        raise ValueError('divergencia WAL D002')
    with w.ro(w.LIVE/'stream.sqlite') as db:
        ref=list(db.execute("""select f.j,f.sealed,h.commit_ms,f.model_hash,f.source_hash,f.atr,f.available,
                         json_extract(f.payload,'$[0].V1_buy'),json_extract(f.payload,'$[0].V1_sell'),
                         c.ref,c.side,c.stamp,c.action from forecasts f join timing h using(t)
                         join choices c on c.request=f.t and c.j=f.j and c.book='Hybrid'
                         where f.t=? and c.ref like 'N|%' order by f.j""",(t,)))
    out=[]
    for j,x in enumerate(rows):
        index,atr,se,av,model,raw,uid,side,stamp,action=forecasts[j]
        v=json.loads(raw)[0]
        if (index!=j or x['origin']!=t or x['symbol']!=w.SY[j] or x['expert']!='V1'
            or x['producer_hash']!=a['chain'] or x['producer_available']!=av or av!=a['available']
            or not t<=av<=se==stamp==x['sealed']<=x['commit']==t+rec[4]<=x['seen']<=a['read'][0]
            or (atr,model,uid,side,v['V1_buy'],v['V1_sell'])!=(x['atr'],x['model'],x['id'],x['side'],x['buy'],x['sell'])
            or side!=v['V1_side'] or action!=('propose' if side else 'abstain')):
            raise ValueError('divergencia de sello WAL D002')
        y=dict(x,route_D002='WAL',review_D002=rec[6],delivery_D002=rec[7],matched_D002=False)
        if len(ref)==4:
            i,old,cm,h,chain,ratr,rav,buy,sell,rid,sd,st,act=ref[j]
            if (i,h,chain,ratr,rav,buy,sell,rid,sd,st,act)!=(j,model,a['chain'],atr,av,x['buy'],x['sell'],uid,side,old,action):
                raise ValueError('divergencia de contenido D002')
            if cm is not None and t<=av<=old<=t+cm<t+1000:
                y.update(matched_D002=True,reference_seal=old,reference_commit=t+cm)
        out.append(y)
    return out


def channel(cut, until):
    receipts, log, checks, reviews, settlements = {}, defaultdict(dict), {}, {}, {}
    holds, alerts = [], []
    hold = None
    with w.ro(w.DEMO/'demo.sqlite') as c:
        c.execute('begin')
        if int(c.execute("select v from control where k='epoch'").fetchone()[0])!=cut:
            raise ValueError('cambió época D002')
        for ms,k,uid,body in c.execute("select ms,kind,id,body from log where ms<=? order by n",(until,)):
            data=json.loads(body)
            if k=='neural':
                for x in receipt_D002(data):
                    if x['id'] in receipts:raise ValueError('acuse repetido')
                    receipts[x['id']]=x
            elif k=='source':
                log[uid][k]=ms
            elif k=='fault':
                msg=data['message']
                if ('wrong_' in msg or 'program_changed' in msg or 'instance' in msg) and hold is None:
                    hold=(ms,msg)
                alerts.append((ms,msg))
            elif k=='manual_identity_review' and hold:
                holds.append((*hold,ms))
                hold=None
            elif k in ('attempt','confirmed_entry','precheck'):
                if k in log[uid]:raise ValueError('evento de ejecución duplicado')
                log[uid][k]=data
        if hold:holds.append((*hold,until+1))
        for uid,ms,state,body in c.execute('select id,ms,status,body from decisions where ms<=?',(until,)):
            checks[uid]=(ms,state,json.loads(body))
        for uid,status,ticket,terms in c.execute('select id,status,ticket,terms from reviews'):
            reviews[uid]=(status,ticket,json.loads(terms))
        for uid,ticket,t,net,fee,info in c.execute('select id,ticket,actual,net,charges,info from deals where actual<=?',(until,)):
            settlements[uid]=(ticket,t,net,fee,json.loads(info))
    return receipts,log,checks,reviews,settlements,holds,alerts


def check_flex(r, evidence, samples):
    receipts,log,checks,reviews,settlements,holds,alerts=evidence
    uid=r['id']
    e=log.get(uid,{})
    ack=receipts.get(uid)
    if ack:
        if ack.get('route_D002')=='WAL':
            r.update(sello_D002_ms=ack['sealed'],commit_D002_ms=ack['commit'],revision_D002=ack['review_D002'])
            if not ack['matched_D002']:return reason(r,'referencia_v1_no_verificable','tecnico')
        if (ack['origin'],ack.get('reference_seal',ack['sealed']),ack['side'],ack['symbol'],ack['model'],ack.get('reference_commit',ack['commit']))!=(
                r['prevista_ms'],r['sello_ms'],r['lado'],r['simbolo'],r['modelo'],r['commit_ms']):
            raise ValueError('divergencia de acuse')
        if ack.get('route_D002')=='WAL':
            # La ruta que recibió el servicio tiene su propia cronología. El lote compartido conserva la original.
            r.update(sello_referencia_ms=r['sello_ms'],commit_referencia_ms=r['commit_ms'],
                     sello_ms=ack['sealed'],commit_ms=ack['commit'],entrega_D002_ms=ack['delivery_D002'])
        r['recepcion_ms']=ack['seen']
    elif 'source' in e:r['recepcion_ms']=e['source']
    check=checks.get(uid)
    review=reviews.get(uid)
    if check:r['decision_demo_ms']=check[0]
    if not r['propuesta']:return r
    if ack and ack.get('review_D002')==1:
        if review or 'attempt' in e:raise ValueError('envío durante revisión D002')
        return reason(r,'revision_sin_envio','revision')
    t=r.get('solicitud_teorica_ms',r['prevista_ms'])
    if not r['recepcion_ms'] and not (check or review or e):
        for a,m,b in holds:
            if a<=t<b:return reason(r,m,'proteccion_identidad')
        near=[x for x in alerts if t-90000<=x[0]<=t+1000]
        if near:r.update(ultimo_aviso=near[-1][1],aviso_ms=near[-1][0])
        sample=samples.get(t//60000-1,{})
        if sample.get('at',t)>=t:sample={}
        r.update(permiso_anterior=sample.get('flex'),muestra_ms=sample.get('at'),estado_anterior=sample.get('flex_state'))
        msg='lote_incompleto' if r.get('lote',4)<4 else 'sin_acuse_causa_no_sellada'
        return reason(r,msg,'sin_entrega')
    if review:
        state,ticket,terms=review
        r.update(revision=state,ticket=ticket,admision='reserva',tecnica='plan_revisado',
                 lotes=terms.get('reference_lots'),riesgo_usd=terms.get('risk'),riesgo_reservado_usd=terms.get('reserved_risk'),plan_ms=terms.get('checked_ms'),
                 sl_centavos=terms.get('sl'),tp_centavos=terms.get('tp'),precio_plan_centavos=terms.get('executed_quote'))
    if 'precheck' in e:
        r['tecnica']='preenvio_fallido'
        return reason(r,e['precheck']['why'])
    if 'attempt' in e:
        a=e['attempt']
        r.update(envio_ms=a['ms_send'],retorno_ms=a['ms_return'],codigo_mt5=a['code'],tecnica='preenvio_ok',
                 precio_solicitado=a['request'].get('price'),orden=a.get('order'))
    if 'confirmed_entry' in e:
        f=e['confirmed_entry']
        if not review or not f['ticket'] or f['ticket']!=ticket:raise ValueError('ticket sin conciliar')
        r.update(fill_ms=f['at'],precio_efectivo=f['price'],lotes=f['volume'],gestion=state)
    if uid in settlements:
        tk,end,net,fee,deals=settlements[uid]
        if not review or tk!=ticket or state!='CLOSED' or not deals:raise ValueError('cierre sin conciliar')
        if not r['fill_ms']:r['fill_ms']=min(d['ms'] for d in deals)
        r.update(cierre_ms=end,neto_usd=net,cargos_usd=fee,gestion=state,codigo_cierre=deals[-1].get('reason'))
        return reason(r,'cierre_conciliado','cerrada')
    if r['fill_ms']:return reason(r,state,'confirmada')
    if 'attempt' in e:return reason(r,'respuesta_sin_fill_'+str(a['code']),'sin_confirmar')
    if review and state=='UNKNOWN':return reason(r,'reserva_sin_acuse_de_envio','sin_confirmar')
    if check:
        _,s,b=check
        msg=b.get('why') or s.removeprefix('rejected:')
        if msg in ECON:r['admision']='denegada'
        return reason(r,msg)
    return reason(r,'sin_veredicto_registrado','pendiente')


def primary():
    out={}
    with w.ro(w.ROOT/'evolution/runtime/demo-live.sqlite3') as c:
        c.execute('begin')
        for key,b in c.execute("select key,value from controls where key like 'four_reject:%'"):
            x=json.loads(b)
            out[key.split(':',1)[1]]=dict(motivo=x['code'],decision_demo_ms=x['utc_ms'])
        for uid,ms,s,packet,order,lat,err,data in c.execute("""select signal,attempted_ms,state,packet,
                order_ticket,latency_ms,rejection,report from intents where candidate in (?,?,?,?)""",w.ARMS):
            p=json.loads(packet)
            r=dict(recepcion_ms=p.get('received_ms'),reserva_ms=ms,admision='reserva',tecnica='plan_revisado',
                   precio_solicitado=p.get('requested_price'),sl=p.get('stop_loss'),tp=p.get('take_profit'),
                   lotes=p.get('volume'),riesgo_usd=p.get('risk'),spread=p.get('spread'),orden=order,
                   latencia_ms=lat,estado=s,motivo=err or s)
            if s=='REJECTED' and lat is None:r['tecnica']='preenvio_fallido'
            # La reserva precede al order_check. La latencia solo existe después de order_send.
            if lat is not None:r.update(envio_constatado=True,tecnica='preenvio_ok')
            d=json.loads(data) if data else {}
            if d.get('entry_deals') and d.get('entry_time_ms'):
                r.update(fill_ms=d['entry_time_ms'],gestion=d.get('state'),ticket=d.get('position_id'))
                if d.get('state')=='CLOSED' and d.get('exit_deals') and d.get('exit_time_ms'):
                    r.update(cierre_ms=d['exit_time_ms'],neto_usd=d.get('diagnostics',{}).get('realized_net'))
            out[uid]=r
    return out

def read_source(lo,hi,cut):
    ch=defaultdict(dict)
    seals={}
    from_neural=max(lo,cut)
    with w.ro(w.LIVE/'stream.sqlite') as c:
        c.execute('begin')
        for t,j,book,side,stamp,ref,fid,expert,act in c.execute("""select request,j,book,side,stamp,ref,
                json_extract(spec,'$.forecast'),json_extract(spec,'$.expert'),action from choices
                where book in ('V1','P3','Hybrid') and ref>=? and ref<?""",(f'N|{from_neural*10}',f'N|{(hi+1)*10}')):
            if book in ch[t,j]:raise ValueError('elección duplicada')
            ch[t,j][book]=dict(side=side,stamp=stamp,id=ref,forecast=fid,expert=expert,action=act)
        for t,j,status,fid,seal,commit,model,source,buy,sell,av in c.execute("""select e.t,e.j,e.status,f.id,f.sealed,h.commit_ms,
                f.model_hash,f.source_hash,json_extract(f.payload,'$[0].V1_buy'),json_extract(f.payload,'$[0].V1_sell'),e.available
                from evaluations e left join forecasts f using(t,j) left join timing h using(t)
                where e.t between ? and ?""",(from_neural,hi)):
            seals[t,j]=(status,fid,seal,commit,model,source,buy,sell,av)
        core={(k,s,t):(stamp,action,raw) for k,s,t,stamp,action,raw in c.execute(
            "select k,s,t,stamp,action,case when action='signal' then payload else null end from core where t between ? and ?",(lo,hi))}
        results={(book,ref):(code,fill,close,net) for book,ref,code,fill,close,net in c.execute("""
            select e.book,e.ref,e.code,e.fill,r.closed,r.net from executions e left join results r using(book,ref)
            where e.book in ('V1','P3') and e.ref>=? and e.ref<?""",(f'N|{from_neural*10}',f'N|{(hi+1)*10}'))}
    return ch,seals,core,results


def pair_outcome(x,results):
    if not x['side']:return ('abstencion',0)
    e=results.get(x['id'])
    if not e:return ('sin_resultado',None)
    code,fill,close,net=e
    if code!=1:return ('no_admitida',None)
    if close is None or net is None:return ('pendiente',None)
    return ('cerrada',net)


def neural(t,j,grid,source,totals,diffs):
    choices,seals,_,results=source
    sym=w.SY[j]
    row=new(t,'D002','V1',sym,f'eval|{t}|{j}')
    row['lote']=grid.get('sellos_V1',0)
    if (t,j) not in seals:return reason(row,grid.get('causa_V1') or 'sin_registro','sin_evaluar')
    status,fid,seal,commit,model,digest,buy,sell,av=seals[t,j]
    row.update(captura_ms=av,estado_fuente=status)
    if status!='sealed':
        return reason(row,'mercado_cerrado' if w.closed(sym,t) else status,'sin_evaluar')
    row.update(completada=True,sello_ms=seal,commit_ms=t+commit if commit is not None else None,
               modelo=model,sha_fuente=digest,buy_R=buy,sell_R=sell)
    if None in (av,seal,commit) or not t<=av<=seal<=t+commit<t+1000:return reason(row,'cronologia_invalida')
    lookup=choices[t,j]
    v,p,h=(lookup.get(k) for k in ('V1','P3','Hybrid'))
    status=pair(fid,seal,v,p)
    totals[status]+=1
    if status=='distinta':
        vals={}
        for k,x in [('V1',v),('P3',p)]:
            state,net=pair_outcome(x,{x['id']:results.get((k,x['id']))})
            vals[k+'_lado']=x['side']
            vals[k+'_resultado']=state
            vals[k+'_neto']=net
        diffs.append(dict(corte=bog(t),simbolo=sym,experto_p3=p['expert'],**vals))
    if not v or not h or h!=v or h['expert']!='V1' or h['stamp']!=seal or h['forecast']!=fid:
        return reason(row,'sin_equivalencia_hybrid')
    row.update(id=h['id'],lado=h['side'],propuesta=bool(h['side']))
    if not h['side']:reason(row,'abstain','abstencion')
    return row


def native(t,i,grid,src,account):
    arm=w.ARMS[i]
    symbol=w.SY[(0,1,1,2)[i]]
    row=new(t,account,arm,symbol,f'escaneo|{arm}|{t}')
    e=src.get(('K0_scan' if i<2 else 'Impulse',symbol,t))
    if not e:
        why=grid.get(arm) or 'sin_registro'
        if why=='sin_registro' and grid.get('equipo') in ('suspension','apagado_voluntario','reinicio'):
            why=grid['equipo']
        return reason(row,why,'sin_evaluar')
    seal,act,payload=e
    if i<2 and act=='slot':
        e=src.get(('K0',symbol,t))
        if not e:
            return reason(row,'sin_precio' if ('K0_gap',symbol,t) in src else 'sin_decision','pendiente')
        seal,act,payload=e
    row.update(estado_fuente=act,sello_ms=seal,completada=act in NORMAL or act=='signal')
    if act!='signal':
        return reason(row,act,'abstencion' if act in NORMAL else 'sin_evaluar')
    p=json.loads(payload)
    origin,req,side=(t,p[2],p[0]) if i<2 else (p['setup'],p['timestamp'],p['side'])
    row.update(id=f'FOUR:{arm}:{origin}',propuesta=True,lado=side,solicitud_teorica_ms=req,origen_ms=origin)
    return row


def main_path(r,plans):
    plan=plans.get(r['id'])
    if not plan:return reason(r,'sin_registro_D001','sin_entrega')
    r.update(plan)
    if r.get('cierre_ms'):return reason(r,'cierre_conciliado','cerrada')
    if r.get('fill_ms'):return reason(r,r['gestion'],'confirmada')
    if r.get('envio_constatado') or r.get('estado')=='UNKNOWN':return reason(r,r['motivo'],'sin_confirmar')
    return reason(r,r['motivo'])


def summarize(rows):
    sig=[x for x in rows if x['propuesta']]
    if len({(x['cuenta'],x['id']) for x in sig})!=len(sig):raise ValueError('propuesta repetida')
    for r in sig:
        dates=[r.get(k) for k in ('sello_ms','recepcion_ms','envio_ms','fill_ms','cierre_ms') if r.get(k)]
        # Relojes de cliente y bróker no siempre coinciden. Mostrar la anomalía sin reescribirlos.
        if dates!=sorted(dates):r['alerta_reloj']=True
    return dict(previstas=len(rows),completas=sum(x['completada'] for x in rows),
                abstenciones=sum(x['tipo']=='abstencion' for x in rows),
                propuestas=len(sig),recibidas=sum(bool(x['recepcion_ms']) for x in sig),
                reserva=sum(x.get('admision')=='reserva' for x in sig),
                enviadas=sum(bool(x['envio_ms'] or x.get('envio_constatado')) for x in sig),
                confirmadas=sum(bool(x['fill_ms']) for x in sig),cerradas=sum(bool(x['cierre_ms']) for x in sig),
                causas=dict(Counter(x['tipo']+' · '+x['motivo'] for x in sig)))


def records(name,items,fields):
    columns=list(fields)+sorted(set().union(*(r.keys() for r in items))-set(fields))
    buf=io.StringIO(newline='')
    writer=csv.DictWriter(buf,columns)
    writer.writeheader()
    writer.writerows(items)
    w.put(w.OUT/name,buf.getvalue())


def build(cut,until,grid,samples):
    source=read_source(min(grid),max(grid),cut)
    channel_data=channel(cut,until)
    plans=primary()
    pairs=Counter()
    rows=[]
    diffs=[]
    for t,d in sorted(grid.items()):
        if t>=cut:
            for j in range(4):
                r=neural(t,j,d,source,pairs,diffs)
                rows.append(check_flex(r,channel_data,samples))
        for i in range(4):
            if i<2 and t%(3*w.M5):continue
            r=native(t,i,d,source[2],'D001')
            rows.append(main_path(r,plans) if r['propuesta'] else r)
            if t>=cut:
                z=native(t,i,d,source[2],'D002')
                rows.append(check_flex(z,channel_data,samples) if z['propuesta'] else z)
    return rows,pairs,diffs

def anchor(db,now,proposals):
    """Una huella por propuesta y origen. No sustituye un acuse ni autoriza ejecución."""
    db.execute("""create table if not exists anclas_locales(
        cuenta text,ref text,origen text,at integer,datos text,sha text,
        primary key(cuenta,ref,origen))""")
    def persist(row,source,data):
        packet=json.dumps([row['cuenta'],row['id'],source,now,data],ensure_ascii=False,
                          sort_keys=True,allow_nan=False,separators=(',',':'))
        digest=hashlib.sha256(packet.encode()).hexdigest()
        db.execute("insert or ignore into anclas_locales values(?,?,?,?,?,?)",
                   (row['cuenta'],row['id'],source,now,packet,digest))
    for r in proposals:
        if r['estrategia']!='V1':continue
        uid=r['id']
        t=r['prevista_ms']
        seen={k for k, in db.execute('select origen from anclas_locales where cuenta=? and ref=?',(r['cuenta'],uid))}
        if 'lote' not in seen:
            with w.ro(w.LIVE/'stream.sqlite') as c:
                chunk=c.execute('select lo,hi,stamp,sha from chunks where lo<? and hi>=?',(t,t)).fetchone()
            if chunk:
                path=w.LIVE/f'quotes/{chunk[0]}.npz'
                if path.is_file():
                    with path.open('rb') as fh:
                        h=hashlib.file_digest(fh,'sha256').hexdigest()
                    if h!=chunk[3]:raise ValueError('huella de cotizaciones discordante')
                    persist(r,'lote',dict(intervalo=chunk,cadena=r['sha_fuente'],modelo=r['modelo'],
                                          sello=r.get('sello_referencia_ms',r['sello_ms']),
                                          commit=r.get('commit_referencia_ms',r['commit_ms']),lado=r['lado']))
        if r['simbolo'] not in w.SY[:2] or 'referencia_K0' in seen:continue
        path=w.LAB/'k0_transicion_20261215/memoria/recepcion.sqlite'
        if not path.is_file() or now-t>8*3600000:continue
        # Un testigo de otra sesión nunca prueba disponibilidad en la D002.
        with w.ro(path) as c:
            rec=c.execute("""select ms,b,a,rec from directas where s=? and ms>=? and ms<=?
                   and rec>=? and rec<=? order by rec,ms limit 2""",
                   (r['simbolo'],t+1000,t+5000,t+1000,min(t+5000,now))).fetchall()
        if rec:
            persist(r,'referencia_K0',dict(simbolo=r['simbolo'],ms_bid_ask_rec=rec[0],
                ambiguo=len(rec)>1 and rec[1][3]==rec[0][3],solo_contraste=True,escala=100))
    for r in proposals:
        for k,h in db.execute("select origen,sha from anclas_locales where cuenta=? and ref=?",(r['cuenta'],r['id'])):
            r['huella_'+k]=h


def standalone(books,mark_until):
    """Misma cinta y economía. Reutiliza una valoración solo si coincide toda la posición."""
    marks=defaultdict(set)
    for b in books.values():
        for terms,mark in b.get('marks',{}).items():
            marks[terms].add(mark)
    summary={k:dict(closed=0,realized=0.,open=0,priced=0,floating=0.) for k in ('V1','P3')}
    with w.ro(w.LIVE/'stream.sqlite') as c:
        for k,ref,t,px,sl,tp,size,risk,end,net,expiry in c.execute("""
          select e.book,e.ref,e.fill,e.price,e.sl,e.tp,e.lots,e.risk,r.closed,r.net,
                 json_extract(p.data,'$.expiry') from executions e left join results r using(book,ref)
          left join pending p using(ref) where e.book in ('V1','P3') and e.code=1 and e.fill<=?""",(mark_until,)):
            b=summary[k]
            if end is not None and end<=mark_until and net is not None:
                b['closed']+=1
                b['realized']+=net
            else:
                b['open']+=1
                values=marks.get((ref,t,px,sl,tp,size,round(risk,6),expiry),set())
                if len(values)==1:
                    b['priced']+=1
                    b['floating']+=next(iter(values))
    for b in summary.values():
        if b['priced']!=b['open']:b['floating']=None
        if not b['closed']:b['realized']=None
    return summary


def publish(db,now,cut,grid,samples,books,mark_until):
    rows,pairs,diffs=build(cut,now,grid,samples)
    summary={k:summarize([r for r in rows if r['cuenta']==k]) for k in ('D001','D002')}
    proposals=[r for r in rows if r['propuesta']]
    ledger=books['HybridV1','Flexible']['ledger']
    for r in proposals:
        if r['cuenta']!='D002':continue
        key=r['id']
        if r['estrategia']!='V1':
            kind='K0' if r['estrategia'].startswith('K0') else 'Impulse'
            key=f"{kind}|{r['simbolo']}|{r['prevista_ms']}"
        if key in ledger:
            r.update({'virtual_'+k:v for k,v in ledger[key].items()})
    post=[x for x in ledger.values() if cut<=int(x['request'])<=min(max(grid),mark_until)]
    settled=[float(x['net']) for x in post if x['net']!='']
    window=dict(propuestas=len(post),cierres=len(settled),realizado=sum(settled) if settled else None,
                decisiones=dict(Counter(x['reason'] for x in post)))
    anchor(db,now,proposals)
    # Registro incremental en la telemetría local. No se escribe en ningún libro de inversión.
    db.execute("""create table if not exists flujo_historial(
                cuenta text,ref text,observado integer,registro text,primary key(cuenta,ref,observado))""")
    for r in proposals:
        key=(r['cuenta'],r['id'])
        old=db.execute('select registro from flujo_historial where cuenta=? and ref=? order by observado desc limit 1',key).fetchone()
        packet=json.dumps(r,sort_keys=True,ensure_ascii=False,allow_nan=False)
        if not old or old[0]!=packet:
            db.execute('insert into flujo_historial values(?,?,?,?)',(*key,now,packet))
    db.commit()
    records('recorrido.csv',rows,['cuenta','estrategia','simbolo','id',*CLOCK,'tipo','motivo'])
    records('propuestas.csv',proposals,['cuenta','estrategia','simbolo','id',*CLOCK,'tipo','motivo'])
    records('decisiones_distintas.csv',diffs,['corte','simbolo','experto_p3','V1_lado','P3_lado','V1_resultado','P3_resultado','V1_neto','P3_neto'])
    doc=['# Quantum · Recorrido de oportunidades', '',
         f'Cortes hasta {bog(max(grid))}. Inicio de D002 en {bog(cut)}. Las dos cuentas se muestran por separado.',
         '', '[Todas las evaluaciones](recorrido.csv) · [Solo propuestas](propuestas.csv) · [Decisiones distintas](decisiones_distintas.csv)',
         '', '| Demo | Previstas | Completas | Abstenciones | Propuestas | Recibidas | Reservadas | Enviadas | Confirmadas | Cerradas |',
         '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for acct,counts in summary.items():
        doc.append('| '+acct+' | '+' | '.join(str(v) for k,v in counts.items() if k!='causas')+' |')
    if now-mark_until>2*w.M5:
        doc+=['',f'**Valoración atrasada.** La última marca tiene {(now-mark_until)/60000:.1f} minutos. El flotante puede haber cambiado.']
    doc+=['','Son evaluaciones por fuente e instrumento. Los acuses de abstención no son propuestas. '
          'Cada fila conserva los tiempos originales en milisegundos Unix. La hora prevista se muestra en Bogotá. '
          'Los campos vacíos representan etapas que no aplican o que carecen de comprobante. La reserva acredita el plan inicial. '
          'El control final aún puede rechazarlo. La principal acredita envíos mediante latencia del servidor aunque falte la hora exacta.',
          '', '## Resultado de cada propuesta por cuenta','']
    for acct,counts in summary.items():
        for k,n in counts['causas'].items():doc.append(f'- {acct} · {k} × {n}')
    postval=f"{sum(settled):.3f} USD" if settled else 'sin cierres valorables'
    doc+=['',f"En el libro virtual Hybrid V1 Flexible, desde la activación de la D002 y hasta el corte común de ambas fuentes, "
          f"hubo {len(post)} propuestas, {len(settled)} cierres y un saldo realizado de {postval}. "
          'Las columnas virtuales identifican la referencia de comparación. Solo el comprobante de la cuenta acredita un envío o ejecución.']
    doc+=['','Un aviso general cercano a la señal queda en su propia columna. Solo se atribuye una retención de identidad '
          'cuando hay un bloqueo persistente sin revisión posterior al decidir. La falta de acuse no se atribuye al bróker.',
          '', 'Las huellas enlazan el lote original de NanoJev y el primer testigo directo disponible de K0 en la ventana posterior. '
          'Este testigo es de otra sesión y nunca se utiliza como precio de ejecución de la D002. '
          'El registro local distingue la hora del tick, su recepción y el archivo posterior de la huella.',
          '', '## V1 y P3 en el mismo corte e instrumento','',
          f"Desde la activación de Flexible hubo {pairs['igual']} decisiones iguales, {pairs['distinta']} distintas y {pairs['sin_par']} sin pareja válida entre los sellos oportunos. "
          'El contraste exige la misma predicción fuente y el mismo sello. Una abstención vale cero únicamente en el contraste por oportunidad. '
          'Los rechazos y las posiciones pendientes se mantienen sin valorar.',
          '',f'## Libros virtuales al {bog(mark_until)}','',
          '| Libro | Modalidad | Cerradas | Realizado USD | Abiertas valorables | Flotante USD | Censuradas |',
          '|---|---|---:|---:|---:|---:|---:|']
    marks=[]
    for (name,mode),b in sorted(books.items()):
        if mode not in ('Flexible','B'):continue
        marks.append({k:b[k] for k in ('model','policy','closed','net','open_valid','floating','censored')})
        doc.append(f"| {name} | {mode} | {b['closed']} | {b['net']:.3f} | {b['open_valid']} | {b['floating']:.3f} | {b['censored']} |")
    native_marks=standalone(books,mark_until)
    doc+=['','### Libros neuronales individuales al mismo corte','',
          '| Libro | Cierres | Realizado USD | Abiertas | Valoradas | Flotante USD |',
          '|---|---:|---:|---:|---:|---:|']
    for name,b in native_marks.items():
        fmt=lambda v:'—' if v is None else format(v,'.3f')
        doc.append(f"| {name} | {b['closed']} | {fmt(b['realized'])} | {b['open']} | {b['priced']} | {fmt(b['floating'])} |")
    doc+=['','Se aprovecha la marca común solo con igualdad de referencia, ejecución, precio, SL, TP, lotes, riesgo y vencimiento. '
          'Sin marca equivalente se deja el flotante pendiente.',
          '', 'Cada libro mantiene su capital y su fecha de inicio. Las cifras incluyen el periodo virtual previo a la activación demo. '
          'Las coincidencias entre libros se cuentan una sola vez en el análisis por oportunidad. No se suman estos importes.']
    w.put(w.OUT/'conversion.md','\n'.join(doc)+'\n')
    w.put(w.OUT/'conversion.json',json.dumps(dict(at=now,until=max(grid),epoch=cut,accounts=summary,
          pairs=pairs,virtual=marks,individual=native_marks,virtual_until=mark_until,flexible_desde_alta=window),ensure_ascii=False,indent=2,allow_nan=False))
    return summary
