from __future__ import annotations

from typing import Any

from backend.services.mongo_user_data import _mongo_database


def _dhan_chart_scan_collection():
    return _mongo_database()["dhan_chart_scans"]


def get_latest_dhan_chart_scan() -> dict[str, Any] | None:
    return _dhan_chart_scan_collection().find_one(
        {"_id": "latest"},
        {"_id": 0},
    )


def save_dhan_chart_scan(snapshot: dict[str, Any]) -> None:
    document = {"_id": "latest", **snapshot}
    _dhan_chart_scan_collection().replace_one(
        {"_id": "latest"},
        document,
        upsert=True,
    )
