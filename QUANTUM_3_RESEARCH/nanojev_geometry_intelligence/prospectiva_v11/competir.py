"""V1.1 | observador de geometrías en memoria y SQLite independiente, sin permisos operativos."""
import sys, os, time, hashlib, math, json, sqlite3, io, datetime as dt, contextlib, msvcrt, statistics
from pathlib import Path
from types import SimpleNamespace as NS
from decimal import Decimal as D,ROUND_FLOOR
import psutil, numpy as np
P=Path(__file__).resolve().parent
L=P.parents[1]; C=L/'Quantum_Experimental/competicion'; E=C/'enlace'; R=E/'run'
Q=L.parent/'quantum/evolution23'; W=L/'runtime_v02_integracion_D002'; V=L/'quantum_neural_rust/v03/live'
MT=C/'MT5_Flexible'; BUS=R/'v1_D002_wal.sqlite'
LIVE=P/'competencia.sqlite'; F=P/'freeze.json'
MODES=('G0','TIME60','G1a','G1b','G2')
STEP=300000;UTC=dt.timezone.utc; BOG=dt.timezone(dt.timedelta(hours=-5))
def require(v,msg):
    if not v:raise ValueError(msg)
def now():return time.time_ns()//1000000
def iso(t):return dt.datetime.fromtimestamp(t/1000,BOG).isoformat(timespec='milliseconds')
def day(t):return t//86400000
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def read(f):return json.loads(f.read_bytes())
def pack(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'),sort_keys=True,allow_nan=False)
def write(f,x):
    tmp=f.with_suffix('.stage'+str(os.getpid()))
    tmp.write_text(json.dumps(x,ensure_ascii=False,sort_keys=True,indent=1,allow_nan=False),'utf8')
    os.replace(tmp,f)
def ro(f):
    db=sqlite3.connect(f.as_uri()+'?mode=ro',uri=True,isolation_level=None,timeout=.06)
    db.execute('pragma query_only=on')
    return contextlib.closing(db)
require(sys.flags.isolated and sys.dont_write_bytecode and __debug__,'usar -I -B')
require(sha(E/'reservaD002.py')=='8276d592d7c0b0d587e1954d8d7a0b448b772f0c4524e5f9e93f2f2b411b348c','S4')
sys.path[:0]=[str(E),str(Q)]
import reservaD002 as s4
from local_conversion import receipt_D002
from local_watch import SY
TERMS=read(C.parent/'contracts.json')['terms']
MODEL=read(C.parent/'seal.json')['files']['weights1.npz']
require(set(TERMS)==set(SY) and MODEL=='be480eeaeac6c30212015605823f56ae3343a83d243ecbaaf7e0a7f08358c26e','model')
def pins():
    return {str(f.relative_to(L.parent)):sha(f) for f in (
        P/'competir.py',P/'protocolo.md',Q/'local_conversion.py',Q/'local_watch.py',
        E/'reservaD002.py',C/'admision.py',C/'perfiles.json',C.parent/'contracts.json',
        W/'primera_operacion.sql',P.parent/'configs/geometries.json',
        *(P.parent/'rust/src'/k for k in ('invalidation.rs','geometry.rs','pivots.rs','engine.inc','target_engine.rs')))}
def permits():
    s=read(R/'estado.json')
    require(s['account']=='D002' and s['profile']=='HybridV1_Flexible' and s['mode']=='demo' and s['runtime']=='V0.2'
        and s['shadow_p3'] and s['permits'] and not s['hold'] and not s['stop'] and not s['errors'] and not s['receipt_error']
        and 0<=now()-s['ts']<12000,'service_not_ready')
    return s
def limit_io(k,a):
    if k in ('socket.connect','subprocess.Popen','os.system','os.startfile'):raise PermissionError('isolated')
    if k=='sqlite3.connect':
        name=str(a[0])
        if name!=str(LIVE) and name not in [x.as_uri()+'?mode=ro' for x in (R/'demo.sqlite',V/'stream.sqlite',BUS)]:raise PermissionError('sqlite destination')
    if k=='open' and isinstance(a[0],str) and a[2]&(os.O_WRONLY|os.O_CREAT|os.O_RDWR|os.O_TRUNC):
        if not Path(a[0]).resolve().is_relative_to(P):raise PermissionError('write outside lab')
def reader():
    # Keep only quotations, contract calculations and read-only reconciliation. Never spawn a terminal to log in.
    grant=read(R/'permiso.json')
    require(grant['server']=='Deriv-Demo' and grant['login']==-102 and grant['only_demo'] is True,'account_pin')
    pid=grant['terminal_pid']; proc=psutil.Process(pid)
    exe=MT/'terminal64.exe'
    require(Path(proc.exe())==exe and proc.create_time()==grant['created'] and sha(exe).upper()==json.loads((C/'instalacion.json').read_text(encoding='utf-8-sig'))['sha256'],'terminal_pin')
    import MetaTrader5 as mt
    for name,m in list(sys.modules.items()):
        if name.split('.')[0]=='MetaTrader5':
            for key in list(vars(m)):
                if (key.startswith('order_') and key not in ('order_calc_profit','order_calc_margin')) or key in ('login','market_book_add','market_book_release','symbol_select'):
                    delattr(m,key)
    require(not hasattr(mt,'order_send') and not hasattr(mt,'order_check') and not hasattr(mt,'login'),'write_api')
    require(proc.is_running() and mt.initialize(path=str(exe),portable=True,timeout=3500),'mt_reader')
    def identity():
        ti,a=mt.terminal_info(),mt.account_info()
        require(proc.is_running() and ti and ti.connected and Path(ti.path)==Path(ti.data_path)==MT and a and a.login==grant['login']
           and a.server=='Deriv-Demo' and a.trade_mode==mt.ACCOUNT_TRADE_MODE_DEMO and a.currency=='USD' and a.margin_mode==mt.ACCOUNT_MARGIN_MODE_RETAIL_HEDGING,'identity')
        return a
    def spec(sym):
        x=mt.symbol_info(sym);c=TERMS[sym]
        require(x and x.name==sym and x.visible and x.trade_mode==mt.SYMBOL_TRADE_MODE_FULL and x.filling_mode&1 and x.order_mode&49==49
          and x.point==x.trade_tick_size==.01 and x.trade_contract_size==c['contract'] and x.volume_step==c['step'] and x.volume_min==c['min'] and x.volume_max==c['max']
          and x.trade_stops_level==c['level'] and 0<=x.trade_freeze_level<c['level'] and x.currency_profit=='USD','changed_spec')
    def tape(sym,lo,hi):
        require(0<lo<=hi<=now() and hi-lo<=61000,'interval')
        a=mt.copy_ticks_range(sym,dt.datetime.fromtimestamp(lo//1000,UTC),dt.datetime.fromtimestamp(hi//1000+1,UTC),mt.COPY_TICKS_ALL)
        require(a is not None,'ticks_unavailable')
        rows=[(int(t),round(b*100),round(o*100)) for t,b,o in zip(a['time_msc'],a['bid'],a['ask']) if lo<=t<=hi]
        require(all(0<b<=o for t,b,o in rows) and all(x[0]<=y[0] for x,y in zip(rows,rows[1:])),'tick_integrity')
        return rows
    identity()
    for sym in SY:spec(sym)
    return NS(identity=identity,spec=spec,tape=tape,tick=mt.symbol_info_tick,positions=mt.positions_get,orders=mt.orders_get,
        history=mt.history_deals_get,close=mt.shutdown,order_calc_profit=mt.order_calc_profit,order_calc_margin=mt.order_calc_margin)
def reference(api):
    a=api.identity()
    require(api.positions()==() and api.orders()==(),'start_flat')
    with ro(R/'demo.sqlite') as d:
        d.row_factory=sqlite3.Row;d.execute('begin')
        state=dict(d.execute('select * from state').fetchone())
        n=0
        for val, in d.execute('select net from deals order by actual desc,ticket desc'):
            if val>=0:break
            n+=1
        require(not state['daystop'] and not state['ddstop'] and not d.execute("select 1 from reviews where status in ('UNKNOWN','OPEN')").fetchone() and a.balance==a.equity,'start_risk')
    return dict(balance=a.balance,high=state['high'],opening=state['opening'],streak=n,day=day(now()),daily=False,stop='',pos=[],maxdd=max(0.,1-a.equity/state['high']),start=a.balance)
def valid_seal(row,t):
    require(row['model']==MODEL and row['expert']=='V1' and t==row['origin']==row['request'] and t<=row['producer_available']<=row['sealed']<=row['commit']<=row['seen']<t+1000
        and row['symbol'] in SY and row['selector_verified'] and row['proof_ok'],'v1_seal')
    b,s=row['buy'],row['sell']
    require(math.isfinite(b+s) and math.isfinite(row['atr']) and row['atr']>0 and row['side']==(0 if max(b,s)<.10 else (1 if b>=s else -1)),'choice')
def pivots(bars,s):
    ix=4 if s>0 else 3
    prices=[b[ix] for b in bars]
    return [[prices[i],int(bars[i+2][1])] for i in range(2,len(bars)-2)
         if all(s*(prices[j]-prices[i])>0 for j in (i-2,i-1,i+1,i+2))]
def context(t,row,chunk):
    j=SY.index(row['symbol'])
    with ro(V/'stream.sqlite') as d:
        bars=[json.loads(raw) for raw, in d.execute('select raw from bars where j=? and k=5 and t<=? order by t',(j,t))]
    raw=(V/'quotes'/f'{t-STEP}.npz').read_bytes()
    require(hashlib.sha256(raw).hexdigest()==chunk,'chunk_changed')
    with np.load(io.BytesIO(raw),allow_pickle=False) as data:
        lo,hi,stamp=map(int,data['interval']);q=data[f'arr_{j}'].astype('i8')
    require(lo==t-STEP and hi==t and stamp==row['producer_available'] and len(q) and (q[:,0]>=0).all() and (q[:,0]<STEP).all()
       and (np.diff(q[:,0])>=0).all() and (q[:,2]>=q[:,1]).all() and (q[:,1]>0).all(),'pre_entry_path')
    mids=(q[:,1]+q[:,2])*.5
    if bars and bars[-1][1]==lo:
        bars.append([lo,t,mids[0],max(mids),min(mids),mids[-1]])
    require(len(bars)>=5 and bars[-1][1]==t and bars[-1][3]==max(mids) and bars[-1][4]==min(mids),'m5_data')
    return dict(levels=pivots(bars,row['side']),p90=int(sorted(q[:,2]-q[:,1])[math.ceil(len(q)*.9)-1]),last_bar=t,sha=chunk)
def geometry(mode,x,s,atr,ctx):
    w=max(1,math.floor(atr+.5));target=x+s*((3*w+1)//2)
    stop=x-s*w;why='';level=None
    if mode in ('G1a','G1b'):stop=x-s*math.floor(atr*(1.25 if mode=='G1a' else 1.5)+.5)
    if mode=='G2':
        level=next((a for a in reversed(ctx['levels']) if s*(x-a[0])>0),None)
        if level is None:why='missing_level'
        else:
            trial=s*math.floor(s*level[0]-max(2,ctx['p90'],.10*atr))
            distance=(x-trial)*s
            if distance<.75*atr:why='under075'
            elif distance>3*atr:why='over3'
            else:stop=trial
    return dict(sl=stop,tp=target,fallback=why,level=level)
def size(api,sym,side,q,g,cap,free):
    c=TERMS[sym];x=q['ask'] if side>0 else q['bid']
    sl,tp=g['sl'],g['tp'];step=D(str(c['step']));unit=D(c['contract'])/100
    loss=unit*(abs(x-sl)+c['fee_ticks']);margin=unit*x/D(c['leverage'])
    require(side*(tp-x)>c['fee_ticks'] and cap>0 and free>0,'budget_or_geometry')
    lots=(min(cap/loss,free/margin,D(str(c['max'])))/step).to_integral_value(rounding=ROUND_FLOOR)*step
    require(lots>=D(str(c['min'])),'budget_or_margin')
    r=dict(symbol=sym,side=side,executed_quote=x,reference_lots=str(lots),risk=str(loss*lots),margin=str(margin*lots),**g)
    return s4.dimension(api,0 if side>0 else 1,r,c,q,cap,free)

def money(pos,px=None):
    c=TERMS[pos['symbol']]
    return (pos['side']*((pos['mark'] if px is None else px)-pos['px'])-c['fee_ticks'])*c['contract']*pos['lots']/100
def equity(b):
    return b['balance']+sum(money(x) for x in b['pos'])
def mark(b,t):
    eq=equity(b)
    if day(t)!=b['day']:b.update(day=day(t),opening=eq,daily=False)
    b['high']=max(b['high'],eq)
    b['maxdd']=max(b['maxdd'],1-eq/b['high'])
    if eq<=b['high']*.97:b['stop']='drawdown'
    if eq<=b['opening']*.985:b['daily']=True
def allowance(b,t,sym):
    mark(b,t)
    require(not b['stop'] and not b['daily'],b['stop'] or 'daily')
    require(len(b['pos'])<2,'slots')
    active=[dict(risk=p['nominal'],pnl=money(p)+p['fee'],symbol=p['symbol']) for p in b['pos']]
    cap=s4.allowance(NS(balance=b['balance'],equity=equity(b)),b,active,sym,b['streak'])
    free=D(str(equity(b)))-sum((D(p['margin']) for p in b['pos']),D(0))
    return cap,free
def store(db,b):
    db.execute('update books set state=? where mode=?',(pack(b),b['mode']))
def books(db):return [json.loads(raw) for raw, in db.execute('select state from books order by rowid')]
def event(db,t,kind,detail):
    db.execute('insert into events values(?,?,?,?)',(t,now(),kind,pack(detail)))
def end(db,b,p,why,exit_t,px):
    result=None if px is None else round(money(p,px),9)
    if b:
        b['pos'].remove(p)
        if result is None:b['stop']='coverage:'+why
        else:
            b['balance']=round(b['balance']+result,9)
            b['streak']=b['streak']+1 if result<0 else 0
    db.execute('insert into outcomes values(?,?,?,?,?,?,?,?)',(p['book'],p['ref'],exit_t,why,px,result,pack(p),now()))
def exit_rule(p,t,bid,ask):
    mark=bid if p['side']>0 else ask
    p['mark']=mark
    p['mfe']=max(p['mfe'],money(p));p['mae']=min(p['mae'],money(p))
    if p['side']*(mark-p['sl'])<=0:return 'SL',mark
    if p['side']*(mark-p['tp'])>=0:return 'TP',p['tp']
    if p['ttl'] and t>=p['ttl']:return 'TIME60',mark
    return None,mark
def update(db,api,hi):
    states=books(db)
    pairs=[json.loads(a) for a, in db.execute('select data from paired')]
    positions=[(b,p) for b in states for p in b['pos']]+[(None,p) for p in pairs]
    if not positions:return
    api.identity()
    # The prefix at the preceding cursor must still be exactly reproducible.
    ticks={};queue=[];removed=set()
    for i,(b,p) in enumerate(positions):
        lo=p['last'];sym=p['symbol']
        if hi<lo:continue
        if hi-lo>61000:
            queue.append((lo+60001,-1,0,i,'coverage',None));continue
        if (lo,sym) not in ticks:ticks[lo,sym]=api.tape(sym,lo,hi)
        tape=ticks[lo,sym];n=len(p['prefix'])
        if [list(x) for x in tape[:n]]!=p['prefix']:
            queue.append((lo,-1,0,i,'revised_quote',None));continue
        last=lo
        for k,(t,bid,ask) in enumerate(tape[n:],n):
            if t-last>60000 or last<p['fund']<=t:
                queue.append((min(last+60001,p['fund']),-1,0,i,'funding_unknown' if p['fund']<=last+60001 else 'gap',None));break
            queue.append((t,SY.index(sym),k,i,bid,ask));last=t
        else:
            if hi-last>60000 or last<p['fund']<=hi:queue.append((min(last+60001,p['fund']),-1,0,i,'funding_unknown' if p['fund']<=last+60001 else 'gap',None))
    for t,j,k,i,bid,ask in sorted(queue):
        if i in removed:continue
        b,p=positions[i]
        if j<0:why,px=bid,None
        else:
            if p['last']!=t:p['last']=t;p['prefix']=[]
            p['prefix'].append([t,bid,ask])
            why,px=exit_rule(p,t,bid,ask)
        if why:
            end(db,b,p,why,t,px);removed.add(i)
            if not b:db.execute('delete from paired where mode=? and ref=?',(p['book'],p['ref']))
        if b:mark(b,t)
    for b in states:store(db,b)
    for i,(b,p) in enumerate(positions):
        if not b and i not in removed:db.execute('update paired set data=? where mode=? and ref=?',(pack(p),p['book'],p['ref']))
def position(book,row,q,r):
    t=q['source'];sym=row['symbol'];c=TERMS[sym];v=float(r['reference_lots']);s=row['side']
    p=dict(book=book,ref=row['id'],symbol=sym,side=s,px=r['executed_quote'],lots=v,entry=t,sl=r['sl'],tp=r['tp'],fee=v*c['contract']*c['fee_ticks']/100,
       spread=v*c['contract']*(q['ask']-q['bid'])/100,margin=r['margin'],nominal=float(r['risk']),risk=float(r['reserved_risk']),fallback=r['fallback'],
       ttl=row['request']+3600000 if book.split('/')[-1]=='TIME60' else None,fund=day(t)*86400000+75600000,
       mark=q['bid'] if s>0 else q['ask'],last=t,prefix=[[t,q['bid'],q['ask']]],mfe=0.,mae=0.)
    if p['fund']<=t:p['fund']+=86400000
    p['mae']=min(money(p),0.)
    return p
def admit(db,api,row,q,ctx,live=True):
    t=q['source'];s=row['side'];sym=row['symbol'];x=q['ask'] if s>0 else q['bid'];ref=row['id']
    states=books(db);common=None;cache={}
    if live:
        require(t>=row['request']+1000 and now()<=row['request']+5000 and 0<=now()-t<2000,'window')
        api.identity();api.spec(sym)
    for b in states:
        m=b['mode']
        g=geometry(m,x,s,row['atr'],ctx)
        def evaluate(label,budget,portfolio):
            key=(g['sl'],g['tp'],*budget)
            if key not in cache:
                cache[key]=size(api,sym,s,q,g,*budget)
            r=dict(cache[key],**g)
            p=position(label,row,q,r)
            if portfolio:
                portfolio['pos'].append(p);mark(portfolio,t);store(db,portfolio)
            else:db.execute('insert into paired values(?,?,?)',(label,ref,pack(p)))
            return dict(valuation=r,cap=str(budget[0]),free=str(budget[1]),quote=q)
        for branch in [m,'pair/'+m]:
            pair=branch.startswith('pair/')
            if pair and common is None:continue
            try:
                budget=common if pair else allowance(b,t,sym)
                detail=evaluate(branch,budget,None if pair else b)
                if branch=='G0':common=budget
                status='open'
            except ValueError as exc:
                if str(exc) in ('S4_contract_drift','S4_broker_values','invalid_broker_valuation','S4_bounds'):raise
                status='rejected';detail=dict(reason=str(exc),geometry=g,quote=q)
            db.execute('insert into decisions values(?,?,?,?,?,?)',(branch,ref,t,now(),status,pack(detail)))
    if live:
        api.identity();permits()
        direct=api.tick(sym)
        require(direct and (direct.time_msc,round(direct.bid*100),round(direct.ask*100))==(t,q['bid'],q['ask']),'changed_quote')
        require(now()<=row['request']+5000 and 0<=now()-t<2000,'late_sizing')
def schema(db):
    db.executescript('''
    create table if not exists meta(k text primary key,v text);
    create table if not exists cuts(t integer primary key,seen integer,status text,details text);
    create table if not exists forecasts(ref text primary key,t integer,j integer,side integer,seal integer,packet text,unique(t,j));
    create table if not exists books(mode text primary key,state text);
    create table if not exists decisions(mode text,ref text,t integer,recorded integer,status text,data text,primary key(mode,ref));
    create table if not exists paired(mode text,ref text,data text,primary key(mode,ref));
    create table if not exists outcomes(mode text,ref text,t integer,reason text,price integer,net real,data text,recorded integer,primary key(mode,ref));
    create table if not exists events(t integer,recorded integer,kind text,data text);
    ''')
def seed(db,seed_state,freeze):
    with db:
        db.execute('insert into meta values(?,?)',('freeze',pack(freeze)))
        for m in MODES:db.execute('insert into books values(?,?)',(m,pack(dict(seed_state,mode=m))))
def reject(db,t,x,why):
    for m in MODES:db.execute('insert into decisions values(?,?,?,?,?,?)',(m,x['id'],t,now(),'unavailable',pack(dict(reason=why))))
def skip_pending(db):
    with db:
        for t,raw in list(db.execute("select t,packet from forecasts f where side!=0 and not exists(select 1 from decisions d where f.ref=d.ref)")):
            reject(db,t,json.loads(raw),'interrupted_no_replay')
def fetch(t):
    with ro(BUS) as d:
        delivery=d.execute('select ts,review,batch,epoch from delivered where t=?',(t,)).fetchone()
    if not delivery:return
    with ro(R/'demo.sqlite') as d:
        handed=d.execute("select ms from log where kind='handoff' and id=?",(str(t),)).fetchone()
        if not handed:return
        neural=d.execute("select body from log where kind='neural' and id=?",(str(t),)).fetchone()
    require(neural and not delivery[1] and t<=delivery[0]<=handed[0]<t+1000,'review_or_stale')
    obj=json.loads(neural[0]);rows=json.loads(delivery[2])
    require(rows==obj['decisions'] and delivery[3]==obj['transport']['epoch']==permits()['transport_epoch'] and len(rows)==4,'receipt')
    for j,row in enumerate(rows):
        valid_seal(row,t);require(row['symbol']==SY[j] and row['id']==f"N|{t*10+j}|{row['side']}",'ref')
    return obj,handed[0]
def seal(db,t,obj,handoff,freeze):
    mark=now();require(t>freeze['start'] and t<=handoff<=mark<t+1000,'seal_late')
    with db:
        db.execute('insert into cuts values(?,?,?,?)',(t,mark,'sealed',pack(dict(handoff=handoff,transport=obj['transport'],rules=freeze['rules']))))
        for j,x in enumerate(obj['decisions']):
            db.execute('insert into forecasts values(?,?,?,?,?,?)',(x['id'],t,j,x['side'],x['sealed'],pack(x)))
        require(now()<t+1000,'late_commit')
    require(now()<t+1000,'late_confirm')
def confirm(db,t,obj):
    # Compare after V1 publishes its original independent reference. Do not read outcomes.
    while now()<t+1200:
        try:
            match=receipt_D002(obj)
            if all(v['matched_D002'] for v in match):return match
        except sqlite3.OperationalError:pass
        time.sleep(.018)
    raise ValueError('source_not_corroborated')
def fresh(api,row):
    t=row['request'];sym=row['symbol']
    x=api.tick(sym);tm=now()
    if not x or x.time_msc<t+1000:return
    require(x.time_msc<=tm<=t+5000 and tm-x.time_msc<2000,'old_or_future_tick')
    q=(x.time_msc,round(x.bid*100),round(x.ask*100))
    tape=api.tape(sym,t+1000,x.time_msc)
    if not tape or tape[-1]!=q:return
    require(q[1]>0 and q[2]>q[1] and tape[0][1:]==q[1:],'quote_changed')
    return dict(source=q[0],bid=q[1],ask=q[2],first=tape[0][0])
def cycle(db,api,t,freeze):
    start=time.perf_counter();got=None
    while now()<t+1000 and time.perf_counter()-start<1.02:
        try:got=fetch(t)
        except sqlite3.OperationalError:pass
        if got:break
        time.sleep(.013)
    if not got:
        pub=read(R/'publisherD002.json')
        with db:db.execute('insert into cuts values(?,?,?,?)',(t,now(),'off_session' if pub.get('t')==t and pub['phase']=='off_session' else 'no_delivery',pack(dict(phase=pub['phase']))))
        return
    obj,hand=got
    seal(db,t,obj,hand,freeze)
    same=confirm(db,t,obj)
    with db:db.execute("update cuts set status='verified' where t=?",(t,))
    todo=[x for x in same if x['side']]
    if not todo:return
    ctx={x['symbol']:context(t,x,obj['transport']['chunk']) for x in todo}
    with db:event(db,t,'geometry_context',ctx)
    while todo and now()<t+5000:
        if now()<t+1000:time.sleep(.005);continue
        ready=[]
        for x in list(todo):
            try:q=fresh(api,x)
            except ValueError as exc:
                with db:reject(db,t,x,str(exc))
                todo.remove(x);continue
            if q:ready.append((q['source'],SY.index(x['symbol']),x,q))
        for u,j,x,q in sorted(ready):
            with db:
                db.execute('begin immediate')
                prev=db.execute("select max(t) from decisions where status='open'").fetchone()[0]
                require(not prev or u>=prev,'out_of_order')
                update(db,api,u)
                admit(db,api,x,q,ctx[x['symbol']])
            todo.remove(x)
        time.sleep(.012)
    with db:
        for x in todo:reject(db,t,x,'no_executable_quote')

def first(api):
    floor=read(W/'released.json')['cut_exclusive']
    acc=api.identity()
    h=api.history(dt.datetime.fromtimestamp(floor/1000,UTC),dt.datetime.fromtimestamp(now()/1000+3,UTC))
    require(h is not None,'history')
    entries=[d for d in h if d.entry==0 and d.type in (0,1) and d.time_msc>floor and d.magic==30902901]
    with ro(R/'demo.sqlite') as d:
        d.row_factory=sqlite3.Row;d.execute('begin')
        require(d.execute("select v from control where k='v02_floor'").fetchone()[0]==str(floor),'floor')
        z=d.execute((W/'primera_operacion.sql').read_text('utf8')).fetchone()
        requests=d.execute("select count(*) from log where ms>? and kind='attempt'",(floor,)).fetchone()[0]
        signals=list(d.execute("select status,count(*) from decisions where ms>? group by status",(floor,)))
        active=d.execute("select count(*) from reviews where status in ('OPEN','UNKNOWN')").fetchone()[0]
    info=dict(at=iso(now()),demo='D002',floor=iso(floor),balance=acc.balance,equity=acc.equity,positions=len(api.positions()),orders=len(api.orders()),unresolved=active,
      requests=requests,entries=len(entries),decisions={k:v for k,v in signals},first=None,classification='pendiente')
    if z:
        z=dict(z);ticket=z['ticket'];require(entries and min(entries,key=lambda d:d.time_msc).position_id==ticket,'first_mismatch')
        rows=[u for u in h if u.position_id==ticket]
        z['broker']=[{k:getattr(x,k) for k in ('time_msc','entry','price','ticket','volume','reason','profit','commission','fee','swap')} for x in rows]
        for k in ('original_signal','transport','quote_ticks','custody_first_check','all_deals'):
            if isinstance(z[k],str):z[k]=json.loads(z[k])
        info['first']=z
        if z['close_ms']:
            net=sum(u.profit+u.fee+u.swap+u.commission for u in rows)
            require(any(u.entry in (1,3) for u in rows) and abs(net-z['net_usd'])<1e-6,'settlement_mismatch')
            if z['custody_exit_reason']=='protection' or (z['custody_first_check'] or {}).get('protection'):tag='incidencia_de_ejecucion'
            elif z['strategy']!='Z_NEURAL':tag='core'
            elif rows[-1].reason in (4,5) and z['custody_first_check']:tag='resultado_economico_V1'
            else:tag='intervencion_o_causa_por_conciliar'
        else:tag='abierta'
        info['classification']=tag
    elif entries:info['classification']='pendiente_de_conciliacion'
    write(P/'primera_D002.json',info)
    return info
def mirror(db,api):
    try:
        a=first(api)
        with db:
            if not db.execute('select 1 from meta where k=?',('first:'+a['classification'],)).fetchone():
                db.execute('insert into meta values(?,?)',('first:'+a['classification'],pack(a)))
    except Exception as ex:
        with db:event(db,now(),'demo_read_error',str(ex))
def report(db):
    from collections import Counter
    cfg=json.loads(db.execute("select v from meta where k='freeze'").fetchone()[0])
    t=now()
    snaps=list(db.execute('select t,status,seen from cuts order by t'));good=[u for u,k,s in snaps if k=='verified']
    days=1+(t-18000000)//86400000-(cfg['start']-18000000)//86400000
    sess=len(set(day(u) for u in good));hours=len(good)/12
    stats=[]
    for b in books(db):
        m=b['mode']
        vals=[n for n, in db.execute('select net from outcomes where mode=? and net is not null order by t',(m,))]
        gain=sum(n for n in vals if n>0);loss=-sum(n for n in vals if n<0)
        rs=[n/json.loads(raw)['risk'] for n,raw in db.execute('select net,data from outcomes where mode=? and net is not null',(m,))]
        count=db.execute("select count(*) from decisions where mode=? and status='open'",(m,)).fetchone()[0]
        stats.append(dict(mode=m,entries=count,closed=len(vals),wins=sum(n>0 for n in vals),losses=sum(n<0 for n in vals),
             net=round(sum(vals),6) if vals else None,expectancy=sum(vals)/len(vals) if vals else None,mean_r=statistics.mean(rs) if rs else None,
             open=len(b['pos']),floating=round(equity(b)-b['balance'],6),dd=b['maxdd'],pf=gain/loss if loss else None,
             capital=b['balance'],blocked=b['stop'] or ('daily' if b['daily'] else ''),unknown=count-len(vals)-len(b['pos']),
             per_calendar=count/days,per_session=count/sess if sess else None,per_hour=count/hours if hours else None,
             reasons=dict(Counter(json.loads(r)['reason'] for r, in db.execute("select data from decisions where mode=? and status!='open'",(m,))))))
    pairs={}
    for m in MODES[1:]:
        rows=[(aa,bb,json.loads(da),json.loads(dx)) for aa,bb,da,dx in db.execute("""select a.net,b.net,a.data,b.data from outcomes a join outcomes b using(ref)
        where a.mode='pair/G0' and b.mode=? and a.net is not null and b.net is not null""",('pair/'+m,))]
        pairs[m]=dict(n=len(rows),distinct=sum(a['sl']!=b['sl'] or a['ttl']!=b['ttl'] for _,_,a,b in rows),
            fallback=sum(bool(b['fallback']) for _,_,a,b in rows),net_change=sum(y-x for x,y,_,_ in rows) if rows else None,
            rescued=sum(x<0<y for x,y,_,_ in rows),lost=sum(x>0>=y for x,y,_,_ in rows),
            extra_profit=sum(max(0,max(y,0)-max(x,0)) for x,y,_,_ in rows),sacrificed=sum(max(0,max(x,0)-max(y,0)) for x,y,_,_ in rows))
    report=dict(start=iso(cfg['start']),updated=iso(t),virtual_only=True,cuts=dict(Counter(k for _,k,_ in snaps)),sessions_observed=sess,
                hours_equivalent=hours,calendar_dates=days,verified_forecasts=len(good)*4,signals=db.execute("select count(*) from forecasts f join cuts c using(t) where c.status='verified' and f.side!=0").fetchone()[0],
                books=stats,paired=pairs,last_verified=iso(good[-1]) if good else None,provisional=True)
    write(P/'resultados.json',report)
    return report
def connect(create=False):
    require(create or LIVE.is_file(),'missing_db')
    db=sqlite3.connect(str(LIVE),timeout=1.)
    require(db.execute('pragma journal_mode=wal').fetchone()[0]=='wal','WAL')
    db.execute('pragma synchronous=full')
    if create:schema(db)
    return db
def main():
    require(sys.argv[1:] in (['--observer'],['--initialize'],['--check']),'usage')
    psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    sys.addaudithook(limit_io)
    lock=(P/'solo.lock').open('a+b');lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    if sys.argv[1]=='--initialize':
        require(not F.exists() and not LIVE.exists(),'exists')
        permits();api=reader()
        try:
            a=first(api);s=reference(api);h=pins()
            cfg=dict(start=now(),seed=s,pins=h,rules=sha(P/'protocolo.md'),model=MODEL,books=list(MODES),orders=False)
            with contextlib.closing(connect(True)) as db:seed(db,s,cfg);write(F,cfg);report(db)
            print('Initialized',iso(cfg['start']),s,a['classification'])
        finally:api.close()
        return
    if sys.argv[1]=='--check':
        api=reader()
        try:print('read-only',api.identity().server,reference(api),first(api)['classification'])
        finally:api.close()
        return
    if (P/'STOP').exists():return
    cfg=read(F);require(cfg['pins']==pins(),'changed')
    db=connect()
    require(json.loads(db.execute("select v from meta where k='freeze'").fetchone()[0])==cfg,'freeze')
    require(db.execute('pragma quick_check').fetchone()==('ok',),'integrity')
    skip_pending(db)
    api=reader()
    boot=now()
    try:
        t=(boot//STEP+1)*STEP
        prev=db.execute('select max(t) from cuts').fetchone()[0] or cfg['start']//STEP*STEP
        require(t>prev,'clock_rollback')
        with db:
            event(db,boot,'boot',dict(pid=os.getpid(),skipped_blocks=(t-prev)//STEP-1))
        lastreport=lastdemo=laststate=lastquotes=0
        while not (P/'STOP').exists():
            n=now()
            if n>=t:
                try:
                    if n-t>=1000:raise ValueError('machine_gap')
                    cycle(db,api,t,cfg)
                except Exception as ex:
                    with db:
                        event(db,t,'exception',repr(ex)[:200])
                        db.execute('insert or ignore into cuts values(?,?,?,?)',(t,now(),'unavailable',pack(str(ex)[:160])))
                    skip_pending(db)
                t=max(t+STEP,(now()//STEP+1)*STEP);laststate=lastdemo=lastreport=0
                continue
            if t-n<2500:
                time.sleep(min(.035,max(.001,(t-now()-6)/1000)));continue
            if n-lastquotes>1750:
                if any(b['pos'] for b in books(db)) or db.execute('select 1 from paired limit 1').fetchone():
                    with db:
                        db.execute('begin immediate');update(db,api,n-1300)
                lastquotes=n
            if n-laststate>10000:
                s=read(R/'estado.json')
                write(P/'estado.json',dict(ms=n,bogota=iso(n),pid=os.getpid(),next=iso(t),demo_active=s.get('permits'),orders=False,ram_mb=psutil.Process().memory_info().rss//2**20,
                    latest=db.execute('select t,seen,status from cuts order by t desc limit 1').fetchone()))
                laststate=n
            if n-lastreport>60000:
                require(pins()==cfg['pins'],'changed')
                report(db);lastreport=n
            if n-lastdemo>30000 and 7000<n%60000<55000:
                mirror(db,api);lastdemo=n
            time.sleep(.33)
    finally:db.close();api.close();lock.close()
if __name__=='__main__':
    try:main()
    except Exception as error:
        write(P/'error.json',dict(at=iso(now()),error=repr(error)[:240]))
        raise
