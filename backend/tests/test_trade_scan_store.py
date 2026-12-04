import copy
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from unittest.mock import patch

from backend.jobs.nightly_trade_scan import run_nightly_scan, seconds_until_next_midnight
from backend.services.trade_scan_store import get_latest_trade_scan, save_trade_scan
from backend.services.tradesetup import SETUPS


class MemoryCollection:
    def __init__(self):
        self.document = None

    def replace_one(self, query, replacement, upsert=False):
        self.document = copy.deepcopy(replacement)

    def find_one(self, query):
        return copy.deepcopy(self.document)


class TradeScanStoreTests(unittest.TestCase):
    def setUp(self):
        self.collection = MemoryCollection()
        self.collection_patch = patch(
            "backend.services.trade_scan_store._trade_scan_collection",
            return_value=self.collection,
        )
        self.collection_patch.start()
        self.addCleanup(self.collection_patch.stop)

    def test_saving_a_new_run_replaces_the_previous_daily_snapshot(self):
        previous = {
            "mode": "MIT",
            "setup": SETUPS["MIT"],
            "scanned": 100,
            "matched": 1,
            "failed": [],
            "rows": [{"symbol": "OLD"}],
            "has_snapshot": True,
            "started_at": "2026-01-01T18:30:00+00:00",
        }
        current = previous | {"matched": 0, "rows": []}
        save_trade_scan("run-1", "2026-01-01T18:30:00+00:00", [previous])
        save_trade_scan("run-2", "2026-01-02T18:30:00+00:00", [current])

        latest = get_latest_trade_scan()

        self.assertEqual(self.collection.document["_id"], "latest")
        self.assertEqual(latest["run_id"], "run-2")
        self.assertEqual(latest["started_at"], "2026-01-02T18:30:00+00:00")
        monthly = next(setup for setup in latest["setups"] if setup["mode"] == "MIT")
        self.assertEqual(monthly["rows"], [])
        self.assertEqual(monthly["matched"], 0)
        self.assertFalse(next(setup for setup in latest["setups"] if setup["mode"] == "HIT")["has_snapshot"])

    def test_nightly_scan_saves_all_modes_and_preserves_a_failed_modes_last_good_rows(self):
        old_hit = {
            "mode": "HIT",
            "setup": SETUPS["HIT"],
            "scanned": 100,
            "matched": 1,
            "failed": [],
            "rows": [{"symbol": "PREVIOUS"}],
            "has_snapshot": True,
            "started_at": "2026-01-01T18:30:00+00:00",
        }
        save_trade_scan("old-run", old_hit["started_at"], [old_hit])

        def fake_scan(mode):
            if mode == "HIT":
                raise RuntimeError("provider unavailable")
            return {
                "mode": mode,
                "setup": SETUPS[mode],
                "scanned": 100,
                "matched": 0,
                "failed": [],
                "rows": [],
            }

        with self.assertLogs("backend.jobs.nightly_trade_scan", level="ERROR"):
            with patch("backend.jobs.nightly_trade_scan.scan_nifty100", side_effect=fake_scan):
                results = run_nightly_scan()

        latest = get_latest_trade_scan()
        hit = next(setup for setup in latest["setups"] if setup["mode"] == "HIT")
        self.assertEqual(len(results), len(SETUPS))
        self.assertEqual(len(latest["setups"]), len(SETUPS))
        self.assertEqual(hit["rows"], [{"symbol": "PREVIOUS"}])
        self.assertEqual(hit["error"], "provider unavailable")
        self.assertEqual(latest["failed"], 1)

    def test_failed_first_scan_has_no_successful_snapshot(self):
        def fake_scan(mode):
            raise RuntimeError("provider unavailable")

        with self.assertLogs("backend.jobs.nightly_trade_scan", level="ERROR"):
            with patch("backend.jobs.nightly_trade_scan.scan_nifty100", side_effect=fake_scan):
                run_nightly_scan()

        latest = get_latest_trade_scan()
        self.assertEqual(len(latest["setups"]), len(SETUPS))
        self.assertFalse(latest["setups"][0]["has_snapshot"])
        self.assertEqual(latest["setups"][0]["rows"], [])

    def test_partial_symbol_failures_keep_prior_rows_and_mark_new_signals(self):
        old_row = {"symbol": "OLD", "status": "SIGNAL", "risk_pct": 1.0, "new": True}
        old_hit = {
            "mode": "HIT",
            "setup": SETUPS["HIT"],
            "scanned": 100,
            "matched": 1,
            "failed": [],
            "rows": [old_row],
            "has_snapshot": True,
            "started_at": "2026-01-01T18:30:00+00:00",
        }
        save_trade_scan("old-run", old_hit["started_at"], [old_hit])

        def fake_scan(mode):
            return {
                "mode": mode,
                "setup": SETUPS[mode],
                "scanned": 100,
                "matched": 1 if mode == "HIT" else 0,
                "failed": [{"symbol": "OLD", "error": "temporary provider error"}] if mode == "HIT" else [],
                "rows": [{"symbol": "NEW", "status": "SIGNAL", "risk_pct": 0.8}] if mode == "HIT" else [],
            }

        with patch("backend.jobs.nightly_trade_scan.scan_nifty100", side_effect=fake_scan):
            run_nightly_scan()

        hit = next(setup for setup in get_latest_trade_scan()["setups"] if setup["mode"] == "HIT")
        rows_by_symbol = {row["symbol"]: row for row in hit["rows"]}
        self.assertIn("OLD", rows_by_symbol)
        self.assertFalse(rows_by_symbol["OLD"]["new"])
        self.assertTrue(rows_by_symbol["NEW"]["new"])
        self.assertEqual(hit["matched"], 2)

    def test_next_run_is_midnight_in_india(self):
        noon = datetime(2026, 12, 5, 12, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        self.assertEqual(seconds_until_next_midnight(noon), 12 * 60 * 60)


if __name__ == "__main__":
    unittest.main()
