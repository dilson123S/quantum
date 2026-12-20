from run import *
def run():
 def pull(f):return pd.read_csv(O/(f+'.csv'))
 tables={}
 for name in ['portfolio_comparison','portfolio_frequency','portfolio_daily','portfolio_trades','sequence_summary','sequence_diagnostic','data_inventory']:
  d=pull(name)
  if name=='data_inventory':d=d[d.provider.str.startswith('Dukascopy ')]
  tables[name]=json.loads(d.to_json(orient='records',double_precision=9))
 tables['ext']=[]
 for name,yr in [('external_summary2023',2023),('external_summary2024',2024),('transfer_results',2026)]:
  df=pull(name).query('group=="all"').rename(columns={'closed_dd':'dd_r','avg_r':'expectancy_r'})
  df['year']=yr
  tables['ext']+=json.loads(df.to_json(orient='records',double_precision=9))
 tables['idx']=[]
 for yr in (2023,2024):
  df=pull('idx_summary'+str(yr)).query('group=="all"')
  tables['idx']+=json.loads(df.to_json(orient='records',double_precision=9))
 out=(W/'page.html.in').read_text('utf8').replace('@@DATA@@',json.dumps(tables,ensure_ascii=False,allow_nan=False).replace('</','<\\/'))
 (W/'Informe.html').write_text(out,encoding='utf8')
