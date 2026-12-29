import tempfile
import unittest
from pathlib import Path

from database.storage import DealStore


class DealStoreTests(unittest.TestCase):
    def test_pending_deal_survives_reopen_and_reserves_only_once(self):
        with tempfile.TemporaryDirectory() as directory:
            db_path = str(Path(directory) / "deals.sqlite3")
            store = DealStore(db_path)
            deal = {
                "listing_id": "440:123",
                "item_name": "Strange Australium Black Box",
                "categories": ("strange_weapons", "australium_weapons"),
                "sale_price": "8300",
                "reference_price": "10000",
                "discount_percent": "17",
                "currency": "EUR",
                "listing_url": "https://skinport.com/item/strange-australium-black-box",
                "detected_at": "2026-12-24T15:00:00+00:00",
            }
            self.assertTrue(store.reserve(**deal))
            store.close()

            reopened = DealStore(db_path)
            self.assertFalse(reopened.reserve(**deal))
            pending = reopened.pending()
            self.assertEqual(len(pending), 1)
            self.assertEqual(pending[0]["categories"], list(deal["categories"]))
            reopened.save_profitability(
                deal["listing_id"],
                {"buy_order_profit_usd": "-5.00"},
            )
            self.assertEqual(
                reopened.pending()[0]["profitability"],
                {"buy_order_profit_usd": "-5.00"},
            )
            reopened.close()


if __name__ == "__main__":
    unittest.main()
