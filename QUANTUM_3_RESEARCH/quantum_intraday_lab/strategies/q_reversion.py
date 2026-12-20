from common import S
p=S['REVERSION']
def detect(b,policy):
 if policy!='no_regime' and not (b.er15<=p['er'] and abs(b.slope15)<=p['slope'] and p['compression'][0]<=b.compression<=p['compression'][1]):return
 if abs(b.z)>=p['z'] and b.sd>0:
  s=1 if b.z<0 else -1
  return dict(direction=s,mu=b.mu,sd=b.sd,extreme=b.low if s>0 else b.high,edge=b.low if s>0 else b.high,atr0=b.atr)
def trigger(z,b,prev,n,policy):
 s=z['direction'];z['edge']=min(z['edge'],b.low) if s>0 else max(z['edge'],b.high)
 v=(b.close-z['mu'])/z['sd']
 if policy=='immediate' or (s*v>=-p['trigger'] and s*(b.close-b.open)>0 and s*(b.clv-.5)>=p['clv']-.5):
  return (s,z['edge']-s*p['pad']*b.atr,z['mu'])
 if n>=p['maxbars']:return 'expired'
