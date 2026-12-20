import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import patch
from . import momentum_advisory as advisory
from .alpha_advisory import schema
from .feed import FEE_RATE


def test_virtual_quote_after_seal_and_gap():
    c = sqlite3.connect(':memory:')
    schema(c)
    bound = 2000000
    version = 'test'
    symbol = 'XRPUSD'
    plan = {'momentum': {}, 'geometry': {'side': 1, 'stop': .65, 'target': .85}}
    c.execute('insert into alpha_seals values(?,?,?,?,?,?,?,?)',
              ('legacy',bound,symbol,1,bound,bound,bound,json.dumps(plan)))
    with patch.object(advisory,'bundle',return_value=(version,{})):
        advisory.seal_menu(c,bound,bound)
        choices = json.dumps({'choices': {'A':symbol,'F':symbol,'G':symbol}})
        seal = bound+21000
        c.execute('insert into momentum_menus values(?,?,?,?,null)',(version,bound,seal,choices))
        tick = SimpleNamespace(time_msc=seal, bid=.75, ask=.751)
        with patch.object(advisory.mt,'symbol_info_tick',return_value=tick),patch('evolution26.feed.now',return_value=seal+30):
            advisory.fill_menu(c,bound)
            assert c.execute('select fills from momentum_menus').fetchone()[0] is None
            tick.time_msc += 1
            advisory.fill_menu(c,bound)
            advisory.fill_menu(c,bound)
        fills=json.loads(c.execute('select fills from momentum_menus').fetchone()[0])
        assert fills[symbol]['status']=='virtual'
        next_tick=tick.time_msc+2000
        c.execute('insert into alpha_direct values(?,?,?,?,?)',(symbol,next_tick,next_tick,.86,.861))
        advisory.settle_menus(c,bound+2100000)
        advisory.settle_menus(c,bound+2100000)
        rows=c.execute('select state,details from momentum_results').fetchall()
        assert len(rows)==1 and rows[0][0]=='sampled_direct'
        assert json.loads(rows[0][1])['reason']=='TP'
        c.execute('delete from momentum_results')
        c.execute('update alpha_direct set broker=broker+18000,receipt=receipt+18000')
        advisory.settle_menus(c,bound+2100000)
        assert c.execute('select state from momentum_results').fetchone()[0]=='gap'

def test_timing_waits_for_later_quote_and_deduplicates():
    from .alpha_discovery import SPEC
    c=sqlite3.connect(':memory:')
    schema(c)
    bound=1000000
    g=dict(side=1,entry=.7511,stop=.65,target=.85)
    plan=dict(momentum={'version':'test'},geometry=g,risk=.1011,bid=.75,ask=.751)
    c.execute('insert into alpha_seals values(?,?,?,?,?,?,?,?)',
              ('legacy',bound,'XRPUSD',1,bound,bound,bound,json.dumps(plan)))
    tick=SimpleNamespace(time_msc=bound+1000,bid=.75,ask=.751)
    with patch.object(advisory,'bundle',return_value=('test',{})),patch.object(advisory.mt,'symbol_info_tick',return_value=tick),patch('evolution26.feed.now',side_effect=lambda:tick.time_msc+2):
        advisory.timing_cycle(c,bound,bound+1000)
        assert c.execute('select fill from momentum_timing').fetchone()[0] is None
        tick.time_msc+=2000
        advisory.timing_cycle(c,bound,bound+3000)
        advisory.timing_cycle(c,bound,bound+3000)
        row=c.execute('select seal,fill from momentum_timing').fetchall()
        assert len(row)==1 and row[0][0]<json.loads(row[0][1])['broker']
        c.execute('insert into alpha_direct values(?,?,?,?,?)',('XRPUSD',tick.time_msc+50,tick.time_msc+50,.85,.851))
        advisory.timing_cycle(c,bound,bound+2200000)
        assert json.loads(c.execute('select outcome from momentum_timing').fetchone()[0])['reason']=='TP'
