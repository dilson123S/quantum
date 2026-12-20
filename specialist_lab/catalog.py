"""Fixed 1.2 hypotheses, before specialist validation. No broker transport."""
PAIRS={
 ("momentum",15):("US SP 500","US Tech 100"),
 ("momentum",30):("US Tech 100","Wall Street 30"),
 ("mean_reversion",30):("US SP 500","US Tech 100"),
 ("compression_breakout",30):("US Tech 100",),
 ("pullback",15):("US Tech 100","XAUUSD","XAGUSD"),
 ("trend_following",30):("USDJPY",),
 ("volatility_expansion",15):("USDJPY",),
 ("pullback",30):("USDJPY",)}
def specialist(strategy,minutes,symbol):
    return symbol in PAIRS.get((strategy,int(minutes)),())
