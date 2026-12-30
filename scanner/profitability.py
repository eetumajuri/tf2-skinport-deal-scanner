"""Market-price lookups and conservative key-resale estimates."""

import re
import time
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

import aiohttp

PRICEDB_BASE_URL = "https://pricedb.io"
BACKPACK_TF_BASE_URL = "https://backpack.tf"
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
        mannco_api_token: str | None = None,
        backpack_tf_api_key: str | None = None,
        backpack_tf_token: str | None = None,
    ):
        self._session = session
        self._mannco_api_token = mannco_api_token
        self._backpack_tf_api_key = backpack_tf_api_key
        self._backpack_tf_token = backpack_tf_token
        self._snapshot_cache: dict[str, tuple[float, list]] = {}
        self._items_by_name: dict[str, str] | None = None
        self._price_cache: dict[str, tuple[float, Mapping]] = {}
        self._backpack_cache: dict[
            tuple[str, str], tuple[float, Mapping]
        ] = {}
        self._key_price_usd: Decimal | None = None
        self._key_price_at = 0.0
        self._usd_rates: dict[str, tuple[float, Decimal]] = {}

    async def market_quote(self, deal: Mapping) -> dict[str, str | None]:
        """Return Backpack.tf order values and listing cost per buy-order key."""
        if _is_unusual_non_warpaint(deal):
            # Never price these without the exact effect.
            return await self._quote_unusual(deal)
        try:
            item = await self._pricedb_item(str(deal["item_name"]))
            key_item = await self._pricedb_item(KEY_NAME)
            quote = self._quote_from_pricedb(item, key_item, deal)
            quote["market_source"] = "Backpack.tf via PriceDB"
            return quote
        except MarketDataError as pricedb_error:
            if not self._backpack_tf_api_key:
                raise MarketDataError(
                    f"{pricedb_error} Set BACKPACK_TF_API_KEY to enable direct "
                    "Backpack.tf buy-order fallback."
                ) from pricedb_error
            try:
                return await self._quote_from_backpack_tf(deal)
            except MarketDataError as backpack_error:
                raise MarketDataError(
                    f"PriceDB quote unavailable ({pricedb_error}); direct "
                    f"Backpack.tf quote unavailable ({backpack_error})."
                ) from backpack_error

    def _quote_from_pricedb(
        self,
        item: Mapping,
        key_item: Mapping,
        deal: Mapping,
    ) -> dict[str, str | None]:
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

    async def _quote_from_backpack_tf(
        self,
        deal: Mapping,
    ) -> dict[str, str | None]:
        item_query, quality = _backpack_item_query(deal)
        key_payload = await self._backpack_search(KEY_NAME, "Unique")
        key_buy = _best_listing(key_payload, "buy", None)
        key_sell = _best_listing(key_payload, "sell", None)
        key_buy_ref = _price_component(
            key_buy.get("currencies") if key_buy else None, "metal"
        )
        key_sell_ref = _price_component(
            key_sell.get("currencies") if key_sell else None, "metal"
        )
        if key_buy_ref is None or key_buy_ref <= 0:
            raise MarketDataError("Backpack.tf has no valid key buy order.")
        if key_sell_ref is None or key_sell_ref <= 0:
            key_sell_ref = key_buy_ref
        item_payload = await self._backpack_search(item_query, quality)
        buy_order = _best_listing(item_payload, "buy", key_buy_ref)
        sell_order = _best_listing(item_payload, "sell", key_sell_ref)
        buy_keys = _key_equivalent(
            buy_order.get("currencies") if buy_order else None, key_buy_ref
        )
        sell_keys = _key_equivalent(
            sell_order.get("currencies") if sell_order else None, key_sell_ref
        )
        sale_price = _decimal(deal.get("sale_price"))
        if sale_price is None or sale_price <= 0:
            raise MarketDataError("The listing has no valid purchase price.")
        sale_price /= Decimal(100)
        if buy_keys is None or buy_keys <= 0:
            raise MarketDataError(
                f"Backpack.tf has no valid buy order for {item_query!r}."
            )
        return {
            "market_source": "Backpack.tf Classifieds",
            "key_buy_ref": _text(key_buy_ref),
            "key_sell_ref": _text(key_sell_ref),
            "buy_order_keys": _text(buy_keys),
            "buy_order_ref": _text(
                _backpack_metal_value(
                    buy_order.get("currencies") if buy_order else None,
                    key_buy_ref,
                )
            ),
            "buy_order_price_per_key": _text(sale_price / buy_keys),
            "sell_order_keys": _text(sell_keys),
            "sell_order_ref": _text(
                _backpack_metal_value(
                    sell_order.get("currencies") if sell_order else None,
                    key_sell_ref,
                )
            ),
            "sell_order_price_per_key": (
                _text(sale_price / sell_keys)
                if sell_keys is not None and sell_keys > 0
                else None
            ),
        }

    async def _quote_unusual(self, deal: Mapping) -> dict[str, str | None]:
        if not self._backpack_tf_token:
            raise MarketDataError("Set BACKPACK_TF_TOKEN to price Unusual items.")
        item_name = await self._unusual_market_name(deal)
        key_orders = await self._snapshot(KEY_NAME)
        key_buy_ref = _price_component(
            _best_snapshot(key_orders, "buy", None), "metal"
        )
        if key_buy_ref is None or key_buy_ref <= 0:
            raise MarketDataError("Backpack.tf has no valid key buy order.")
        key_sell_ref = _price_component(
            _best_snapshot(key_orders, "sell", None), "metal"
        ) or key_buy_ref
        orders = await self._snapshot(item_name)
        quote_data = self._quote_from_pricedb(
            {
                "buy": _best_snapshot(orders, "buy", key_buy_ref),
                "sell": _best_snapshot(orders, "sell", key_sell_ref),
            },
            {"buy": {"metal": key_buy_ref}, "sell": {"metal": key_sell_ref}},
            deal,
        )
        quote_data["market_source"] = f"Backpack.tf listings: {item_name}"
        return quote_data

    async def _unusual_market_name(self, deal: Mapping) -> str:
        """Find the one known effect for this item named in the listing."""
        name = str(deal.get("item_name", "")).strip()
        if name.casefold().startswith("strange "):
            raise MarketDataError("Strange Unusual items are not supported yet.")
        base = re.sub(r"^unusual\s+", "", name, flags=re.IGNORECASE).casefold()
        texts = [
            str(text).casefold() for text in deal.get("listing_texts", ()) if text
        ]
        catalogue = await self._catalogue()
        effects = set()
        for known_name, sku in catalogue.items():
            parts = sku.split(";")
            if (
                len(parts) < 3
                or parts[1] != "5"
                or not any(re.fullmatch(r"u\d+", part) for part in parts)
                or not known_name.endswith(f" {base}")
            ):
                continue
            effect = known_name[: -len(base) - 1]
            pattern = rf"(?<!\w){re.escape(effect)}(?!\w)"
            if any(re.search(pattern, text) for text in texts):
                effects.add(effect)
        # "Flames" also matches inside "Burning Flames": keep the longer one.
        effects = {
            e for e in effects if not any(e != other and e in other for other in effects)
        }
        if len(effects) != 1:
            raise MarketDataError(f"Could not identify the Unusual effect of {name!r}.")
        return f"{effects.pop()} {base}".title()

    async def _snapshot(self, item_name: str) -> list:
        cached = self._snapshot_cache.get(item_name)
        if cached is not None and time.monotonic() - cached[0] < PRICE_CACHE_SECONDS:
            return cached[1]
        payload = await self._get_json(
            f"{BACKPACK_TF_BASE_URL}/api/classifieds/listings/snapshot",
            params={
                "token": self._backpack_tf_token,
                "appid": "440",
                "sku": item_name,
            },
        )
        listings = payload.get("listings") if isinstance(payload, Mapping) else None
        if not isinstance(listings, list):
            raise MarketDataError(f"Backpack.tf has no listings for {item_name!r}.")
        self._snapshot_cache[item_name] = (time.monotonic(), listings)
        return listings

    async def _catalogue(self) -> dict[str, str]:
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
        return self._items_by_name

    async def _backpack_search(
        self,
        item_name: str,
        quality: str,
    ) -> Mapping:
        cache_key = (item_name.casefold(), quality.casefold())
        cached = self._backpack_cache.get(cache_key)
        now = time.monotonic()
        if cached is not None and now - cached[0] < PRICE_CACHE_SECONDS:
            return cached[1]
        if not self._backpack_tf_api_key:
            raise MarketDataError("BACKPACK_TF_API_KEY is not configured.")
        payload = await self._get_json(
            f"{BACKPACK_TF_BASE_URL}/api/classifieds/search/v1",
            params={
                "key": self._backpack_tf_api_key,
                "appid": "440",
                "item": item_name,
                "quality": quality,
                "tradable": "1",
                "craftable": "1",
                "intent": "both",
                "page_size": "30",
            },
        )
        if not isinstance(payload, Mapping):
            raise MarketDataError("Backpack.tf returned an invalid search response.")
        self._backpack_cache[cache_key] = (time.monotonic(), payload)
        return payload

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

        await self._catalogue()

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
        params: Mapping[str, str] | None = None,
    ) -> object:
        try:
            async with self._session.get(
                url,
                headers=headers,
                params=params,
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


def _currencies(price: object) -> tuple[Decimal, Decimal] | None:
    """Return (keys, metal); an omitted one is zero, but not both."""
    if not isinstance(price, Mapping) or not ({"keys", "metal"} & set(price)):
        return None
    keys = _decimal(price.get("keys", 0))
    metal = _decimal(price.get("metal", 0))
    if keys is None or metal is None or keys < 0 or metal < 0:
        return None
    return keys, metal


def _key_equivalent(price: object, key_metal: Decimal) -> Decimal | None:
    amounts = _currencies(price)
    if amounts is None:
        return None
    return amounts[0] + amounts[1] / key_metal


def _best_snapshot(
    listings: list, side: str, key_metal: Decimal | None
) -> Mapping | None:
    """Highest buy or lowest sell currencies from a snapshot."""
    prices = [
        entry["currencies"]
        for entry in listings
        if isinstance(entry, Mapping)
        and entry.get("intent") == side
        and _currencies(entry.get("currencies")) is not None
    ]
    if not prices:
        return None
    # With no key rate we are pricing the key itself, which is listed in metal.
    if key_metal is None:
        prices = [p for p in prices if _currencies(p)[0] == 0]
        value = lambda p: _currencies(p)[1]
    else:
        value = lambda p: _key_equivalent(p, key_metal)
    return (max if side == "buy" else min)(prices, key=value, default=None)


def _best_listing(
    payload: Mapping,
    side: str,
    key_metal: Decimal | None,
) -> Mapping | None:
    bucket = payload.get(side)
    listings = bucket.get("listings") if isinstance(bucket, Mapping) else bucket
    if not isinstance(listings, list):
        return None
    valid = [
        listing
        for listing in listings
        if isinstance(listing, Mapping)
        and isinstance(listing.get("currencies"), Mapping)
    ]
    if not valid:
        return None
    if key_metal is None or key_metal <= 0:
        def raw_price(listing: Mapping) -> tuple[Decimal, Decimal]:
            currencies = listing["currencies"]
            return (
                _price_component(currencies, "keys") or Decimal(0),
                _price_component(currencies, "metal") or Decimal(0),
            )

        return (max if side == "buy" else min)(valid, key=raw_price)
    priced = [
        (value, listing)
        for listing in valid
        if (
            value := _key_equivalent(listing.get("currencies"), key_metal)
        )
        is not None
    ]
    if not priced:
        return None
    return (max if side == "buy" else min)(priced, key=lambda pair: pair[0])[1]


def _backpack_item_query(deal: Mapping) -> tuple[str, str]:
    name = str(deal.get("item_name", "")).strip()
    quality = str(deal.get("quality", "")).strip()
    if not quality:
        tags = deal.get("market_tags")
        if isinstance(tags, (list, tuple)):
            quality = next(
                (
                    value
                    for value in tags
                    if isinstance(value, str)
                    and value.casefold() in {"unusual", "strange"}
                ),
                "",
            )
    if quality and name.casefold().startswith(f"{quality.casefold()} "):
        name = name[len(quality) :].strip()

    categories = deal.get("categories")
    is_warpaint = (
        "war paint" in name.casefold()
        or (
            isinstance(categories, (list, tuple))
            and any("warpaint" in str(category) for category in categories)
        )
    )
    tags = deal.get("market_tags")
    if quality.casefold() == "unusual" and is_warpaint and isinstance(
        tags, (list, tuple)
    ):
        excluded = {
            "unusual",
            "strange",
            "war paint",
            "well-worn",
            "minimal wear",
            "field-tested",
            "battle scarred",
            "factory new",
            "mercenary",
            "commando",
            "assassin",
            "elite",
        }
        effects = [
            tag.strip()
            for tag in tags
            if isinstance(tag, str)
            and tag.strip()
            and tag.casefold() not in excluded
            and not tag.casefold().endswith(" collection")
        ]
        if effects:
            effect = effects[-1]
            if not name.casefold().startswith(f"{effect.casefold()} "):
                name = f"{effect} {name}"
    return name, quality or "Unique"


def _backpack_metal_value(
    price: object,
    key_metal: Decimal | None,
) -> Decimal | None:
    amounts = _currencies(price)
    if key_metal is None or key_metal <= 0 or amounts is None:
        return None
    return amounts[0] * key_metal + amounts[1]


def _is_unusual_non_warpaint(deal: Mapping) -> bool:
    name = str(deal.get("item_name", "")).casefold()
    if "war paint" in name or any(
        "warpaint" in str(c) for c in deal.get("categories", ())
    ):
        return False
    return (
        str(deal.get("quality", "")).casefold() == "unusual"
        or name.startswith("unusual ")
        or "unusual_hats" in deal.get("categories", ())
    )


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
