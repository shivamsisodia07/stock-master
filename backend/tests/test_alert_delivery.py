import asyncio
import json
import os
import unittest
from unittest.mock import patch

from backend.main import AlertDeliveryRequest, deliver_alert


class TelegramResponse:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return json.dumps({
            "ok": True,
            "result": {
                "chat": {
                    "id": -1001234567890,
                    "title": "Market Alerts",
                },
            },
        }).encode("utf-8")


class AlertDeliveryTests(unittest.TestCase):
    @patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "unit-test-token"})
    @patch("backend.main.urllib.request.urlopen", return_value=TelegramResponse())
    def test_delivery_returns_verified_chat_name(self, _urlopen):
        result = asyncio.run(deliver_alert(AlertDeliveryRequest(
            telegram_enabled=True,
            telegram_chat_id="-1001234567890",
            message="Test",
        )))

        self.assertEqual(result["chat_id"], "-1001234567890")
        self.assertEqual(result["chat_name"], "Market Alerts")
