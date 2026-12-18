import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.jobs import dhan_chart_scan_service


class DhanChartScanServiceTests(unittest.TestCase):
    def test_configure_logging_writes_to_configured_log_file(self):
        root_logger = logging.getLogger()
        original_handlers = list(root_logger.handlers)
        original_level = root_logger.level
        with tempfile.TemporaryDirectory() as directory:
            log_directory = Path(directory)
            log_path = log_directory / "service.log"
            with (
                patch.object(dhan_chart_scan_service, "LOG_DIRECTORY", log_directory),
                patch.object(dhan_chart_scan_service, "LOG_PATH", log_path),
            ):
                dhan_chart_scan_service.configure_logging()
                added_handlers = [
                    handler
                    for handler in root_logger.handlers
                    if handler not in original_handlers
                ]
                try:
                    logging.getLogger("dhan_chart_scan_service_test").info(
                        "service log test"
                    )
                    for handler in added_handlers:
                        handler.flush()
                    self.assertIn("service log test", log_path.read_text(encoding="utf-8"))
                finally:
                    for handler in added_handlers:
                        root_logger.removeHandler(handler)
                        handler.close()
                    root_logger.setLevel(original_level)

    def test_failed_scan_retries_twice_then_stops(self):
        attempts = []
        delays = []

        def scan(**_kwargs):
            attempts.append(True)
            return {"status": "failed", "error": "test failure"}

        with (
            patch.object(
                dhan_chart_scan_service,
                "load_chart_scan_symbols",
                return_value=["HDFCBANK", "SBIN"],
            ),
            patch.object(dhan_chart_scan_service, "save_chart_scan_outputs"),
        ):
            result = dhan_chart_scan_service.run_scan_with_retries(
                scan=scan,
                sleep=delays.append,
            )

        self.assertFalse(result)
        self.assertEqual(len(attempts), 3)
        self.assertEqual(delays, [60] * 2)

    def test_partial_scan_retries_only_failed_symbols_and_keeps_successes(self):
        scans = []
        saved = []

        def scan(**kwargs):
            scans.append(kwargs)
            if len(scans) == 1:
                return {
                    "status": "partial",
                    "started_at": "2026-12-19T00:00:00+00:00",
                    "completed_at": "2026-12-19T00:01:00+00:00",
                    "results": [{"symbol": "SBIN"}],
                    "errors": [{"image": "HDFCBANK.png", "error": "OCR failed"}],
                    "failed_symbols": ["HDFCBANK"],
                    "error": "HDFCBANK.png: OCR failed",
                }
            return {
                "status": "complete",
                "completed_at": "2026-12-19T00:02:00+00:00",
                "results": [{"symbol": "HDFCBANK"}],
                "errors": [],
                "failed_symbols": [],
                "error": None,
            }

        with (
            patch.object(
                dhan_chart_scan_service,
                "load_chart_scan_symbols",
                return_value=["HDFCBANK", "SBIN"],
            ),
            patch.object(
                dhan_chart_scan_service,
                "save_chart_scan_outputs",
                side_effect=saved.append,
            ),
        ):
            result = dhan_chart_scan_service.run_scan_with_retries(
                scan=scan,
                sleep=lambda _delay: None,
            )

        self.assertTrue(result)
        self.assertEqual(scans[0]["symbols"], ["HDFCBANK", "SBIN"])
        self.assertEqual(scans[1]["symbols"], ["HDFCBANK"])
        self.assertFalse(scans[0]["persist"])
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["status"], "complete")
        self.assertEqual(
            [row["symbol"] for row in saved[0]["results"]],
            ["HDFCBANK", "SBIN"],
        )
        self.assertEqual(saved[0]["failed_symbols"], [])

    def test_first_scan_is_immediate_and_next_run_uses_12_hour_anchor(self):
        scans = []
        delays = []

        def scan(**_kwargs):
            scans.append(True)
            return {"status": "complete", "scanned": 47}

        def stop_after_scheduled_delay(delay):
            delays.append(delay)
            raise RuntimeError("stop test loop")

        with (
            patch.object(
                dhan_chart_scan_service,
                "load_chart_scan_symbols",
                return_value=["HDFCBANK"],
            ),
            patch.object(dhan_chart_scan_service, "save_chart_scan_outputs"),
            self.assertRaisesRegex(RuntimeError, "stop test loop"),
        ):
            dhan_chart_scan_service.run_forever(
                scan=scan,
                sleep=stop_after_scheduled_delay,
                monotonic=lambda: 100.0,
            )

        self.assertEqual(len(scans), 1)
        self.assertEqual(delays, [dhan_chart_scan_service.SCAN_INTERVAL_SECONDS])


if __name__ == "__main__":
    unittest.main()
