import json
from unittest import TestCase

from command_center.adaptive import capital_comparison, decision_rows, strategy_groups


def scan(ident, symbol="USDJPY", side=0, reason="no_trigger", origin="demo_decision", bar=1000):
    return dict(source="evolution", id=ident, origin=origin, strategy="B1-NE", symbol=symbol,
                state="rejected", decision="rejected", accepted=0, signal_ms=bar, sealed_ms=bar+20,
                features=json.dumps({"side":side}), cost=json.dumps({"ticket":{"reason":reason}}))


class AdaptiveViews(TestCase):
    def test_group_scans_across_observers_preserve_originals_and_distinct_bars(self):
        rows = decision_rows([scan("demo"), scan("observer",reason="missed_window",origin="prospective_hypothetical"),
                              scan("next",bar=2000), scan("position",side=1,reason="missed_window"),
                              scan("history",origin="historical_replay")])
        self.assertEqual(len(rows),4)
        self.assertEqual(rows[0]["clasificación"],"Ausencia de señal")
        self.assertEqual([r["id"] for r in rows[0]["referencias"]],["demo","observer"])
        self.assertEqual(rows[2]["clasificación"],"Señal bloqueada")
        self.assertIn("Venció la ventana de entrada", rows[0]["motivo"])

    def test_costs_and_capital_do_not_duplicate_strategy_totals(self):
        measures = {"net_usd":2.5,"n":3}
        case = {"capital_label":"10000","capital":10000,"cost":1,"baseline":measures,"challenger":measures,
                "groups":[{"symbol":"USDJPY","arm":"B1-NE/60","regime":"lateral","baseline":measures,"challenger":measures}]}
        scenarios = [case,dict(case,cost=2),dict(case,capital_label="demo",capital=7980.61)]
        self.assertEqual(len(capital_comparison(scenarios)),6)
        rows = strategy_groups(scenarios,{"strategy":"B1-NE","symbol":"USDJPY"})
        self.assertEqual(len(rows),4)
        self.assertEqual(rows[0]["neto_usd"],2.5)
        self.assertEqual(strategy_groups(scenarios,{"origin":"mt5_demo_fill"}),[])
