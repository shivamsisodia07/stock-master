import copy
import unittest
from unittest.mock import patch

from backend.services.dhan_chart_scan_store import (
    get_latest_dhan_chart_scan,
    save_dhan_chart_scan,
)


class MemoryCollection:
    def __init__(self):
        self.document = None

    def replace_one(self, query, replacement, upsert=False):
        self.document = copy.deepcopy(replacement)
        self.query = query
        self.upsert = upsert

    def find_one(self, query, projection=None):
        self.query = query
        self.projection = projection
        if self.document is None or self.document.get("_id") != query.get("_id"):
            return None
        return {
            key: copy.deepcopy(value)
            for key, value in self.document.items()
            if not projection or projection.get(key, 1)
        }


class DhanChartScanStoreTests(unittest.TestCase):
    def setUp(self):
        self.collection = MemoryCollection()
        self.database = {"dhan_chart_scans": self.collection}
        self.database_patch = patch(
            "backend.services.dhan_chart_scan_store._mongo_database",
            return_value=self.database,
        )
        self.database_patch.start()
        self.addCleanup(self.database_patch.stop)

    def test_saving_a_new_scan_replaces_the_latest_report(self):
        previous = {"status": "complete", "results": [{"symbol": "OLD"}]}
        current = {"status": "complete", "results": [{"symbol": "NEW"}]}

        save_dhan_chart_scan(previous)
        save_dhan_chart_scan(current)

        self.assertEqual(self.collection.query, {"_id": "latest"})
        self.assertTrue(self.collection.upsert)
        self.assertEqual(self.collection.document["_id"], "latest")
        self.assertEqual(self.collection.document["results"], [{"symbol": "NEW"}])

    def test_latest_scan_is_read_from_mongodb_without_returning_mongo_id(self):
        snapshot = {"status": "complete", "results": [{"symbol": "RELIANCE"}]}
        save_dhan_chart_scan(snapshot)

        latest = get_latest_dhan_chart_scan()

        self.assertEqual(self.collection.query, {"_id": "latest"})
        self.assertEqual(self.collection.projection, {"_id": 0})
        self.assertEqual(latest, snapshot)

    def test_latest_scan_returns_none_when_mongodb_has_no_saved_report(self):
        self.assertIsNone(get_latest_dhan_chart_scan())


if __name__ == "__main__":
    unittest.main()
