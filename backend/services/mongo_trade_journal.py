import threading
import uuid

from pymongo import ReturnDocument

from backend.services.mongo_user_data import _mongo_database
from backend.services.trade_journal import _now, _validate_trade, _with_metrics


_index_lock = threading.Lock()
_index_ready = False


def _journal_collection():
    global _index_ready
    collection = _mongo_database()["user_journal_trades"]
    with _index_lock:
        if not _index_ready:
            collection.create_index(
                [("user_id", 1), ("id", 1)],
                unique=True,
                name="user_journal_trade_id_unique",
            )
            _index_ready = True
    return collection


def list_user_journal_trades(user_id: str) -> list[dict]:
    documents = list(
        _journal_collection().find({"user_id": user_id}, {"_id": 0})
    )
    documents.sort(
        key=lambda document: (
            document["trade"].get("entry_date", ""),
            document["created_at"],
        ),
        reverse=True,
    )
    return [
        _with_metrics(
            document["id"],
            document["trade"],
            document["created_at"],
            document["updated_at"],
        )
        for document in documents
    ]


def create_user_journal_trade(user_id: str, trade: dict) -> dict:
    _validate_trade(trade)
    trade_id = str(uuid.uuid4())
    timestamp = _now()
    _journal_collection().insert_one({
        "user_id": user_id,
        "id": trade_id,
        "trade": trade,
        "created_at": timestamp,
        "updated_at": timestamp,
    })
    return _with_metrics(trade_id, trade, timestamp, timestamp)


def update_user_journal_trade(
    user_id: str,
    trade_id: str,
    trade: dict,
) -> dict | None:
    _validate_trade(trade)
    timestamp = _now()
    document = _journal_collection().find_one_and_update(
        {"user_id": user_id, "id": trade_id},
        {"$set": {"trade": trade, "updated_at": timestamp}},
        return_document=ReturnDocument.AFTER,
    )
    if document is None:
        return None
    return _with_metrics(
        trade_id,
        document["trade"],
        document["created_at"],
        document["updated_at"],
    )


def delete_user_journal_trade(user_id: str, trade_id: str) -> bool:
    result = _journal_collection().delete_one({"user_id": user_id, "id": trade_id})
    return result.deleted_count > 0