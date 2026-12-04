import copy
import unittest
from unittest.mock import patch

from backend.services.mongo_trade_journal import (
    create_user_journal_trade,
    delete_user_journal_trade,
    list_user_journal_trades,
    update_user_journal_trade,
)


class FakeCollection:
    def __init__(self):
        self.documents = {}

    def create_index(self, *_args, **_kwargs):
        return "user_journal_trade_id_unique"

    def find(self, query, _projection):
        return [
            copy.deepcopy(document)
            for document in self.documents.values()
            if document["user_id"] == query["user_id"]
        ]

    def insert_one(self, document):
        self.documents[document["id"]] = copy.deepcopy(document)

    def find_one_and_update(self, query, update, **_kwargs):
        document = self.documents.get(query["id"])
        if document is None or document["user_id"] != query["user_id"]:
            return None
        document.update(copy.deepcopy(update["$set"]))
        return copy.deepcopy(document)

    def delete_one(self, query):
        document = self.documents.get(query["id"])
        if document is None or document["user_id"] != query["user_id"]:
            return type("DeleteResult", (), {"deleted_count": 0})()
        del self.documents[query["id"]]
        return type("DeleteResult", (), {"deleted_count": 1})()


def trade_data(**overrides):
    return {
        "symbol": "RELIANCE",
        "setup": "MIT",
        "side": "LONG",
        "entry_date": "2026-11-18",
        "exit_date": "2026-11-20",
        "entry_price": 100,
        "exit_price": 110,
        "quantity": 10,
        "stop_price": 95,
        "target_price": 115,
        "fees": 5,
        "zone_score": 8,
        "trigger": "",
        "exit_reason": "",
        "followed_rules": True,
        "emotions": "",
        "lessons": "",
        "screenshot_url": "",
        "notes": "",
        **overrides,
    }


class MongoTradeJournalTests(unittest.TestCase):
    def setUp(self):
        self.collection = FakeCollection()
        patcher = patch(
            "backend.services.mongo_trade_journal._journal_collection",
            return_value=self.collection,
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_journal_records_are_scoped_to_user_and_support_crud(self):
        saved = create_user_journal_trade("user-one", trade_data())
        create_user_journal_trade("user-two", trade_data(symbol="TCS"))

        self.assertEqual([trade["symbol"] for trade in list_user_journal_trades("user-one")], ["RELIANCE"])
        self.assertEqual([trade["symbol"] for trade in list_user_journal_trades("user-two")], ["TCS"])
        self.assertIsNone(
            update_user_journal_trade("user-two", saved["id"], trade_data(notes="Not owned"))
        )
        self.assertFalse(delete_user_journal_trade("user-two", saved["id"]))

        updated = update_user_journal_trade("user-one", saved["id"], trade_data(notes="Reviewed"))
        self.assertEqual(updated["notes"], "Reviewed")
        self.assertTrue(delete_user_journal_trade("user-one", saved["id"]))
        self.assertEqual(list_user_journal_trades("user-one"), [])

    def test_invalid_journal_trade_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Stop price"):
            create_user_journal_trade(
                "user-one",
                trade_data(stop_price=101),
            )
        self.assertEqual(list_user_journal_trades("user-one"), [])


if __name__ == "__main__":
    unittest.main()