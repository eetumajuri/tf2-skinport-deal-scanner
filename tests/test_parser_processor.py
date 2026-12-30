import asyncio
import json
import unittest
from decimal import Decimal
from pathlib import Path

from config import Config
from scanner.parser import ListingParseError, parse_listing
from scanner.processor import ListingProcessor, ScannerStats


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "tf2_strange_australium_listed.json"


def scanner_config(
    minimum_sale_price=None,
    maximum_sale_price=None,
) -> Config:
    return Config(
        app_id=440,
        currency="EUR",
        locale="en",
        maximum_price_per_key=Decimal("1.55"),
        minimum_sale_price=minimum_sale_price,
        maximum_sale_price=maximum_sale_price,
        monitored_categories=("australium_weapons", "strange_weapons"),
        rare_collectible_terms=(),
        discord_webhook_url="https://discord.com/api/webhooks/test/token",
        database_path=":memory:",
    )


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.capture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        self.sale = self.capture["sales"][0]

    def test_parses_observed_feed_payload_and_builds_listing_link(self):
        parsed = parse_listing(self.sale)
        self.assertEqual(parsed.listing_id, "440:62526829")
        self.assertEqual(parsed.name, "Strange Australium Black Box")
        self.assertEqual(
            parsed.listing_url,
            "https://skinport.com/item/strange-australium-black-box",
        )

    def test_ignores_other_appids_and_rejects_missing_stable_ids(self):
        self.assertIsNone(parse_listing({**self.sale, "appid": 730}))
        with self.assertRaises(ListingParseError):
            parse_listing({key: value for key, value in self.sale.items() if key != "productId"})
        with self.assertRaises(ListingParseError):
            parse_listing({**self.sale, "appid": 440.5})


class ProcessorTests(unittest.IsolatedAsyncioTestCase):
    async def test_matching_listing_is_queued_independent_of_reference_price(self):
        notifications = asyncio.Queue()
        stats = ScannerStats()
        processor = ListingProcessor(scanner_config(), notifications, stats)
        capture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

        await processor.handle_feed_message(capture)

        self.assertEqual(stats.matching_items, 1)
        self.assertEqual(notifications.qsize(), 1)
        candidate = notifications.get_nowait()
        self.assertNotIn("reference_price", candidate)
        self.assertNotIn("discount_percent", candidate)

    async def test_matching_listing_is_queued_for_market_valuation(self):
        notifications = asyncio.Queue()
        stats = ScannerStats()
        processor = ListingProcessor(scanner_config(), notifications, stats)
        listing = {
            "appid": 440,
            "productId": 777,
            "marketHashName": "Strange Australium Black Box",
            "category": "Primary weapon",
            "quality": "Strange",
            "salePrice": 8300,
            "referencePrice": 10000,
            "currency": "EUR",
            "url": "strange-australium-black-box",
        }

        await processor.handle_feed_message(
            {"eventType": "listed", "sales": [listing]}
        )
        await processor.handle_feed_message(
            {"eventType": "listed", "sales": [listing]}
        )

        self.assertEqual(stats.deals_found, 0)
        self.assertEqual(notifications.qsize(), 2)
        self.assertEqual(stats.duplicates, 0)

    async def test_sold_events_do_not_enqueue_candidates(self):
        notifications = asyncio.Queue()
        stats = ScannerStats()
        processor = ListingProcessor(scanner_config(), notifications, stats)
        listing = {
            "appid": 440,
            "productId": 778,
            "marketHashName": "Strange Australium Black Box",
            "category": "Primary weapon",
            "quality": "Strange",
            "salePrice": 8301,
            "referencePrice": 10000,
        }

        await processor.handle_feed_message(
            {"eventType": "listed", "sales": [listing]}
        )
        await processor.handle_feed_message(
            {"eventType": "sold", "sales": [listing]}
        )

        self.assertEqual(notifications.qsize(), 1)
        self.assertEqual(stats.sold_sales, 1)

    async def test_missing_reference_price_does_not_prevent_market_candidate(self):
        notifications = asyncio.Queue()
        stats = ScannerStats()
        processor = ListingProcessor(scanner_config(), notifications, stats)
        listing = {
            "appid": 440,
            "productId": 779,
            "marketHashName": "Strange Australium Black Box",
            "category": "Primary weapon",
            "quality": "Strange",
            "salePrice": 100,
            "suggestedPrice": 10000,
        }

        await processor.handle_feed_message(
            {"eventType": "listed", "sales": [listing]}
        )

        self.assertEqual(notifications.qsize(), 1)
        self.assertEqual(stats.deals_found, 0)

    async def test_sale_price_bounds_are_in_currency_units_and_inclusive(self):
        notifications = asyncio.Queue()
        stats = ScannerStats()
        config = scanner_config(
            minimum_sale_price=Decimal("80"),
            maximum_sale_price=Decimal("83"),
        )
        processor = ListingProcessor(config, notifications, stats)
        listing = {
            "appid": 440,
            "productId": 780,
            "marketHashName": "Strange Australium Black Box",
            "category": "Primary weapon",
            "quality": "Strange",
            "salePrice": 8300,
            "referencePrice": 10000,
        }

        await processor.handle_feed_message(
            {"eventType": "listed", "sales": [listing]}
        )
        await processor.handle_feed_message(
            {
                "eventType": "listed",
                "sales": [
                    {**listing, "productId": 781, "salePrice": 8000},
                    {
                        **listing,
                        "productId": 782,
                        "salePrice": 8400,
                        "referencePrice": 20000,
                    },
                ],
            }
        )

        self.assertEqual(stats.deals_found, 0)
        self.assertEqual(notifications.qsize(), 2)
