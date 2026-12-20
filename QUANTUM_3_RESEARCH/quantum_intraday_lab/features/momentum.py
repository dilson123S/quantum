def momentum(x,n,atr):return x.diff(n)/atr.where(atr>0)
def body(z):return (z.close-z.open).abs()/z.atr.where(z.atr>0)
