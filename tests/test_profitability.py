import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
import unittest
from unittest.mock import patch

from scanner.profitability import MarketDataError, ProfitabilityCalculator


class ProfitabilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_calculates_key_cost_and_both_cashout_scenarios(self):
        async def items(_request):
            return web.json_response(
                {
                    "items": [
                        {"name": "Strange Australium Black Box", "sku": "item;sku"},
                        {
                            "name": "Mann Co. Supply Crate Key",
                            "sku": "5021;6",
                        },
                    ]
                }
            )

        async def item_price(request):
            if request.match_info["sku"] == "5021;6":
                return web.json_response(
                    {
                        "name": "Mann Co. Supply Crate Key",
                        "buy": {"keys": 0, "metal": 67.33},
                        "sell": {"keys": 0, "metal": 68.11},
                        "time": 1700000000,
                        "source": "bptf",
                    }
                )
            return web.json_response(
                {
                    "name": "Strange Australium Black Box",
                    "buy": {"keys": 10, "metal": 34.055},
                    "sell": {"keys": 12, "metal": 0},
                    "time": 1700000000,
                    "source": "bptf",
                }
            )

        async def mannco_price(request):
            self.assertEqual(
                request.headers["Authorization"], "Bearer test-token"
            )
            self.assertTrue(
                request.path.endswith("/item/pricing/mann-co-supply-crate-key")
            )
            return web.json_response(
                {"item": {"lowest_sale_price": 500}}
            )

        app = web.Application()
        app.router.add_get("/api/items", items)
        app.router.add_get("/api/item/{sku:.*}", item_price)
        app.router.add_get("/item/pricing/{item:.*}", mannco_price)
        server = TestServer(app)
        await server.start_server()
        try:
            with (
                patch(
                    "scanner.profitability.PRICEDB_BASE_URL",
                    str(server.make_url("")),
                ),
                patch(
                    "scanner.profitability.MANNCO_BASE_URL",
                    str(server.make_url("")),
                ),
                patch(
                    "scanner.profitability.FX_BASE_URL",
                    str(server.make_url("/v6/latest")),
                ),
            ):
                async with aiohttp.ClientSession() as session:
                    calculator = ProfitabilityCalculator(session, "test-token")
                    quote = await calculator.market_quote(
                        {
                            "item_name": "Strange Australium Black Box",
                            "sale_price": "10000",
                            "currency": "USD",
                        }
                    )
                    estimate = await calculator.estimate(
                        {
                            "item_name": "Strange Australium Black Box",
                            "sale_price": "10000",
                            "currency": "USD",
                        }
                    )

            self.assertEqual(estimate["key_price_usd"], "5")
            self.assertEqual(estimate["price_in_keys"], "20")
            self.assertEqual(estimate["buy_order_keys"], "10.5")
            self.assertEqual(estimate["buy_order_net_usd"], "49.875")
            self.assertEqual(estimate["buy_order_profit_usd"], "-50.125")
            self.assertEqual(estimate["sell_order_keys"], "12")
            self.assertEqual(estimate["sell_order_net_usd"], "57.00")
            self.assertEqual(estimate["sell_order_profit_usd"], "-43.00")
            self.assertEqual(estimate["backpack_key_buy_metal"], "67.33")
            self.assertEqual(estimate["backpack_key_sell_metal"], "68.11")
            self.assertEqual(estimate["backpack_key_average_metal"], "67.72")
            self.assertEqual(estimate["backpack_buyout_metal"], "707.355")
            self.assertEqual(estimate["backpack_sell_order_metal"], "817.32")
            self.assertEqual(estimate["average_order_keys"], "11.25")
            self.assertEqual(estimate["average_order_net_usd"], "53.4375")
            self.assertEqual(estimate["average_order_profit_usd"], "-46.5625")
            self.assertEqual(quote["key_buy_ref"], "67.33")
            self.assertEqual(quote["key_sell_ref"], "68.11")
            self.assertAlmostEqual(
                float(quote["buy_order_keys"]),
                10 + 34.055 / 67.33,
            )
            self.assertEqual(quote["buy_order_ref"], "707.355")
            self.assertAlmostEqual(
                float(quote["buy_order_price_per_key"]),
                100 / (10 + 34.055 / 67.33),
            )
            self.assertEqual(quote["sell_order_keys"], "12")
            self.assertEqual(quote["sell_order_ref"], "817.32")
            self.assertEqual(quote["sell_order_price_per_key"], "8.333333333333333333333333333")
        finally:
            await server.close()

    async def test_requires_mannco_token_for_cashout_estimate(self):
        async with aiohttp.ClientSession() as session:
            calculator = ProfitabilityCalculator(session, None)
            with self.assertRaisesRegex(MarketDataError, "MANNCO_STORE_API_TOKEN"):
                await calculator.estimate(
                    {
                        "item_name": "Strange Australium Black Box",
                        "sale_price": "10000",
                        "currency": "USD",
                    }
                )


if __name__ == "__main__":
    unittest.main()
