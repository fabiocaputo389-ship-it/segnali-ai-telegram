import unittest
from engine import build_levels, risk_quantity, scan_symbol

class EngineTests(unittest.TestCase):
    def test_long_levels(self):
        tp, sl = build_levels(100, 2, 'LONG')
        self.assertGreater(tp, 100)
        self.assertLess(sl, 100)
    def test_short_levels(self):
        tp, sl = build_levels(100, 2, 'SHORT')
        self.assertLess(tp, 100)
        self.assertGreater(sl, 100)
    def test_risk_quantity_positive(self):
        self.assertGreater(risk_quantity(1000, .25, 100, 98), 0)
    def test_classic_candles_parse(self):
        rows=[]
        for i in range(220):
            p=100+i*.1
            rows.append([str(i),str(p),str(p+1),str(p-1),str(p+.2),str(100+i),str(10000)])
        # Synthetic data need not generate a signal; parsing and EMA200 must not fail.
        scan_symbol('TESTUSDT', rows, '5m')

if __name__ == '__main__':
    unittest.main()
