import unittest
from decimal import Decimal
from unittest.mock import AsyncMock, patch

from config import Config
from scanner.feed import SkinportFeed
from scanner.processor import ScannerStats


class FeedTests(unittest.IsolatedAsyncioTestCase):
    async def test_connect_subscribes_to_tf2_after_each_connection(self):
        config = Config(
            app_id=440,
            currency="EUR",
            locale="en",
            minimum_discount=Decimal("17"),
            minimum_net_profit_usd=Decimal("0"),
            minimum_sale_price=None,
            maximum_sale_price=None,
            monitored_categories=("strange_weapons",),
            rare_collectible_terms=(),
            discord_webhook_url="https://discord.com/api/webhooks/test/token",
            database_path=":memory:",
            reference_price_field="referencePrice",
            mannco_store_api_token=None,
        )
        with patch("scanner.feed.socketio.AsyncClient") as client_factory:
            client = client_factory.return_value
            client.emit = AsyncMock()
            stats = ScannerStats()
            feed = SkinportFeed(config, AsyncMock(), stats)

            await feed._handle_connect()
            await feed._handle_connect()

            self.assertEqual(client.emit.await_count, 2)
            self.assertEqual(
                client.emit.await_args_list[0].args,
                (
                    "saleFeedJoin",
                    {"currency": "EUR", "locale": "en", "appid": 440},
                ),
            )
            self.assertTrue(stats.connected)


if __name__ == "__main__":
    unittest.main()
