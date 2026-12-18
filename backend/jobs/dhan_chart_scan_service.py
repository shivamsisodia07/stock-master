from __future__ import annotations

import argparse
import logging
import sys
import time
from collections.abc import Callable
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from backend.services.dhan_chart_scan import (
    NSE_TIMEZONE,
    REPORT_PATH,
    load_chart_scan_symbols,
    run_login_setup,
    run_scheduled_chart_scan,
    save_chart_scan_outputs,
)

logger = logging.getLogger(__name__)
LOG_DIRECTORY = Path(__file__).resolve().parents[3] / "logs"
LOG_PATH = LOG_DIRECTORY / "dhan_chart_scan_service.log"
SCAN_INTERVAL_SECONDS = 12 * 60 * 60
RETRY_DELAY_SECONDS = 60
MAX_ATTEMPTS = 3


def configure_logging() -> None:
    LOG_DIRECTORY.mkdir(parents=True, exist_ok=True)
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s"
    )

    log_path = str(LOG_PATH.resolve())
    if not any(
        getattr(handler, "baseFilename", None) == log_path
        for handler in root_logger.handlers
    ):
        file_handler = RotatingFileHandler(
            LOG_PATH,
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root_logger.addHandler(file_handler)

    if not any(type(handler) is logging.StreamHandler for handler in root_logger.handlers):
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        root_logger.addHandler(console_handler)


def run_scan_with_retries(
    scan: Callable[..., dict[str, Any]] = run_scheduled_chart_scan,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    symbols = load_chart_scan_symbols()
    symbol_order = {symbol: index for index, symbol in enumerate(symbols)}
    remaining = list(symbols)
    results_by_symbol: dict[str, dict[str, Any]] = {}
    errors_by_symbol: dict[str, dict[str, str]] = {}
    latest_snapshot: dict[str, Any] | None = None
    latest_error: str | None = None
    started_at = datetime.now(timezone.utc).isoformat()
    scan_date = datetime.now(NSE_TIMEZONE).date().isoformat()

    for attempt in range(1, MAX_ATTEMPTS + 1):
        attempted_symbols = list(remaining)
        logger.info(
            "Starting Dhan chart scan attempt %d/%d for %d stock(s): %s",
            attempt,
            MAX_ATTEMPTS,
            len(attempted_symbols),
            ", ".join(attempted_symbols),
        )
        try:
            snapshot = scan(symbols=attempted_symbols, persist=False)
        except Exception as error:
            logger.exception(
                "Dhan chart scan attempt %d/%d raised an error.",
                attempt,
                MAX_ATTEMPTS,
            )
            latest_error = str(error)
        else:
            latest_snapshot = snapshot
            started_at = snapshot.get("started_at") or started_at
            latest_error = snapshot.get("error")
            for result in snapshot.get("results", []):
                symbol = str(result.get("symbol", "")).upper()
                if symbol in symbol_order:
                    results_by_symbol[symbol] = result
                    errors_by_symbol.pop(symbol, None)

            error_rows = snapshot.get("errors", [])
            for item in error_rows:
                symbol = str(item.get("image", "")).rsplit(".", 1)[0].upper()
                if symbol in attempted_symbols:
                    errors_by_symbol[symbol] = item

            reported_failed = snapshot.get("failed_symbols")
            if snapshot.get("status") == "complete":
                remaining = []
            elif isinstance(reported_failed, list) and reported_failed:
                failed_set = {str(symbol).upper() for symbol in reported_failed}
                remaining = [
                    symbol for symbol in attempted_symbols if symbol in failed_set
                ] or attempted_symbols
            else:
                remaining = attempted_symbols

            if not remaining:
                logger.info(
                    "Dhan chart scan completed: %d stocks saved.",
                    len(results_by_symbol),
                )
                break
            logger.error(
                "Dhan chart scan attempt %d/%d failed for %d stock(s): %s. Details: %s",
                attempt,
                MAX_ATTEMPTS,
                len(remaining),
                ", ".join(remaining),
                latest_error or "no additional error details",
            )

        if attempt < MAX_ATTEMPTS:
            logger.info("Retrying the Dhan chart scan in %d seconds.", RETRY_DELAY_SECONDS)
            sleep(RETRY_DELAY_SECONDS)

    if remaining:
        logger.critical(
            "Dhan chart scan still has %d failed stock(s) after %d attempts; stopping service.",
            len(remaining),
            MAX_ATTEMPTS,
        )

    ordered_results = sorted(
        results_by_symbol.values(),
        key=lambda result: symbol_order[str(result.get("symbol", "")).upper()],
    )
    final_errors = [errors_by_symbol[symbol] for symbol in remaining if symbol in errors_by_symbol]
    snapshot = {
        **(latest_snapshot or {}),
        "status": "complete" if not remaining else "partial" if ordered_results else "failed",
        "scan_date": (latest_snapshot or {}).get("scan_date") or scan_date,
        "started_at": started_at,
        "completed_at": (latest_snapshot or {}).get("completed_at")
        or datetime.now(timezone.utc).isoformat(),
        "scanned": len(ordered_results),
        "failed": len(remaining),
        "results": ordered_results,
        "errors": final_errors,
        "failed_symbols": remaining,
        "error": (
            "; ".join(
                f"{item.get('image', 'image')}: {item.get('error', 'scan failed')}"
                for item in final_errors
            )
            or latest_error
            if remaining
            else None
        ),
    }
    try:
        save_chart_scan_outputs(snapshot)
    except Exception:
        logger.exception("Unable to save the completed Dhan chart scan report.")
        return False
    logger.info(
        "Saved chart scan data to backend/data and report to %s.",
        REPORT_PATH,
    )
    return not remaining


def run_forever(
    scan: Callable[..., dict[str, Any]] = run_scheduled_chart_scan,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> int:
    next_scan_at = monotonic()
    logger.info(
        "Dhan chart scan service started; interval=%d seconds, report=%s, log=%s",
        SCAN_INTERVAL_SECONDS,
        REPORT_PATH,
        LOG_PATH,
    )
    while True:
        if not run_scan_with_retries(scan=scan, sleep=sleep):
            return 1

        next_scan_at += SCAN_INTERVAL_SECONDS
        delay = next_scan_at - monotonic()
        if delay <= 0:
            missed_intervals = int(-delay // SCAN_INTERVAL_SECONDS) + 1
            next_scan_at += missed_intervals * SCAN_INTERVAL_SECONDS
            delay = next_scan_at - monotonic()
        logger.info("Next Dhan chart scan is scheduled in %.0f seconds.", delay)
        sleep(delay)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Continuously scan Dhan charts for stocks listed in stocks.txt."
    )
    parser.add_argument(
        "--login",
        action="store_true",
        help="open Dhan login setup first, then begin scanning",
    )
    args = parser.parse_args(argv)

    configure_logging()
    if args.login:
        try:
            logger.info("Starting interactive Dhan login setup.")
            run_login_setup()
            logger.info("Dhan login setup completed.")
        except RuntimeError:
            logger.exception("Dhan login setup did not complete.")
            return 1
    return run_forever()


if __name__ == "__main__":
    sys.exit(main())
