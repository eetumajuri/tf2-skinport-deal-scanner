import asyncio
from decimal import Decimal
import unittest
from unittest.mock import AsyncMock

from database.storage import DealStore
from main import _notification_worker
from scanner.processor import ScannerStats


class FakeMarketQuotes:
    async def market_quote(self, deal):
        price_per_key = {
            "qualifying item": "1.55",
            "expensive item": "1.56",
        }[deal["item_name"]]
        return {
            "buy_order_price_per_key": price_per_key,
            "buy_order_keys": "10",
            "buy_order_ref": "673.3",
            "sell_order_price_per_key": "1.40",
            "sell_order_keys": "11",
            "sell_order_ref": "749.1",
            "key_buy_ref": "67.33",
            "key_sell_ref": "68.11",
        }


class NotificationWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_threshold_is_inclusive_and_only_qualifying_listing_alerts(self):
        queue = asyncio.Queue()
        store = DealStore(":memory:")
        notifier = AsyncMock()
        stats = ScannerStats()
        stop_event = asyncio.Event()
        retry_tasks = set()
        worker = asyncio.create_task(
            _notification_worker(
                queue,
                store,
                notifier,
                FakeMarketQuotes(),
                Decimal("1.55"),
                stats,
                stop_event,
                retry_tasks,
            )
        )
        candidate = {
            "listing_id": "440:1",
            "item_name": "qualifying item",
            "categories": ("warpaints",),
            "sale_price": "1000",
            "currency": "EUR",
            "listing_url": None,
            "detected_at": "2026-12-30T00:00:00+00:00",
        }
        queue.put_nowait(candidate)
        queue.put_nowait({**candidate, "listing_id": "440:2", "item_name": "expensive item"})
        queue.put_nowait(candidate)

        try:
            await asyncio.wait_for(queue.join(), timeout=1)
        finally:
            worker.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await worker

        self.assertEqual(notifier.send.await_count, 1)
        self.assertEqual(stats.deals_found, 1)
        self.assertEqual(stats.duplicates, 1)
        self.assertEqual(stats.notifications_sent, 1)
        self.assertEqual(store.pending(), [])
        store.close()


if __name__ == "__main__":
    unittest.main()
