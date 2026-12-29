"""Environment-backed configuration for the scanner."""

import os
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

from dotenv import load_dotenv

from scanner.classifier import DEFAULT_MONITORED_CATEGORIES

SUPPORTED_CURRENCIES = frozenset(
    {
        "AUD",
        "BRL",
        "CAD",
        "CHF",
        "CNY",
        "CZK",
        "DKK",
        "EUR",
        "GBP",
        "HRK",
        "NOK",
        "PLN",
        "RUB",
        "SEK",
        "TRY",
        "USD",
    }
)
SUPPORTED_LOCALES = frozenset(
    {"en", "de", "ru", "fr", "zh", "nl", "fi", "es", "tr"}
)


class ConfigError(ValueError):
    """Raised when required scanner configuration is invalid."""


@dataclass(frozen=True)
class Config:
    app_id: int
    currency: str
    locale: str
    minimum_discount: Decimal
    minimum_net_profit_usd: Decimal
    minimum_sale_price: Decimal | None
    maximum_sale_price: Decimal | None
    monitored_categories: tuple[str, ...]
    rare_collectible_terms: tuple[str, ...]
    discord_webhook_url: str
    database_path: str
    reference_price_field: str
    mannco_store_api_token: str | None

    @classmethod
    def from_environment(cls) -> "Config":
        load_dotenv()

        app_id = _read_int("APP_ID", 440)
        if app_id != 440:
            raise ConfigError("APP_ID must be 440 for Team Fortress 2.")

        try:
            minimum_discount = Decimal(os.getenv("MIN_DISCOUNT_PERCENT", "17"))
        except InvalidOperation as exc:
            raise ConfigError("MIN_DISCOUNT_PERCENT must be a number.") from exc
        if not minimum_discount.is_finite() or not 0 <= minimum_discount <= 100:
            raise ConfigError("MIN_DISCOUNT_PERCENT must be between 0 and 100.")
        minimum_net_profit_usd = _read_decimal("MIN_NET_PROFIT_USD", "0")
        if minimum_net_profit_usd < 0:
            raise ConfigError("MIN_NET_PROFIT_USD must be non-negative.")
        minimum_sale_price = _read_optional_decimal("MIN_SALE_PRICE")
        maximum_sale_price = _read_optional_decimal("MAX_SALE_PRICE")
        if (
            minimum_sale_price is not None
            and maximum_sale_price is not None
            and minimum_sale_price > maximum_sale_price
        ):
            raise ConfigError("MIN_SALE_PRICE cannot exceed MAX_SALE_PRICE.")

        categories = _read_csv(
            "MONITORED_CATEGORIES",
            ",".join(DEFAULT_MONITORED_CATEGORIES),
        )
        if not categories:
            raise ConfigError("MONITORED_CATEGORIES must include at least one category.")
        unknown = set(categories) - set(DEFAULT_MONITORED_CATEGORIES)
        if unknown:
            raise ConfigError(f"Unknown monitored categories: {', '.join(sorted(unknown))}")

        webhook = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
        if not _is_discord_webhook(webhook):
            raise ConfigError(
                "Set DISCORD_WEBHOOK_URL to an HTTPS Discord webhook in .env."
            )

        reference_price_field = os.getenv(
            "REFERENCE_PRICE_FIELD", "referencePrice"
        ).strip()
        if reference_price_field not in {"referencePrice", "suggestedPrice"}:
            raise ConfigError(
                "REFERENCE_PRICE_FIELD must be referencePrice or suggestedPrice."
            )

        rare_terms = tuple(
            dict.fromkeys(
                term.strip()
                for term in os.getenv("RARE_COLLECTIBLE_TERMS", "").split("|")
                if term.strip()
            )
        )
        currency = os.getenv("CURRENCY", "EUR").strip().upper()
        locale = os.getenv("LOCALE", "en").strip().lower()
        database_path = os.getenv("DATABASE_PATH", "data/deals.sqlite3").strip()
        mannco_store_api_token = os.getenv("MANNCO_STORE_API_TOKEN", "").strip()
        if not currency or not locale or not database_path:
            raise ConfigError("CURRENCY, LOCALE, and DATABASE_PATH must not be empty.")
        if currency not in SUPPORTED_CURRENCIES:
            raise ConfigError(f"Unsupported feed currency: {currency}.")
        if locale not in SUPPORTED_LOCALES:
            raise ConfigError(f"Unsupported feed locale: {locale}.")

        return cls(
            app_id=app_id,
            currency=currency,
            locale=locale,
            minimum_discount=minimum_discount,
            minimum_net_profit_usd=minimum_net_profit_usd,
            minimum_sale_price=minimum_sale_price,
            maximum_sale_price=maximum_sale_price,
            monitored_categories=categories,
            rare_collectible_terms=rare_terms,
            discord_webhook_url=webhook,
            database_path=database_path,
            reference_price_field=reference_price_field,
            mannco_store_api_token=mannco_store_api_token or None,
        )


def _read_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer.") from exc


def _read_optional_decimal(name: str) -> Decimal | None:
    value = os.getenv(name, "").strip()
    if not value:
        return None
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ConfigError(f"{name} must be a number.") from exc
    if not number.is_finite() or number < 0:
        raise ConfigError(f"{name} must be a non-negative number.")
    return number


def _read_decimal(name: str, default: str) -> Decimal:
    try:
        number = Decimal(os.getenv(name, default))
    except InvalidOperation as exc:
        raise ConfigError(f"{name} must be a number.") from exc
    if not number.is_finite():
        raise ConfigError(f"{name} must be a finite number.")
    return number


def _read_csv(name: str, default: str) -> tuple[str, ...]:
    values = os.getenv(name, default)
    return tuple(dict.fromkeys(part.strip() for part in values.split(",") if part.strip()))


def _is_discord_webhook(value: str) -> bool:
    parsed = urlparse(value)
    return (
        parsed.scheme == "https"
        and parsed.hostname in {"discord.com", "discordapp.com"}
        and parsed.path.startswith("/api/webhooks/")
    )
