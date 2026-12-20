"""Sensitivity of shadow advice; intersect stress fills with previously base-scored signals."""
import sqlite3
import pandas as pd
from .statistics_lab import OUT,CUT,END,bootstrap


def main():
    with sqlite3.connect((OUT/'strategy_memory.sqlite3').resolve().as_uri()+'?mode=ro',uri=True) as con:
        votes=pd.read_sql_query("select strategy,minutes,symbol,signal_ms,advice from shadow_experiences where signal_ms>=?",con,params=(CUT.value//1000000,))
    frame=pd.read_pickle(OUT/'trades.pkl')
    frame=frame[(frame.signal_ms>=CUT.value//1000000)&(frame.exit_ms<END.value//1000000)]
    frame=frame.merge(votes,on=['strategy','minutes','symbol','signal_ms'],how='left',validate='many_to_one')
    rows=[]
    for (s,tf,cost),g in frame.groupby(['strategy','minutes','cost']):
        subset=g[g.advice.eq('ACCEPT')]
        rows.append(dict(strategy=s,minutes=tf,cost=cost,n=len(subset),net=subset.net.sum(),daily_count=len(subset)/len(pd.date_range(CUT,END,inclusive='left')),
                         unmatched=len(g[g.advice.isna()]),**bootstrap(subset,CUT,END)))
    pd.DataFrame(rows).to_csv(OUT/'shadow_cost_sensitivity.csv',index=False)

if __name__=='__main__':main()
