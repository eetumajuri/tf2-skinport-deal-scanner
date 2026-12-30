import json
import unittest
from decimal import Decimal
from pathlib import Path

from scanner.classifier import (
    AUSTRALIUM_WEAPONS,
    PROFESSIONAL_KILLSTREAK_WEAPONS,
    RARE_COLLECTIBLES,
    STRANGE_WEAPONS,
    STRANGE_PROFESSIONAL_KILLSTREAK_WEAPONS,
    STRANGE_UNUSUAL_WARPAINTS,
    STRANGE_WARPAINTS,
    UNUSUAL_WARPAINTS,
    UNUSUAL_HATS,
    WARPAINTS,
    classify_listing,
)
from scanner.discount import (
    discount_percentage,
    meets_discount_threshold,
    price_from_cents,
)


class ClassifierTests(unittest.TestCase):
    def setUp(self):
        self.black_box = {
            "appid": 440,
            "marketHashName": "Strange Australium Black Box",
            "quality": "Strange",
            "category": "Primary weapon",
        }

    def test_detects_both_confirmed_matches_once(self):
        self.assertEqual(
            classify_listing(self.black_box),
            (AUSTRALIUM_WEAPONS, STRANGE_WEAPONS),
        )

    def test_classifies_sanitized_real_feed_capture(self):
        fixture_path = Path(__file__).parent / "fixtures" / "tf2_strange_australium_listed.json"
        capture = json.loads(fixture_path.read_text(encoding="utf-8"))
        self.assertEqual(capture["eventType"], "listed")
        self.assertEqual(len(capture["sales"]), 1)
        self.assertEqual(
            classify_listing(capture["sales"][0]),
            (AUSTRALIUM_WEAPONS, STRANGE_WEAPONS),
        )

    def test_ignores_non_tf2_and_non_weapon_listings(self):
        self.assertEqual(classify_listing({**self.black_box, "appid": 730}), ())
        self.assertEqual(
            classify_listing({**self.black_box, "category": "Hat"}),
            (),
        )

    def test_categories_need_their_metadata_or_explicit_terms(self):
        listing = {
            "appid": 440,
            "marketHashName": "Unusual Team Captain",
            "quality": "Unusual",
            "category": "Tool",
        }
        self.assertEqual(
            classify_listing(
                listing,
                (
                    UNUSUAL_HATS,
                    PROFESSIONAL_KILLSTREAK_WEAPONS,
                    RARE_COLLECTIBLES,
                ),
            ),
            (),
        )

    def test_unusual_and_professional_killstreak_heuristics(self):
        unusual_hat = {
            "appid": 440,
            "marketHashName": "Unusual Team Captain",
            "quality": None,
            "category": "Hat",
            "tags": [{"name": "Unusual", "filter_type": "quality"}],
        }
        pro_killstreak_weapon = {
            "appid": 440,
            "marketHashName": "Professional Killstreak Rocket Launcher",
            "category": "Primary weapon",
            "tags": [{"name": "Professional Killstreak"}],
        }
        self.assertEqual(
            classify_listing(unusual_hat),
            (UNUSUAL_HATS,),
        )
        self.assertEqual(
            classify_listing(pro_killstreak_weapon),
            (PROFESSIONAL_KILLSTREAK_WEAPONS,),
        )

    def test_strange_professional_killstreak_is_a_distinct_category(self):
        strange_pro_weapon = {
            "appid": 440,
            "marketHashName": "Strange Professional Killstreak Rocket Launcher",
            "quality": "Strange",
            "category": "Primary weapon",
            "tags": [{"name": "Professional Killstreak"}],
        }
        self.assertEqual(
            classify_listing(strange_pro_weapon),
            (
                STRANGE_WEAPONS,
                PROFESSIONAL_KILLSTREAK_WEAPONS,
                STRANGE_PROFESSIONAL_KILLSTREAK_WEAPONS,
            ),
        )
        self.assertEqual(
            classify_listing(
                {**strange_pro_weapon, "quality": "Unique"},
                (STRANGE_PROFESSIONAL_KILLSTREAK_WEAPONS,),
            ),
            (),
        )

    def test_rare_collectibles_require_explicit_terms(self):
        collectible = {
            "appid": 440,
            "marketHashName": "Golden Frying Pan",
            "category": "Melee weapon",
        }
        self.assertEqual(classify_listing(collectible), ())
        self.assertEqual(
            classify_listing(
                collectible,
                (RARE_COLLECTIBLES,),
                ("Golden Frying Pan",),
            ),
            (RARE_COLLECTIBLES,),
        )

    def test_classifies_warpaints_and_each_strange_unusual_combination(self):
        cases = (
            (
                {"marketHashName": "War Paint", "category": "Tool"},
                (WARPAINTS,),
            ),
            (
                {
                    "marketHashName": "Strange War Paint",
                    "quality": "Strange",
                    "category": "Tool",
                },
                (WARPAINTS, STRANGE_WARPAINTS),
            ),
            (
                {
                    "marketHashName": "Unusual War Paint",
                    "quality": "Unusual",
                    "category": "Tool",
                },
                (WARPAINTS, UNUSUAL_WARPAINTS),
            ),
            (
                {
                    "marketHashName": "Strange Unusual War Paint",
                    "quality": "Strange",
                    "category": "Tool",
                    "tags": [{"name": "Unusual", "filter_type": "effect"}],
                },
                (
                    WARPAINTS,
                    STRANGE_WARPAINTS,
                    UNUSUAL_WARPAINTS,
                    STRANGE_UNUSUAL_WARPAINTS,
                ),
            ),
        )
        for item, expected in cases:
            with self.subTest(name=item["marketHashName"]):
                matches = classify_listing({"appid": 440, **item})
                self.assertEqual(matches, expected)


class DiscountTests(unittest.TestCase):
    def test_calculates_positive_discount_from_cent_values(self):
        self.assertEqual(discount_percentage(820, 1000), Decimal("18"))

    def test_threshold_is_inclusive(self):
        self.assertTrue(meets_discount_threshold(820, 1000, 18))
        self.assertFalse(meets_discount_threshold(821, 1000, 18))

    def test_converts_cent_prices_for_absolute_price_filters(self):
        self.assertEqual(price_from_cents(8300), Decimal("83"))
        self.assertIsNone(price_from_cents("invalid"))

    def test_missing_zero_or_invalid_reference_is_not_a_discount(self):
        for price in (None, 0, "invalid", float("nan")):
            with self.subTest(price=price):
                self.assertIsNone(discount_percentage(100, price))
                self.assertFalse(meets_discount_threshold(100, price))


if __name__ == "__main__":
    unittest.main()
