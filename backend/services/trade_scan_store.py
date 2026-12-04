from __future__ import annotations

from typing import Any

from backend.services.mongo_user_data import _mongo_database
from backend.services.tradesetup import SETUPS


def _trade_scan_collection():
    return _mongo_database()["daily_trade_scans"]


def save_trade_scan(
    run_id: str,
    started_at: str,
    setups: list[dict[str, Any]],
) -> None:
    document = {
        "_id": "latest",
        "run_id": run_id,
        "started_at": started_at,
        "setups": setups,
        "scanned": sum(setup.get("scanned", 0) for setup in setups),
        "matched": sum(setup.get("matched", 0) for setup in setups),
        "failed": sum(
            len(setup.get("failed", [])) + bool(setup.get("error"))
            for setup in setups
        ),
    }
    _trade_scan_collection().replace_one({"_id": "latest"}, document, upsert=True)


def get_latest_trade_scan() -> dict[str, Any]:
    document = _trade_scan_collection().find_one({"_id": "latest"})
    if document is None:
        return {
            "run_id": None,
            "started_at": None,
            "scanned": 0,
            "matched": 0,
            "failed": 0,
            "setups": [],
        }

    setups_by_mode = {
        setup.get("mode"): setup
        for setup in document.get("setups", [])
        if setup.get("mode") in SETUPS
    }
    setups = []
    for mode, setup_config in SETUPS.items():
        setup = dict(setups_by_mode.get(mode, {}))
        setup.setdefault("mode", mode)
        setup.setdefault("setup", setup_config)
        setup.setdefault("scanned", 0)
        setup.setdefault("matched", 0)
        setup.setdefault("failed", [])
        setup.setdefault("rows", [])
        setup.setdefault("has_snapshot", False)
        setup.setdefault("started_at", None)
        setup.setdefault("error", None)
        setups.append(setup)

    return {
        "run_id": document.get("run_id"),
        "started_at": document.get("started_at"),
        "scanned": document.get("scanned", 0),
        "matched": document.get("matched", 0),
        "failed": document.get("failed", 0),
        "setups": setups,
    }
