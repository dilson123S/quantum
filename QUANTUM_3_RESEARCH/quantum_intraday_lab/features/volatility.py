import numpy as np,pandas as pd
def tr(z):
 prev=z.close.shift().fillna(z.open)
 return np.maximum(z.high,prev)-np.minimum(z.low,prev)
def wilder(x,n=14):
 v=np.asarray(x,dtype=float);out=np.full(len(x),np.nan)
 if len(x)>=n:
  out[n-1]=np.mean(v[:n])
  for i in range(n,len(x)):out[i]=(out[i-1]*(n-1)+v[i])/n
 return pd.Series(out,index=x.index)
