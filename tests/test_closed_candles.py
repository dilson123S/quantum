"""Regression tests for immutable-bar and MT5 pending-order semantics."""
from types import SimpleNamespace

import data.downloader as downloader_module
import execution.mt5_connector as connector_module
from data.downloader import DataDownloader
from execution.mt5_connector import MT5Connector


def test_downloader_excludes_forming_mt5_candle_by_default(monkeypatch):
    class FakeMT5:
        def __init__(self):
            self.starts = []

        def copy_rates_from_pos(self, symbol, timeframe, start_pos, count):
            self.starts.append(start_pos)
            return [(1, 1.0, 1.1, 0.9, 1.0, 10, 1, 0)] * count

        @staticmethod
        def account_info():
            return None

        @staticmethod
        def last_error():
            return "unused"

    fake = FakeMT5()
    monkeypatch.setattr(downloader_module, "mt5", fake)
    downloader = DataDownloader()
    assert downloader.download_rates("EURUSD", "M15", count=2) is not None
    assert downloader.download_rates("EURUSD", "M15", count=2, closed_only=False) is not None
    assert fake.starts == [1, 0]


def test_placed_pending_order_is_not_retried(monkeypatch):
    class FakeMT5:
        TRADE_RETCODE_DONE = 10009
        TRADE_RETCODE_PLACED = 10008

        def __init__(self):
            self.calls = 0

        def order_send(self, request):
            self.calls += 1
            return SimpleNamespace(retcode=10008, comment="placed")

    fake = FakeMT5()
    monkeypatch.setattr(connector_module, "MT5_AVAILABLE", True)
    monkeypatch.setattr(connector_module, "mt5", fake)
    connector = MT5Connector(mock_mode=False)
    result = connector.execute_with_retry({"action": 5, "symbol": "EURUSD"}, max_retries=3)
    assert result.retcode == 10008
    assert fake.calls == 1

def test_entry_guard_rejects_stale_and_future_bars():
    import pandas as pd
    from main import QuantTradingBot

    bar = pd.Timestamp("2026-09-22T12:00:00Z")
    fresh = QuantTradingBot._is_fresh_entry_bar
    assert fresh(bar, "H2", pd.Timestamp("2026-09-22T14:01:00Z"))
    assert not fresh(bar, "H2", pd.Timestamp("2026-09-22T13:59:00Z"))
    assert not fresh(bar, "H2", pd.Timestamp("2026-09-22T14:04:00Z"))

def test_first_closed_bar_at_startup_only_synchronizes():
    from unittest.mock import Mock
    import pandas as pd
    from main import QuantTradingBot

    bar = pd.Timestamp("2026-09-22T12:00:00Z")
    bot = QuantTradingBot.__new__(QuantTradingBot)
    bot.config = SimpleNamespace(timeframes=SimpleNamespace(entry="H1", setup="H4", higher="D1"))
    bot.last_bar_time = {}
    bot.connector = Mock()
    bot.downloader = Mock()
    bot.downloader.download_rates.return_value = pd.DataFrame({"time": [bar]})
    bot._server_now = Mock(return_value=bar + pd.Timedelta(hours=1, seconds=1))
    bot.process_symbol("XAUUSD")
    assert bot.last_bar_time["XAUUSD"] == bar
    bot.downloader.download_rates.assert_called_once_with("XAUUSD", "H1", count=1, closed_only=True)
