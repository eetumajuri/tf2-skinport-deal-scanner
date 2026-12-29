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
                "sale_price": "8300",
                "reference_price": "10000",
                "discount_percent": "17",
                "currency": "EUR",
                "listing_url": "https://skinport.com/item/strange-australium-black-box",
                "detected_at": "2026-12-24T15:00:00+00:00",
                "profitability": {
                    "purchase_price_usd": "100",
                    "key_price_usd": "5",
                    "price_in_keys": "20",
                    "buy_order_keys": "10",
                    "buy_order_net_usd": "47.5",
                    "buy_order_profit_usd": "-52.5",
                    "sell_order_keys": "12",
                    "sell_order_net_usd": "57",
                    "sell_order_profit_usd": "-43",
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
            self.assertIn("€83.00", [field["value"] for field in embed["fields"]])
            self.assertIn(
                "20.00 keys",
                next(
                    field["value"]
                    for field in embed["fields"]
                    if field["name"] == "Skinport cost / key (Mannco.store)"
                ),
            )
        finally:
            await server.close()


if __name__ == "__main__":
    unittest.main()
