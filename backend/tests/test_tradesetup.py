import unittest

import pandas as pd

from backend.services.tradesetup import SETUPS, ema, ema_support, execution_trigger, trend_is_up


class IncomeTradeSetupTests(unittest.TestCase):
    def test_summary_has_all_six_setups(self):
        self.assertEqual(set(SETUPS), {"HIT", "DIT", "WIT", "MIT", "QIT", "YIT"})

    def test_setup_timeframes_and_limits_match_dashboard(self):
        self.assertEqual(
            (SETUPS["HIT"]["location"], SETUPS["HIT"]["trend"], SETUPS["HIT"]["execution"], SETUPS["HIT"]["max_stop_pct"]),
            ("4H", "1H", "15m", 1.5),
        )
        self.assertEqual(
            (SETUPS["DIT"]["location"], SETUPS["DIT"]["trend"], SETUPS["DIT"]["execution"], SETUPS["DIT"]["max_stop_pct"]),
            ("Daily", "4H", "1H", 2.5),
        )
        self.assertEqual(
            [(SETUPS[mode]["location"], SETUPS[mode]["trend"], SETUPS[mode]["execution"])
             for mode in ("WIT", "MIT", "QIT", "YIT")],
            [
                ("Weekly", "Daily", "1H"),
                ("Monthly", "Weekly", "Daily"),
                ("Quarterly", "Monthly", "Weekly"),
                ("Yearly", "Quarterly", "Monthly"),
            ],
        )

    def test_trend_requires_recent_high_and_low_structure(self):
        frame = pd.DataFrame({
            "Open": [100] * 12,
            "High": [101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112],
            "Low": [99, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110],
            "Close": [100] * 12,
            "Volume": [100] * 12,
        })
        self.assertTrue(trend_is_up(frame))

    def test_execution_trigger_is_close_above_ema9_not_only_a_cross(self):
        close = pd.Series([100] * 10 + [110, 111], dtype=float)
        frame = pd.DataFrame({
            "Open": close,
            "High": close + 1,
            "Low": close - 1,
            "Close": close,
            "Volume": [100] * len(close),
        })
        fast = ema(close, 9)
        self.assertGreater(close.iloc[-1], fast.iloc[-1])
        self.assertGreater(close.iloc[-2], fast.iloc[-2])
        self.assertTrue(execution_trigger(frame))

    def test_trend_alignment_uses_ema20_above_ema50(self):
        close = pd.Series(range(100, 160), dtype=float)
        frame = pd.DataFrame({
            "Open": close,
            "High": close + 1,
            "Low": close - 1,
            "Close": close,
            "Volume": [100] * len(close),
        })
        self.assertTrue(ema_support(frame))

        flat = frame.copy()
        flat["Close"] = 100
        self.assertFalse(ema_support(flat))


if __name__ == "__main__":
    unittest.main()
