"""Broker-published weekly templates, observed M1 quality and fee evidence."""
import hashlib,re,requests
from .feed import *
URL="https://deriv.com/trading-specifications"
def audit():
    response=requests.get(URL,timeout=20);response.raise_for_status()
    rows=re.findall(r'"name":"([^"]+)"[^{}]*?"trading-hours-gmt":"([^"]+)"',response.text.replace(r'\"','"'))
    lookup={k.casefold():v for k,v in rows}
    data=json.loads((OUT/'catalog.json').read_text())
    results={}
    for r in data["contracts"]:
        n=r["symbol"];schedule=lookup.get(n.casefold())
        results[n]=dict(public_gmt=schedule,account_dated_session=None,seen_weekend=bool(r.get('observed_weekend_hours')))
        if not r["selected"]:continue
        a=bars(n,mt.TIMEFRAME_M1,datetime.now(UTC)-timedelta(days=7),datetime.now(UTC)-timedelta(minutes=1))
        if len(a):
            results[n].update(m1_bars=len(a),m1_weekend=int((a.index.dayofweek>=5).sum()),m1_gap_min=float(a.index.to_series().diff().max().total_seconds()/60))
    publish("calendar.json",dict(source=URL,sha256=hashlib.sha256(response.content).hexdigest(),symbols=results))
if __name__=="__main__":
    with connected():audit()
