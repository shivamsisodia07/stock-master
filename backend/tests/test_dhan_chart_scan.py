import importlib.util
import json
import subprocess
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw

from backend.services import dhan_chart_scan


ROOT = Path(__file__).resolve().parents[2]
SCANNER_PATH = ROOT / "stocks-scrapping" / "scan_demand_zones.py"
SPEC = importlib.util.spec_from_file_location("scan_demand_zones", SCANNER_PATH)
zone_scanner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(zone_scanner)

SCREENSHOTTER_PATH = ROOT / "stocks-scrapping" / "dhan_screenshots.py"
SCREENSHOTTER_SPEC = importlib.util.spec_from_file_location(
    "dhan_screenshots",
    SCREENSHOTTER_PATH,
)
dhan_screenshots = importlib.util.module_from_spec(SCREENSHOTTER_SPEC)
SCREENSHOTTER_SPEC.loader.exec_module(dhan_screenshots)


class DhanChartScanTests(unittest.TestCase):
    def test_screenshot_bands_are_classified_as_demand_and_supply(self):
        image = Image.new("RGB", (400, 300), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((12, 100, 390, 119), fill=(220, 240, 220))
        draw.rectangle((12, 150, 390, 169), fill=(245, 220, 220))

        zones = zone_scanner.find_zone_bands(image, slope=-1, intercept=300)

        self.assertEqual(zones["demand"], [{"low": 180, "high": 200}])
        self.assertEqual(zones["supply"], [{"low": 130, "high": 150}])

    def test_nearest_zone_status_handles_both_sides_of_price(self):
        demand = [{"low": 100.0, "high": 105.0}]
        supply = [{"low": 110.0, "high": 115.0}]

        self.assertEqual(
            zone_scanner.nearest_zone_status(106.0, demand, "demand", 2)[0],
            "NEAR DEMAND",
        )
        self.assertEqual(
            zone_scanner.nearest_zone_status(109.0, supply, "supply", 2)[0],
            "NEAR SUPPLY",
        )

    def test_latest_snapshot_replaces_prior_day_results(self):
        monday = datetime(2026, 12, 14, 16, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        with tempfile.TemporaryDirectory() as directory:
            snapshot_path = Path(directory) / "latest.json"
            report_path = Path(directory) / "report.json"
            with (
                patch.object(dhan_chart_scan, "SNAPSHOT_PATH", snapshot_path),
                patch.object(dhan_chart_scan, "REPORT_PATH", report_path),
            ):
                dhan_chart_scan._save_snapshot({
                    "status": "complete",
                    "scan_date": "2026-12-11",
                    "results": [{"symbol": "OLD"}],
                })
                dhan_chart_scan._save_snapshot({
                    "status": "complete",
                    "scan_date": "2026-12-14",
                    "results": [{"symbol": "TODAY"}],
                })

                latest = dhan_chart_scan.get_latest_chart_scan(monday)

        self.assertEqual(latest["scan_date"], "2026-12-14")
        self.assertEqual(latest["results"], [{"symbol": "TODAY"}])
        self.assertEqual(latest["status"], "complete")

    def test_latest_local_report_adds_dhan_chart_link_from_security_id_cache(self):
        timezone = ZoneInfo("Asia/Kolkata")
        today = datetime.now(timezone).date().isoformat()
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "report.json"
            snapshot_path = Path(directory) / "snapshot.json"
            security_ids_path = Path(directory) / "security_ids.json"
            report_path.write_text(
                json.dumps({
                    "status": "complete",
                    "scan_date": today,
                    "results": [{"symbol": "MOTHERSON", "price": 420.0}],
                }),
                encoding="utf-8",
            )
            security_ids_path.write_text(
                json.dumps({"MOTHERSON": "4204"}),
                encoding="utf-8",
            )

            with (
                patch.object(dhan_chart_scan, "REPORT_PATH", report_path),
                patch.object(dhan_chart_scan, "SNAPSHOT_PATH", snapshot_path),
                patch.object(dhan_chart_scan, "SECURITY_IDS_PATH", security_ids_path),
            ):
                latest = dhan_chart_scan.get_latest_chart_scan(
                    datetime.now(timezone)
                )

        self.assertEqual(
            latest["results"][0]["dhan_chart_url"],
            "https://charts.dhan.co/?ispopup=true&symbol=NSEE4204:MOTHERSON",
        )

    def test_previous_session_data_is_cleared_on_a_new_weekday(self):
        timezone = ZoneInfo("Asia/Kolkata")
        monday = datetime(2026, 12, 14, 9, 0, tzinfo=timezone)
        with tempfile.TemporaryDirectory() as directory:
            snapshot_path = Path(directory) / "latest.json"
            report_path = Path(directory) / "report.json"
            with (
                patch.object(dhan_chart_scan, "SNAPSHOT_PATH", snapshot_path),
                patch.object(dhan_chart_scan, "REPORT_PATH", report_path),
            ):
                dhan_chart_scan._save_snapshot({
                    "status": "complete",
                    "scan_date": "2026-12-11",
                    "results": [{"symbol": "OLD"}],
                })

                latest = dhan_chart_scan.get_latest_chart_scan(monday)

                saved = dhan_chart_scan.get_latest_chart_scan(monday)

        self.assertEqual(latest["status"], "idle")
        self.assertEqual(latest["results"], [])
        self.assertEqual(saved["scan_date"], None)

    def test_old_running_snapshot_is_marked_interrupted(self):
        timezone = ZoneInfo("Asia/Kolkata")
        sunday = datetime(2026, 12, 13, 1, 0, tzinfo=timezone)
        with tempfile.TemporaryDirectory() as directory:
            snapshot_path = Path(directory) / "latest.json"
            report_path = Path(directory) / "report.json"
            with (
                patch.object(dhan_chart_scan, "SNAPSHOT_PATH", snapshot_path),
                patch.object(dhan_chart_scan, "REPORT_PATH", report_path),
            ):
                dhan_chart_scan._save_snapshot({
                    "status": "running",
                    "scan_date": sunday.date().isoformat(),
                    "started_at": "2026-12-12T19:20:04+00:00",
                    "completed_at": None,
                    "scanned": 0,
                    "failed": 0,
                    "results": [],
                    "error": None,
                })

                latest = dhan_chart_scan.get_latest_chart_scan(sunday)

        self.assertEqual(latest["status"], "failed")
        self.assertEqual(latest["error"], dhan_chart_scan.INTERRUPTED_SCAN_ERROR)
        self.assertIsNotNone(latest["completed_at"])

    def test_manual_scan_saves_results_for_the_website(self):
        timezone = ZoneInfo("Asia/Kolkata")
        sunday = datetime(2026, 12, 13, 1, 0, tzinfo=timezone)
        results = [{"symbol": "RELIANCE", "demand_zones": [], "supply_zones": []}]
        with tempfile.TemporaryDirectory() as directory:
            snapshot_path = Path(directory) / "latest.json"
            security_ids_path = Path(directory) / "security_ids.json"
            security_ids_path.write_text("{}", encoding="utf-8")
            with (
                patch.object(dhan_chart_scan, "SNAPSHOT_PATH", snapshot_path),
                patch.object(dhan_chart_scan, "REPORT_PATH", Path(directory) / "report.json"),
                patch.object(dhan_chart_scan, "SECURITY_IDS_PATH", security_ids_path),
                patch.object(dhan_chart_scan, "_capture_and_scan", return_value=(results, [])),
            ):
                exit_code = dhan_chart_scan.run_manual_chart_scan(sunday)
                latest = dhan_chart_scan.get_latest_chart_scan(sunday)

        self.assertEqual(exit_code, 0)
        self.assertEqual(latest["status"], "complete")
        self.assertEqual(latest["results"], results)

    def test_partial_ocr_results_are_saved_instead_of_discarded(self):
        timezone = ZoneInfo("Asia/Kolkata")
        sunday = datetime(2026, 12, 13, 1, 0, tzinfo=timezone)
        results = [{"symbol": "RELIANCE", "demand_zones": [], "supply_zones": []}]
        errors = [{"image": "PNB.png", "error": "Could not read the current price"}]
        with tempfile.TemporaryDirectory() as directory:
            snapshot_path = Path(directory) / "latest.json"
            security_ids_path = Path(directory) / "security_ids.json"
            security_ids_path.write_text("{}", encoding="utf-8")
            with (
                patch.object(dhan_chart_scan, "SNAPSHOT_PATH", snapshot_path),
                patch.object(dhan_chart_scan, "REPORT_PATH", Path(directory) / "report.json"),
                patch.object(dhan_chart_scan, "SECURITY_IDS_PATH", security_ids_path),
                patch.object(
                    dhan_chart_scan,
                    "_capture_and_scan",
                    return_value=(results, errors),
                ),
            ):
                exit_code = dhan_chart_scan.run_manual_chart_scan(sunday)
                latest = dhan_chart_scan.get_latest_chart_scan(sunday)

        self.assertEqual(exit_code, 0)
        self.assertEqual(latest["status"], "partial")
        self.assertEqual(latest["scanned"], 1)
        self.assertEqual(latest["failed"], 1)
        self.assertEqual(latest["results"], results)
        self.assertIn("PNB.png", latest["error"])

    def test_zone_scanner_nonzero_exit_can_return_partial_json(self):
        process_result = subprocess.CompletedProcess(
            args=["zone-scanner"],
            returncode=1,
            stdout='{"scanned": 100, "results": [], "errors": []}',
            stderr="",
        )
        with patch.object(
            dhan_chart_scan.subprocess,
            "run",
            return_value=process_result,
        ):
            result = dhan_chart_scan._run_command(
                ["zone-scanner"],
                {},
                "Demand/supply image scan",
                allow_nonzero=True,
            )

        self.assertEqual(result.returncode, 1)
        self.assertIn('"scanned": 100', result.stdout)

    def test_capture_keeps_successes_when_ocr_reports_an_image_error(self):
        symbols = [(f"SYM{index}", f"Stock {index}") for index in range(3)]
        results = [{"symbol": symbol} for symbol, _ in symbols[:-1]]
        errors = [{"image": "SYM2.png", "error": "Price text not found"}]
        scanner_output = {
            "scanned": len(symbols),
            "results": results,
            "errors": errors,
        }
        commands = []

        def fake_run_command(command, env, description, **_kwargs):
            commands.append((command, env, description))
            if description == "Dhan screenshot capture":
                return subprocess.CompletedProcess(command, 0, "", "")
            return subprocess.CompletedProcess(
                command,
                1,
                json.dumps(scanner_output),
                "",
            )

        with tempfile.TemporaryDirectory() as directory:
            stocks_path = Path(directory) / "stocks.txt"
            stocks_path.write_text("SYM0\nSYM1\nSYM2\n", encoding="utf-8")
            with (
                patch.object(dhan_chart_scan, "STOCKS_FILE", stocks_path),
                patch.object(dhan_chart_scan, "_run_command", side_effect=fake_run_command),
            ):
                successful_results, image_errors = dhan_chart_scan._capture_and_scan()

        self.assertEqual(len(successful_results), 2)
        self.assertEqual(successful_results[0]["name"], "SYM0")
        self.assertEqual(image_errors, errors)
        screenshot_env = commands[0][1]
        self.assertEqual(screenshot_env["SWINGTRADER_SYMBOLS"], "SYM0,SYM1,SYM2")
        scanner_command = commands[1][0]
        self.assertEqual(
            scanner_command[scanner_command.index("--near-percent") + 1],
            "10.0",
        )

    def test_json_report_overwrites_previous_scan(self):
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "report.json"
            snapshot_path = Path(directory) / "snapshot.json"
            with (
                patch.object(dhan_chart_scan, "REPORT_PATH", report_path),
                patch.object(dhan_chart_scan, "SNAPSHOT_PATH", snapshot_path),
            ):
                dhan_chart_scan.save_chart_scan_outputs({"results": [{"symbol": "OLD"}]})
                dhan_chart_scan.save_chart_scan_outputs({"results": [{"symbol": "NEW"}]})
                saved_report = json.loads(report_path.read_text(encoding="utf-8"))

        self.assertEqual(saved_report["results"], [{"symbol": "NEW"}])

    def test_friday_results_remain_current_through_the_weekend(self):
        saturday = datetime(2026, 12, 12, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))

        self.assertTrue(dhan_chart_scan._is_current_market_session("2026-12-11", saturday))

    def test_archive_keeps_only_today_and_the_previous_market_day(self):
        today = date(2026, 12, 15)
        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / "archive"
            for archive_day in ("2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15"):
                (archive_path / archive_day).mkdir(parents=True)
            (archive_path / "notes").mkdir()
            (archive_path / "keep.txt").write_text("not a dated archive", encoding="utf-8")

            with patch.object(dhan_screenshots, "ARCHIVE_DIR", archive_path):
                dhan_screenshots._prune_archive(today)

            remaining = {path.name for path in archive_path.iterdir()}

        self.assertEqual(
            remaining,
            {"2026-12-14", "2026-12-15", "notes", "keep.txt"},
        )


if __name__ == "__main__":
    unittest.main()
