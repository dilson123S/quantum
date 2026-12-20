import csv,json
from pathlib import Path
L=Path(__file__).resolve().parent
R=L/'results'
def csvs(f):
 with (R/(f+'.csv')).open(encoding='utf-8-sig') as s:return list(csv.DictReader(s))
data=dict(p=csvs('portfolios'),days=[x for x in csvs('daily') if x['model'].startswith('Hybrid')],ch=[x for x in csvs('displacement') if x['pair']=='HybridP3-HybridV1'])
(R/'Quantum_Experimental.html').write_text((L/'panel.html').read_text(encoding='utf-8-sig').replace('__DATA__',json.dumps(data,separators=(',',':')).replace('</','<\\/')),encoding='utf8')

