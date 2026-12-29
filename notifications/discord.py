"""Asynchronous Discord webhook delivery with bounded retries."""

import asyncio
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

import aiohttp


class NotificationError(RuntimeError):
    """Raised when a webhook notification could not be delivered."""


class PermanentNotificationError(NotificationError):
    """Raised for webhook responses that should not be retried."""


class DiscordNotifier:
    def __init__(
        self,
        session: aiohttp.ClientSession,
        webhook_url: str,
        max_attempts: int = 5,
    ):
        self._session = session
        self._webhook_url = webhook_url
        self._max_attempts = max_attempts

    async def send(self, deal: Mapping) -> None:
        payload = _embed_payload(deal)
        last_error = "unknown delivery error"

        for attempt in range(self._max_attempts):
            try:
                async with self._session.post(
                    self._webhook_url,
                    json=payload,
                    params={"wait": "true"},
                    allow_redirects=False,
                ) as response:
                    if 200 <= response.status < 300:
                        return
                    if response.status == 429:
                        retry_after = await _retry_after(response)
                        last_error = "Discord rate limit"
                        if attempt + 1 == self._max_attempts:
                            break
                        response.release()
                        await asyncio.sleep(retry_after)
                        continue
                    if response.status >= 500:
                        last_error = f"Discord server error {response.status}"
                    else:
                        raise PermanentNotificationError(
                            f"Discord rejected webhook with HTTP {response.status}."
                        )
            except PermanentNotificationError:
                raise
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                last_error = type(exc).__name__

            if attempt + 1 < self._max_attempts:
                await asyncio.sleep(min(2**attempt, 16))

        raise NotificationError(
            f"Discord delivery failed after {self._max_attempts} attempts: {last_error}."
        )


async def _retry_after(response: aiohttp.ClientResponse) -> float:
    header = response.headers.get("Retry-After")
    if header:
        try:
            return max(0.0, float(header))
        except ValueError:
            pass
    try:
        body = await response.json(content_type=None)
    except (aiohttp.ClientError, ValueError):
        return 2.0
    try:
        return max(0.0, float(body.get("retry_after", 2.0)))
    except (AttributeError, TypeError, ValueError):
        return 2.0


def _embed_payload(deal: Mapping) -> dict:
    sale = _format_price(deal.get("sale_price"), deal.get("currency", ""))
    reference = _format_price(
        deal.get("reference_price"), deal.get("currency", "")
    )
    categories = ", ".join(
        category.replace("_", " ").title()
        for category in deal.get("categories", [])
    )
    discount = _decimal(deal.get("discount_percent"))
    discount_text = f"{discount:.1f}%" if discount is not None else "unknown"
    detected_at = deal.get("detected_at")
    fields = [
        {"name": "Category", "value": categories or "Uncategorized", "inline": True},
        {"name": "Sale price", "value": sale, "inline": True},
        {"name": "Reference price", "value": reference, "inline": True},
        {"name": "Discount", "value": discount_text, "inline": True},
    ]
    profitability = deal.get("profitability")
    if isinstance(profitability, Mapping):
        fields.extend(_profitability_fields(profitability))
    elif profitability is None:
        fields.append(
            {
                "name": "Key resale estimate",
                "value": "Unavailable (market data or Mannco.store API token missing).",
                "inline": False,
            }
        )
    listing_url = deal.get("listing_url")
    if isinstance(listing_url, str):
        fields.append(
            {
                "name": "Skinport listing",
                "value": f"[Open this exact item]({listing_url})",
                "inline": False,
            }
        )
    embed = {
        "title": str(deal.get("item_name", "TF2 listing"))[:256],
        "description": (
            "Potential deal meets the configured threshold. Verify the listing "
            "and reference price before purchase."
        ),
        "color": 0x2ECC71,
        "fields": fields,
        "footer": {
            "text": (
                "Profit estimates use PriceDB and Mannco.store; 5% Mannco.store "
                "seller fee included, $1 withdrawal fee excluded. Prices can change."
            )
        },
    }
    if isinstance(deal.get("listing_url"), str):
        embed["url"] = deal["listing_url"]
    if isinstance(detected_at, str):
        embed["timestamp"] = detected_at
    return {"username": "TF2 Skinport Scanner", "embeds": [embed]}


def _profitability_fields(profitability: Mapping) -> list[dict]:
    key_price = _usd(profitability.get("key_price_usd"))
    price_in_keys = _decimal(profitability.get("price_in_keys"))
    if key_price is None or price_in_keys is None:
        return [
            {
                "name": "Key resale estimate",
                "value": "Unavailable (market price data is incomplete).",
                "inline": False,
            }
        ]

    fields = [
        {
            "name": "Skinport cost / key (Mannco.store)",
            "value": (
                f"{_usd(profitability.get('purchase_price_usd'))} / {key_price} "
                f"= {price_in_keys:.2f} keys"
            ),
            "inline": False,
        }
    ]
    key_buy = _metal(profitability.get("backpack_key_buy_metal"))
    key_sell = _metal(profitability.get("backpack_key_sell_metal"))
    if key_buy is not None and key_sell is not None:
        key_average = _metal(profitability.get("backpack_key_average_metal"))
        fields.append(
            {
                "name": "Backpack.tf key price",
                "value": (
                    f"Buy {key_buy} ref · sell {key_sell} ref · "
                    f"average {key_average} ref per key"
                ),
                "inline": False,
            }
        )
    for metric, label in (
        ("backpack_buyout_metal", "Backpack.tf item buyout"),
        ("backpack_sell_order_metal", "Backpack.tf item sell order"),
    ):
        metal = _metal(profitability.get(metric))
        if metal is not None:
            fields.append(
                {
                    "name": label,
                    "value": f"{metal} refined equivalent",
                    "inline": True,
                }
            )
    scenarios = (
        ("buy", "Backpack.tf bot buy (instant sale)"),
        ("sell", "Backpack.tf sell order (indicative)"),
    )
    for side, label in scenarios:
        keys = _decimal(profitability.get(f"{side}_order_keys"))
        net = _usd(profitability.get(f"{side}_order_net_usd"))
        profit = _decimal(profitability.get(f"{side}_order_profit_usd"))
        if keys is None or net is None or profit is None:
            value = "No valid PriceDB quote."
        else:
            sign = "+" if profit >= 0 else "−"
            value = (
                f"{keys:.2f} keys → {net} net "
                f"(profit/loss: {sign}{_usd(abs(profit))})"
            )
        fields.append({"name": label, "value": value, "inline": False})
    average_keys = _decimal(profitability.get("average_order_keys"))
    average_net = _usd(profitability.get("average_order_net_usd"))
    average_profit = _decimal(profitability.get("average_order_profit_usd"))
    if (
        average_keys is not None
        and average_net != "Unavailable"
        and average_profit is not None
    ):
        sign = "+" if average_profit >= 0 else "−"
        fields.append(
            {
                "name": "Buy/sell midpoint (estimate)",
                "value": (
                    f"{average_keys:.2f} keys → {average_net} net "
                    f"(profit/loss: {sign}{_usd(abs(average_profit))})"
                ),
                "inline": False,
            }
        )
    target = _usd(profitability.get("profit_target_usd"))
    target_met = profitability.get("profit_target_met") == "True"
    if target != "Unavailable":
        fields.append(
            {
                "name": "Bot buyout profit target (info only)",
                "value": f"{target}: {'met' if target_met else 'not met'}",
                "inline": False,
            }
        )
    return fields


def _metal(value: object) -> Decimal | None:
    return _decimal(value)


def _usd(value: object) -> str:
    amount = _decimal(value)
    return "Unavailable" if amount is None else f"${amount:,.2f}"


def _format_price(value: object, currency: object) -> str:
    amount = _decimal(value)
    if amount is None:
        return "Unavailable"
    amount /= Decimal(100)
    currency_code = str(currency or "")
    symbols = {"EUR": "€", "USD": "$", "GBP": "£"}
    symbol = symbols.get(currency_code, f"{currency_code} ")
    return f"{symbol}{amount:,.2f}"


def _decimal(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None
