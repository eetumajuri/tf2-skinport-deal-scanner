import json
from pathlib import Path
import unittest
from decimal import Decimal

from scanner.classifier import (
    AUSTRALIUM_WEAPONS,
    PROFESSIONAL_KILLSTREAK_WEAPONS,
    RARE_COLLECTIBLES,
    STRANGE_WEAPONS,
    UNUSUAL_HATS,
    classify_listing,
)
from scanner.discount import discount_percentage, meets_discount_threshold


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

    def test_unimplemented_categories_do_not_match_by_guess(self):
        listing = {
            "appid": 440,
            "marketHashName": "Unusual Team Captain",
            "quality": "Unusual",
            "category": "Hat",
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


class DiscountTests(unittest.TestCase):
    def test_calculates_positive_discount_from_cent_values(self):
        self.assertEqual(discount_percentage(820, 1000), Decimal("18"))

    def test_threshold_is_inclusive(self):
        self.assertTrue(meets_discount_threshold(820, 1000, 18))
        self.assertFalse(meets_discount_threshold(821, 1000, 18))

    def test_missing_zero_or_invalid_reference_is_not_a_discount(self):
        for price in (None, 0, "invalid", float("nan")):
            with self.subTest(price=price):
                self.assertIsNone(discount_percentage(100, price))
                self.assertFalse(meets_discount_threshold(100, price))


if __name__ == "__main__":
    unittest.main()
