"""Validate physical CSV structure, numeric fields, finite values and paired simulation evidence."""
import csv,hashlib
from .data import *
from evolution26.validation import sample
def run():
    reports=[]
    for folder in (OLD,OUT):
        for f in sorted(folder.glob("*.csv")):
            with f.open(encoding="utf-8-sig",newline="") as stream:
                reader=csv.reader(stream,strict=True);header=next(reader)
                if len(set(header))!=len(header):raise ValueError((f,"duplicate columns"))
                for i,r in enumerate(reader,2):
                    if len(r)!=len(header):raise ValueError((f,i,"row length"))
            d=pd.read_csv(f,keep_default_na=False,encoding="utf-8-sig",dtype=str)
            num=[]
            for col in d:
                values=d.loc[d[col]!="",col]
                n=pd.to_numeric(values,errors="coerce")
                if col.startswith("mc_") or n.notna().any() and n.notna().mean()>.5:
                    if not np.isfinite(n.to_numpy(float)).all():raise ValueError((f,col,values[~np.isfinite(n)].tolist()[:3]))
                    num.append(col)
            reports.append(dict(file=f.parent.parent.name+"/"+f.name,rows=len(d),numeric_checked=num,sha256=hashlib.sha256(f.read_bytes()).hexdigest()))
    d=pd.read_csv(OLD/"discovery.csv")
    value=float(d.query("book=='Synthetic' and capital==7980.61 and stress==1 and rate==.0005").mc_net_p05.item())
    l=pd.read_pickle(OLD/"discovery_closed.pkl").query("book=='Synthetic'")
    daily=np.bincount((l.end//DAY-(STOP//DAY-14)).astype(int),weights=l.net,minlength=14)
    replay=float(sample(daily,7980.61,np.zeros(14))["mc_net_p05"])
    h=json.loads((OLD/"manifest.json").read_text())["sha256"][str(Path("results")/"discovery.csv")]
    assert np.isclose(replay,value,atol=1e-8,rtol=0)
    save("csv_audit.json",dict(files=reports,synthetic_discovery_stored=value,synthetic_recomputed=replay,manifest_match=h==hashlib.sha256((OLD/"discovery.csv").read_bytes()).hexdigest(),note="Celdas vacías conservadas si la métrica no era aplicable."))
if __name__=="__main__":run()

