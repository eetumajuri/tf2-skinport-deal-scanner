"""Market-price lookups and conservative key-resale estimates."""

import time
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

import aiohttp

PRICEDB_BASE_URL = "https://pricedb.io"
MANNCO_BASE_URL = "https://api.mannco.store"
FX_BASE_URL = "https://open.er-api.com/v6/latest"
KEY_NAME = "Mann Co. Supply Crate Key"
KEY_SLUG = "mann-co-supply-crate-key"
MANNCO_SELL_FEE = Decimal("0.05")
PRICE_CACHE_SECONDS = 300
FX_CACHE_SECONDS = 3600


class MarketDataError(RuntimeError):
    """Raised when a market price cannot be safely used."""


class ProfitabilityCalculator:
    def __init__(
        self,
        session: aiohttp.ClientSession,
        mannco_api_token: str | None,
    ):
        self._session = session
        self._mannco_api_token = mannco_api_token
        self._items_by_name: dict[str, str] | None = None
        self._price_cache: dict[str, tuple[float, Mapping]] = {}
        self._key_price_usd: Decimal | None = None
        self._key_price_at = 0.0
        self._usd_rates: dict[str, tuple[float, Decimal]] = {}

    async def market_quote(self, deal: Mapping) -> dict[str, str | None]:
        """Return Backpack.tf order values and listing cost per buy-order key."""
        item = await self._pricedb_item(str(deal["item_name"]))
        key_item = await self._pricedb_item(KEY_NAME)
        key_buy_metal = _price_component(key_item.get("buy"), "metal")
        key_sell_metal = _price_component(key_item.get("sell"), "metal")
        sale_price = _decimal(deal.get("sale_price"))
        if sale_price is None or sale_price <= 0:
            raise MarketDataError("The listing has no valid purchase price.")
        sale_price /= Decimal(100)

        result: dict[str, str | None] = {
            "market_source": "Backpack.tf via PriceDB",
            "key_buy_ref": _text(key_buy_metal),
            "key_sell_ref": _text(key_sell_metal),
            "buy_order_keys": None,
            "buy_order_ref": None,
            "buy_order_price_per_key": None,
            "sell_order_keys": None,
            "sell_order_ref": None,
            "sell_order_price_per_key": None,
        }
        for side, key_rate in (
            ("buy", key_buy_metal),
            ("sell", key_sell_metal),
        ):
            amount_in_keys = (
                _key_equivalent(item.get(side), key_rate)
                if key_rate is not None and key_rate > 0
                else None
            )
            value_in_ref = _backpack_metal_value(item.get(side), key_rate)
            if amount_in_keys is None or amount_in_keys <= 0:
                continue
            result[f"{side}_order_keys"] = _text(amount_in_keys)
            result[f"{side}_order_ref"] = _text(value_in_ref)
            result[f"{side}_order_price_per_key"] = _text(
                sale_price / amount_in_keys
            )

        if result["buy_order_price_per_key"] is None:
            raise MarketDataError(
                "PriceDB has no valid Backpack.tf buy order for the item."
            )
        return result

    async def estimate(self, deal: Mapping) -> dict[str, str | None]:
        """Estimate USD profit using both PriceDB buy and sell prices."""
        if not self._mannco_api_token:
            raise MarketDataError(
                "Set MANNCO_STORE_API_TOKEN to enable profit estimates."
            )

        item = await self._pricedb_item(str(deal["item_name"]))
        key_item = await self._pricedb_item(KEY_NAME)
        key_buy_metal = _price_component(key_item.get("buy"), "metal")
        key_sell_metal = _price_component(key_item.get("sell"), "metal")
        if key_sell_metal is None or key_sell_metal <= 0:
            raise MarketDataError("PriceDB has no valid Mann Co. key metal price.")
        key_average_metal = (
            (key_buy_metal + key_sell_metal) / Decimal(2)
            if key_buy_metal is not None
            else None
        )

        key_price_usd = await self._mannco_key_price()
        purchase_currency = str(deal.get("currency", "")).upper()
        purchase_price = _decimal(deal.get("sale_price"))
        if purchase_price is None or purchase_price < 0:
            raise MarketDataError("The listing has no valid purchase price.")
        purchase_price /= Decimal(100)
        purchase_price_usd = purchase_price * await self._usd_rate(
            purchase_currency
        )

        result: dict[str, str | None] = {
            "purchase_price_usd": _text(purchase_price_usd),
            "key_price_usd": _text(key_price_usd),
            "price_in_keys": _text(purchase_price_usd / key_price_usd),
            "pricedb_time": _text(item.get("time")),
            "backpack_key_buy_metal": _text(key_buy_metal),
            "backpack_key_sell_metal": _text(key_sell_metal),
            "backpack_key_average_metal": _text(key_average_metal),
            "buy_order_keys": None,
            "backpack_buyout_metal": None,
            "buy_order_net_usd": None,
            "buy_order_profit_usd": None,
            "sell_order_keys": None,
            "backpack_sell_order_metal": None,
            "sell_order_net_usd": None,
            "sell_order_profit_usd": None,
            "average_order_keys": None,
            "average_order_net_usd": None,
            "average_order_profit_usd": None,
        }

        for side in ("buy", "sell"):
            amount_in_keys = _key_equivalent(item.get(side), key_sell_metal)
            if amount_in_keys is None:
                continue
            quote = item.get(side)
            key_rate = key_buy_metal if side == "buy" else key_sell_metal
            metal_value = _backpack_metal_value(quote, key_rate)
            if metal_value is not None:
                result[
                    "backpack_buyout_metal"
                    if side == "buy"
                    else "backpack_sell_order_metal"
                ] = _text(metal_value)
            net_usd = amount_in_keys * key_price_usd * (
                Decimal(1) - MANNCO_SELL_FEE
            )
            result[f"{side}_order_keys"] = _text(amount_in_keys)
            result[f"{side}_order_net_usd"] = _text(net_usd)
            result[f"{side}_order_profit_usd"] = _text(
                net_usd - purchase_price_usd
            )

        buy_keys = _decimal(result["buy_order_keys"])
        sell_keys = _decimal(result["sell_order_keys"])
        buy_net = _decimal(result["buy_order_net_usd"])
        sell_net = _decimal(result["sell_order_net_usd"])
        buy_profit = _decimal(result["buy_order_profit_usd"])
        sell_profit = _decimal(result["sell_order_profit_usd"])
        if buy_keys is not None and sell_keys is not None:
            result["average_order_keys"] = _text(
                (buy_keys + sell_keys) / Decimal(2)
            )
        if buy_net is not None and sell_net is not None:
            average_net = (buy_net + sell_net) / Decimal(2)
            result["average_order_net_usd"] = _text(average_net)
            result["average_order_profit_usd"] = _text(
                average_net - purchase_price_usd
            )
        if all(
            result[f"{side}_order_profit_usd"] is None
            for side in ("buy", "sell")
        ):
            raise MarketDataError("PriceDB has no valid buy or sell prices.")
        return result

    async def _pricedb_item(self, item_name: str) -> Mapping:
        cache_key = item_name.casefold()
        cached = self._price_cache.get(cache_key)
        now = time.monotonic()
        if cached is not None and now - cached[0] < PRICE_CACHE_SECONDS:
            return cached[1]

        if self._items_by_name is None:
            payload = await self._get_json(f"{PRICEDB_BASE_URL}/api/items")
            items = payload.get("items") if isinstance(payload, Mapping) else payload
            if not isinstance(items, list):
                raise MarketDataError("PriceDB returned an invalid item catalogue.")
            self._items_by_name = {
                name.casefold(): sku
                for entry in items
                if isinstance(entry, Mapping)
                and isinstance((name := entry.get("name")), str)
                and isinstance((sku := entry.get("sku")), str)
            }

        sku = self._items_by_name.get(cache_key)
        if sku is None:
            raise MarketDataError(f"PriceDB has no exact match for {item_name!r}.")
        payload = await self._get_json(
            f"{PRICEDB_BASE_URL}/api/item/{quote(sku, safe='')}"
        )
        item = payload.get("item", payload) if isinstance(payload, Mapping) else None
        if not isinstance(item, Mapping):
            raise MarketDataError(f"PriceDB returned invalid prices for {item_name!r}.")
        source = item.get("source")
        if not isinstance(source, str) or source.casefold() != "bptf":
            raise MarketDataError(
                f"PriceDB has no Backpack.tf price for {item_name!r}."
            )
        self._price_cache[cache_key] = (time.monotonic(), item)
        return item

    async def _mannco_key_price(self) -> Decimal:
        if (
            self._key_price_usd is not None
            and time.monotonic() - self._key_price_at < PRICE_CACHE_SECONDS
        ):
            return self._key_price_usd
        url = (
            f"{MANNCO_BASE_URL}/item/pricing/"
            f"{quote(KEY_SLUG, safe='')}"
        )
        payload = await self._get_json(
            url,
            headers={"Authorization": f"Bearer {self._mannco_api_token}"},
        )
        item = payload.get("item", payload) if isinstance(payload, Mapping) else None
        price_cents = (
            _decimal(item.get("lowest_sale_price"))
            if isinstance(item, Mapping)
            else None
        )
        if price_cents is None or price_cents <= 0:
            raise MarketDataError(
                "Mannco.store has no valid lowest sale price for the key."
            )
        self._key_price_usd = price_cents / Decimal(100)
        self._key_price_at = time.monotonic()
        return self._key_price_usd

    async def _usd_rate(self, currency: str) -> Decimal:
        if currency == "USD":
            return Decimal(1)
        cached = self._usd_rates.get(currency)
        if cached is not None and time.monotonic() - cached[0] < FX_CACHE_SECONDS:
            return cached[1]
        payload = await self._get_json(
            f"{FX_BASE_URL}/{quote(currency, safe='')}"
        )
        rates = payload.get("rates") if isinstance(payload, Mapping) else None
        rate = _decimal(rates.get("USD")) if isinstance(rates, Mapping) else None
        if rate is None or rate <= 0:
            raise MarketDataError(
                f"Could not get a valid USD exchange rate for {currency!r}."
            )
        self._usd_rates[currency] = (time.monotonic(), rate)
        return rate

    async def _get_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> object:
        try:
            async with self._session.get(
                url,
                headers=headers,
                allow_redirects=False,
            ) as response:
                if response.status != 200:
                    raise MarketDataError(
                        f"Market data request failed with HTTP {response.status}."
                    )
                try:
                    return await response.json(content_type=None)
                except (aiohttp.ClientError, ValueError) as exc:
                    raise MarketDataError(
                        "Market data service returned invalid JSON."
                    ) from exc
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise MarketDataError(
                f"Market data request failed: {type(exc).__name__}."
            ) from exc


def _key_equivalent(price: object, key_metal: Decimal) -> Decimal | None:
    if not isinstance(price, Mapping):
        return None
    keys = _price_component(price, "keys")
    metal = _price_component(price, "metal")
    if keys is None or metal is None or keys < 0 or metal < 0:
        return None
    return keys + metal / key_metal


def _backpack_metal_value(
    price: object,
    key_metal: Decimal | None,
) -> Decimal | None:
    if key_metal is None or key_metal <= 0 or not isinstance(price, Mapping):
        return None
    keys = _price_component(price, "keys")
    metal = _price_component(price, "metal")
    if keys is None or metal is None:
        return None
    return keys * key_metal + metal


def _price_component(price: object, name: str) -> Decimal | None:
    if not isinstance(price, Mapping):
        return None
    value = _decimal(price.get(name))
    return value if value is not None and value >= 0 else None


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _text(value: object) -> str | None:
    number = _decimal(value)
    if number is None:
        return None
    return str(number)
