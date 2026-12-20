from common import S
p=S['EXPANSION']
def detect(b,policy):
 if b.hi12-b.lo12<=p['width']*b.atr and (policy=='no_compression' or b.compression<=p['compression']):
  return dict(direction=0,hi=b.hi12,lo=b.lo12,atr0=b.atr)
def trigger(z,b,prev,n,policy):
 if n==1:
  s=1 if b.close>b.open else -1
  edge=z['hi'] if s>0 else z['lo']
  if not (s*(b.close-edge)>p['offset']*z['atr0'] and s*(b.close-b.open)>0 and b.body>=p['body'] and s*(b.clv-.5)>=p['clv']-.5):return 'no_break'
  sl=min(b.low,edge-p['pad']*b.atr) if s>0 else max(b.high,edge+p['pad']*b.atr)
  z.update(direction=s,edge=edge,sl=sl,tol=b.atr*p['retest'][1])
  if policy!='retest':return (s,sl,0.)
 else:
  s=z['direction'];edge=z['edge']
  if b.low<=edge+z['tol'] and b.high>=edge-z['tol'] and s*(b.close-edge)>0:return (s,z['sl'],0.)
  if n>=1+p['retest'][0]:return 'expired'
