import unittest
from common import *
from data.bar_builder import bars
from data.tick_reader import row,tape
from data.session_calendar import *
from data.contract_adapter import contracts
import numpy as np
class Datos(unittest.TestCase):
 def test_bar(self):
  q=tuple(map(np.array,([0,30000,M,M+30000,3*M],[7,6,12,16,22],[9,8,14,20,24])))
  f=bars('x',q,1)
  self.assertEqual(f.open_time.tolist(),[0,M,M*3])
  self.assertEqual(f.close.tolist(),[7,18,23])
  self.assertEqual(f.high.tolist(),[8,18,23]);self.assertEqual(f.median_spread.tolist(),[2,3,2])
  self.assertEqual(f.tick_count.tolist(),[2,2,1])
  self.assertFalse(bars('x',q,5).complete.any())
  self.assertEqual(row('x',q,0).bid,.07)
 def test_utc(self):
  self.assertEqual(schedule(day('2026-03-06'))[1]%DAY,870*M)
  self.assertEqual(schedule(day('2026-03-09'))[1]%DAY,810*M)
  self.assertFalse(schedule(day('2026-07-03'))[0])
 def test_restrict(self):
  with self.assertRaises(ValueError):tape('XAUUSD',END)
  with self.assertRaises(ValueError):tape('BTCUSD',START)
 def test_contract(self):self.assertEqual(len(contracts()),4)
 def test_isolation(self):self.assertEqual(len(isolation()),7)
