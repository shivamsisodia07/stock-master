import copy
import os
import unittest
from unittest.mock import patch

from backend.services import mongo_user_data
from backend.services.mongo_user_data import get_user_workspace, save_user_workspace


class FakeCollection:
    def __init__(self):
        self.documents = {}

    def find_one(self, query):
        document = self.documents.get(query["_id"])
        return copy.deepcopy(document)

    def update_one(self, query, update):
        document = self.documents.get(query["_id"])
        if not document:
            return
        data = document.setdefault("data", {})
        legacy_value = data.get("sample_trades")
        current_value = data.get("trade_tracker")
        if "$rename" in update and legacy_value is not None and current_value is None:
            data["trade_tracker"] = data.pop("sample_trades")
        if "$unset" in update and legacy_value is not None and current_value is not None:
            data.pop("sample_trades", None)

    def find_one_and_update(self, query, update, **_kwargs):
        user_id = query["_id"]
        incoming = update["$set"]
        existing = self.documents.get(user_id)
        if existing is None or existing["updated_at"] < incoming["updated_at"]:
            self.documents[user_id] = {"_id": user_id, **copy.deepcopy(incoming)}
        return copy.deepcopy(self.documents[user_id])


class MongoUserDataTests(unittest.TestCase):
    def setUp(self):
        self.collection = FakeCollection()
        self.collection_patcher = patch(
            "backend.services.mongo_user_data._workspace_collection",
            return_value=self.collection,
        )
        self.collection_patcher.start()
        self.addCleanup(self.collection_patcher.stop)

    def test_database_client_uses_a_longer_server_selection_timeout(self):
        with (
            patch.dict(
                os.environ,
                {
                    "MONGODB_URI": "mongodb://example.test:27017",
                    "MONGODB_DATABASE": "test_database",
                },
            ),
            patch.object(mongo_user_data, "_client", None),
            patch.object(mongo_user_data, "MongoClient") as mongo_client,
        ):
            database = mongo_user_data._mongo_database()

        mongo_client.assert_called_once_with(
            "mongodb://example.test:27017",
            serverSelectionTimeoutMS=30_000,
        )
        self.assertIs(database, mongo_client.return_value["test_database"])

    def test_workspace_is_saved_and_scoped_to_each_user(self):
        user_data = {
            "watchlist": ["RELIANCE"],
            "alert_rules": [{"id": "RELIANCE:monthly:demand"}],
            "alert_history": [{"symbol": "RELIANCE"}],
            "alert_delivery": [{"telegram_enabled": True}],
            "trade_tracker": [{"id": "plan-1", "symbol": "RELIANCE"}],
        }
        saved = save_user_workspace(
            "user-one",
            user_data,
            100,
        )

        self.assertEqual(saved["data"]["watchlist"], ["RELIANCE"])
        self.assertEqual(saved["data"]["alert_rules"], user_data["alert_rules"])
        self.assertEqual(saved["data"]["trade_tracker"], user_data["trade_tracker"])
        self.assertEqual(get_user_workspace("user-two")["data"]["watchlist"], [])
        self.assertEqual(get_user_workspace("user-two")["data"]["alert_rules"], [])
        self.assertEqual(get_user_workspace("user-two")["data"]["trade_tracker"], [])
        self.assertEqual(get_user_workspace("user-one")["updated_at"], 100)

    def test_legacy_trade_tracker_field_is_renamed_in_mongo(self):
        self.collection.documents["user-one"] = {
            "_id": "user-one",
            "data": {"sample_trades": [{"id": "plan-1", "symbol": "RELIANCE"}]},
            "updated_at": 42,
        }

        result = get_user_workspace("user-one")

        self.assertEqual(result["data"]["trade_tracker"], [{"id": "plan-1", "symbol": "RELIANCE"}])
        self.assertNotIn("sample_trades", self.collection.documents["user-one"]["data"])

    def test_legacy_trade_tracker_field_is_removed_when_new_field_exists(self):
        self.collection.documents["user-one"] = {
            "_id": "user-one",
            "data": {
                "sample_trades": [{"id": "old-plan"}],
                "trade_tracker": [{"id": "new-plan"}],
            },
            "updated_at": 42,
        }

        result = get_user_workspace("user-one")

        self.assertEqual(result["data"]["trade_tracker"], [{"id": "new-plan"}])
        self.assertNotIn("sample_trades", self.collection.documents["user-one"]["data"])

    def test_saving_workspace_migrates_legacy_trade_tracker_field(self):
        self.collection.documents["user-one"] = {
            "_id": "user-one",
            "data": {"sample_trades": [{"id": "plan-1", "symbol": "RELIANCE"}]},
            "updated_at": 42,
        }

        result = save_user_workspace(
            "user-one",
            {"trade_tracker": [{"id": "plan-2", "symbol": "TCS"}]},
            43,
        )

        self.assertEqual(result["data"]["trade_tracker"], [{"id": "plan-2", "symbol": "TCS"}])
        self.assertNotIn("sample_trades", self.collection.documents["user-one"]["data"])

    def test_stale_writes_do_not_replace_newer_workspace_data(self):
        current_data = {"watchlist": ["TCS"], "alert_rules": [], "alert_history": [], "alert_delivery": []}
        stale_data = {"watchlist": ["INFY"], "alert_rules": [], "alert_history": [], "alert_delivery": []}
        save_user_workspace("user-one", current_data, 200)

        result = save_user_workspace("user-one", stale_data, 150)

        self.assertEqual(result["updated_at"], 200)
        self.assertEqual(result["data"]["watchlist"], ["TCS"])


if __name__ == "__main__":
    unittest.main()
