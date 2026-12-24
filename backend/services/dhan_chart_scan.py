from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from backend.data.universe import STOCKS
from backend.services.dhan_chart_scan_store import get_latest_dhan_chart_scan

logger = logging.getLogger(__name__)
NSE_TIMEZONE = ZoneInfo("Asia/Kolkata")
PROJECT_DIRECTORY = Path(__file__).resolve().parents[2]
SCRAPER_DIRECTORY = PROJECT_DIRECTORY / "stocks-scrapping"
SCREENSHOT_SCRIPT = SCRAPER_DIRECTORY / "dhan_screenshots.py"
ZONE_SCANNER_SCRIPT = SCRAPER_DIRECTORY / "scan_demand_zones.py"
PROFILE_DIRECTORY = SCRAPER_DIRECTORY / "browser_profile"
STOCKS_FILE = SCRAPER_DIRECTORY / "stocks.txt"
SECURITY_IDS_PATH = SCRAPER_DIRECTORY / "security_ids.json"
SNAPSHOT_PATH = PROJECT_DIRECTORY / "backend" / "data" / "dhan_chart_zones_latest.json"
REPORT_DIRECTORY = Path(
    os.environ.get(
        "DHAN_SCAN_REPORT_DIR",
        str(PROJECT_DIRECTORY.parent / "stock_data"),
    )
)
REPORT_PATH = REPORT_DIRECTORY / "dhan_chart_scan_report.json"
NEAR_ZONE_PERCENT = 10.0
INTERRUPTED_SCAN_ERROR = (
    "A previous chart scan was interrupted. Run the chart scan again from a terminal."
)


def _empty_scan() -> dict[str, Any]:
    return {
        "status": "idle",
        "scan_date": None,
        "started_at": None,
        "completed_at": None,
        "scanned": 0,
        "failed": 0,
        "results": [],
        "error": None,
    }


def _is_current_market_session(scan_date: str | None, now: datetime) -> bool:
    if not scan_date:
        return True
    scanned_day = datetime.fromisoformat(scan_date).date()
    local_now = now.astimezone(NSE_TIMEZONE)
    if local_now.weekday() < 5:
        return scanned_day == local_now.date()
    last_friday = local_now.date() - timedelta(days=local_now.weekday() - 4)
    return last_friday <= scanned_day <= local_now.date()


def get_latest_chart_scan(now: datetime | None = None) -> dict[str, Any]:
    source_path = REPORT_PATH if REPORT_PATH.is_file() else SNAPSHOT_PATH
    if not source_path.is_file():
        return _empty_scan()
    try:
        snapshot = json.loads(source_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.exception("Unable to read the latest Dhan chart scan snapshot.")
        raise
    if not isinstance(snapshot, dict):
        raise ValueError("The saved Dhan chart scan snapshot has an invalid format.")
    if not _is_current_market_session(
        snapshot.get("scan_date"),
        now or datetime.now(NSE_TIMEZONE),
    ):
        empty = _empty_scan()
        save_chart_scan_outputs(empty)
        return empty
    if snapshot.get("status") == "running":
        snapshot = {
            **snapshot,
            "status": "failed",
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "failed": 1,
            "error": INTERRUPTED_SCAN_ERROR,
        }
        save_chart_scan_outputs(snapshot)
    return _add_dhan_chart_links(snapshot)


def get_latest_chart_scan_from_mongo(now: datetime | None = None) -> dict[str, Any]:
    snapshot = get_latest_dhan_chart_scan()
    if snapshot is None or not _is_current_market_session(
        snapshot.get("scan_date"),
        now or datetime.now(NSE_TIMEZONE),
    ):
        return _empty_scan()
    return _add_dhan_chart_links(snapshot)


def _add_dhan_chart_links(snapshot: dict[str, Any]) -> dict[str, Any]:
    results = snapshot.get("results")
    if not isinstance(results, list) or not results:
        return snapshot

    try:
        security_ids = json.loads(SECURITY_IDS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        logger.warning("Dhan security ID cache is missing; chart links are unavailable.")
        security_ids = {}
    except (OSError, json.JSONDecodeError):
        logger.exception("Unable to read the Dhan security ID cache.")
        security_ids = {}
    if not isinstance(security_ids, dict):
        logger.error("The Dhan security ID cache has an invalid format.")
        security_ids = {}

    linked_results = []
    for row in results:
        if not isinstance(row, dict):
            linked_results.append(row)
            continue
        symbol = str(row.get("symbol", "")).upper()
        security_id = str(security_ids.get(symbol, "")).strip()
        if security_id.isdigit():
            row = {
                **row,
                "dhan_chart_url": (
                    f"https://charts.dhan.co/?ispopup=true&symbol=NSEE{security_id}:{symbol}"
                ),
            }
        linked_results.append(row)
    return {**snapshot, "results": linked_results}


def _write_json_atomically(path: Path, snapshot: dict[str, Any], indent: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(".tmp")
    temporary_path.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=indent),
        encoding="utf-8",
    )
    temporary_path.replace(path)


def _save_snapshot(snapshot: dict[str, Any]) -> None:
    _write_json_atomically(SNAPSHOT_PATH, snapshot)


def save_chart_scan_outputs(snapshot: dict[str, Any]) -> None:
    _write_json_atomically(SNAPSHOT_PATH, snapshot)
    _write_json_atomically(REPORT_PATH, snapshot, indent=2)


def load_chart_scan_symbols() -> list[str]:
    if not STOCKS_FILE.is_file():
        raise RuntimeError(f"The stock list is missing: {STOCKS_FILE}")
    symbols = []
    for line in STOCKS_FILE.read_text(encoding="utf-8").splitlines():
        entry = line.split("#", 1)[0].strip()
        if not entry:
            continue
        symbol = entry.split(":", 1)[0].strip().upper()
        if symbol and symbol not in symbols:
            symbols.append(symbol)
    if not symbols:
        raise RuntimeError(f"The stock list is empty: {STOCKS_FILE}")
    return symbols


def _run_command(
    command: list[str],
    env: dict[str, str],
    description: str,
    stream_output: bool = False,
    allow_nonzero: bool = False,
) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            command,
            cwd=SCRAPER_DIRECTORY,
            env=env,
            capture_output=not stream_output,
            text=True,
            timeout=3600,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"{description} could not run: {error}") from error
    if result.returncode and not allow_nonzero:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(
            f"{description} failed: {detail[-4000:] or f'exit code {result.returncode}'}"
        )
    return result


def _capture_and_scan(
    requested_symbols: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    names = {symbol.upper(): name for symbol, name in STOCKS}
    if requested_symbols is None:
        symbols = load_chart_scan_symbols()
    else:
        symbols = list(dict.fromkeys(symbol.upper() for symbol in requested_symbols))
        if not symbols:
            raise ValueError("No stocks were selected for the chart scan.")
    if not SCREENSHOT_SCRIPT.is_file() or not ZONE_SCANNER_SCRIPT.is_file():
        raise RuntimeError("The Dhan screenshot or zone-scanner script is missing.")

    with tempfile.TemporaryDirectory(prefix="swingtrader-dhan-scan-") as image_directory:
        env = os.environ.copy()
        env.update({
            "SWINGTRADER_SYMBOLS": ",".join(symbols),
            "SWINGTRADER_SCREENSHOTS_DIR": image_directory,
            "SWINGTRADER_BROWSER_PROFILE": str(PROFILE_DIRECTORY),
            "SWINGTRADER_KEEP_HISTORY": "0",
        })
        _run_command(
            [sys.executable, str(SCREENSHOT_SCRIPT)],
            env,
            "Dhan screenshot capture",
        )
        scan = _run_command(
            [
                sys.executable,
                str(ZONE_SCANNER_SCRIPT),
                "--dir",
                image_directory,
                "--near-percent",
                str(NEAR_ZONE_PERCENT),
                "--json",
            ],
            env,
            "Demand/supply image scan",
            allow_nonzero=True,
        )
        try:
            output = json.loads(scan.stdout)
        except json.JSONDecodeError as error:
            raise RuntimeError("The zone scanner returned invalid JSON.") from error
        errors = output.get("errors", [])
        results = output.get("results", [])
        if (
            output.get("scanned") != len(symbols)
            or not isinstance(results, list)
            or not isinstance(errors, list)
            or len(results) + len(errors) != len(symbols)
        ):
            raise RuntimeError(
                f"Expected results for all {len(symbols)} listed stocks; "
                f"captured {output.get('scanned', 0)} "
                f"image(s), analyzed {len(results)} and failed {len(errors)}."
            )
        for result in results:
            symbol = str(result.get("symbol", "")).upper()
            result["name"] = names.get(symbol, symbol)
        return results, errors


def _run_scan(
    scan_date: str,
    started_at: str,
    symbols: list[str] | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    requested_symbols = symbols if symbols is not None else load_chart_scan_symbols()
    try:
        results, errors = _capture_and_scan(requested_symbols)
        error_symbols = [
            Path(str(item.get("image", ""))).stem.upper()
            for item in errors
        ]
        failed_symbols = (
            list(dict.fromkeys(error_symbols))
            if all(symbol and symbol in requested_symbols for symbol in error_symbols)
            else list(requested_symbols)
        )
        error = None
        if errors:
            details = "; ".join(
                f"{item.get('image', 'image')}: {item.get('error', 'scan failed')}"
                for item in errors[:10]
            )
            if len(errors) > 10:
                details += f"; and {len(errors) - 10} more"
        snapshot = {
            "status": "partial" if errors and results else "failed" if errors else "complete",
            "scan_date": scan_date,
            "started_at": started_at,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "scanned": len(results),
            "failed": len(errors),
            "results": results,
            "errors": errors,
            "failed_symbols": failed_symbols,
            "error": details if errors else error,
        }
    except Exception as error:
        logger.exception("Listed-stock Dhan chart scan failed.")
        snapshot = {
            "status": "failed",
            "scan_date": scan_date,
            "started_at": started_at,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "scanned": 0,
            "failed": 1,
            "results": [],
            "errors": [],
            "failed_symbols": list(requested_symbols),
            "error": str(error),
        }
    if persist:
        _save_snapshot(snapshot)
    return snapshot


def run_manual_chart_scan(now: datetime | None = None) -> int:
    local_now = (now or datetime.now(NSE_TIMEZONE)).astimezone(NSE_TIMEZONE)
    print("Starting the listed-stock chart scan. Keep this terminal open until it finishes.")
    snapshot = _run_scan(
        local_now.date().isoformat(),
        datetime.now(timezone.utc).isoformat(),
    )
    if snapshot["status"] != "complete":
        if snapshot["status"] == "partial":
            print(
                f"Chart scan finished with partial results: {snapshot['scanned']} "
                f"stocks saved, {snapshot['failed']} image(s) failed analysis."
            )
            print(snapshot["error"], file=sys.stderr)
            return 0
        print(f"Chart scan failed: {snapshot['error']}", file=sys.stderr)
        return 1
    print(f"Chart scan complete: {snapshot['scanned']} listed stocks saved.")
    return 0


def run_scheduled_chart_scan(
    now: datetime | None = None,
    symbols: list[str] | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    local_now = (now or datetime.now(NSE_TIMEZONE)).astimezone(NSE_TIMEZONE)
    snapshot = _run_scan(
        local_now.date().isoformat(),
        datetime.now(timezone.utc).isoformat(),
        symbols=symbols,
        persist=persist,
    )
    if persist:
        save_chart_scan_outputs(snapshot)
    return snapshot


def run_login_setup(symbols: list[str] | None = None) -> None:
    env = os.environ.copy()
    env["SWINGTRADER_SYMBOLS"] = ",".join(
        symbols if symbols is not None else load_chart_scan_symbols()
    )
    env["SWINGTRADER_BROWSER_PROFILE"] = str(PROFILE_DIRECTORY)
    try:
        result = subprocess.run(
            [sys.executable, str(SCREENSHOT_SCRIPT), "--login"],
            cwd=SCRAPER_DIRECTORY,
            env=env,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"Dhan login setup could not run: {error}") from error
    if result.returncode:
        raise RuntimeError(f"Dhan login setup failed with exit code {result.returncode}.")


if __name__ == "__main__":
    raise SystemExit(run_manual_chart_scan())
