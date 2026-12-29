import os
import unittest
from decimal import Decimal
from unittest.mock import patch

from config import Config, ConfigError


WEBHOOK = "https://discord.com/api/webhooks/test/token"


class ConfigTests(unittest.TestCase):
    @patch("config.load_dotenv")
    def test_defaults_to_tf2_and_inclusive_seventeen_percent(self, _load_dotenv):
        with patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": WEBHOOK}, clear=True):
            config = Config.from_environment()

        self.assertEqual(config.app_id, 440)
        self.assertEqual(str(config.minimum_discount), "17")
        self.assertEqual(str(config.minimum_net_profit_usd), "0")
        self.assertIsNone(config.minimum_sale_price)
        self.assertIsNone(config.maximum_sale_price)
        self.assertEqual(config.reference_price_field, "referencePrice")
        self.assertEqual(config.rare_collectible_terms, ())
        self.assertIsNone(config.mannco_store_api_token)

    @patch("config.load_dotenv")
    def test_reads_mannco_store_api_token(self, _load_dotenv):
        with patch.dict(
            os.environ,
            {
                "DISCORD_WEBHOOK_URL": WEBHOOK,
                "MANNCO_STORE_API_TOKEN": "api-token",
            },
            clear=True,
        ):
            config = Config.from_environment()
        self.assertEqual(config.mannco_store_api_token, "api-token")

    @patch("config.load_dotenv")
    def test_reads_and_validates_minimum_net_profit(self, _load_dotenv):
        with patch.dict(
            os.environ,
            {
                "DISCORD_WEBHOOK_URL": WEBHOOK,
                "MIN_NET_PROFIT_USD": "2.50",
            },
            clear=True,
        ):
            config = Config.from_environment()
        self.assertEqual(config.minimum_net_profit_usd, Decimal("2.50"))

        with patch.dict(
            os.environ,
            {
                "DISCORD_WEBHOOK_URL": WEBHOOK,
                "MIN_NET_PROFIT_USD": "-0.01",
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
