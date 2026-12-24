import asyncio
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from backend import main
from backend.services.mongo_user_data import MongoDBNotConfigured


class DhanChartScanApiTests(unittest.TestCase):
    def test_public_latest_route_returns_the_mongo_report(self):
        snapshot = {
            "status": "complete",
            "scan_date": "2026-12-24",
            "results": [{"symbol": "RELIANCE"}],
        }
        with patch.object(
            main,
            "get_latest_chart_scan_from_mongo",
            return_value=snapshot,
        ):
            result = asyncio.run(main.public_latest_dhan_chart_scan())

        self.assertEqual(result, snapshot)

    def test_latest_route_reports_unconfigured_mongodb_as_service_unavailable(self):
        with patch.object(
            main,
            "get_latest_chart_scan_from_mongo",
            side_effect=MongoDBNotConfigured("MONGODB_URI is not configured."),
        ):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(main.public_latest_dhan_chart_scan())

        self.assertEqual(raised.exception.status_code, 503)
        self.assertEqual(
            raised.exception.detail,
            "MONGODB_URI is not configured.",
        )


if __name__ == "__main__":
    unittest.main()
