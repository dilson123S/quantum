def compression(atr,n=100):
 base=atr.shift(1).rolling(n).median()
 return atr/base.where(base>0)
