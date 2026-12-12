import unittest
import duckdb
import pandas as pd

from stock_management.backtester import _check_signal
from stock_management.db import SCHEMA_SQL
from stock_management.screener import _classify_lot_type, _get_drop_reason


class TestScreenerHelpers(unittest.TestCase):
    def test_classify_lot_type(self):
        self.assertEqual(
            _classify_lot_type(pd.Series({"market": "US", "raw_close": 500.0}), 5000.0, 25000.0),
            "米国(1株~)",
        )
        self.assertEqual(
            _classify_lot_type(pd.Series({"market": "JP", "raw_close": 5000.0}), 5000.0, 25000.0),
            "単元(100株)",
        )
        self.assertEqual(
            _classify_lot_type(pd.Series({"market": "JP", "raw_close": 12000.0}), 5000.0, 25000.0),
            "S株(未満株)",
        )
        self.assertEqual(
            _classify_lot_type(pd.Series({"market": "JP", "raw_close": 25001.0}), 5000.0, 25000.0),
            "除外(値嵩)",
        )

    def test_get_drop_reason(self):
        cfg = {"sma_25_dev_min": -6.0, "sma_25_dev_max": 5.0, "rsi_14_min": 30.0, "rsi_14_max": 65.0}
        row = pd.Series(
            {
                "close": 1000.0,
                "sma_200": 1100.0,
                "sma_75_slope_pct": -0.5,
                "sma_25_dev_pct": -8.0,
                "rsi_14": 25.0,
                "lot_type": "単元(100株)",
                "earnings_warn": True,
            }
        )
        reason = _get_drop_reason(row, cfg)
        self.assertIn("トレンド外", reason)
        self.assertIn("25MA乖離(-8.0%)", reason)
        self.assertIn("RSI(25.0)", reason)
        self.assertIn("決算直前(⚠️)", reason)

    def test_volume_profile_in_memory(self):
        con = duckdb.connect(":memory:")
        con.execute(
            "CREATE TABLE daily_prices (code VARCHAR, date DATE, close DOUBLE, volume DOUBLE)"
        )
        rows = [
            ("7936", "2026-11-10", 4000.0, 1000.0),
            ("7936", "2026-11-11", 4500.0, 3000.0),
            ("7936", "2026-11-12", 5000.0, 2000.0),
        ]
        con.executemany("INSERT INTO daily_prices VALUES (?, ?, ?, ?)", rows)
        vp_df = con.execute(
            "SELECT close, volume FROM daily_prices WHERE code = '7936'"
        ).df()
        self.assertEqual(len(vp_df), 3)
        self.assertEqual(vp_df["volume"].sum(), 6000.0)

    def test_check_signal_models(self):
        base = {
            "close": 1000.0,
            "open": 990.0,
            "sma_200": 950.0,
            "sma_75_slope_pct": 0.5,
            "sma_25_dev_pct": 1.0,
            "rsi_14": 50.0,
            "vol_ratio_25d": 1.6,
            "atr_pct": 2.5,
        }
        # Model A / B / C いずれも条件を満たす
        self.assertTrue(_check_signal(pd.Series(base), "A"))
        self.assertTrue(_check_signal(pd.Series(base), "B"))
        self.assertTrue(_check_signal(pd.Series(base), "C"))

        # 陰線では Model A / B は False（Model C は陽線条件なしのため True）
        bearish = dict(base, open=1010.0)
        self.assertFalse(_check_signal(pd.Series(bearish), "A"))
        self.assertFalse(_check_signal(pd.Series(bearish), "B"))
        self.assertTrue(_check_signal(pd.Series(bearish), "C"))

        # 出来高倍率が 1.5 未満なら Model B は False
        low_vol = dict(base, vol_ratio_25d=1.49)
        self.assertFalse(_check_signal(pd.Series(low_vol), "B"))

        # ATR% が 3.0 超なら Model C は False
        high_atr = dict(base, atr_pct=3.01)
        self.assertFalse(_check_signal(pd.Series(high_atr), "C"))

    def test_v_technical_indicators_atr_in_memory(self):
        con = duckdb.connect(":memory:")
        con.execute(SCHEMA_SQL)
        con.execute(
            "INSERT INTO stocks (code, market, name) VALUES ('TEST', 'JP', 'Test Corp')"
        )
        # 20日分のダミーデータ（高値-安値=20、終値=1000 なので ATR14=20, ATR%=2.0%）
        rows = [
            ("TEST", f"2026-11-{d:02d}", 995.0, 1010.0, 990.0, 1000.0, 1000.0, 100000.0, 100000000.0)
            for d in range(1, 21)
        ]
        con.executemany(
            "INSERT INTO daily_prices VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows
        )
        res = con.execute(
            "SELECT atr_14, atr_pct FROM v_technical_indicators WHERE code = 'TEST' ORDER BY date DESC LIMIT 1"
        ).fetchone()
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res[0], 20.0, places=2)
        self.assertAlmostEqual(res[1], 2.0, places=2)


if __name__ == "__main__":
    unittest.main()
