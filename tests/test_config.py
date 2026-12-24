import os
import unittest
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
        self.assertEqual(config.reference_price_field, "referencePrice")
        self.assertEqual(config.rare_collectible_terms, ())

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
