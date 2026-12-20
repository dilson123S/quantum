def efficiency(x,n=12):
 den=x.diff().abs().rolling(n).sum()
 return (x.diff(n).abs()/den).mask(den==0,0.)
