import json
import logging
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from rich.console import Console

from backend.jobs import dhan_chart_scan_service


class DhanChartScanServiceTests(unittest.TestCase):
    def test_main_writes_startup_record_to_log_file(self):
        root_logger = logging.getLogger()
        original_handlers = list(root_logger.handlers)
        original_handler_levels = {
            handler: handler.level for handler in original_handlers
        }
        original_level = root_logger.level
        config = dhan_chart_scan_service.ScanServiceConfig(
            scan_interval_minutes=1,
            retry_attempts=1,
            retry_delay_seconds=0,
            log_level="INFO",
            symbols=("HDFCBANK",),
        )
        with tempfile.TemporaryDirectory() as directory:
            log_directory = Path(directory)
            log_path = log_directory / "service.log"
            try:
                with (
                    patch.object(dhan_chart_scan_service, "LOG_DIRECTORY", log_directory),
                    patch.object(dhan_chart_scan_service, "LOG_PATH", log_path),
                    patch.object(dhan_chart_scan_service, "load_dotenv"),
                    patch.object(dhan_chart_scan_service, "load_scan_config", return_value=config),
                    patch.object(dhan_chart_scan_service, "console", Console(file=StringIO())),
                    patch.object(
                        dhan_chart_scan_service,
                        "run_forever",
                        side_effect=RuntimeError("stop test"),
                    ),
                    self.assertRaisesRegex(RuntimeError, "stop test"),
                ):
                    dhan_chart_scan_service.main([])
                self.assertIn(
                    "Dhan chart scan log file:",
                    log_path.read_text(encoding="utf-8"),
                )
            finally:
                for handler in list(root_logger.handlers):
                    if handler not in original_handlers:
                        root_logger.removeHandler(handler)
                        handler.close()
                for handler in original_handlers:
                    if handler not in root_logger.handlers:
                        root_logger.addHandler(handler)
                    handler.setLevel(original_handler_levels[handler])
                root_logger.setLevel(original_level)

    def test_main_prints_the_log_file_path(self):
        config = dhan_chart_scan_service.ScanServiceConfig(
            scan_interval_minutes=1,
            retry_attempts=1,
            retry_delay_seconds=0,
            log_level="INFO",
            symbols=("HDFCBANK",),
        )
        output = StringIO()
        test_console = Console(file=output, force_terminal=False, highlight=False)
        with (
            patch.object(dhan_chart_scan_service, "load_dotenv"),
            patch.object(dhan_chart_scan_service, "configure_logging"),
            patch.object(dhan_chart_scan_service, "load_scan_config", return_value=config),
            patch.object(dhan_chart_scan_service, "console", test_console),
            patch.object(
                dhan_chart_scan_service,
                "run_forever",
                side_effect=RuntimeError("stop test"),
            ),
            self.assertRaisesRegex(RuntimeError, "stop test"),
        ):
            dhan_chart_scan_service.main([])

        self.assertIn(str(dhan_chart_scan_service.LOG_PATH.resolve()), output.getvalue())

    def test_config_loads_interval_retries_and_normalized_symbols(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "dhan_chart_scan.json"
            config_path.write_text(
                json.dumps({
                    "scan_interval_minutes": 30,
                    "retry_attempts": 4,
                    "retry_delay_seconds": 10,
                    "log_level": "debug",
                    "symbols": [" hdfcbank ", "SBIN", "HDFCBANK"],
                }),
                encoding="utf-8",
            )

            config = dhan_chart_scan_service.load_scan_config(config_path)

        self.assertEqual(config.scan_interval_seconds, 1800)
        self.assertEqual(config.retry_attempts, 4)
        self.assertEqual(config.retry_delay_seconds, 10)
        self.assertEqual(config.log_level, "DEBUG")
        self.assertEqual(config.symbols, ("HDFCBANK", "SBIN"))

    def test_config_rejects_zero_retry_attempts(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "dhan_chart_scan.json"
            config_path.write_text(
                json.dumps({
                    "scan_interval_minutes": 720,
                    "retry_attempts": 0,
                    "retry_delay_seconds": 60,
                    "symbols": ["HDFCBANK"],
                }),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "retry_attempts"):
                dhan_chart_scan_service.load_scan_config(config_path)

    def test_configure_logging_writes_to_configured_log_file(self):
        root_logger = logging.getLogger()
        original_handlers = list(root_logger.handlers)
        original_handler_levels = {
            handler: handler.level for handler in original_handlers
        }
        original_level = root_logger.level
        with tempfile.TemporaryDirectory() as directory:
            log_directory = Path(directory)
            log_path = log_directory / "service.log"
            with (
                patch.object(dhan_chart_scan_service, "LOG_DIRECTORY", log_directory),
                patch.object(dhan_chart_scan_service, "LOG_PATH", log_path),
            ):
                dhan_chart_scan_service.configure_logging("DEBUG")
                added_handlers = [
                    handler
                    for handler in root_logger.handlers
                    if handler not in original_handlers
                ]
                try:
                    logging.getLogger("dhan_chart_scan_service_test").info(
                        "service log test"
                    )
                    logging.getLogger("dhan_chart_scan_service_test").debug(
                        "debug log test"
                    )
                    for handler in added_handlers:
                        handler.flush()
                    self.assertIn("service log test", log_path.read_text(encoding="utf-8"))
                    self.assertIn("debug log test", log_path.read_text(encoding="utf-8"))
                    self.assertFalse(
                        any(
                            type(handler) is logging.StreamHandler
                            for handler in root_logger.handlers
                        )
                    )
                finally:
                    for handler in added_handlers:
                        root_logger.removeHandler(handler)
                        handler.close()
                    for handler in original_handlers:
                        if handler not in root_logger.handlers:
                            root_logger.addHandler(handler)
                    for handler, level in original_handler_levels.items():
                        handler.setLevel(level)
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
            patch.object(dhan_chart_scan_service, "save_dhan_chart_scan"),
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
        mongo_saved = []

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
            patch.object(
                dhan_chart_scan_service,
                "save_dhan_chart_scan",
                side_effect=mongo_saved.append,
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
        self.assertEqual(mongo_saved, saved)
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
            patch.object(dhan_chart_scan_service, "save_dhan_chart_scan"),
            patch.object(dhan_chart_scan_service.console, "print") as console_print,
            self.assertRaisesRegex(RuntimeError, "stop test loop"),
        ):
            dhan_chart_scan_service.run_forever(
                scan=scan,
                sleep=stop_after_scheduled_delay,
                monotonic=lambda: 100.0,
            )

        self.assertEqual(len(scans), 1)
        self.assertEqual(delays, [dhan_chart_scan_service.SCAN_INTERVAL_SECONDS])
        console_print.assert_called_once_with("[bold green]Scan started[/bold green]")

    def test_mongo_save_failure_returns_a_failed_scan_cycle(self):
        locally_saved = []
        with (
            patch.object(
                dhan_chart_scan_service,
                "load_chart_scan_symbols",
                return_value=["HDFCBANK"],
            ),
            patch.object(
                dhan_chart_scan_service,
                "save_chart_scan_outputs",
                side_effect=locally_saved.append,
            ),
            patch.object(
                dhan_chart_scan_service,
                "save_dhan_chart_scan",
                side_effect=RuntimeError("MongoDB unavailable"),
            ),
        ):
            result = dhan_chart_scan_service.run_scan_with_retries(
                scan=lambda **_kwargs: {"status": "complete", "results": []},
                sleep=lambda _delay: None,
            )

        self.assertFalse(result)
        self.assertEqual(len(locally_saved), 1)

    def test_service_starts_next_scan_cycle_after_failed_cycle(self):
        scans = []
        delays = []
        clock = [0.0]

        def scan(**kwargs):
            scans.append(kwargs["symbols"])
            if len(scans) == 1:
                return {"status": "failed", "error": "temporary scan failure"}
            return {"status": "complete", "results": []}

        def sleep(delay):
            delays.append(delay)
            clock[0] += delay
            if len(scans) == 2:
                raise RuntimeError("stop after second cycle")

        with (
            patch.object(dhan_chart_scan_service, "save_chart_scan_outputs"),
            patch.object(dhan_chart_scan_service, "save_dhan_chart_scan"),
            self.assertRaisesRegex(RuntimeError, "stop after second cycle"),
        ):
            dhan_chart_scan_service.run_forever(
                scan=scan,
                sleep=sleep,
                monotonic=lambda: clock[0],
                interval_seconds=7,
                retry_attempts=1,
                symbols=["CUSTOM"],
            )

        self.assertEqual(scans, [["CUSTOM"], ["CUSTOM"]])
        self.assertEqual(delays, [7, 7])


if __name__ == "__main__":
    unittest.main()
