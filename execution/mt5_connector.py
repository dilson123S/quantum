import time
import logging
import os
import math
import hashlib
import json
import sys
import threading
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Optional, Any, List
from datetime import datetime, timedelta, timezone
import pandas as pd
from data.mt5_time import normalize_mt5_bar_times, to_mt5_query_time

try:
    import MetaTrader5 as mt5
    MT5_AVAILABLE = True
except ImportError:
    mt5 = None
    MT5_AVAILABLE = False


logger = logging.getLogger(__name__)
_ROOT = Path(__file__).resolve().parents[1]
_LOADED_SOURCE_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()

_AUDIT_FIELDS = {
    "attempt_id": "TEXT PRIMARY KEY", "ts_ms": "INTEGER", "updated_ms": "INTEGER",
    "checkpoint": "INTEGER", "state": "TEXT", "pid": "INTEGER", "source_sha256": "TEXT",
    "account": "INTEGER", "server": "TEXT", "ticket": "INTEGER", "symbol": "TEXT",
    "magic": "INTEGER", "expected_magic": "INTEGER", "side": "TEXT", "sl_before": "REAL",
    "tp_before": "REAL", "sl_requested": "REAL", "tp_requested": "REAL", "sl_after": "REAL",
    "tp_after": "REAL", "widening": "INTEGER", "caller": "TEXT", "origin": "TEXT",
    "dispatch_ms": "INTEGER", "retcode_sent": "INTEGER", "broker_comment": "TEXT",
    "retcode": "INTEGER", "comment": "TEXT", "sl_observed_after": "REAL",
}


def _store_stop_audit(path, row):
    """Monotone upsert also permits idempotent replay of JSONL after contention."""
    cols = tuple(_AUDIT_FIELDS)
    definitions = ", ".join(f"{col} {kind}" for col, kind in _AUDIT_FIELDS.items())
    assignments = ", ".join(f"{col}=excluded.{col}" for col in cols[1:])
    with closing(sqlite3.connect(path, timeout=.05)) as db, db:
        db.execute("begin immediate")
        db.execute(f"create table if not exists modify_audit({definitions})")
        db.execute(f"insert into modify_audit({','.join(cols)}) values({','.join('?' for _ in cols)}) "
                   f"on conflict(attempt_id) do update set {assignments} "
                   "where excluded.checkpoint>modify_audit.checkpoint",tuple(row.get(k) for k in cols))


class MT5Connector:
    """
    Wrapper for MetaTrader5 API with fallback/mock capabilities if MT5 is unavailable.
    """

    def __init__(self, mock_mode: bool = False, *, protection_db=None):
        self.mock_mode = mock_mode or not MT5_AVAILABLE
        self.connected = False
        self._stop_lock = threading.Lock()
        self._protection_db = protection_db or (Path(__file__).resolve().parents[1] / "data" / "stop-protection.sqlite3")
        self._audit_local = bool(protection_db or self.mock_mode)
        self._audit_db = (Path(self._protection_db).with_suffix(".audit.sqlite3") if self._audit_local
                          else _ROOT/"evolution/runtime/demo-live.sqlite3")

    @staticmethod
    def is_terminal_running() -> bool:
        """Check if terminal64.exe process exists in Windows."""
        try:
            import psutil
            for p in psutil.process_iter(['name']):
                if p.info.get('name') and 'terminal64' in p.info['name'].lower():
                    return True
        except Exception:
            pass
        try:
            import subprocess
            output = subprocess.check_output(
                ["tasklist", "/FI", "IMAGENAME eq terminal64.exe", "/NH"],
                text=True, creationflags=0x08000000
            )
            return "terminal64.exe" in output.lower()
        except Exception:
            return False

    def initialize(self, path: Optional[str] = None, login: Optional[int] = None, password: Optional[str] = None, server: Optional[str] = None, timeout: int = 60000, require_running_gui: bool = True) -> bool:
        """Initializes the MT5 terminal. Guarantees we attach to user's visible GUI instead of spawning headless background process."""
        if self.mock_mode:
            logger.info("MOCK: MT5 initialized.")
            self.connected = True
            return True

        if require_running_gui and not self.is_terminal_running():
            logger.warning("[GUI REQUERIDA] MetaTrader 5 no está abierto en pantalla. Por favor abre la aplicación MT5 desde tu escritorio.")
            self.connected = False
            return False

        init_args = {}
        if path: init_args["path"] = path
        if login: init_args["login"] = login
        if password: init_args["password"] = password
        if server: init_args["server"] = server
        init_args["timeout"] = timeout

        if not mt5.initialize(**init_args):
            logger.error(f"MT5 initialization failed, error code: {mt5.last_error()}")
            self.connected = False
            return False

        logger.info("MT5 initialized successfully (attached to GUI session).")
        self.connected = True
        return True

    def login(self, login: int, password: str, server: str) -> bool:
        if self.mock_mode:
            logger.info(f"MOCK: Logged in to {server} as {login}.")
            return True

        if not mt5.login(login, password, server):
            logger.error(f"MT5 login failed, error code: {mt5.last_error()}")
            return False
        
        logger.info(f"MT5 login successful for {login}.")
        return True

    def shutdown(self) -> None:
        if self.mock_mode:
            logger.info("MOCK: MT5 shutdown.")
            self.connected = False
            return
            
        mt5.shutdown()
        self.connected = False
        logger.info("MT5 shutdown successfully.")

    def is_connected(self) -> bool:
        if self.mock_mode:
            return self.connected
        
        # terminal_info doesn't necessarily mean connected to broker, but usually sufficient
        info = mt5.terminal_info()
        return info is not None and info.connected

    def reconnect(self, max_retries: int = 3, delay: int = 5) -> bool:
        for attempt in range(max_retries):
            if self.is_connected():
                return True
            logger.warning(f"Reconnecting to MT5, attempt {attempt + 1}/{max_retries}...")
            self.shutdown()
            if self.initialize():
                return True
            time.sleep(delay)
        return False

    def get_account_info(self) -> Optional[Any]:
        if self.mock_mode:
            class MockAccountInfo:
                margin_free = 10000.0
                balance = 10000.0
                equity = 10000.0
                trade_allowed = True
                # MT5 values: demo=0, contest=1, real=2.
                trade_mode = 0
            return MockAccountInfo()

        account_info = None
        for attempt in range(3):
            account_info = mt5.account_info()
            if account_info is not None:
                return account_info
            err = mt5.last_error()
            if attempt < 2 and isinstance(err, (tuple, list)) and len(err) > 0 and err[0] == -10001:
                time.sleep(0.15 * (attempt + 1))
                continue
            break

        if account_info is None:
            logger.error(f"Failed to get account info, error code: {mt5.last_error()}")
        return account_info

    def validate_execution_account(self, mode: Any, allow_live_trading: bool) -> tuple[bool, str]:
        """Validate the account type immediately before opening an order.

        This method intentionally lives next to the MT5 adapter so both the
        orchestrator and OrderManager can apply the same policy.  `live`
        requires the explicit configuration switch *and* a real account;
        `demo` refuses to route an order to a real account.
        """
        mode_value = getattr(mode, "value", mode)
        mode_value = str(mode_value).lower()

        if mode_value not in {"demo", "live"}:
            return True, ""
        if mode_value == "live" and not allow_live_trading:
            return False, "Live trading is disabled by bot.allow_live_trading."

        account = self.get_account_info()
        if account is None:
            return False, "Unable to read MT5 account information."
        if getattr(account, "trade_allowed", True) is False:
            return False, "Trading is disabled for the connected MT5 account."

        account_mode = getattr(account, "trade_mode", None)
        demo_mode = getattr(mt5, "ACCOUNT_TRADE_MODE_DEMO", 0) if mt5 else 0
        real_mode = getattr(mt5, "ACCOUNT_TRADE_MODE_REAL", 2) if mt5 else 2
        if account_mode is None:
            return False, "MT5 account type is unavailable; refusing to route an order."
        if mode_value == "demo" and account_mode != demo_mode:
            return False, "Demo mode requires an MT5 demo account."
        if mode_value == "live" and account_mode != real_mode:
            return False, "Live mode requires an MT5 real account."

        return True, ""

    def get_symbol_info(self, symbol: str) -> Optional[Any]:
        if self.mock_mode:
            class MockSymbolInfo:
                digits = 5
                point = 0.00001
                filling_mode = 1 # FOK
                trade_mode = 4 # FULL
            return MockSymbolInfo()
            
        symbol_info = None
        for attempt in range(3):
            symbol_info = mt5.symbol_info(symbol)
            if symbol_info is not None:
                return symbol_info
            err = mt5.last_error()
            if attempt < 2 and isinstance(err, (tuple, list)) and len(err) > 0 and err[0] == -10001:
                time.sleep(0.15 * (attempt + 1))
                continue
            break

        if symbol_info is None:
            logger.error(f"Failed to get symbol info for {symbol}, error code: {mt5.last_error()}")
        return symbol_info

    def get_symbol_tick(self, symbol: str) -> Optional[Any]:
        if self.mock_mode:
            class MockTick:
                ask = 1.10010
                bid = 1.10000
                time = int(time.time())
            return MockTick()

        tick = None
        for attempt in range(3):
            tick = mt5.symbol_info_tick(symbol)
            if tick is not None:
                return tick
            err = mt5.last_error()
            if attempt < 2 and isinstance(err, (tuple, list)) and len(err) > 0 and err[0] == -10001:
                time.sleep(0.15 * (attempt + 1))
                continue
            break

        if tick is None:
            logger.error(f"Failed to get symbol tick for {symbol}, error code: {mt5.last_error()}")
        return tick

    def select_symbol(self, symbol: str, enable: bool = True) -> bool:
        if self.mock_mode:
            return True
        return mt5.symbol_select(symbol, enable)

    def get_rates(self, symbol: str, timeframe: str, count: int = 500) -> Optional[pd.DataFrame]:
        if self.mock_mode:
            return pd.DataFrame()
            
        tf_map = {
            "M1": mt5.TIMEFRAME_M1, "M5": mt5.TIMEFRAME_M5, "M15": mt5.TIMEFRAME_M15,
            "H1": mt5.TIMEFRAME_H1, "H4": mt5.TIMEFRAME_H4, "D1": mt5.TIMEFRAME_D1
        }
        mt5_tf = tf_map.get(timeframe, mt5.TIMEFRAME_H1)
        
        rates = mt5.copy_rates_from_pos(symbol, mt5_tf, 0, count)
        if rates is None or len(rates) == 0:
            return None
        
        df = pd.DataFrame(rates)
        account = mt5.account_info()
        server = getattr(account, "server", "") if account else ""
        df['time'] = normalize_mt5_bar_times(df['time'], server)
        return df

    def get_rates_range(self, symbol: str, timeframe: str, start: datetime, end: datetime) -> Optional[pd.DataFrame]:
        if self.mock_mode:
            return pd.DataFrame()

        tf_map = {
            "M1": mt5.TIMEFRAME_M1, "M5": mt5.TIMEFRAME_M5, "M15": mt5.TIMEFRAME_M15,
            "H1": mt5.TIMEFRAME_H1, "H4": mt5.TIMEFRAME_H4, "D1": mt5.TIMEFRAME_D1
        }
        mt5_tf = tf_map.get(timeframe, mt5.TIMEFRAME_H1)

        account = mt5.account_info()
        server = getattr(account, "server", "") if account else ""
        rates = mt5.copy_rates_range(
            symbol, mt5_tf,
            to_mt5_query_time(start, server),
            to_mt5_query_time(end, server),
        )
        if rates is None or len(rates) == 0:
            return None
            
        df = pd.DataFrame(rates)
        df['time'] = normalize_mt5_bar_times(df['time'], server)
        return df

    def get_positions(self, symbol: Optional[str] = None, magic: Optional[int] = None) -> List[Any]:
        if self.mock_mode:
            return []
            
        kwargs = {}
        if symbol: kwargs["symbol"] = symbol
        positions = mt5.positions_get(**kwargs)
        if positions is None:
            return []
        if magic is not None:
            positions = [p for p in positions if p.magic == magic]
        return list(positions)

    def find_position_ticket(self, symbol: str, magic: int, comment: str) -> Optional[int]:
        """Return the open MT5 position matching an idempotency comment."""
        position = self.find_position_by_comment(symbol, magic, comment)
        if position is None:
            return None
        # On hedging accounts multiple positions can exist.  The most recent
        # matching ticket is the safest association for the just-filled order.
        return int(position.ticket)

    def find_position_by_comment(self, symbol: str, magic: int, comment: str) -> Optional[Any]:
        """Return the newest open position matching this bot's comment."""
        matches = [
            position for position in self.get_positions(symbol=symbol, magic=magic)
            if getattr(position, "comment", "") == comment
        ]
        return max(matches, key=lambda item: getattr(item, "time_msc", 0)) if matches else None

    def get_pending_orders(self, magic: Optional[int] = None) -> List[Any]:
        """Return this bot's pending MT5 orders (not positions)."""
        if self.mock_mode:
            return []
        orders = mt5.orders_get()
        if orders is None:
            return []
        if magic is not None:
            orders = [order for order in orders if getattr(order, "magic", None) == magic]
        return list(orders)

    def find_pending_order_by_comment(self, symbol: str, magic: int, comment: str) -> Optional[Any]:
        matches = [
            order for order in self.get_pending_orders(magic=magic)
            if getattr(order, "symbol", None) == symbol and getattr(order, "comment", "") == comment
        ]
        return max(matches, key=lambda item: getattr(item, "time_setup_msc", 0)) if matches else None

    def cancel_pending_order(self, ticket: int) -> Optional[Any]:
        """Cancel a still-pending order by ticket; never closes a position."""
        if self.mock_mode:
            class MockResult:
                retcode = 10009
                order = ticket
                comment = "Mock pending order cancelled"
            return MockResult()
        request = {
            "action": mt5.TRADE_ACTION_REMOVE,
            "order": int(ticket),
        }
        return self.execute_with_retry(request)

    def get_historical_order_status(self, ticket: int) -> Optional[str]:
        """Return the terminal state for a pending order that left the book."""
        if self.mock_mode or mt5 is None:
            return None
        try:
            orders = mt5.history_orders_get(ticket=int(ticket))
            if not orders:
                return None
            latest = max(orders, key=lambda order: getattr(order, "time_done_msc", 0))
            state = getattr(latest, "state", None)
            mapping = {
                getattr(mt5, "ORDER_STATE_FILLED", 4): "FILLED",
                getattr(mt5, "ORDER_STATE_CANCELED", 3): "CANCELLED",
                getattr(mt5, "ORDER_STATE_EXPIRED", 5): "EXPIRED",
                getattr(mt5, "ORDER_STATE_REJECTED", 2): "REJECTED",
            }
            return mapping.get(state, f"STATE_{state}")
        except Exception as exc:
            logger.warning("Unable to read MT5 history for pending order %s: %s", ticket, exc)
            return None

    def get_closed_position_result(
        self,
        ticket: int,
        lookback_days: int = 30,
    ) -> Optional[dict]:
        """Read the authoritative close result for an MT5 position.

        Returns None while the position is still open or MT5 history has not
        yet made the close deal available.  Profit includes commission, swap
        and fee, so daily stats match the broker's realised result.
        """
        if self.mock_mode or mt5 is None:
            return None

        try:
            deals = mt5.history_deals_get(position=int(ticket))
            if deals is None:
                start = datetime.now(timezone.utc) - timedelta(days=lookback_days)
                deals = mt5.history_deals_get(start, datetime.now(timezone.utc) + timedelta(days=1))
                if deals is not None:
                    deals = [
                        deal for deal in deals
                        if int(getattr(deal, "position_id", 0)) == int(ticket)
                    ]
            if not deals:
                return None

            entry_in = getattr(mt5, "DEAL_ENTRY_IN", 0)
            exit_deals = [deal for deal in deals if getattr(deal, "entry", entry_in) != entry_in]
            if not exit_deals:
                return None

            last_exit = max(exit_deals, key=lambda deal: getattr(deal, "time_msc", 0))
            net_profit = sum(
                float(getattr(deal, "profit", 0.0))
                + float(getattr(deal, "commission", 0.0))
                + float(getattr(deal, "swap", 0.0))
                + float(getattr(deal, "fee", 0.0))
                for deal in deals
            )
            exit_time = datetime.fromtimestamp(
                int(getattr(last_exit, "time", 0)), tz=timezone.utc
            )
            return {
                "exit_price": float(getattr(last_exit, "price", 0.0)),
                "profit": round(net_profit, 2),
                "exited_at": exit_time,
            }
        except Exception as exc:
            logger.warning("Unable to reconcile MT5 position %s: %s", ticket, exc)
            return None

    def get_position_by_ticket(self, ticket: int) -> Optional[Any]:
        if self.mock_mode:
            return None
            
        positions = mt5.positions_get(ticket=ticket)
        if positions is None or len(positions) == 0:
            return None
        return positions[0]

    def get_filling_mode(self, symbol: str) -> int:
        if self.mock_mode:
            return 0 # ORDER_FILLING_FOK
            
        symbol_info = self.get_symbol_info(symbol)
        if symbol_info is None:
            return mt5.ORDER_FILLING_FOK

        mode = getattr(symbol_info, "filling_mode", 0)
        # In MT5 symbol info: bit 0 (1) = FOK supported, bit 1 (2) = IOC supported
        if mode & 1:
            return mt5.ORDER_FILLING_FOK
        if mode & 2:
            return mt5.ORDER_FILLING_IOC
        return mt5.ORDER_FILLING_RETURN

    def calc_margin(self, order_type: int, symbol: str, volume: float, price: float) -> Optional[float]:
        if self.mock_mode:
            return volume * price * 0.01 # fake margin

        margin = mt5.order_calc_margin(order_type, symbol, volume, price)
        if margin is None:
            logger.error(f"Failed to calculate margin: {mt5.last_error()}")
        return margin

    def calc_profit(self, order_type: int, symbol: str, volume: float, price_open: float, price_close: float) -> Optional[float]:
        if self.mock_mode:
            diff = (price_close - price_open) if order_type == 0 else (price_open - price_close)
            return diff * volume * 100000

        profit = mt5.order_calc_profit(order_type, symbol, volume, price_open, price_close)
        if profit is None:
            logger.error(f"Failed to calculate profit: {mt5.last_error()}")
        return profit

    def _retired_entry(self, request):
        if self.mock_mode:
            return False
        if mt5 is None:
            return True
        action = request.get("action")
        return not ((action == mt5.TRADE_ACTION_DEAL and request.get("position"))
                    or (action == mt5.TRADE_ACTION_REMOVE and request.get("order")))

    def send_order(self, request: dict) -> Any:
        if self._retired_entry(request):
            return SimpleNamespace(retcode=10013, comment="strategies_retired_management_only")
        if self._unreserved_gold_entry(request):
            return SimpleNamespace(retcode=10013, comment="gold_D_requires_shared_coordinator")
        if mt5 and request.get("action") == mt5.TRADE_ACTION_SLTP:
            return SimpleNamespace(retcode=10013, comment="use_guarded_modify_position")
        if self.mock_mode:
            class MockResult:
                retcode = 10009
                order = 12345
                price = request.get('price', 0.0)
                volume = request.get('volume', 0.0)
                comment = "Mock order sent"
            return MockResult()
            
        return mt5.order_send(request)

    def check_order(self, request: dict) -> Any:
        if self.mock_mode:
            class MockCheckResult:
                retcode = 0
                margin = 100.0
                margin_free = 9900.0
                profit = 0.0
                comment = "Mock check passed"
            return MockCheckResult()

        return mt5.order_check(request)

    def _checkpoint(self,row,state):
        row.update(state=state,checkpoint=row["checkpoint"]+1,updated_ms=time.time_ns()//1000000)
        try:
            if not self._audit_local and not self._audit_db.is_file():
                raise OSError("missing coordinator")
            _store_stop_audit(self._audit_db,row)
            return True
        except (sqlite3.Error,OSError):
            try:
                folder=self._audit_db.parent if self._audit_local else Path(mt5.terminal_info().data_path)/"MQL5/Files"
                path=folder/datetime.now(timezone.utc).strftime("stop_audit_%Y%m%d.log")
                with path.open("a",encoding="utf8") as stream:
                    stream.write(json.dumps(row,default=str)+"\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                return True
            except (OSError,AttributeError,TypeError):
                logger.exception("SLTP audit unavailable %s",row["attempt_id"])
                return False

    def modify_position(self, ticket, sl=None, tp=None, *, expected_magic=None, caller=None):
        frame=sys._getframe(1)
        row=dict(attempt_id=uuid.uuid4().hex,ts_ms=time.time_ns()//1000000,checkpoint=0,
                 ticket=ticket,expected_magic=expected_magic,sl_requested=sl,tp_requested=tp,
                 caller=caller or f"{frame.f_globals.get('__name__')}.{frame.f_code.co_name}:{frame.f_lineno}",
                 pid=os.getpid(),source_sha256=_LOADED_SOURCE_SHA256,origin="local",retcode_sent=0)
        if not self._checkpoint(row,"started"):
            return SimpleNamespace(order=ticket,retcode=10013,comment="audit_unavailable")
        try:
            result=self._modify_guarded(ticket,sl,tp,expected_magic,row)
            row.update(retcode=getattr(result,"retcode",None),comment=getattr(result,"comment",None))
            return result
        except Exception as exc:
            row["comment"]=type(exc).__name__
            raise
        finally:
            if not self._checkpoint(row,"finished" if row.get("retcode") is not None else "unknown"):
                logger.error("SLTP audit finalization failed for %s",row["attempt_id"])

    def _modify_guarded(self,ticket,sl,tp,expected_magic,row):
        """Ordinary SL protection; an ambiguous acknowledgement requires reconciliation."""
        def refuse(reason):
            logger.warning("SLTP ticket=%s refused=%s", ticket, reason)
            return SimpleNamespace(order=ticket, retcode=10013, comment=reason)

        if self.mock_mode:
            return refuse("no_broker_position")

        def guarded():
            with self._stop_lock, closing(sqlite3.connect(self._protection_db, timeout=2)) as db, db:
                db.execute("create table if not exists stops(k text primary key, price real not null)")
                db.execute("begin immediate")
                account = mt5.account_info() if mt5 and not self.mock_mode else None
                if account:
                    row.update(account=account.login,server=account.server)
                if not account or account.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO or account.server != "Deriv-Demo":
                    return refuse("demo_identity")
                pos = self.get_position_by_ticket(ticket)
                if pos:
                    sign=1 if pos.type==mt5.POSITION_TYPE_BUY else -1
                    row.update(symbol=pos.symbol,magic=pos.magic,side="BUY" if sign==1 else "SELL",
                               sl_before=pos.sl,tp_before=pos.tp,sl_after=sl,tp_after=pos.tp if tp is None else tp,
                               widening=int(bool(pos.sl and sl is not None and sign*(sl-pos.sl)<0)),
                               sl_observed_after=pos.sl)
                if not pos or pos.ticket != ticket or not expected_magic or pos.magic != expected_magic:
                    return refuse("ownership")
                info = mt5.symbol_info(pos.symbol)
                quote = mt5.symbol_info_tick(pos.symbol)
                if not info or not quote or not 0 < quote.bid <= quote.ask or not info.trade_tick_size > 0:
                    return refuse("contract_or_quote")
                if not 0 <= time.time()*1000 - quote.time_msc <= 5000:
                    return refuse("stale_quote")
                step = info.trade_tick_size
                side = 1 if pos.type == mt5.POSITION_TYPE_BUY else -1
                mark = quote.bid if side == 1 else quote.ask
                key = (account.login, pos.identifier, pos.magic, pos.symbol, side)
                key = repr(key)
                saved = db.execute("select price from stops where k=?", (key,)).fetchone()
                best = saved[0] if saved else None
                if pos.sl and (best is None or side*(pos.sl-best)>0):
                    best = pos.sl
                    db.execute("insert or replace into stops values (?,?)", (key,best))
                if tp is not None and tp != pos.tp:
                    return refuse("target_change")
                if sl is None or not math.isfinite(sl) or sl <= 0:
                    return refuse("invalid_stop")
                new = round(round(sl/step)*step, info.digits)
                row["sl_after"]=new
                if (best is not None and side*(new-best)<0) or new == pos.sl:
                    return refuse("no_improvement")
                distance = side*(mark-new)
                freeze = info.trade_freeze_level*info.point
                if (distance <= 0 or distance < info.trade_stops_level*info.point or distance <= freeze
                        or pos.sl and freeze and side*(mark-pos.sl)<=freeze):
                    return refuse("stops_or_freeze")
                request = dict(action=mt5.TRADE_ACTION_SLTP, position=ticket, symbol=pos.symbol,
                               magic=expected_magic, sl=new, tp=pos.tp)
                check = mt5.order_check(request)
                latest = self.get_position_by_ticket(ticket)
                def identity(p):
                    return (p.ticket,p.identifier,p.symbol,p.magic,p.type,p.sl,p.tp) if p else None
                verified_account = mt5.account_info()
                if (not verified_account or verified_account.login != account.login
                        or verified_account.server != account.server or verified_account.trade_mode != account.trade_mode):
                    return refuse("account_changed")
                if not check or check.retcode or identity(latest)!=identity(pos):
                    return refuse("precheck_or_state_changed")
                logger.info("SLTP pid=%s ticket=%s symbol=%s old=%s new=%s magic=%s",
                            os.getpid(),ticket,pos.symbol,pos.sl,new,expected_magic)
                row.update(dispatch_ms=time.time_ns()//1000000,origin="dispatch",sl_observed_after=None)
                if not self._checkpoint(row,"pre_send"):
                    return refuse("audit_unavailable")
                final=self.get_position_by_ticket(ticket)
                current=mt5.account_info()
                if identity(final)!=identity(pos) or (not current or (current.login,current.server,current.trade_mode)!=
                        (account.login,account.server,account.trade_mode)):
                    row["origin"]="local"
                    return refuse("precheck_or_state_changed")
                result = mt5.order_send(request)
                row.update(retcode_sent=getattr(result,"retcode",None),broker_comment=getattr(result,"comment",None),origin="broker")
                after = self.get_position_by_ticket(ticket)
                row["sl_observed_after"]=getattr(after,"sl",None)
                if not result or result.retcode != mt5.TRADE_RETCODE_DONE:
                    return result
                db.execute("insert or replace into stops values (?,?)", (key,new))
                if (not after or identity(after)[:5]!=identity(pos)[:5] or after.sl!=new or after.tp!=pos.tp):
                    return refuse("accepted_observation_mismatch")
                return result

        try:
            return guarded()
        except (sqlite3.Error, OSError) as exc:
            return refuse("guard_storage_unavailable:" + type(exc).__name__)

    def close_position(self, ticket: int, volume: Optional[float] = None, symbol: Optional[str] = None) -> Any:
        if self.mock_mode:
            class MockResult:
                retcode = 10009
                order = ticket
                comment = "Mock close sent"
            return MockResult()
            
        position = self.get_position_by_ticket(ticket)
        if position is None:
            logger.error(f"Position {ticket} not found for closing.")
            return None

        sym = symbol or position.symbol
        vol = volume or position.volume
        order_type = mt5.ORDER_TYPE_SELL if position.type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY
        
        tick = self.get_symbol_tick(sym)
        if tick is None:
            return None
            
        price = tick.bid if order_type == mt5.ORDER_TYPE_SELL else tick.ask
        
        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "position": ticket,
            "symbol": sym,
            "volume": float(vol),
            "type": order_type,
            "price": float(price),
            "deviation": 20,
            "magic": position.magic,
            "comment": "Close Position",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": self.get_filling_mode(sym),
        }
        
        return self.execute_with_retry(request)

    def _unreserved_gold_entry(self, request):
        return (not self.mock_mode and mt5 is not None and request.get("magic")==26082514
                and request.get("symbol")=="XAUUSD" and not request.get("position")
                and request.get("action") in (mt5.TRADE_ACTION_DEAL, mt5.TRADE_ACTION_PENDING))

    def execute_with_retry(self, request: dict, max_retries: int = 3, delay: float = 0.5) -> Optional[Any]:
        if self._retired_entry(request):
            return SimpleNamespace(retcode=10013, comment="strategies_retired_management_only")
        if self._unreserved_gold_entry(request):
            return SimpleNamespace(retcode=10013, comment="gold_D_requires_shared_coordinator")
        if mt5 and request.get("action") == mt5.TRADE_ACTION_SLTP:
            return SimpleNamespace(retcode=10013, comment="use_guarded_modify_position")
        if self.mock_mode:
            return self.send_order(request)

        retryable_errors = [10004, 10012, 10025, 10026] # REQUOTE, PRICE_OFF, NO_MONEY, BROKER_BUSY

        for attempt in range(max_retries):
            # Refresh price on retry if it's a market order
            if attempt > 0 and request.get("action") == mt5.TRADE_ACTION_DEAL:
                tick = self.get_symbol_tick(request["symbol"])
                if tick:
                    request["price"] = tick.ask if request["type"] == mt5.ORDER_TYPE_BUY else tick.bid
                    
            result = mt5.order_send(request)
            if result is None:
                logger.error(f"order_send failed unconditionally, code: {mt5.last_error()}")
                return None
                
            # TRADE_RETCODE_PLACED is a successful acknowledgement for a
            # pending order. Retrying it would submit duplicate stop orders.
            successful_retcodes = {
                getattr(mt5, "TRADE_RETCODE_DONE", 10009),
                getattr(mt5, "TRADE_RETCODE_PLACED", 10008),
                10009,
                10008,
            }
            if result.retcode in successful_retcodes:
                return result
                
            if result.retcode in retryable_errors:
                logger.warning(f"Retryable error {result.retcode}, attempt {attempt + 1}/{max_retries}...")
                time.sleep(delay)
                continue
                
            if result.retcode == 10018 or "market closed" in (result.comment or "").lower():
                logger.debug(f"Order action rejected because market is closed: {result.comment}")
                return result

            logger.error(f"Order failed with unrecoverable code {result.retcode}: {result.comment}")
            return result
            
        return result
