"""CPU batch activation. Same causal definitions as experiences.bank. Rust for full Wilder prefix."""
from base03 import *
def make(raw,k):
 n=len(raw)
 if n<74:return None
 raw=np.asarray(raw,dtype='f8')
 atr=np.asarray(core.atr(np.ascontiguousarray(raw[:,2:6])))
 # All rolling and lagged values have finite lookback except Wilder (computed on full prefix).
 f=raw[-100:]
 o,h,l,c=f[:,2:6].T;a=atr[-100:]
 prev=np.r_[np.nan,c[:-1]]
 hh=np.r_[np.full(13,np.nan),np.lib.stride_tricks.sliding_window_view(h,14).max(1)]
 ll=np.r_[np.full(13,np.nan),np.lib.stride_tricks.sliding_window_view(l,14).min(1)]
 with np.errstate(all='ignore'):
  x=np.column_stack([np.log(c/prev),(c-o)/a,(h-l)/a,(h-np.maximum(o,c))/a,(np.minimum(o,c)-l)/a,a/c,f[:,7]/a,np.log1p(f[:,6]),(c-ll)/(hh-ll)])
  er=(c[-1]-c[-13])/abs(np.diff(c[-13:])).sum()
  z={'ctx_trend'+str(k):(c[-1]-c[-13])/a[-1],'ctx_er'+str(k):er,'ctx_vol'+str(k):a[-1]/np.median(a[-61:-1])}
  z.update({'ctx_'+name+str(k):val for name,val in zip(orig.F,x[-1])})
 return x,z,a[-1],(c[-1]-c[-4])/a[-1],f[-1,7]
def batch(raw,t,w):
 cal=schedule(t//DAY)
 if not (cal[0] and t+90*M+5000<cal[2] and t%DAY>=5*M):return {}
 ctx={}
 for j in range(4):
  a=raw[j,5]
  missing=len(a)<2 or a[-1][1]!=t or a[-2][1]!=t-5*M
  ctx['ctx_missing'+str(j)]=int(missing)
  ctx['ctx_ret'+str(j)]=0 if missing else np.log(a[-1][5]/a[-2][5])
 ctx.update(ctx_sin=np.sin(2*np.pi*t/DAY),ctx_cos=np.cos(2*np.pi*t/DAY),ctx_ny=(t-cal[1])/DAY,ctx_usa=int(t>=cal[1]),ctx_asia=int(t%DAY<420*M))
 inputs=[];banks={k:[] for k in orig.TF}
 for j,s in enumerate(d.SY):
  z=dict(ctx,sym=j,request=t)
  for i in range(4):z['ctx_asset'+str(i)]=int(i==j)
  part={}
  for k,width in zip(orig.TF,orig.WIDTH):
   a=raw[j,k]
   if len(a)<74 or not 0<=t-a[-1][1]<k*M:break
   x,y,atr,mom,spread=make(a,k)
   if not np.isfinite(x[-width:]).all():break
   part[k]=x[-width:];z.update(y);z['i'+str(k)]=(len(inputs)+1)*width-1
   if k==5:z.update(atr=atr,ctx_cost=(spread+d.contracts[s]['fee_ticks'])/atr,ctx_momentum=mom)
  if len(part)!=3 or not np.isfinite(list(z.values())).all():continue
  for k in orig.TF:banks[k].append(part[k])
  inputs.append(z)
 if not inputs:return {}
 g=pd.DataFrame(inputs)
 p=predict(g,{k:pd.DataFrame(np.vstack(v),columns=orig.F) for k,v in banks.items()},w)
 for model in models:p[model+'_side']=decide(p[[model+'_buy',model+'_sell']].values)
 return {r['sym']:(float(r['atr']),v) for r,v in zip(inputs,p.to_dict('records'))}
def cache(db):
 a={(j,k):[] for j in range(4) for k in orig.TF}
 for j,k,row in db.execute("select j,k,raw from bars order by j,k,t"):a[j,k].append(json.loads(row))
 return a
