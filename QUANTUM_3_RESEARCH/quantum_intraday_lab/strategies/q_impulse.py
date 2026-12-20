from common import S
p=S['IMPULSE']
def detect(b,policy):
 for s in (1,-1):
  if (s*b.mom3>=p['momentum'] and b.er>=p['er'] and b.body>=p['body'] and s*(b.clv-.5)>=p['clv']-.5
      and s*(b.close-b.ema20)>0 and s*b.slope15>0 and s*(b.close60-b.ema5060)>0 and b.hi3>b.lo3):
   return dict(direction=s,lo=b.lo3,hi=b.hi3,edge=b.lo3 if s>0 else b.hi3,retraced=False)
def trigger(z,b,prev,n,policy):
 s=z['direction']
 if policy=='immediate':return entry(z,b)
 if n==1:z['edge']=b.low if s>0 else b.high
 else:z['edge']=min(z['edge'],b.low) if s>0 else max(z['edge'],b.high)
 frac=(z['hi']-z['edge'] if s>0 else z['edge']-z['lo'])/(z['hi']-z['lo'])
 z['depth']=frac
 if frac>1:return 'origin_broken'
 if frac>p['retracement'][1]:return 'too_deep'
 if z['retraced'] and s*(b.close-(prev.high if s>0 else prev.low))>0 and s*(b.close-b.open)>0 and s*(b.clv-.5)>=p['trigger']-.5:
  return entry(z,b)
 if frac>=p['retracement'][0]:z['retraced']=True
 if n>=p['maxbars']:return 'expired'
def entry(z,b):
 return (z['direction'],z['edge']-z['direction']*p['pad']*b.atr,0.)
