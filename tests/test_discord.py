import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
import unittest

from notifications.discord import DiscordNotifier


class DiscordNotifierTests(unittest.IsolatedAsyncioTestCase):
    async def test_retries_rate_limit_and_posts_embed(self):
        requests = []

        async def webhook(request):
            requests.append(await request.json())
            if len(requests) == 1:
                return web.Response(
                    status=429,
                    text='{"retry_after": 0}',
                    headers={"Retry-After": "0"},
                    content_type="application/json",
                )
            return web.Response(status=204)

        app = web.Application()
        app.router.add_post("/api/webhooks/{webhook_id}/{token}", webhook)
        server = TestServer(app)
        await server.start_server()
        try:
            deal = {
                "item_name": "Strange Australium Black Box",
                "categories": ["australium_weapons", "strange_weapons"],
                "sale_price": "1575",
                "currency": "EUR",
                "listing_url": "https://skinport.com/item/strange-australium-black-box",
                "detected_at": "2026-12-24T15:00:00+00:00",
                "profitability": {
                    "key_buy_ref": "67.33",
                    "key_sell_ref": "68.11",
                    "market_source": "Backpack.tf Classifieds",
                    "buy_order_keys": "10.5",
                    "buy_order_ref": "706.965",
                    "buy_order_price_per_key": "1.5",
                    "sell_order_keys": "12",
                    "sell_order_ref": "817.32",
                    "sell_order_price_per_key": "1.3125",
                    "alert_limit_per_key": "1.55",
                },
            }
            async with aiohttp.ClientSession() as session:
                notifier = DiscordNotifier(
                    session,
                    str(server.make_url("/api/webhooks/test/token")),
                )
                await notifier.send(deal)

            self.assertEqual(len(requests), 2)
            embed = requests[-1]["embeds"][0]
            self.assertEqual(embed["title"], deal["item_name"])
            self.assertEqual(embed["url"], deal["listing_url"])
            self.assertIn("€15.75", [field["value"] for field in embed["fields"]])
            fields = {field["name"]: field["value"] for field in embed["fields"]}
            self.assertEqual(fields["Market data source"], "Backpack.tf Classifieds")
            self.assertIn("Buy 67.33 ref", fields["Backpack.tf key price"])
            self.assertIn(
                "10.50 keys (706.96 ref) · €1.50/key",
                fields["Item buy order (Backpack.tf)"],
            )
            self.assertIn(
                "€1.50/key (alert limit: €1.55/key)",
                fields["Skinport cost per key (buy-order valuation)"],
            )
            self.assertNotIn("Reference price", fields)
            self.assertEqual(
                fields["Skinport listing"],
                "[Open this exact item](https://skinport.com/item/strange-australium-black-box)",
            )
        finally:
            await server.close()


if __name__ == "__main__":
    unittest.main()
