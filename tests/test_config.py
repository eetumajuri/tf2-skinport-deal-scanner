import os
import unittest
from decimal import Decimal
from unittest.mock import patch

from config import Config, ConfigError


WEBHOOK = "https://discord.com/api/webhooks/test/token"


class ConfigTests(unittest.TestCase):
    @patch("config.load_dotenv")
    def test_defaults_to_tf2_and_cost_per_key_threshold(self, _load_dotenv):
        with patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": WEBHOOK}, clear=True):
            config = Config.from_environment()

        self.assertEqual(config.app_id, 440)
        self.assertEqual(config.maximum_price_per_key, Decimal("1.55"))
        self.assertIsNone(config.minimum_sale_price)
        self.assertIsNone(config.maximum_sale_price)
        self.assertEqual(config.rare_collectible_terms, ())

    @patch("config.load_dotenv")
    def test_reads_and_validates_cost_per_key_limit(self, _load_dotenv):
        with patch.dict(
            os.environ,
            {
                "DISCORD_WEBHOOK_URL": WEBHOOK,
                "MAX_PRICE_PER_KEY": "1.40",
            },
            clear=True,
        ):
            config = Config.from_environment()
        self.assertEqual(config.maximum_price_per_key, Decimal("1.40"))

        with patch.dict(
            os.environ,
            {
                "DISCORD_WEBHOOK_URL": WEBHOOK,
                "MAX_PRICE_PER_KEY": "0",
            },
            clear=True,
        ):
            with self.assertRaises(ConfigError):
                Config.from_environment()

        with patch.dict(
            os.environ,
            {
                "DISCORD_WEBHOOK_URL": WEBHOOK,
                "MAX_PRICE_PER_KEY": "invalid",
            },
            clear=True,
        ):
            with self.assertRaises(ConfigError):
                Config.from_environment()

    @patch("config.load_dotenv")
    def test_rejects_missing_webhook_and_unknown_categories(self, _load_dotenv):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ConfigError):
                Config.from_environment()

    @patch("config.load_dotenv")
    def test_reads_pipe_separated_rare_collectible_terms(self, _load_dotenv):
        with patch.dict(
            os.environ,
            {
                "DISCORD_WEBHOOK_URL": WEBHOOK,
                "RARE_COLLECTIBLE_TERMS": "Golden Frying Pan|Australium",
            },
            clear=True,
        ):
            config = Config.from_environment()
        self.assertEqual(
            config.rare_collectible_terms,
            ("Golden Frying Pan", "Australium"),
        )

    @patch("config.load_dotenv")
    def test_reads_backpack_tf_api_key(self, _load_dotenv):
        with patch.dict(
            os.environ,
            {
                "DISCORD_WEBHOOK_URL": WEBHOOK,
                "BACKPACK_TF_API_KEY": "backpack-key",
            },
            clear=True,
        ):
            config = Config.from_environment()
        self.assertEqual(config.backpack_tf_api_key, "backpack-key")

    @patch("config.load_dotenv")
    def test_upgrades_old_default_categories_to_include_warpaints(self, _load_dotenv):
        with patch.dict(
            os.environ,
            {
                "DISCORD_WEBHOOK_URL": WEBHOOK,
                "MONITORED_CATEGORIES": (
                    "unusual_hats,australium_weapons,strange_weapons,"
                    "professional_killstreak_weapons,"
                    "strange_professional_killstreak_weapons,rare_collectibles"
                ),
            },
            clear=True,
        ):
            config = Config.from_environment()
        self.assertIn("warpaints", config.monitored_categories)
        self.assertIn("strange_warpaints", config.monitored_categories)
        self.assertIn("unusual_warpaints", config.monitored_categories)
        self.assertIn("strange_unusual_warpaints", config.monitored_categories)

    @patch("config.load_dotenv")
    def test_reads_price_bounds_and_rejects_reversed_range(self, _load_dotenv):
        with patch.dict(
            os.environ,
            {
                "DISCORD_WEBHOOK_URL": WEBHOOK,
                "MIN_SALE_PRICE": "5.50",
                "MAX_SALE_PRICE": "50",
            },
            clear=True,
        ):
            config = Config.from_environment()
        self.assertEqual(config.minimum_sale_price, Decimal("5.50"))
        self.assertEqual(config.maximum_sale_price, Decimal("50"))

        with patch.dict(
            os.environ,
            {
                "DISCORD_WEBHOOK_URL": WEBHOOK,
                "MIN_SALE_PRICE": "50",
                "MAX_SALE_PRICE": "5",
            },
            clear=True,
        ):
            with self.assertRaises(ConfigError):
                Config.from_environment()

        with patch.dict(
            os.environ,
            {
                "DISCORD_WEBHOOK_URL": WEBHOOK,
                "MONITORED_CATEGORIES": "made_up_category",
            },
            clear=True,
        ):
            with self.assertRaises(ConfigError):
                Config.from_environment()


if __name__ == "__main__":
    unittest.main()
