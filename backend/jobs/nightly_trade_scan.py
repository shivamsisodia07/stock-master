from __future__ import annotations

import asyncio
import logging
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo
from uuid import uuid4

from dotenv import load_dotenv

from backend.services.tradesetup import SETUPS, scan_nifty100
from backend.services.trade_scan_store import get_latest_trade_scan, save_trade_scan

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
logger = logging.getLogger(__name__)
NIGHTLY_SCAN_TIMEZONE = ZoneInfo("Asia/Kolkata")


def seconds_until_next_midnight(now: datetime | None = None) -> float:
    current_time = now or datetime.now(NIGHTLY_SCAN_TIMEZONE)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=NIGHTLY_SCAN_TIMEZONE)
    local_now = current_time.astimezone(NIGHTLY_SCAN_TIMEZONE)
    next_day = local_now.date() + timedelta(days=1)
    next_midnight = datetime.combine(next_day, time.min, tzinfo=NIGHTLY_SCAN_TIMEZONE)
    return max(0.0, (next_midnight - local_now).total_seconds())


def run_nightly_scan() -> list[dict[str, Any]]:
    run_id = str(uuid4())
    started_at = datetime.now(timezone.utc).isoformat()
    previous = get_latest_trade_scan()
    previous_setups = {
        setup.get("mode"): setup
        for setup in previous.get("setups", [])
    }

    results = []
    for mode in SETUPS:
        error_message = None
        try:
            result = scan_nifty100(mode)
        except Exception as error:
            logger.exception("Nightly %s scan failed.", mode)
            error_message = str(error)
            previous_setup = previous_setups.get(mode, {})
            if previous_setup.get("has_snapshot"):
                result = dict(previous_setup)
            else:
                result = {
                    "mode": mode,
                    "setup": SETUPS[mode],
                    "scanned": 0,
                    "matched": 0,
                    "failed": [],
                    "rows": [],
                    "has_snapshot": False,
                    "started_at": None,
                }
        else:
            previous_setup = previous_setups.get(mode, {})
            previous_rows = {
                str(row.get("symbol", "")).upper(): row
                for row in previous_setup.get("rows", [])
            }
            rows_by_symbol = {
                str(row.get("symbol", "")).upper(): row
                for row in result.get("rows", [])
            }
            if previous_setup.get("has_snapshot"):
                for failure in result.get("failed", []):
                    symbol = str(failure.get("symbol", "")).upper()
                    if symbol in previous_rows and symbol not in rows_by_symbol:
                        rows_by_symbol[symbol] = dict(previous_rows[symbol])
                result["rows"] = sorted(
                    rows_by_symbol.values(),
                    key=lambda row: (
                        row.get("status") != "SIGNAL",
                        row.get("risk_pct") if row.get("risk_pct") is not None else float("inf"),
                    ),
                )
                result["matched"] = len(result["rows"])

            previous_signals = {
                row.get("symbol")
                for row in previous_setup.get("rows", [])
                if str(row.get("status", "")).upper() == "SIGNAL"
            }
            for row in result.get("rows", []):
                row["new"] = bool(
                    previous_setup.get("has_snapshot")
                    and str(row.get("status", "")).upper() == "SIGNAL"
                    and row.get("symbol") not in previous_signals
                )
            result.update({
                "has_snapshot": True,
                "started_at": started_at,
                "last_success_at": started_at,
            })

        result.update({
            "mode": mode,
            "error": error_message,
            "last_attempt_at": started_at,
        })
        results.append(result)

    save_trade_scan(run_id, started_at, results)
    return results


async def _run_scheduled_scan() -> None:
    try:
        results = await asyncio.to_thread(run_nightly_scan)
    except Exception:
        logger.exception("Scheduled Nifty 100 trade scan could not be saved.")
        return
    failed = sum(bool(result.get("error")) + len(result.get("failed", [])) for result in results)
    logger.info(
        "Scheduled scan completed: %d setup types, %d matches, %d failures.",
        len(results),
        sum(result.get("matched", 0) for result in results),
        failed,
    )


async def nightly_trade_scan_loop() -> None:
    try:
        latest = await asyncio.to_thread(get_latest_trade_scan)
        latest_started_at = latest.get("started_at")
        latest_date = (
            datetime.fromisoformat(latest_started_at)
            .astimezone(NIGHTLY_SCAN_TIMEZONE)
            .date()
            if latest_started_at
            else None
        )
        if latest_date != datetime.now(NIGHTLY_SCAN_TIMEZONE).date():
            await _run_scheduled_scan()
    except Exception:
        logger.exception("Unable to check whether today's scheduled scan has run.")
        await _run_scheduled_scan()

    while True:
        await asyncio.sleep(seconds_until_next_midnight())
        await _run_scheduled_scan()


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    results = run_nightly_scan()
    scanned = sum(result.get("scanned", 0) for result in results)
    matched = sum(result.get("matched", 0) for result in results)
    failed = sum(len(result.get("failed", [])) + bool(result.get("error")) for result in results)
    logger.info(
        "Nightly scan completed: %d setup types, %d stocks scanned, %d matches, %d failures.",
        len(results),
        scanned,
        matched,
        failed,
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
