"""Check H1 selection independently without opening the price archive or MT5."""
import pathlib,datetime,sqlite3,json,hashlib
P=pathlib.Path(__file__).resolve().parent
A=P/'evidence'
proof=json.loads((A/'context_audit.json').read_bytes())
b=(P/'initial_H1.json').read_bytes()
assert hashlib.sha256(b).hexdigest()==proof['context_sha']
a=json.loads(b)
c=sqlite3.connect((P.parent/'live/stream.sqlite').as_uri()+'?mode=ro',uri=True,timeout=3)
c.execute('pragma query_only=1')
c.execute('begin')
roll=c.execute('select start from rollout').fetchone()[0]
assert a['created']<=roll
out=[]
def utc(t):return datetime.datetime.fromtimestamp(t/1000,datetime.timezone.utc).isoformat()
for j,rows in enumerate(a['bars']):
 x=[r for r in proof['checks'] if r['sym']==j]
 assert len(rows)==49 and len(set(r['open_ms'] for r in x))==len(x)
 assert [r['open_ms'] for r in x]==[a['end']-(i+1)*3600000 for i in range(len(x))]
 selected=[r for r in x[::-1] if r['max_gap']<=60000]
 assert len(selected)==len(rows)==49
 for r,h in zip(rows,selected):
  assert r[0]==h['open_ms'] and h['n']==r[6]>0 and h['complete'] and r[1]==r[0]+3600000 and r[9]
 for k in (5,15,60):
  z=[json.loads(r[0]) for r in c.execute('select raw from bars where j=? and k=? and t<=? order by t',(j,k,roll))]
  assert z[0][0]>=a['end'] and all(r[9] and r[1]-r[0]==k*60000 for r in z)
  assert len(z)+(49 if k==60 else 0)>=74
 out.append(dict(sym=j,checked=len(x),selected=len(rows),discarded=len(x)-len(rows),first=utc(rows[0][0]),last_close=utc(rows[-1][1]),ticks=sum(h['n'] for h in selected),worst_gap_ms=max(h['max_gap'] for h in selected),h1_at_start=len(z)+49))
c.close()
print(json.dumps(dict(context_created=utc(a['created']),since=utc(roll),result=out),indent=1))
