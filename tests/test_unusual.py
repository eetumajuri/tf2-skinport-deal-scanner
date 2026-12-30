import unittest

from scanner.profitability import MarketDataError, ProfitabilityCalculator


class FakeCalculator(ProfitabilityCalculator):
    def __init__(self):
        super().__init__(None, backpack_tf_token="token")
        self._items_by_name = {
            "burning flames team captain": "378;5;u13",
            "flames team captain": "378;5;u999",
            "nuts n' bolts team captain": "378;5;u31",
        }
        self.searched = []

    async def _snapshot(self, item_name):
        self.searched.append(item_name)
        if "Key" in item_name:
            return [{"intent": "buy", "currencies": {"metal": 60}}]
        # Whole-key orders omit "metal".
        return [
            {"intent": "buy", "currencies": {"keys": 15}},
            {"intent": "buy", "currencies": {"metal": 30}},
            {"intent": "sell", "currencies": {"keys": 20}},
        ]


def deal(*texts):
    return {
        "item_name": "Unusual Team Captain",
        "quality": "Unusual",
        "sale_price": "1500",
        "listing_texts": texts,
    }


class UnusualPricingTests(unittest.IsolatedAsyncioTestCase):
    async def test_searches_exact_effect(self):
        calculator = FakeCalculator()
        quote = await calculator.market_quote(deal("Effect: Burning Flames"))
        self.assertEqual(calculator.searched[-1], "Burning Flames Team Captain")
        self.assertEqual(quote["buy_order_keys"], "15")
        self.assertEqual(quote["buy_order_price_per_key"], "1")

    async def test_unknown_effect_is_skipped(self):
        calculator = FakeCalculator()
        with self.assertRaises(MarketDataError):
            await calculator.market_quote(deal("Level 10 Hat"))
        self.assertEqual(calculator.searched, [])
