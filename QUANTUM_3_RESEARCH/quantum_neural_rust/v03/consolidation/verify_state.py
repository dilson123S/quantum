"""Independent read-only checks. No trading interface."""
import datetime as dt, json, pathlib, sqlite3, sys, hashlib, time
P=pathlib.Path(__file__).resolve().parent;V=P.parent;D=V/'live'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
c=sqlite3.connect((D/'stream.sqlite').as_uri()+'?mode=ro',uri=True,timeout=4)
c.execute("pragma query_only=ON")
if '--backup' in sys.argv:
 fn=P/'pre/stream.sqlite'
 assert not fn.exists()
 with sqlite3.connect(str(fn)) as r:c.backup(r)
 r.close()
c.execute('begin')
assert c.execute('pragma quick_check').fetchone()==('ok',)
start,pos,chain=c.execute('select * from state').fetchone()
last=1797379200000;key=''
for lo,hi,h,u in c.execute('select * from chunks order by lo'):
 assert lo==last and hi>lo and u>=hi
 assert h==sha(D/f'quotes/{lo}.npz')
 key=hashlib.sha256((key+h).encode()).hexdigest();last=hi
assert last==pos and key==chain
one=lambda q:c.execute(q).fetchone()[0]
n=lambda q:one('select count(*) from '+q)
def utc(t):return dt.datetime.fromtimestamp(t/1000,dt.timezone.utc).isoformat()
r={'asof':utc(time.time_ns()/1e6),'ok':True,'through':utc(pos),'chunks':n('chunks'),'hash':key,
 'boots':c.execute('select t,pid,pos from boots order by t desc limit 5').fetchall(),
 'evaluations':dict(c.execute('select status,count(*) from evaluations group by status')),
 'bars':c.execute('select j,k,count(*),max(t) from bars group by j,k').fetchall(),
 'forecasts':n('forecasts'),'mature_sides':n('labels where why>0')}
assert not n('forecasts where sealed>=t+1000 or t>available or available>sealed')
assert not n('labels l join forecasts f using(id) where l.entry<=f.sealed or l.recorded<l.matured')
if n("sqlite_master where type='table' and name='rollout'") and n('rollout'):
 _,t,h,d=c.execute('select * from rollout').fetchone()
 assert h==sha(P/'initial_H1.json') and d==sha(P/'protocol.json')
 assert not n(f'forecasts where t<={t} or sealed<={t}')
 assert not n("executions join choices using(book,ref) where stamp>=fill or action<>'propose'")
 assert not n('pair join forecasts using(id) where pair.mature<=forecasts.sealed')
 assert not n('scores s join labels l using(id,side) where s.why<>l.why or abs(s.r-l.net_r)>1e-9 or l.matured<>s.mature')
 assert not n('choices a join forecasts f on f.id=json_extract(a.spec,"$.forecast") where f.sealed<>a.stamp')
 assert not n("""choices where book='P3' and (json_extract(spec,'$.selection.pair_last')>=request or json_extract(spec,'$.selection.session_last')>=request)""")
 r.update(since=utc(t),pairs=n('pair'),scores=n('scores where why>0'),late=n('issues'),timing=c.execute("select count(*),max(capture),max(infer),max(seal),max(commit_ms) from timing").fetchone(),decisions=c.execute('select book,action,count(*) from choices group by book,action').fetchall(),virtual=n('executions where code=1'),closed=n('results'),last=c.execute("select t,j,available,sealed from forecasts order by t desc,j limit 4").fetchall())
c.close()
print(json.dumps(r,indent=1))
