"""Read-model regressions with isolated ledger records, including flat and disconnected cases."""
from unittest import TestCase
from unittest.mock import patch
from datetime import datetime,timezone,timedelta
from command_center import data

class Snapshots(TestCase):
    def setUp(self):
        q=patch.object(data,"query",return_value=[]);q.start();self.addCleanup(q.stop)
    def heartbeat(self,minutes):
        return dict(at_utc=(datetime.now(timezone.utc)-timedelta(minutes=minutes)).isoformat(),
                    connection="Deriv-Demo",account={"equity":1000,"balance":1000},risk_limits={"aggregate":.0075},
                    evolution_positions=0,regimes={},incidents={})
    def test_empty(self):
        with patch.object(data,"read",return_value=self.heartbeat(0)),patch.object(data,"positions",return_value=[]),patch.object(data,"chart",return_value=[]),patch("command_center.broker.snapshot",return_value={"account":"Demo autorizada"}):
            d=data.dispatch("overview",{})
        self.assertTrue(d["online"]);self.assertEqual(d["positions"],0);self.assertIsNone(d["realized"])
    def test_recent_heartbeat_without_account(self):
        with patch.object(data,"read",return_value=self.heartbeat(0)),patch.object(data,"positions",return_value=[]),patch("command_center.broker.snapshot",return_value={}):
            d=data.dispatch("terminal",{})
        self.assertTrue(d["heartbeat_reciente"]);self.assertFalse(d["online"])
    def test_stale(self):
        with patch.object(data,"read",return_value=self.heartbeat(4)),patch.object(data,"positions",return_value=[]),patch.object(data,"chart",return_value=[]),patch("command_center.broker.snapshot") as account:
            self.assertFalse(data.dispatch("overview",{})["online"])
            account.assert_not_called()
    def test_open_position(self):
        row=dict(state="OPEN",tickets=[17],pending=0,risk=5,float_usd=2,stop_loss=90,take_profit=120)
        with patch.object(data,"read",return_value=self.heartbeat(0)),patch.object(data,"positions",return_value=[row]),patch("command_center.broker.snapshot",return_value={"owned_positions":{17:dict(current=105,sl=90,tp=120)}}):
            d=data.dispatch("terminal",{})
        self.assertEqual(d["rows"][0]["distance_sl"],15);self.assertEqual(d["exposure"],7)
