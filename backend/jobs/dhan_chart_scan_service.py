from __future__ import annotations

import argparse
import json
import logging
import math
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, NoReturn

from dotenv import load_dotenv
from rich.console import Console

from backend.services.dhan_chart_scan import (
    NSE_TIMEZONE,
    REPORT_PATH,
    load_chart_scan_symbols,
    run_login_setup,
    run_scheduled_chart_scan,
    save_chart_scan_outputs,
)
from backend.services.dhan_chart_scan_store import save_dhan_chart_scan

logger = logging.getLogger(__name__)
console = Console(highlight=False)
LOG_DIRECTORY = Path(__file__).resolve().parents[3] / "logs"
LOG_PATH = LOG_DIRECTORY / "dhan_chart_scan_service.log"
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "dhan_chart_scan.json"
SCAN_INTERVAL_SECONDS = 12 * 60 * 60
RETRY_DELAY_SECONDS = 60
MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class ScanServiceConfig:
    scan_interval_minutes: float
    retry_attempts: int
    retry_delay_seconds: float
    log_level: str
    symbols: tuple[str, ...]

    @property
    def scan_interval_seconds(self) -> float:
        return self.scan_interval_minutes * 60


def load_scan_config(path: Path = CONFIG_PATH) -> ScanServiceConfig:
    try:
        raw_config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Unable to read Dhan scan config at {path}: {error}") from error
    if not isinstance(raw_config, dict):
        raise ValueError(f"Dhan scan config at {path} must contain a JSON object.")

    interval_minutes = raw_config.get("scan_interval_minutes")
    if (
        isinstance(interval_minutes, bool)
        or not isinstance(interval_minutes, (int, float))
        or not math.isfinite(interval_minutes)
        or interval_minutes <= 0
    ):
        raise ValueError("scan_interval_minutes must be a positive number.")

    retry_attempts = raw_config.get("retry_attempts")
    if isinstance(retry_attempts, bool) or not isinstance(retry_attempts, int) or retry_attempts < 1:
        raise ValueError("retry_attempts must be an integer of at least 1.")

    retry_delay_seconds = raw_config.get("retry_delay_seconds")
    if (
        isinstance(retry_delay_seconds, bool)
        or not isinstance(retry_delay_seconds, (int, float))
        or not math.isfinite(retry_delay_seconds)
        or retry_delay_seconds < 0
    ):
        raise ValueError("retry_delay_seconds must be a non-negative number.")

    raw_log_level = raw_config.get("log_level", "INFO")
    if not isinstance(raw_log_level, str) or raw_log_level.upper() not in {
        "DEBUG",
        "INFO",
        "WARNING",
        "ERROR",
        "CRITICAL",
    }:
        raise ValueError("log_level must be DEBUG, INFO, WARNING, ERROR, or CRITICAL.")

    raw_symbols = raw_config.get("symbols")
    if not isinstance(raw_symbols, list):
        raise ValueError("symbols must be a non-empty list of stock symbols.")
    symbols = []
    for symbol in raw_symbols:
        if not isinstance(symbol, str):
            raise ValueError("Every entry in symbols must be a stock symbol string.")
        normalized_symbol = symbol.strip().upper()
        if not normalized_symbol or "," in normalized_symbol or any(
            character.isspace() for character in normalized_symbol
        ):
            raise ValueError(f"Invalid stock symbol in config: {symbol!r}")
        if normalized_symbol not in symbols:
            symbols.append(normalized_symbol)
    if not symbols:
        raise ValueError("symbols must contain at least one stock symbol.")

    return ScanServiceConfig(
        scan_interval_minutes=float(interval_minutes),
        retry_attempts=retry_attempts,
        retry_delay_seconds=float(retry_delay_seconds),
        log_level=raw_log_level.upper(),
        symbols=tuple(symbols),
    )


def configure_logging(log_level: str = "INFO") -> None:
    level = getattr(logging, log_level.upper(), None)
    if not isinstance(level, int):
        raise ValueError(f"Unsupported log level: {log_level}")
    LOG_DIRECTORY.mkdir(parents=True, exist_ok=True)
    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s"
    )

    log_path = str(LOG_PATH.resolve())
    file_handler = next(
        (
            handler
            for handler in root_logger.handlers
            if getattr(handler, "baseFilename", None) == log_path
        ),
        None,
    )
    if file_handler is None:
        file_handler = RotatingFileHandler(
            LOG_PATH,
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        root_logger.addHandler(file_handler)
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)

    for handler in list(root_logger.handlers):
        if type(handler) is logging.StreamHandler:
            root_logger.removeHandler(handler)


def run_scan_with_retries(
    scan: Callable[..., dict[str, Any]] = run_scheduled_chart_scan,
    sleep: Callable[[float], None] = time.sleep,
    symbols: list[str] | tuple[str, ...] | None = None,
    retry_attempts: int = MAX_ATTEMPTS,
    retry_delay_seconds: float = RETRY_DELAY_SECONDS,
) -> bool:
    if retry_attempts < 1:
        raise ValueError("retry_attempts must be at least 1.")
    selected_symbols = list(
        dict.fromkeys(
            symbol.upper()
            for symbol in (
                symbols if symbols is not None else load_chart_scan_symbols()
            )
        )
    )
    if not selected_symbols:
        raise ValueError("At least one stock symbol is required for a Dhan chart scan.")
    symbol_order = {symbol: index for index, symbol in enumerate(selected_symbols)}
    remaining = list(selected_symbols)
    results_by_symbol: dict[str, dict[str, Any]] = {}
    errors_by_symbol: dict[str, dict[str, str]] = {}
    latest_snapshot: dict[str, Any] | None = None
    latest_error: str | None = None
    started_at = datetime.now(timezone.utc).isoformat()
    scan_date = datetime.now(NSE_TIMEZONE).date().isoformat()

    for attempt in range(1, retry_attempts + 1):
        attempted_symbols = list(remaining)
        logger.info(
            "Starting Dhan chart scan attempt %d/%d for %d stock(s): %s",
            attempt,
            retry_attempts,
            len(attempted_symbols),
            ", ".join(attempted_symbols),
        )
        try:
            snapshot = scan(symbols=attempted_symbols, persist=False)
        except Exception as error:
            logger.exception(
                "Dhan chart scan attempt %d/%d raised an error.",
                attempt,
                retry_attempts,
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
                retry_attempts,
                len(remaining),
                ", ".join(remaining),
                latest_error or "no additional error details",
            )

        if attempt < retry_attempts:
            logger.info("Retrying the Dhan chart scan in %.0f seconds.", retry_delay_seconds)
            sleep(retry_delay_seconds)

    if remaining:
        logger.critical(
            "Dhan chart scan still has %d failed stock(s) after %d attempts.",
            len(remaining),
            retry_attempts,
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
        logger.exception("Unable to save the completed Dhan chart scan JSON report.")
        return False
    try:
        save_dhan_chart_scan(snapshot)
    except Exception:
        logger.exception(
            "Chart scan report was saved locally, but its MongoDB write failed; "
            "the service will retry on a later scan cycle."
        )
        return False
    logger.info(
        "Saved chart scan data to backend/data, report to %s, and MongoDB.",
        REPORT_PATH,
    )
    return not remaining


def run_forever(
    scan: Callable[..., dict[str, Any]] = run_scheduled_chart_scan,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
    interval_seconds: float = SCAN_INTERVAL_SECONDS,
    retry_attempts: int = MAX_ATTEMPTS,
    retry_delay_seconds: float = RETRY_DELAY_SECONDS,
    symbols: list[str] | tuple[str, ...] | None = None,
) -> NoReturn:
    if interval_seconds <= 0:
        raise ValueError("interval_seconds must be positive.")
    next_scan_at = monotonic()
    logger.info(
        "Dhan chart scan service started; interval=%.2f hours, retry_attempts=%d, "
        "symbols=%s, report=%s, log=%s",
        interval_seconds / 3600,
        retry_attempts,
        ", ".join(symbols) if symbols is not None else "stocks.txt",
        REPORT_PATH,
        LOG_PATH,
    )
    while True:
        # console.print("[bold green]Scan started[/bold green]")
        logger.info("Starting Dhan chart scan cycle.")
        try:
            scan_succeeded = run_scan_with_retries(
                scan=scan,
                sleep=sleep,
                symbols=symbols,
                retry_attempts=retry_attempts,
                retry_delay_seconds=retry_delay_seconds,
            )
        except Exception:
            logger.exception(
                "Unexpected Dhan chart scan cycle failure; service will retry on its next interval."
            )
            scan_succeeded = False
        if not scan_succeeded:
            logger.error(
                "Dhan chart scan cycle failed; service remains running and will try again."
            )

        next_scan_at += interval_seconds
        delay = next_scan_at - monotonic()
        if delay <= 0:
            missed_intervals = int(-delay // interval_seconds) + 1
            next_scan_at += missed_intervals * interval_seconds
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

    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    configure_logging()
    try:
        config = load_scan_config()
    except (RuntimeError, ValueError):
        logger.exception("Unable to load Dhan chart scan configuration.")
        return 1
    configure_logging(config.log_level)
    logger.info("Dhan chart scan log file: %s", LOG_PATH.resolve())
    console.print(f"[dim]Dhan chart scan logs: {LOG_PATH.resolve()}[/dim]")
    if args.login:
        try:
            logger.info("Starting interactive Dhan login setup.")
            run_login_setup(list(config.symbols))
            logger.info("Dhan login setup completed.")
        except RuntimeError:
            logger.exception("Dhan login setup did not complete.")
            return 1
    return run_forever(
        interval_seconds=config.scan_interval_seconds,
        retry_attempts=config.retry_attempts,
        retry_delay_seconds=config.retry_delay_seconds,
        symbols=config.symbols,
    )


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("Fatal error in Dhan chart scan service; check logs for details.")
        sys.exit(1)
